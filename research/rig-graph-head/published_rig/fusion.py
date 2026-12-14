import argparse
import json
from pathlib import Path
import sys
import time
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

sys.path.insert(0, str(Path(__file__).resolve().parent))
from load_conv import UNet3D, LocalDecoder, REV

LIMIT = 1.16
ROLE_TO_PART = [0, 1, 1, 2, 3, 4, 5]


def sample(vol, xyz):
    return (
        F.grid_sample(
            vol,
            (xyz / LIMIT)[:, :, None, None, :],
            align_corners=True,
            padding_mode="border",
        )
        .squeeze(-1)
        .squeeze(-1)
        .transpose(1, 2)
    )


def gridbook(file, device):
    return torch.tensor(
        np.load(file)["prior"].astype("f").transpose(0, 3, 2, 1).copy(), device=device
    )[None]


class Fusion(nn.Module):
    def __init__(self):
        super().__init__()
        self.visual = nn.Sequential(nn.LayerNorm(1024), nn.Linear(1024, 12))
        self.encoder = UNet3D(
            32, 32, f_maps=[16, 32, 48], num_groups=4, is_segmentation=False
        )
        self.decoder = LocalDecoder(
            dim=3, c_dim=32, hidden_size=80, n_blocks=5, padding=0
        )
        self.decoder.fc_out = nn.Linear(80, 43)
        self.coarse = nn.Conv3d(32, 1, 1)
        nn.init.zeros_(self.coarse.weight)
        nn.init.zeros_(self.coarse.bias)
        nn.init.normal_(self.decoder.fc_out.weight, std=0.02)
        nn.init.zeros_(self.decoder.fc_out.bias)

    def encode(self, prior, tokens):
        b = len(prior)
        n = 32
        line = torch.linspace(-LIMIT, LIMIT, n, device=prior.device)
        z, y, x = torch.meshgrid(line, line, line, indexing="ij")
        xyz = torch.stack([x, y, z]).unsqueeze(0).expand(b, -1, -1, -1, -1)
        rgb = self.visual(tokens).transpose(1, 2).reshape(b, 12, 8, 8)
        uv = torch.stack([x[:, 0, :] * 0.85, -z[:, 0, :] * 0.85], -1)[None].expand(
            b, -1, -1, -1
        )
        spatial = (
            F.grid_sample(rgb, uv, align_corners=False, padding_mode="border")
            .unsqueeze(3)
            .expand(-1, -1, -1, n, -1)
        )
        globalrgb = rgb.mean((2, 3))[:, :, None, None, None].expand_as(spatial)
        small = F.interpolate(
            prior, size=(n, n, n), mode="trilinear", align_corners=True
        )
        g = self.encoder(
            torch.cat(
                [small * 5, xyz, xyz.norm(dim=1, keepdim=True), spatial, globalrgb], 1
            )
        )
        return g, self.coarse(g), prior

    def query(self, xyz, context):
        grid, coarse, vol = context
        h = self.decoder(xyz / (2 * LIMIT), {"grid": grid})
        raw = sample(vol[:, :1], xyz)
        skin = raw + 0.30 * sample(coarse, xyz).tanh() + 0.05 * h[:, :, :1].tanh()
        sdf = torch.cat([skin, 0.10 * h[:, :, 1:6]], 2)
        d = 0.10 * h[:, :, 13:].view(*xyz.shape[:2], 10, 3)
        side = xyz[:, :, 0, None] * xyz.new_tensor([1, -1, 0, 0, 1, -1, 0, 0, 0, 0])
        return sdf, h[:, :, 6:13], d * (side >= 0)[:, :, :, None]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("pack", type=Path)
    p.add_argument("queries", type=Path)
    p.add_argument("normal", type=Path)
    p.add_argument("priors", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--epochs", type=int, default=12)
    a = p.parse_args()
    torch.manual_seed(29071)
    torch.cuda.set_per_process_memory_fraction(0.33)
    torch.set_float32_matmul_precision("high")
    rng = np.random.default_rng(29071)
    cases = []
    records = json.loads((a.pack / "manifest.json").read_text("utf8"))["cases"]
    for c in records:
        if c["split"] != "train":
            continue
        name = c["id"]
        d = dict(np.load(a.queries / name / "queries.npz"))
        ex = np.load(a.normal / name / "normals.npz")
        d["field"] = ex["field"]
        d["norm"] = ex["norm"]
        d["id"] = name
        vi = next(
            i
            for i, v in enumerate(c["views"])
            if Path(v["path"]).name
            == ("view-03.png" if name == "vitruvian" else "view-front.png")
        )
        d["token"] = torch.tensor(
            np.load(a.pack / name / "tokens.npy")[vi].astype("f"), device="cuda"
        )[None]
        d["prior"] = gridbook(a.priors / (name + ".npz"), "cuda")
        cases.append(d)
    a.out.mkdir(parents=True, exist_ok=False)
    model = Fusion().cuda()
    opt = torch.optim.AdamW(model.parameters(), lr=0.0009, weight_decay=0.0005)
    chunk = 4096
    batch = 2
    rows = [
        (i, j, min(j + chunk, len(d["xyz"])))
        for i, d in enumerate(cases)
        for j in range(0, len(d["xyz"]), chunk)
    ]
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(
        opt, T_max=a.epochs * ((len(rows) + batch - 1) // batch), eta_min=0.00007
    )
    start = time.perf_counter()
    rmap = torch.tensor(ROLE_TO_PART, device="cuda")
    avg = lambda x, sel: ((x * sel).sum((0, 1)) / sel.sum((0, 1)).clamp_min(1)).mean()
    for ep in range(1, a.epochs + 1):
        order = rng.permutation(len(rows))
        perms = [rng.permutation(len(d["xyz"])) for d in cases]
        vals = []
        coverage = 0
        for j in range(0, len(order), batch):
            cols = [[] for _ in range(9)]
            priors = []
            tokens = []
            for row in order[j : j + batch]:
                ci, st, en = rows[row]
                d = cases[ci]
                idx = perms[ci][st:en]
                coverage += len(idx)
                ok = np.arange(chunk) < len(idx)
                idx = np.pad(idx, (0, chunk - len(idx)), mode="edge")
                si = rng.integers(len(d["surf"]), size=1280)
                s = d["surf"][si]
                normal = d["norm"][si].astype("f")
                eps = rng.uniform(0.006, 0.018, (len(s), 1)).astype("f")
                xyz = np.concatenate(
                    [d["xyz"][idx], s, s + normal * eps, s - normal * eps]
                )
                ls = [
                    xyz,
                    d["field"][idx].astype("f"),
                    ok,
                    d["role"][si].astype("int64"),
                    d["delta"][si].astype("f"),
                    d["mask"][si],
                    eps[:, 0],
                    normal,
                    s,
                ]
                priors.append(d["prior"])
                tokens.append(d["token"])
                for col, val in zip(cols, ls):
                    col.append(val)
            x, gt, ok, role, dt, known, eps = [
                torch.as_tensor(np.stack(v), device="cuda") for v in cols[:7]
            ]
            opt.zero_grad(set_to_none=True)
            cx = model.encode(torch.cat(priors), torch.cat(tokens))
            field, sem, delta = model.query(x, cx)
            sq = field[:, :chunk]
            err = (sq.clamp(-0.15, 0.15) - gt).abs()
            near = (gt.abs() < 0.05) & ok[:, :, None]
            pos = (gt > 0) & ok[:, :, None]
            neg = (gt <= 0) & ok[:, :, None]
            dist = avg(err, near) + 0.25 * avg(err, ok[:, :, None].expand_as(err))
            cls = 0.5 * (
                avg(F.softplus(-sq / 0.012), pos) + avg(F.softplus(sq / 0.012), neg)
            )
            center, outer, inner = field[:, chunk:].chunk(3, 1)
            part = rmap[role][:, :, None]
            val = lambda z: z.gather(-1, part).squeeze(-1)
            thin = part.squeeze(-1) > 1
            t0 = thin.float() * 0.014
            normal = (
                (val(center) - t0).abs().mean()
                + 0.5 * (val(outer) - (t0 - eps)).abs().mean()
                + 0.5 * (val(inner) - torch.where(thin, t0 - eps, eps)).abs().mean()
            )
            seg = F.cross_entropy(
                sem[:, chunk : chunk + role.shape[1]].reshape(-1, 7), role.flatten()
            )
            pdelta = delta[:, chunk : chunk + role.shape[1]]
            de = F.smooth_l1_loss(pdelta, dt, beta=0.008, reduction="none").mean(-1)
            active = known & (dt.norm(dim=-1) > 0.001)
            pose = avg(de, active) + 0.3 * avg(de, known)
            coarse = cx[1].tanh()
            rough = sum(coarse.diff(n=2, dim=k).square().mean() for k in (2, 3, 4))
            loss = 18 * dist + cls + 8 * normal + 0.5 * seg + 16 * pose + 0.09 * rough
            assert torch.isfinite(loss)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(
                model.parameters(), 3, error_if_nonfinite=True
            )
            opt.step()
            sched.step()
            vals.append(float(loss.detach()))
        assert coverage == sum(len(d["xyz"]) for d in cases)
        log = {
            "epoch": ep,
            "updates": len(vals),
            "queries": coverage,
            "loss": float(np.mean(vals)),
            "elapsed_s": time.perf_counter() - start,
        }
        print(log, flush=True)
        with (a.out / "history.jsonl").open("a") as f:
            f.write(json.dumps(log) + "\n")
        if ep in (1, a.epochs):
            torch.save(
                {
                    "state": model.state_dict(),
                    "epoch": ep,
                    "source": REV,
                    "train": [d["id"] for d in cases],
                },
                a.out / f"epoch-{ep:02}.pt",
            )


if __name__ == "__main__":
    main()
