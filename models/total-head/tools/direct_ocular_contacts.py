"""Recompute animated eye contacts on the complete and separated ocular meshes in Blender."""

import json
import sys
from collections import Counter
from itertools import chain, combinations
from pathlib import Path

import numpy as np
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_anime_contacts import BASE, compound, evaluate, read, series
from direct_dental_audit import triangles

ROOT = BASE / "ocular"


def challenge():
    # Off-grid eye closure and simultaneous, full horizontal and vertical gaze.
    for k in range(4):
        for t in (0.0, 0.15, 0.32, 0.48, 0.63, 0.81, 0.92, 1.0):
            c = np.zeros(11)
            c[:2] = t
            c[5 + k % 2] = 1.0
            c[7 + k // 2] = 1.0
            c[9:] = 1.0 - t
            yield f"corner_{k}_{t}", c


def inspect(v, f, m, stress=False, fast=False):
    segments = {}
    i = j = 0
    for name, n, count in m["parts"]:
        if name == "Skin" or name.endswith((".L", ".R")):
            tri = triangles(f[j : j + count])[0]
            segments[name] = (slice(i, i + n), tri.tolist(), list(map(set, tri)))
        i += n
        j += count
    names = list(segments)
    stats = Counter()
    states = {}
    extra = (
        (f"{s}_{j}", evaluate(v, c, None))
        for s, count in [(391534, 20), (190621, 32)]
        for j, c in enumerate(compound(s, count))
    )
    frames = chain(series(v, m["poses"]), extra)
    if stress:
        frames = ((key, evaluate(v, c, None)) for key, c in challenge())
    if fast:
        frames = enumerate(v)
    total = 0
    for label, p in frames:
        total += 1
        trees = {}
        row = Counter()
        for k, (sub, tri, adj) in segments.items():
            b = BVHTree.FromPolygons(p[sub].tolist(), tri, all_triangles=True)
            trees[k] = b
            if k == "Skin":
                count = sum(
                    1 for a, c in b.overlap(b) if a < c and adj[a].isdisjoint(adj[c])
                )
                if count:
                    row["skin_self"] += count
            if k.startswith(("Lash.", "Highlight.", "Iris.", "Brow.")):
                count = sum(
                    1 for a, c in b.overlap(b) if a < c and adj[a].isdisjoint(adj[c])
                )
                if count:
                    row["internal_" + k.rsplit(".", 1)[0]] += count
            if k.startswith("Eye."):
                count = sum(
                    1 for a, c in b.overlap(b) if a < c and adj[a].isdisjoint(adj[c])
                )
                if count:
                    row["white_self"] += count
        for a, b in combinations(names, 2):
            n = len(trees[a].overlap(trees[b]))
            if not n:
                continue
            k = a.rsplit(".", 1)[0]
            h = b.rsplit(".", 1)[0]
            if k == "Skin":
                tag = "skin_" + h
            elif a[-1] != b[-1]:
                tag = "opposite_sides"
            else:
                tag = "_".join(sorted((k, h)))
            row[tag] += n
        if row:
            states[label] = dict(row)
        stats.update(row)
    return {"total": total, "counts": dict(stats), "states": states}


def run():
    if "--cold" in sys.argv:
        p = (
            ROOT
            / read(ROOT / "isolated.json")["directory"]
            / "runs/direct/parts/view-front"
        )
        m = read(p / "head.json")
        with np.load(p / "head.npz") as z:
            result = {
                k: inspect(
                    z["control_vertices"], z["faces_local"], m, stress=(k == "stress")
                )
                for k in ("regular", "stress")
            }
        (ROOT / "cold.json").write_text(json.dumps(result), encoding="utf8")
        return
    stress = "--stress" in sys.argv
    baseline = "--baseline" in sys.argv
    root = BASE / "cranial" if baseline else ROOT
    rows = {}
    total = Counter()
    fast = "--fast" in sys.argv
    for key, status in read(BASE / "cranial/audit.json").items():
        if "error" in status:
            continue
        with np.load(root / "validation" / (key + ".npz")) as z:
            r = inspect(
                z["vertices"], z["faces"], json.loads(z["meta"].item()), stress, fast
            )
        rows[key] = r
        total.update(r["counts"])
        print(key, r["counts"], flush=True)
    name = "before" if baseline else "after"
    if stress:
        name += "_stress"
    if fast:
        name += "_keys"
    print(dict(total), flush=True)
    (ROOT / (name + ".json")).write_text(
        json.dumps({"summary": dict(total), "cases": rows}), encoding="utf8"
    )


if __name__ == "__main__":
    run()
