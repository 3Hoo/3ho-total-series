"""Composed inference audit. Training sources and calibration family never share labels."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch

from .data import ROOT, read_json, rgb
from .decode import decode
from .infer import load, normals
from .patches import descriptors, load_dinov2, pixels
from .spatial import MID, NAMES, NATIVE, centers, load_spatial, project, slices
from .train import lease

# Approximate visible centers annotated from the five 448px front views.
# Eye opening, not iris. Subject's left is screen right. No training on these points.
FRONT = {
    "ellie": [[285, 251], [163, 251], [286, 205], [162, 205], [224, 326]],
    "jay": [[247, 191], [201, 191], [249, 163], [199, 163], [224, 336]],
    "phil": [[247, 165], [201, 165], [254, 130], [194, 130], [224, 311]],
    "rex": [[243, 165], [205, 165], [244, 138], [204, 138], [224, 305]],
    "victoria": [[264, 244], [184, 244], [262, 196], [186, 196], [224, 333]],
}


def summary(values):
    return {key: float(np.mean([row[key] for row in values])) for key in values[0]}


def errors(v, target, parts, f):
    distances = np.linalg.norm(v - target, axis=-1)
    stats = {}
    start = 0
    for name, sl in slices(parts).items():
        stats[name] = float(np.quantile(distances[sl], 0.95))
        count = next(n for key, _, n in parts if key == name)
        t = f[start : start + count]
        stats[name + "_flips"] = int(
            ((normals(v[sl], t) * normals(target[sl], t)).sum(1) <= 0).sum()
        )
        start += count
    stats["moving_mean_p95"] = float(
        np.mean([stats[k] for k in (*NAMES, "Lash.L", "Lash.R", "Freckles")])
    )
    return stats


@torch.no_grad()
def run(args):
    base, meta = load(args.joint, args.device)
    spatial, ck = load_spatial(args.spatial, args.device)
    pack = read_json(MID / "source.json")
    report = {"step": ck["step"], "native": [], "calibration": []}
    with np.load(MID / "pack.npz", allow_pickle=False) as z:
        faces = z["faces"]
    for i in range(192, 224):
        path = NATIVE / f"frame_{i:04}.png"
        with np.load(path.with_suffix(".npz"), allow_pickle=False) as z:
            v = z["vertices"]
            angle = torch.tensor([z["yaw"].item()], device=args.device).deg2rad()
        with np.load(
            NATIVE / "patches" / path.with_suffix(".npz").name, allow_pickle=False
        ) as z:
            x = torch.tensor(z["patches"][None], device=args.device)
        pred, (pts, top, _, pose, _) = decode(base, meta, rgb(path).to(args.device))
        if pred["parts"] != pack["parts"] or not np.array_equal(top, faces):
            raise ValueError(f"Invalid topology on frame {i}")
        dv, _, mu = spatial(x)
        expected = project(
            centers(torch.tensor(v[None], device=args.device), pack["parts"]),
            angle,
            pack,
        )
        report["native"].append(
            {
                "index": i,
                "pose": pred["poses"][pose],
                "anchor_px": float((mu - expected).norm(dim=-1).mean() * 168),
                "joint": errors(pts, v, pack["parts"], faces),
                "spatial": errors(pts + dv[0].cpu().numpy(), v, pack["parts"], faces),
            }
        )
    report["native_mean"] = {
        k: summary([r[k] for r in report["native"]]) for k in ("joint", "spatial")
    }
    report["mean_anchor_px"] = float(
        np.mean([r["anchor_px"] for r in report["native"]])
    )
    if args.calibrate:
        encoder = load_dinov2(args.device)
        for name, points in FRONT.items():
            folder = (
                ROOT.parent / "rig-graph-head/data/paired-native-v1" / (name + "-v1")
            )
            info = read_json(folder / "case.json")
            if (
                info["license"] != "CC-BY-4.0"
                or info["family"] != "studio-sprite-fright"
                or any(s["family"] == info["family"] for s in meta["sources"])
            ):
                raise ValueError("Calibration requires a disjoint licensed source")
            path = folder / "view-front.png"
            tokens = descriptors(encoder, pixels(path)[None].to(args.device))
            dv, _, mu = spatial(tokens)
            xy = (mu[0].cpu().numpy() + 1) * 224
            row = {
                "id": name,
                "source_url": info["source_url"],
                "credit": info["credit"],
                "license": info["license"],
                "predicted_centers": xy.tolist(),
                "anchor_errors": np.linalg.norm(xy - points, axis=1).tolist(),
            }
            try:
                layout, (verts, top, _, _, _) = decode(
                    base, meta, rgb(path).to(args.device)
                )
                row["layout"] = layout.get("id", "novel")
                if layout["parts"] == pack["parts"]:
                    row["wrong_faces_vs_sheet"] = int((top != faces).any(1).sum())
                    with np.load(folder / "target.npz", allow_pickle=False) as z:
                        v = z["vertices"]
                        scale = np.ptp(v, axis=0).max() / 2
                        canon = (v - (v.min(0) + v.max(0)) / 2) / scale
                        idx = z["faces"][z["role"] == 0]
                        skin = canon[np.unique(idx[idx >= 0])]
                    from scipy.spatial import cKDTree

                    pred = verts[: pack["parts"][0][1]]
                    row["skin_p95_over_box"] = float(
                        max(
                            np.quantile(cKDTree(a).query(b)[0], 0.95)
                            for a, b in ((skin, pred), (pred, skin))
                        )
                        / 2
                    )
                    for key, xyz in (
                        ("joint", verts),
                        ("spatial", verts + dv[0].cpu().numpy()),
                    ):
                        anchors = centers(torch.tensor(xyz[None]), pack["parts"])
                        pos = project(anchors, torch.zeros(1), pack)[0].numpy()
                        row[key + "_fixed_camera_errors"] = np.linalg.norm(
                            (pos + 1) * 224 - points, axis=1
                        ).tolist()
            except ValueError as exc:
                row["rejected"] = str(exc)
            report["calibration"].append(row)
    out = args.spatial.parent / (
        "audit_calibration.json" if args.calibrate else "audit_native.json"
    )
    out.write_text(json.dumps(report, indent=2), encoding="utf8")
    print(report["native_mean"], report["mean_anchor_px"])
    for r in report["calibration"]:
        print(
            r["id"],
            r.get("layout"),
            np.round(r["anchor_errors"], 1),
            r.get("skin_p95_over_box"),
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("joint", type=Path)
    p.add_argument("spatial", type=Path)
    p.add_argument("--device", default="cuda")
    p.add_argument("--calibrate", action="store_true")
    args = p.parse_args()
    with lease(args.device):
        run(args)
