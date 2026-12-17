"""Learn face-relative depth of native curved sheet parts using training rows only."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch

from .data import ROOT, read_json, validate_sources
from .identity import TRAIN_END
from .spatial import MID, slices

SHEETS = ("Eye.L", "Eye.R", "Mouth", "Freckles")


ANCHORS = ("Brow.L", "Brow.R")


def ray_depth(states, topology, parts, names=SHEETS):
    import open3d as o3d

    n, m = parts[0][1:]
    if np.abs(states[:, :n] - states[0, :n]).max() > 3e-5:
        raise ValueError("This sheet decoder requires static skin across gestures")
    f = topology[:m]
    triangles = np.concatenate((f[:, :3], f[f[:, 3] >= 0][:, [0, 2, 3]])).astype(
        np.uint32
    )
    scene = o3d.t.geometry.RaycastingScene(nthreads=1)
    scene.add_triangles(np.ascontiguousarray(states[0, :n]), triangles)
    slots = slices(parts)
    idx = np.concatenate([np.arange(slots[s].start, slots[s].stop) for s in names])
    points = states[:, idx]
    rays = np.zeros((*points.shape[:2], 6), np.float32)
    rays[:, :, :3] = points
    rays[:, :, 1] = -2.0
    rays[:, :, 4] = 1.0
    y = scene.cast_rays(rays, nthreads=1)["t_hit"].numpy() - 2.0
    if not np.isfinite(y).all():
        raise ValueError("Detached sheet outside head silhouette")
    return idx, y, y - points[:, :, 1]


def descriptors(states, n):
    skin = states[0, :n]
    span = np.ptp(skin, axis=0)
    z = skin[:, 2]
    bands = np.linspace(z.min(), z.max(), 7)[1:-1]
    w = np.exp(-0.5 * ((z[:, None] - bands) / 0.13) ** 2)
    w /= w.sum(0, keepdims=True)
    return np.concatenate(
        [span, *(w.T @ a for a in (skin[:, 0] ** 2, skin[:, 1], skin[:, 1] ** 2))]
    )


def features(states, head):
    x = descriptors(states, head["n"])
    return np.r_[1.0, np.clip((x - head["mu"]) / head["std"], -3.0, 3.0)]


def anchor_depth(states, topology, parts):
    slots = slices(parts)
    gap = ray_depth(states, topology, parts, ANCHORS)[2]
    cuts = np.cumsum([slots[s].stop - slots[s].start for s in ANCHORS])[:-1]
    return np.stack(
        [np.quantile(g, 0.1, axis=1) for g in np.split(gap, cuts, axis=1)], 1
    )


def predict(states, topology, parts, head):
    idx, y, old = ray_depth(states, topology, parts)
    log_depth = (features(states, head) @ head["weights"]).reshape(y.shape)
    depth = np.exp(log_depth)
    if not np.isfinite(depth).all() or depth.max() > 0.05:
        raise ValueError("Unexpected sheet depth")
    result = states.copy()
    result[:, idx, 1] = y - depth
    if "anchors" in head:
        # Translate rigidly per part and gesture, preserving the artist's local shape.
        slots = slices(parts)
        if tuple(head.get("anchor_names", ())) != ANCHORS:
            raise ValueError("Incompatible depth head, refit with --anchors")
        current = anchor_depth(states, topology, parts)
        target = (features(states, head) @ head["anchors"]).reshape(current.shape)
        shift = current - target
        if not np.isfinite(shift).all() or np.abs(shift).max() > 0.1:
            raise ValueError("Attachment outside supported range")
        for j, name in enumerate(ANCHORS):
            result[:, slots[name], 1] += shift[:, j, None]
    return result, old, depth


def fit(args):
    src = read_json(MID / "source.json")
    validate_sources([src])
    ck = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
    if (
        ck.get("identity") != 1
        or ck["parts"] != src["parts"]
        or ck["source"] != src["source_sha256"]
    ):
        raise ValueError("Wrong training source")
    folder = ROOT / "runs/direct" / ck["capture"]
    with np.load(MID / "pack.npz", allow_pickle=False) as z:
        f = z["faces"]
    x = []
    gaps = []
    anchors = []
    for i in range(0, TRAIN_END, 2):
        with np.load(folder / f"frame_{i:04d}.npz", allow_pickle=False) as row:
            states = row["vertices"]
        _, _, depth = ray_depth(states, f, src["parts"])
        x.append(descriptors(states, src["parts"][0][1]))
        gaps.append(depth)
        if args.anchors:
            anchors.append(anchor_depth(states, f, src["parts"]))
    x = np.asarray(x)
    gaps = np.stack(gaps)
    mu = x.mean(0)
    std = x.std(0).clip(0.001)
    design = np.column_stack((np.ones(len(x)), np.clip((x - mu) / std, -3.0, 3.0)))
    # Positive design intent from the native sheet renderer. Flag contradictory labels.
    if (gaps <= 0).any():
        raise ValueError(f"Non-positive native gaps {(gaps <= 0).sum()}")
    labels = np.log(gaps).reshape(len(x), -1)
    penalty = np.eye(design.shape[1]) * args.ridge
    penalty[0, 0] = 0.0
    w = np.linalg.solve(design.T @ design + penalty, design.T @ labels)
    ck["depth_head"] = {
        "weights": torch.tensor(w, dtype=torch.float32),
        "n": src["parts"][0][1],
        "mu": torch.tensor(mu, dtype=torch.float32),
        "std": torch.tensor(std, dtype=torch.float32),
        "data": ck["capture"],
        "ridge": args.ridge,
    }
    if args.anchors:
        labels = np.stack(anchors).reshape(len(x), -1)
        w2 = np.linalg.solve(design.T @ design + penalty, design.T @ labels)
        ck["depth_head"]["anchors"] = torch.tensor(w2, dtype=torch.float32)
        ck["depth_head"]["anchor_names"] = ANCHORS
    report = {
        "settings": len(x),
        "source_min_gap": float(gaps.min()),
        "source_max_gap": float(gaps.max()),
        "training_mae": float(
            np.abs(np.exp(design @ w) - gaps.reshape(len(x), -1)).mean()
        ),
    }
    print(report)
    torch.save(ck, args.out)
    args.out.with_suffix(".layers.json").write_text(
        json.dumps(report, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("checkpoint", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--ridge", type=float, default=3.0)
    p.add_argument("--anchors", action="store_true")
    fit(p.parse_args())
