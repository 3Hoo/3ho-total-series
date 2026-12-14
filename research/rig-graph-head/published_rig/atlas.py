import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import hashlib
import sys
import time
from types import SimpleNamespace
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

sys.path.insert(0, str(Path(__file__).resolve().parent))
from chart_data import H, W, domain

SRC = Path(
    os.environ.get(
        "ATLAS_SRC",
        str(Path(os.environ.get("LOCALAPPDATA", "")) / "3ho-model-cache/AtlasNet"),
    )
)
REV = "c9aba65c670182b71ff55afc5fadcea9e43eecd8"
assert (
    hashlib.sha256(
        (SRC / "model/model_blocks.py").read_bytes().replace(b"\r\n", b"\n")
    ).hexdigest()
    == "c316dd3384901f3c890a11fe8dabd578c20e3fa51bd47eaced19c1bb8a014f61"
)
sp = importlib.util.spec_from_file_location(
    "atlas_mapping", SRC / "model/model_blocks.py"
)
ref = importlib.util.module_from_spec(sp)
sp.loader.exec_module(ref)


class Atlas(nn.Module):
    def __init__(self, rank=0):
        super().__init__()
        self.image = nn.Sequential(
            nn.LayerNorm(1024), nn.Linear(1024, 128), nn.SiLU(), nn.Linear(128, 96)
        )
        self.origin = nn.Linear(96, 3)
        self.mode = nn.Linear(96, 2)
        self.embedding = nn.Parameter(torch.randn(1, 20, 40, 80) * 0.035)
        self.mapper = ref.Mapping2Dto3D(
            SimpleNamespace(
                bottleneck_size=96,
                dim_template=20 + 24,
                hidden_neurons=96,
                num_layers=3,
                activation="softplus",
            )
        )
        self.mapper.last_conv = nn.Conv1d(96, 15 + 180, 1)
        nn.init.normal_(self.mapper.last_conv.weight, std=0.015)
        nn.init.zeros_(self.mapper.last_conv.bias)
        self.rank = rank
        if rank:
            self.coeff = nn.Linear(96, rank)
            self.register_buffer("geometry_images", torch.zeros(1 + rank, H * W, 15))
            nn.init.zeros_(self.coeff.bias)

    def forward(self, token, uv):
        code = self.image(token.mean(1))
        feat = F.grid_sample(
            self.embedding.expand(len(uv), -1, -1, -1),
            uv[:, :, None, :],
            align_corners=True,
            padding_mode="border",
        ).squeeze(-1)
        angles = uv * uv.new_tensor([np.pi, np.pi / 2])
        ph = angles[:, :, :, None] * uv.new_tensor([1, 2, 3, 4, 6, 8])
        feat = torch.cat(
            [
                feat,
                ph.cos().flatten(2).transpose(1, 2),
                ph.sin().flatten(2).transpose(1, 2),
            ],
            1,
        )
        y = self.mapper(feat, code[:, :, None]).transpose(1, 2)
        fields = y[:, :, :15]
        if self.rank:
            ix = torch.remainder(torch.round((uv[:, :, 0] + 1) * W / 2).long(), W)
            iy = torch.round((uv[:, :, 1] + 1) * (H - 1) / 2).long().clamp(0, H - 1)
            site = iy * W + ix
            b = self.geometry_images[:, site].permute(1, 0, 2, 3)
            coef = self.coeff(code)
            fields = (
                b[:, 0] + (b[:, 1:] * coef[:, :, None, None]).sum(1) + fields * 0.16
            )
        return (
            fields,
            y[:, :, 15:].reshape(len(uv), -1, 6, 10, 3) * 0.12,
            self.origin(code) * 0.25,
            self.mode(code),
        )


def uvgrid():
    th, ph, _ = domain()
    return np.stack([th / np.pi, ph / (np.pi / 2)], axis=-1).astype("f")


