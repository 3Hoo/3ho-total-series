"""Independent BVH sweep of blink plus brow elevation, and quad/UV checks."""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_dental_audit import BASE, tree, triangles


def inspect(path):
    with np.load(path) as z:
        v = z["vertices"]
        f = z["faces"]
        uv = z["uv"]
        meta = json.loads(z["meta"].item())
    objects = {}
    i = j = 0
    for name, n, count in meta["parts"]:
        q = f[j : j + count]
        objects[name] = (v[:, i : i + n], triangles(q)[0].tolist(), q)
        if name.startswith("Brow."):
            if (n, count) != (51, 32) or np.any(q < 0):
                raise ValueError("Missing brow quads")
            edges = np.stack([q.ravel(), np.roll(q, -1, axis=1).ravel()], axis=1)
            unique, counts = np.unique(np.sort(edges, 1), axis=0, return_counts=True)
            if len(unique) != 82 or (counts == 1).sum() != 36 or counts.max() > 2:
                raise ValueError("Edge count")
            tex = uv[j : j + count].astype(float)
            e = np.roll(tex, -1, axis=1) - tex
            area = np.linalg.det(np.stack([e, np.roll(e, -1, axis=1)], axis=2))
            if (area * np.sign(area[:, 0:1]) <= 1e-8).any():
                raise ValueError("Folded UV")
        i += n
        j += count
    low = 1.0
    samples = 0
    for id0, side in enumerate(("L", "R")):
        blink = 1 + id0
        raised = 10 + id0
        brow, tris, q = objects["Brow." + side]
        adjacency = list(map(set, tris))
        for i in np.linspace(0, 1, 17):
            obstacles = []
            for obj in ("Skin", "Lash." + side):
                x, faces, _ = objects[obj]
                obstacles.append(tree(x[0] + i * (x[blink] - x[0]), faces))
            for j in np.linspace(0, 1, 17):
                p = brow[0] + i * (brow[blink] - brow[0]) + j * (brow[raised] - brow[0])
                b = tree(p, tris)
                if any(b.overlap(ob) for ob in obstacles) or any(
                    a < c and adjacency[a].isdisjoint(adjacency[c])
                    for a, c in b.overlap(b)
                ):
                    raise ValueError((path.stem, side, i, j))
                e = np.roll(p[q], -1, axis=1) - p[q]
                n = np.cross(e, np.roll(e, -1, axis=1))
                s = n.sum(1, keepdims=True)
                dot = (n * s).sum(2) / (
                    np.linalg.norm(n, axis=2) * np.linalg.norm(s, axis=2)
                ).clip(1e-16)
                low = min(low, float(dot.min()))
                samples += 1
    if low <= 0.0:
        raise ValueError("Folded quad")
    return {"side_states": samples, "min_quad_dot": low}


if __name__ == "__main__":
    out = BASE / "brow"
    cases = {
        k: inspect(out / "validation" / (k + ".npz"))
        for k in json.loads((out / "audit.json").read_text(encoding="utf8"))
    }
    print(len(cases), min(d["min_quad_dot"] for d in cases.values()))
    (out / "motion.json").write_text(json.dumps(cases, indent=2), encoding="utf8")
