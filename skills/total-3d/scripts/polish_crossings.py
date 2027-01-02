"""Blender subprocess: relax only the two-ring neighborhoods of BVH contacts."""

import sys
from pathlib import Path

import numpy as np
from mathutils.bvhtree import BVHTree


def contacts(v, f):
    tree = BVHTree.FromPolygons(v, f, all_triangles=True)
    pairs = np.array([(a, b) for a, b in tree.overlap(tree) if a < b], "i").reshape(
        -1, 2
    )
    hits = []
    for part in np.array_split(pairs, 48):
        a, b = f[part[:, 0]], f[part[:, 1]]
        hits.extend(part[~(a[:, :, None] == b[:, None, :]).any(axis=(1, 2))])
    return np.asarray(hits, "i").reshape(-1, 2)


def relax(v, f, pairs, steps):
    gain = np.zeros(len(v))
    gain[f[pairs]] = 1
    for weight in (0.44, 0.13):
        ring = f[(gain[f] > 0).any(1)]
        gain[ring] = np.maximum(gain[ring], weight)
    ids, local = np.unique(f[(gain[f] > 0).any(1)], return_inverse=True)
    src = local.ravel()
    dst = local.reshape(-1, 3)[:, [1, 2, 0]].ravel()
    deg = np.bincount(src)[:, None]
    x = v[ids].copy()
    for _ in range(steps):
        total = np.zeros_like(x)
        np.add.at(total, src, x[dst])
        x += 0.53 * gain[ids, None] * (total / deg - x)
    return ids, x, local.reshape(-1, 3)


def normals(v, faces):
    a, b, c = v[faces.T]
    return np.cross(b - a, c - a)


def rounded(v):
    return (v * 0.001).astype("f").astype("d") * 1000


def main(path):
    with np.load(path, allow_pickle=False) as data:
        original = data["original"]
        v, f, weights, radius = (data[n] for n in ("v", "f", "weights", "radius"))
    base = rounded(v)
    v = base.copy()
    bad = contacts(v, f)
    trace = [len(bad)]
    for _ in range(6):
        if not len(bad):
            break
        ids, x, local = relax(v, f, bad, 2)
        normal = normals(original[ids], local)
        for factor in (1, 0.5, 0.25):
            trial = v.copy()
            delta = v[ids] + factor * (x - v[ids]) - base[ids]
            gain = (
                np.minimum(1, radius / np.maximum(1e-12, np.linalg.norm(delta, axis=1)))
                * weights[ids]
            )
            change = rounded(base[ids] + gain[:, None] * delta) - v[ids]
            for _ in range(12):
                trial[ids] = rounded(v[ids] + change)
                flipped = np.einsum("ij,ij->i", normal, normals(trial[ids], local)) <= 0
                if not flipped.any():
                    break
                change[np.unique(local[flipped])] *= 0.5
            else:
                continue
            hits = contacts(trial, f)
            if len(hits) < len(bad):
                v, bad = trial, hits
                trace.append(len(bad))
                break
        else:
            break
    if len(bad):
        raise ValueError(f"Unresolved BVH pairs: {trace}; inspect contacts manually")
    np.savez(path.with_name("result.npz"), v=v, trace=trace)


if __name__ == "__main__":
    main(Path(sys.argv[sys.argv.index("--") + 1]))
