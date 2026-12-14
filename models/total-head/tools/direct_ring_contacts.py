"""Blender BVH audit of parent and child topology at the same predicted deformation."""

import json
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

import numpy as np
from mathutils.bvhtree import BVHTree


def geometry(parts, faces, origins):
    i = j = 0
    data = {}
    for name, n, m in parts:
        f = faces[j : j + m]
        quad = f[:, 3] >= 0
        tri = np.concatenate((f[:, :3], f[quad][:, [0, 2, 3]]))
        labels = origins[j : j + m]
        data[name] = (
            slice(i, i + n),
            tri.tolist(),
            np.concatenate((labels, labels[quad])),
        )
        i += n
        j += m
    if j != len(faces):
        raise ValueError("Missing faces")
    return data


def hits(data, points):
    trees = {
        k: BVHTree.FromPolygons(points[s].tolist(), f, all_triangles=True)
        for k, (s, f, _) in data.items()
    }
    result = {}
    for a, b in combinations(data, 2):
        x, y = data[a][2], data[b][2]
        result[a + "/" + b] = {
            (int(x[i]), int(y[j])) for i, j in trees[a].overlap(trees[b])
        }
    _, tri, owners = data["Skin"]
    result["Skin/self"] = {
        (int(owners[i]), int(owners[j]))
        for i, j in trees["Skin"].overlap(trees["Skin"])
        if owners[i] < owners[j] and set(tri[i]).isdisjoint(tri[j])
    }
    return result


def compare(folder):
    meta = json.loads((folder / "head.json").read_text(encoding="utf8"))
    policy = meta["ring_policy"]
    count = policy["added"]
    parts = meta["parts"]
    n, m = parts[0][1:]
    base = [["Skin", n - count, m - count], *parts[1:]]
    with np.load(folder / "parent.npz") as z, np.load(folder / "head.npz") as t:
        x = z["control_vertices"]
        y = t["control_vertices"]
        parent = np.arange(len(z["faces_local"]))
        child = np.insert(parent, m - count, policy["parents"])
        source = geometry(base, z["faces_local"], parent)
        predicted = geometry(parts, t["faces_local"], child)
    changes = {
        k: Counter()
        for k in (
            "lost_pairs",
            "added_pairs",
            "new_contacts",
            "lost_contacts",
            "prior_counts",
            "after_counts",
        )
    }
    frames = 0
    for j, label in enumerate(meta["poses"]):
        for mix in [0.0] if not j else [0.25, 0.5, 0.75, 1.0]:
            frames += 1
            before = hits(source, x[0] * (1.0 - mix) + x[j] * mix)
            after = hits(predicted, y[0] * (1.0 - mix) + y[j] * mix)
            for group, raw in before.items():
                now = after[group]
                changes["prior_counts"][group] += len(raw)
                changes["after_counts"][group] += len(now)
                changes["added_pairs"][group] += len(now - raw)
                changes["lost_pairs"][group] += len(raw - now)
                changes["new_contacts"][group] += bool(now and not raw)
                changes["lost_contacts"][group] += bool(raw and not now)
    report = {k: dict(+v) for k, v in changes.items()}
    report["frames"] = frames
    (folder / "contacts.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print(
        folder.name,
        report["added_pairs"],
        report["lost_pairs"],
        report["new_contacts"],
        report["lost_contacts"],
        flush=True,
    )


if __name__ == "__main__":
    for path in sys.argv[sys.argv.index("--") + 1 :]:
        compare(Path(path))
