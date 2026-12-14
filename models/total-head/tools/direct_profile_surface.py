"""Independent pre/post check on the same outer-face edges, and on quad corners."""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from total_head.direct.fair import zone
from total_head.direct.mesh_io import normals
from total_head.direct.profile_fit import OUT
from total_head.direct.transfer import BASE, read


def run():
    with np.load(BASE / "anime_rig/rig.npz") as z:
        ref = z["controls"][0, :2358]
        faces = z["faces"][:2392]
        roles = json.loads(z["meta"].item())["skin_region"]
    weight = zone(ref)
    edges = {}
    ids = []
    for i, q in enumerate(faces):
        if roles[i] != 0:
            continue
        v = q[q >= 0]
        for a, b in zip(v, np.roll(v, -1), strict=True):
            if (b, a) in edges and min(weight[a], weight[b]) > 0.65:
                ids.append([edges[b, a], i])
            edges[a, b] = i
    left, right = np.array(ids).T

    def angles(x):
        n = normals(x, faces)
        n = n / np.linalg.norm(n, axis=1, keepdims=True).clip(min=1e-10)
        return np.rad2deg(np.arccos((n[left] * n[right]).sum(1).clip(-1, 1)))

    cases = {}
    for k, v in read(OUT / "audit.json").items():
        if "error" in v:
            continue
        with (
            np.load(OUT / "validation" / (k + ".npz")) as z,
            np.load(BASE / "contour/validation" / (k + ".npz")) as prev,
        ):
            m = json.loads(z["meta"].item())
            if not np.array_equal(z["faces"], prev["faces"]) or not np.array_equal(
                z["lid"], prev["lid"]
            ):
                raise ValueError(k)
            control = z["vertices"]
            q = z["faces"][2392 : m["parts"][0][2]]
            x = control[:, q]
            e = np.roll(x, -1, axis=2) - x
            n = np.cross(e, np.roll(e, -1, axis=2))
            dot = (n * n.sum(2)[:, :, None]).sum(3)
            if dot.min() <= 0:
                raise ValueError("Reversed neck or scalp corner " + k)
            lengths = np.linalg.norm(e, axis=3)
            cases[k] = {
                "previous": np.percentile(
                    angles(prev["vertices"][0]), [50, 95, 99, 100]
                ).tolist(),
                "current": np.percentile(
                    angles(control[0]), [50, 95, 99, 100]
                ).tolist(),
                "longest_ratio": float((lengths.max(2) / lengths.min(2)).max()),
                "strength": m["profile_fit"]["strength"],
                "trust": m["profile_fit"]["trust"],
            }
    summary = {}
    for key in ["gabby", "inspector", "amarillo", "source"]:
        sel = [d for k, d in cases.items() if k.startswith(key + "_")]
        summary[key] = {
            name: np.mean([r[name] for r in sel], axis=0).tolist()
            for name in ["previous", "current", "strength", "trust"]
        }
        print(key, summary[key])
    (OUT / "surface.json").write_text(
        json.dumps(
            {
                "cases": cases,
                "summary": summary,
                "edges": len(left),
                "percentiles": [50, 95, 99, 100],
            },
            indent=2,
        ),
        encoding="utf8",
    )


if __name__ == "__main__":
    run()
