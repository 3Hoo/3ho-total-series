"""Source-copy diagnostic on the reserved Sprite Fright production family."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch
from scipy.spatial import cKDTree

from .audit_spatial import FRONT
from .continuous import load_controls
from .data import ROOT, read_json, rgb
from .decode import decode
from .infer import load
from .spatial import MID

SOURCES = {
    "blender-studio-gabby-v3": MID,
    "komachi": ROOT / "runs/direct/komachi",
    "einar-v1": ROOT / "runs/direct/einar_groom",
}


def distance(a, b):
    return float(
        max(np.quantile(cKDTree(u).query(v)[0], 0.95) for u, v in ((a, b), (b, a))) / 2
    )


@torch.no_grad()
def audit(joint, controls):
    net, meta = load(joint, "cpu")
    spatial, book, _ = load_controls(controls, joint, "cpu")
    # Require a static skin across controls and all learned residual directions.
    parts = read_json(MID / "source.json")["parts"]
    n = parts[0][1]
    nv = sum(p[1] for p in parts)
    if spatial.basis.view(len(spatial.basis), -1, nv, 3)[:, :, :n].abs().max() > 1e-6:
        raise ValueError("Run full live feature inference for a mobile skin decoder")
    report = {
        "metric": "Max directional nearest-vertex P95 / canonical box longest side. Predicted visible skin vs full reference, no ICP. Not surface P95.",
        "cases": [],
    }
    inventory = read_json(ROOT / "runs/evaluator_alignment_v1/split_snapshot.json")
    for key in FRONT:
        name = key + "-v1"
        folder = ROOT.parent / "rig-graph-head/data/paired-native-v1" / name
        info = read_json(folder / "case.json")
        if (
            info["family"] != "studio-sprite-fright"
            or info["license"] != "CC-BY-4.0"
            or inventory["paired_native_inventory"][name]["source_sha256"]
            != info["source_sha256"]
            or any(m["family"] == info["family"] for m in meta["sources"])
        ):
            raise ValueError("Unexpected calibration lineage")
        with np.load(folder / "target.npz", allow_pickle=False) as z:
            v = z["vertices"]
            v = (v - (v.min(0) + v.max(0)) / 2) / (np.ptp(v, axis=0).max() / 2)
            f = z["faces"][z["role"] == 0]
            target = v[np.unique(f[f >= 0])]
        r = {
            "case": name,
            "source": info["source_url"],
            "credit": info["credit"],
            "license": info["license"],
            "views": [],
        }
        for view in ("front", "left", "right"):
            layout, (vs, _, _, _, states) = decode(
                net, meta, rgb(folder / f"view-{view}.png"), book
            )
            n = layout["parts"][0][1]
            with np.load(SOURCES[layout["id"]] / "pack.npz", allow_pickle=False) as z:
                donor = z["vertices"][0, :n]
            if layout["id"] == "blender-studio-gabby-v3":
                skin = (
                    states[:, :n]
                    + spatial.mean.view(-1, nv, 3)[: len(states), :n].numpy()
                )
                if np.ptp(skin, axis=0).max() > 1e-6:
                    raise ValueError("Pose-dependent cranium requires live inference")
                vs[:n] = skin[0]
            r["views"].append(
                {
                    "view": view,
                    "layout": layout["id"],
                    "partial": bool(layout.get("scope")),
                    "input_distance": distance(vs[:n], target),
                    "training_distance": distance(vs[:n], donor),
                    "unchanged_training_distance": distance(donor, target),
                }
            )
        report["cases"].append(r)
    rows = [v for c in report["cases"] for v in c["views"]]
    report["average"] = {
        k: float(np.mean([v[k] for v in rows]))
        for k in ("input_distance", "training_distance", "unchanged_training_distance")
    }
    report["identity_count"] = len(report["cases"])
    report["view_count"] = len(rows)
    report["partial_views"] = sum(v["partial"] for v in rows)
    report["closer_to_training"] = sum(
        v["training_distance"] < v["input_distance"] for v in rows
    )
    report["consistent_layouts"] = sum(
        len({v["layout"] for v in r["views"]}) == 1 for r in report["cases"]
    )
    controls.with_suffix(".generalization.json").write_text(
        json.dumps(report, indent=2), encoding="utf8"
    )
    print({k: v for k, v in report.items() if k != "cases"})


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("joint", type=Path)
    p.add_argument("controls", type=Path)
    args = p.parse_args()
    audit(args.joint, args.controls)
