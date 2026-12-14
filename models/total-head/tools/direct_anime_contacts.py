"""Blender checks on the final layered rig; report skin and inter-part contacts separately."""

import json
import sys
from collections import Counter
from itertools import chain
from pathlib import Path

import numpy as np

sys.path[:0] = [
    str(Path(__file__).resolve().parent),
    str(Path(__file__).resolve().parents[1]),
]
from direct_dental_audit import BASE, read, triangles
from direct_dental_compare import series

from total_head.direct.lid_mix import compound, evaluate
from total_head.direct.mesh_io import global_faces

ROOT = BASE / "anime_rig"


def inspect(v, f, m):
    blocks = {}
    start = 0
    for name, _, n in m["parts"]:
        blocks[name] = slice(start, start + n)
        start += n
    q = global_faces(m["parts"], f)
    tri = np.vstack([q[:, :3], q[q[:, 0] != q[:, 3]][:, [0, 2, 3]]])

    def normal(p):
        a, b, c = tri.T
        n = np.cross(p[b] - p[a], p[c] - p[a])
        return n / np.linalg.norm(n, axis=1).clip(1e-14)[:, None]

    ref = normal(v[0])
    faces = q.copy()
    faces[f[:, 3] < 0, 3] = -1
    geo = {
        k: triangles(faces[r])
        for k, r in blocks.items()
        if k in ("Skin", "Teeth.Upper", "Teeth.Lower", "Tongue", "Eye.L", "Eye.R")
    }
    skin, owner = geo["Skin"]
    corners = list(map(set, skin))
    frames = {}
    extra = (
        (f"{seed}_{i}", evaluate(v, controls, None))
        for seed, n in [(391534, 20), (190621, 32)]
        for i, controls in enumerate(compound(seed, n))
    )
    for label, p in chain(series(v, m["poses"]), extra):
        points = p.tolist()
        from mathutils.bvhtree import BVHTree

        surfaces = {
            k: BVHTree.FromPolygons(points, t.tolist(), all_triangles=True)
            for k, (t, _) in geo.items()
        }
        b = surfaces["Skin"]
        pairs = sorted(
            {
                (int(owner[i]), int(owner[j]))
                for i, j in b.overlap(b)
                if owner[i] < owner[j] and corners[i].isdisjoint(corners[j])
            }
        )
        stats = Counter()
        stats["skin"] = len(pairs)
        stats["tongue_skin"] = len(b.overlap(surfaces["Tongue"]))
        stats["inverted"] = int(((ref * normal(p)).sum(1) <= 0).sum())
        stats["opposing"] = len(
            surfaces["Teeth.Upper"].overlap(surfaces["Teeth.Lower"])
        )
        stats["outside"] = int(np.abs(p).max() > 1.005)
        for name in ("Teeth.Upper", "Teeth.Lower"):
            stats["tongue"] += len(surfaces[name].overlap(surfaces["Tongue"]))
            for i, _ in b.overlap(surfaces[name]):
                stats["lining" if m["skin_region"][owner[i]] == 7 else "outer_lip"] += 1
        for name in ("Eye.L", "Eye.R"):
            stats["white_skin"] += len(b.overlap(surfaces[name]))
        frames[label] = {"counts": dict(stats), "pairs": pairs}
    counts = Counter()
    for val in frames.values():
        counts.update(val["counts"])
    return {"frames": frames, "counts": dict(counts)}


def main():
    report = read(ROOT / "audit.json")
    m = read(ROOT / "inspector/head.json")
    totals = Counter()
    cases = {}
    for row in report["rows"]:
        if "error" in row:
            continue
        key = row["key"]
        with np.load(ROOT / "validation" / (key + ".npz")) as z:
            data = inspect(z["vertices"], z["faces"], m)
        if len(data["frames"]) != 101:
            raise ValueError("Missing controls")
        totals.update(data["counts"])
        print(key, data["counts"], flush=True)
        cases[key] = data
    print(dict(totals))
    (ROOT / "contacts.json").write_text(
        json.dumps({"summary": dict(totals), "cases": cases}), encoding="utf8"
    )


if __name__ == "__main__":
    main()
