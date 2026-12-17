"""Spatial control decoder for native sheet eyes, lashes, brows and mouth."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from .data import ROOT, read_json, validate_sources
from .patches import DINO_SHA256, descriptors, load_dinov2, pixels
from .train import lease

NAMES = ("Eye.L", "Eye.R", "Brow.L", "Brow.R", "Mouth")
NATIVE = ROOT / "runs/direct/native_views"
MID = ROOT / "runs/direct/gabby_mid"


def slices(parts):
    result = {}
    start = 0
    for name, n, _ in parts:
        result[name] = slice(start, start + n)
        start += n
    return result


def centers(vertices, parts):
    slots = slices(parts)
    return torch.stack([vertices[:, slots[k]].mean(1) for k in NAMES], 1)


def project(v, yaw, meta):
    # Orthographic camera matching the original intake, including its vertical tilt.
    world = v * meta["scale"] + v.new_tensor(meta["center"])
    x, y, z = world.unbind(-1)
    c, s = yaw[:, None].cos(), yaw[:, None].sin()
    right = x * c + y * s
    up = (z - 0.725 - 0.04 * (x * s - y * c)) / (1 + 0.04**2) ** 0.5
    return torch.stack([right, -up], -1) / 0.32


def grid(device):
    xy = torch.arange(24, device=device) / 12 - 23 / 24
    y, x = torch.meshgrid(xy, xy, indexing="ij")
    return torch.stack([x, y], -1).reshape(-1, 2)


class SpatialDecoder(nn.Module):
    def __init__(self, nv, rank=24):
        super().__init__()
        self.proj = nn.Sequential(
            nn.Conv2d(2048, 48, 1), nn.GroupNorm(6, 48), nn.GELU()
        )
        self.heat = nn.Sequential(
            nn.Conv2d(50, 48, 3, padding=1), nn.GELU(), nn.Conv2d(48, len(NAMES), 1)
        )
        self.context = nn.Sequential(
            nn.Conv2d(48, 12, 1),
            nn.AvgPool2d(3),
            nn.Flatten(),
            nn.Linear(12 * 8 * 8, 64),
            nn.GELU(),
        )
        self.coeff = nn.Sequential(
            nn.Linear(64 + len(NAMES) * 4, 96), nn.GELU(), nn.Linear(96, rank)
        )
        self.register_buffer("basis", torch.zeros(rank, nv * 3))
        self.register_buffer("mean", torch.zeros(nv * 3))
        self.register_buffer("xy", grid("cpu"))

    @torch.no_grad()
    def init_basis(self, residuals):
        x = residuals.flatten(1)
        self.mean.copy_(x.mean(0))
        x = x - self.mean
        # Small subject Gram matrix. Only the training fold contributes.
        _, u = torch.linalg.eigh(x @ x.T)
        self.basis.copy_(u[:, -len(self.basis) :].T @ x / (len(x) - 1) ** 0.5)

    def forward(self, patches):
        h = self.proj(patches.float() * 32)
        xy = self.xy.T.view(1, 2, 24, 24).expand(len(h), -1, -1, -1)
        heat = self.heat(torch.cat([h, xy], 1)).flatten(2)
        p = heat.softmax(-1)
        mu = p @ self.xy
        sigma = ((p @ self.xy.square()) - mu.square()).clamp_min(1e-6).sqrt()
        code = self.coeff(
            torch.cat([self.context(h), mu.flatten(1) * 6, sigma.flatten(1) * 6], 1)
        )
        offset = (self.mean + code @ self.basis).reshape(len(h), -1, 3)
        return offset, heat, mu


def dataset(folder, device):
    meta = read_json(MID / "source.json")
    validate_sources([meta])
    with np.load(MID / "pack.npz", allow_pickle=False) as z:
        neutral = torch.tensor(z["vertices"][0], device=device)
    patches = []
    vertices = []
    angles = []
    for i in range(224):
        name = f"frame_{i:04d}"
        with (
            np.load(folder / "patches" / (name + ".npz"), allow_pickle=False) as feat,
            np.load(folder / (name + ".npz"), allow_pickle=False) as z,
        ):
            if (
                feat["encoder"].item() != DINO_SHA256
                or feat["sha"].item()
                != hashlib.sha256((folder / (name + ".png")).read_bytes()).hexdigest()
            ):
                raise ValueError("Invalid feature cache")
            patches.append(torch.tensor(feat["patches"], device=device))
            vertices.append(torch.tensor(z["vertices"], device=device))
            angles.append(float(z["yaw"]))
    return (
        torch.stack(patches),
        torch.stack(vertices),
        torch.tensor(angles, device=device).deg2rad(),
        neutral,
        meta,
    )


def train(args):
    torch.manual_seed(192)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    if (out / "best.pt").exists():
        raise FileExistsError("Choose a new output directory")
    x, v, yaw, neutral, meta = dataset(args.data, args.device)
    model = SpatialDecoder(len(neutral)).to(args.device)
    model.init_basis(v[:160] - neutral)
    slots = slices(meta["parts"])
    coords = project(centers(v, meta["parts"]), yaw, meta)
    targets = (-((coords[:, :, None] - model.xy) / 0.075).square().sum(-1) / 2).softmax(
        -1
    )
    weights = v.new_zeros(len(neutral))
    for name in (*NAMES, "Lash.L", "Lash.R", "Freckles"):
        weights[slots[name]] = 1 / len(neutral[slots[name]]) / 8
    opt = torch.optim.AdamW(model.parameters(), lr=0.001, weight_decay=0.01)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, args.steps, eta_min=0.00002)
    best = float("inf")
    for step in range(1, args.steps + 1):
        idx = torch.randint(160, (16,), device=args.device)
        dv, heat, mu = model(x[idx])
        d = dv + neutral - v[idx]
        recon = (d.square().sum(-1) * weights).sum(-1).mean()
        anchor = (mu - coords[idx]).square().mean()
        loc = F.kl_div(heat.log_softmax(-1), targets[idx], reduction="batchmean") / len(
            NAMES
        )
        loss = recon * 1000 + anchor * 25 + loc * 0.2
        opt.zero_grad(set_to_none=True)
        loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(), 1.0, error_if_nonfinite=True)
        opt.step()
        sched.step()
        if step == 1 or step % 100 == 0 or step == args.steps:
            with torch.no_grad():
                dv, _, mu = model(x[160:192])
                val = float(
                    (
                        ((dv + neutral - v[160:192]).square().sum(-1) * weights)
                        .sum(-1)
                        .mean()
                    ).sqrt()
                )
                px = float((mu - coords[160:192]).norm(dim=-1).mean() * 168)
                record = {
                    "step": step,
                    "train_rmse": float(recon.detach().sqrt()),
                    "dev_rmse": val,
                    "dev_anchor_px": px,
                }
                print(record, flush=True)
                with (out / "metrics.jsonl").open("a") as f:
                    print(json.dumps(record), file=f)
                if val < best:
                    best = val
                    torch.save(
                        {
                            "model": model.state_dict(),
                            "step": step,
                            "source": meta["source_sha256"],
                            "parts": meta["parts"],
                            "encoder": DINO_SHA256,
                            "rank": len(model.basis),
                            "split": [160, 32, 32],
                        },
                        out / "tmp.pt",
                    )
                    (out / "tmp.pt").replace(out / "best.pt")


def load_spatial(path, device):
    ck = torch.load(path, map_location="cpu", weights_only=True)
    if ck["encoder"] != DINO_SHA256:
        raise ValueError("Wrong feature extractor")
    net = SpatialDecoder(sum(n for _, n, _ in ck["parts"]), ck["rank"])
    net.load_state_dict(ck["model"])
    return net.eval().to(device), ck


@torch.no_grad()
def condition(path, image, layout, result, device):
    net, ck = load_spatial(path, device)
    if ck["parts"] != layout["parts"] or layout.get("source_sha256") != ck["source"]:
        raise ValueError("Unsupported topology for this spatial decoder")
    encoder = load_dinov2(device)
    x = descriptors(encoder, pixels(image)[None].to(device))
    dv, _, mu = net(x)
    _, faces, lid, pose, controls = result
    controls = controls + dv[0].cpu().numpy()
    layout["projected_centers"] = dict(zip(NAMES, mu[0].tolist(), strict=True))
    layout["spatial_step"] = ck["step"]
    return controls[pose], faces, lid, pose, controls


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--data", type=Path, default=NATIVE)
    p.add_argument("--out", type=Path, default=ROOT / "runs/direct/spatial_v1")
    p.add_argument("--steps", type=int, default=1800)
    p.add_argument("--device", default="cuda")
    args = p.parse_args()
    with lease(args.device):
        train(args)
