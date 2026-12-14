"""Non-training calibration on a different production family. Never publish these predictions."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch
from scipy.spatial import cKDTree

from .data import ROOT, read_json, rgb
from .decode import decode
from .infer import load


@torch.inference_mode()
def calibrate(path):
    model, meta = load(path, "cpu")
    case = ROOT.parent / "rig-graph-head/data/paired-native-v1/ellie-v1"
    info = read_json(case / "case.json")
    if (
        info["license"] != "CC-BY-4.0"
        or info["source_sha256"]
        != "3dd235218725a9e68890073bbeacb4820f9b34db65d44f80c31bb88696a3c54c"
        or any(s["family"] == info["family"] for s in meta["sources"])
    ):
        raise ValueError("Invalid reserved calibration case")
    with np.load(case / "target.npz", allow_pickle=False) as z:
        v = z["vertices"]
        f = z["faces"][z["role"] == 0]
        ref = (v - (v.min(0) + v.max(0)) / 2) / (np.ptp(v, axis=0).max() / 2)
        skin = ref[np.unique(f[f >= 0])]
    result = {
        "family": info["family"],
        "source": info["source_url"],
        "credit": "Ellie (Sprite Fright), Blender Studio, CC BY 4.0",
        "metric": "Symmetric maximum of directional vertex P95 / canonical box longest side. No alignment. Diagnostic only.",
    }
    for name in ("front", "left", "right"):
        x = rgb(case / f"view-{name}.png")
        try:
            layout, (verts, faces, _, pose, _) = decode(model, meta, x)
            key, n, _ = layout["parts"][0]
            if key != "Skin":
                raise ValueError("No skin")
            dist = (
                max(
                    np.quantile(cKDTree(a).query(b)[0], 0.95)
                    for a, b in [(skin, verts[:n]), (verts[:n], skin)]
                )
                / 2
            )
            result[name] = {
                "layout": layout.get("id", "new"),
                "pose": layout["poses"][pose],
                "skin_vertex_p95": float(dist),
                "points": len(verts),
                "polygons": len(faces),
            }
        except ValueError as error:
            result[name] = {"rejected": str(error)}
    print(result)
    (path.parent / "ellie_calibration.json").write_text(
        json.dumps(result, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("checkpoint", type=Path)
    calibrate(p.parse_args().checkpoint)
