import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

ROOT = Path(__file__).resolve().parents[1]
src = Path(
    os.environ.get(
        "ONET_SRC",
        str(
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "3ho-model-cache/occupancy_networks"
        ),
    )
)
sys.path.insert(0, str(src))
spec = importlib.util.spec_from_file_location(
    "upstream_onet_decoders", src / "im2mesh/onet/models/decoder.py"
)
upstream = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upstream)
ROLES = np.array([0, 1, 1, 2, 3, 4, 5])
REV = "406f79468fb8b57b3e76816aaa73b1915c53ad22"


class PartField(nn.Module):
    def __init__(self):
        super().__init__()
        self.img = nn.Sequential(nn.LayerNorm(1024), nn.Linear(1024, 32))
        self.dec = upstream.DecoderCBatchNorm(dim=27, z_dim=0, c_dim=64, hidden_size=80)
        self.dec.fc_out = nn.Conv1d(80, 6 + 7 + 30, 1)
        nn.init.normal_(self.dec.fc_out.weight, std=0.035)
        nn.init.zeros_(self.dec.fc_out.bias)

    def forward(self, xyz, tokens, yaw):
        b, n, _ = xyz.shape
        f = self.img(tokens).transpose(1, 2).reshape(b, 32, 8, 8)
        ang = yaw[:, None] * math.pi / 180
        u = xyz[:, :, 0] * ang.cos() + xyz[:, :, 1] * ang.sin()
        grid = 0.85 * torch.stack([u, -xyz[:, :, 2]], -1)
        local = F.grid_sample(
            f, grid.unsqueeze(2), padding_mode="border", align_corners=False
        ).squeeze(-1)
        cond = torch.cat([local, f.mean((2, 3))[:, :, None].expand(-1, -1, n)], 1)
        phase = xyz[:, :, :, None] * xyz.new_tensor([1.0, 2.0, 4.0, 8.0]) * math.pi
        pos = torch.cat([xyz, phase.sin().flatten(2), phase.cos().flatten(2)], -1)
        y = self.dec(pos, None, cond).transpose(1, 2)
        delta = 0.1 * y[:, :, 13:].reshape(b, n, 10, 3)
        mask = (
            xyz[:, :, 0, None] * xyz.new_tensor([1, -1, 0, 0, 1, -1, 0, 0, 0, 0]) >= 0
        ).to(xyz.dtype)
        return 0.10 * y[:, :, :6], y[:, :, 6:13], delta * mask[:, :, :, None]


def view_angles(c):
    vals = c.get("quality_evidence", {}).get("production_render_views", [])
    byfile = {i["file"]: i["yaw_deg"] for i in vals}
    mapping = c.get("view_angles_degrees", {})
    out = []
    for j, v in enumerate(c["views"]):
        f = Path(v["path"]).name
        key = Path(f).stem.removeprefix("view-")
        deg = byfile.get(f, mapping.get(key, None))
        if deg is None and "views_deg" in c:
            deg = c["views_deg"][j]
        if deg is None:
            raise ValueError(("no camera info", c["id"], f))
        out.append(deg)
    return np.array(out, "f")


