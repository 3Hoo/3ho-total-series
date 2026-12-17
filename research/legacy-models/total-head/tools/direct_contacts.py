"""Compare triangle intersections inside native production assemblies in Blender."""

import json
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

import numpy as np
from mathutils.bvhtree import BVHTree


def audit(path):
    with np.load(path, allow_pickle=False) as z:
        parts = json.loads(str(z["parts"]))
        faces = z["faces"]
        ref, pred = z["reference"], z["predicted"]
        result = {k: str(z[k]) for k in ("credit", "license", "source")}
    if ref.shape != pred.shape or not np.isfinite(pred).all():
        raise ValueError("Missing states")
    specs = {}
    i = j = 0
    for name, nv, nf in parts:
        f = faces[j : j + nf] - i
        if f.min() < 0 or f.max() >= nv:
            raise ValueError(name)
        tris = np.concatenate([f[:, :3], f[f[:, 3] != f[:, 0]][:, [0, 2, 3]]])
        specs[name] = (slice(i, i + nv), tris.tolist())
        i += nv
        j += nf

    def check(frame):
        trees = {
            name: BVHTree.FromPolygons(frame[sl].tolist(), tris, all_triangles=True)
            for name, (sl, tris) in specs.items()
        }
        return {
            a + "/" + b: len(trees[a].overlap(trees[b]))
            for a, b in combinations(specs, 2)
        }

    rows = []
    sums = {
        k: Counter() for k in ("reference", "predicted", "added_states", "lost_states")
    }
    for index, (r, p) in enumerate(zip(ref, pred, strict=True)):
        for pose, (a, b) in enumerate(zip(r, p, strict=True)):
            raw, out = check(a), check(b)
            sums["reference"].update(raw)
            sums["predicted"].update(out)
            sums["added_states"].update(k for k in raw if not raw[k] and out[k])
            sums["lost_states"].update(k for k in raw if raw[k] and not out[k])
            rows.append(
                {"sample": index, "pose": pose, "reference": raw, "predicted": out}
            )
    result.update(
        states=len(rows),
        triangulation="0-2 diagonal, zero BVH epsilon",
        **{k: dict(+v) for k, v in sums.items()},
    )
    print(result, flush=True)
    result["rows"] = rows
    path.with_suffix(".json").write_text(json.dumps(result, indent=2), encoding="utf8")


for arg in sys.argv[sys.argv.index("--") + 1 :]:
    audit(Path(arg))