def train(a):
    a.out.mkdir(parents=True, exist_ok=False)
    torch.manual_seed(301)
    rng = np.random.default_rng(301)
    torch.set_float32_matmul_precision("high")
    torch.cuda.set_per_process_memory_fraction(0.27)
    dev = "cuda"
    cases = []
    corpus = json.loads((a.pack / "manifest.json").read_text("utf8"))["cases"]
    sheet = "blender-studio-gabby-v3"
    ct = 0
    for name in [c["id"] for c in corpus if c["split"] == "train"] + [sheet]:
        data = np.load(a.data / (name + ".npz"))
        to = lambda x: torch.as_tensor(x, device=dev)
        d = {k: to(data[k]) for k in ("center", "mode")}
        d["field"] = to(data["field"].reshape(-1, 15))
        d["motion"] = to(
            data["motion"].reshape(6, -1, 10, 3).transpose(1, 0, 2, 3).copy()
        )
        d["valid"] = to(data["valid"].reshape(6, -1, 10).transpose(1, 0, 2).copy())
        d["token"] = to(
            np.load(a.pack / name / "tokens.npy")
            if name != sheet
            else np.load(a.data / "gabby-tokens.npy")[[0, 1, 4]]
        )
        d["id"] = name
        d["special"] = np.flatnonzero((data["field"][:, :, 8:] > -0.15).any(-1))
        d["strata"] = [np.flatnonzero(data["field"][:, :, j] > 0) for j in range(8, 15)]
        cases.append(d)
        ct += len(d["token"])
    model = Atlas(a.rank).cuda()
    if a.rank:
        data = torch.stack([c["field"].float() for c in cases])
        mean = data.mean(0, keepdim=True)
        diff = (data - mean).flatten(1)
        _, u = torch.linalg.eigh(diff @ diff.T)
        u = u[:, -a.rank :].flip(1)
        axes = (u.T @ diff).reshape(a.rank, H * W, 15)
        model.geometry_images.copy_(torch.cat([mean, axes]))
    opt = torch.optim.AdamW(model.parameters(), lr=0.0015, weight_decay=0.0003)
    step = 1024
    rows = [
        (i, j, k)
        for i, d in enumerate(cases)
        for j in range(len(d["token"]))
        for k in range(0, W * H, step)
    ]
    B = 4
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(
        opt, T_max=a.epochs * math.ceil(len(rows) / B), eta_min=0.00006
    )
    uv = to(uvgrid().reshape(-1, 2))
    start = time.perf_counter()
    for ep in range(1, a.epochs + 1):
        order = rng.permutation(len(rows))
        perms = {
            (i, j): rng.permutation(W * H)
            for i, d in enumerate(cases)
            for j in range(len(d["token"]))
        }
        vals = []
        count = 0
        for q in range(0, len(order), B):
            batches = [[] for _ in range(7)]
            for row in order[q : q + B]:
                i, j, k = rows[row]
                d = cases[i]
                ix = perms[(i, j)][k : k + step]
                count += len(ix)
                idx = to(
                    np.concatenate(
                        [
                            np.pad(ix, (0, step - len(ix)), mode="edge"),
                            rng.choice(d["special"], 512)
                            if not a.rank
                            else np.concatenate(
                                [
                                    rng.choice(l if len(l) else d["special"], 80)
                                    for l in d["strata"]
                                ]
                            ),
                        ]
                    )
                )
                items = [
                    uv[idx],
                    d["token"][j],
                    d["field"][idx],
                    d["motion"][idx],
                    d["valid"][idx],
                    d["center"],
                    d["mode"],
                ]
                for v, x in zip(batches, items):
                    v.append(x)
            u, token, gt, delta, known, c, mode = [torch.stack(x) for x in batches]
            gt = gt.float()
            delta = delta.float()
            pred, dp, c0, m0 = model(token.float(), u)
            mask = gt[:, :, 7:]
            inside = mask > 0
            radialmask = torch.cat([inside[:, :, :6], inside[:, :, 1:2]], -1)
            rd = F.smooth_l1_loss(
                pred[:, :, :7], gt[:, :, :7], beta=0.015, reduction="none"
            )
            reg = (rd * (radialmask.float() + 0.015)).sum() / (
                radialmask.float() + 0.015
            ).sum()
            err = (pred[:, :, 7:] - mask).abs()
            surface = (err * (1 + (mask.abs() < 0.2).float() * 2)).mean()
            geo = F.smooth_l1_loss(dp, delta, reduction="none", beta=0.008).mean(-1)
            pos = known & (delta.norm(dim=-1) > 0.001)
            motion = (geo * pos).sum() / pos.sum().clamp_min(1) + 0.3 * (
                geo * known
            ).sum() / known.sum().clamp_min(1)
            loss = (
                9 * reg
                + 2 * surface
                + 12 * motion
                + 6 * F.smooth_l1_loss(c0, c, beta=0.015)
                + 0.24 * F.cross_entropy(m0, mode.long())
            )
            if a.rank:
                prob = torch.sigmoid(pred[:, :, 7:] / 0.055)
                truth = inside.float()
                dice = 1 - (2 * (prob * truth).sum(1) + 1) / ((prob + truth).sum(1) + 1)
                loss = (
                    loss
                    + 0.32 * dice.mean()
                    + 0.12
                    * F.binary_cross_entropy_with_logits(pred[:, :, 7:] / 0.055, truth)
                )
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(
                model.parameters(), 3, error_if_nonfinite=True
            )
            opt.step()
            sched.step()
            vals.append(float(loss.detach()))
        assert count == ct * H * W
        log = dict(
            epoch=ep,
            sites=count,
            steps=len(vals),
            loss=float(np.mean(vals)),
            elapsed_s=time.perf_counter() - start,
        )
        print(log, flush=True)
        with (a.out / "train.jsonl").open("a") as f:
            f.write(json.dumps(log) + "\n")
        if ep in (1, a.epochs):
            torch.save(
                {
                    "state": model.state_dict(),
                    "train": [d["id"] for d in cases],
                    "unseen_sheet_view": "view-profile.png",
                    "rank": a.rank,
                    "epoch": ep,
                    "source": REV,
                },
                a.out / f"epoch-{ep:02}.pt",
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("pack", type=Path)
    p.add_argument("data", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--epochs", type=int, default=36)
    p.add_argument("--rank", type=int, default=0)
    train(p.parse_args())