def train(a):
    assert (
        subprocess.check_output(
            ["git", "-C", str(src), "rev-parse", "HEAD"], text=True
        ).strip()
        == REV
    )
    torch.manual_seed(9253)
    torch.cuda.set_per_process_memory_fraction(0.25)
    torch.set_float32_matmul_precision("high")
    rng = np.random.default_rng(9253)
    cases = []
    meta = json.loads((a.pack / "manifest.json").read_text("utf8"))
    a.out.mkdir(parents=True, exist_ok=False)
    for c in meta["cases"]:
        if c["split"] != "train":
            continue
        d = dict(np.load(a.data / c["id"] / "queries.npz"))
        d["tokens"] = np.load(a.pack / c["id"] / "tokens.npy")
        d["yaw"] = view_angles(c)
        d["id"] = c["id"]
        cases.append(d)
    net = PartField().cuda()
    opt = torch.optim.AdamW(net.parameters(), lr=0.001, weight_decay=0.001)
    chunk = 1536
    B = 4
    rows = [
        (i, j, min(j + chunk, len(d["xyz"])))
        for i, d in enumerate(cases)
        for j in range(0, len(d["xyz"]), chunk)
    ]
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(
        opt, a.epochs * math.ceil(len(rows) / B), eta_min=0.00012
    )
    tot = time.perf_counter()
    to = lambda x: torch.from_numpy(np.stack(x)).cuda()
    for ep in range(1, a.epochs + 1):
        perm = [rng.permutation(len(d["xyz"])) for d in cases]
        order = rng.permutation(len(rows))
        vals = []
        coverage = 0
        for s in range(0, len(order), B):
            frames = [[] for _ in range(9)]
            for r in order[s : s + B]:
                i, j, end = rows[r]
                d = cases[i]
                ix = perm[i][j:end]
                valid = np.arange(chunk) < len(ix)
                coverage += len(ix)
                ix = np.pad(ix, (0, chunk - len(ix)), mode="edge")
                si = rng.integers(len(d["surf"]), size=768)
                view = rng.integers(len(d["tokens"]))
                allx = np.concatenate([d["xyz"][ix], d["surf"][si]])
                fields = [
                    allx,
                    d["tokens"][view].astype("f"),
                    d["yaw"][view],
                    d["field"][ix].astype("f"),
                    valid,
                    d["role"][si].astype("int64"),
                    d["delta"][si].astype("f"),
                    d["mask"][si],
                    si,
                ]
                for l, k in zip(frames, fields):
                    l.append(k)
            xyz, token, yaw, gt, valid, role, dt, known = [to(x) for x in frames[:8]]
            opt.zero_grad(set_to_none=True)
            occ, sem, dp = net(xyz, token, yaw)
            pred = occ[:, :chunk]
            dist = (pred - gt).abs()
            near = (gt.abs() < 0.045) & valid[:, :, None]
            pos = (gt > 0) & valid[:, :, None]
            neg = (gt <= 0) & valid[:, :, None]
            avg = lambda x, sel: (
                (x * sel).sum((0, 1)) / sel.sum((0, 1)).clamp_min(1)
            ).mean()
            sdf = avg(dist, near) + 0.25 * avg(dist, valid[:, :, None].expand_as(dist))
            sign = 0.5 * (
                avg(F.softplus(-pred / 0.012), pos) + avg(F.softplus(pred / 0.012), neg)
            )
            seg = F.cross_entropy(sem[:, chunk:].reshape(-1, 7), role.flatten())
            err = F.smooth_l1_loss(
                dp[:, chunk:], dt, reduction="none", beta=0.008
            ).mean(-1)
            active = known & (dt.norm(dim=-1) > 0.001)
            pose = avg(err, active) + 0.3 * avg(err, known)
            loss = 18 * sdf + sign + 0.5 * seg + 16 * pose
            assert torch.isfinite(loss)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 4, error_if_nonfinite=True)
            opt.step()
            sched.step()
            vals.append(float(loss.detach()))
        assert coverage == sum(len(d["xyz"]) for d in cases)
        row = {
            "epoch": ep,
            "query_coverage": coverage,
            "updates": len(vals),
            "mean_loss": float(np.mean(vals)),
            "elapsed_seconds": time.perf_counter() - tot,
        }
        print(row, flush=True)
        with (a.out / "train.jsonl").open("a") as f:
            f.write(json.dumps(row) + "\n")
        if ep in (1, a.epochs):
            torch.save(
                {
                    "epoch": ep,
                    "state": net.state_dict(),
                    "upstream": REV,
                    "seed": 9253,
                    "train": [c["id"] for c in cases],
                },
                a.out / f"epoch-{ep:02}.pt",
            )
    print("peak", torch.cuda.max_memory_allocated(), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("pack", type=Path)
    p.add_argument("data", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--epochs", type=int, default=5)
    train(p.parse_args())
