"""Blender BVH and continuous vector-area bounds for final, refined animation cages."""

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_dental_audit import BASE, Layout, read, tree
from direct_dental_compare import classify, series

OUT = BASE / "tissue"
SOURCE = BASE / "envelope/relief"


def area_bound(v, f, steps=16):
    # n(t) = n0 + bt + ct^2 for two linearly interpolated diagonals.
    # On intervals of length h, the distance to its chord is <= |c|h^2/4.
    q = f.copy()
    q[q[:, 3] < 0, 3] = q[q[:, 3] < 0, 0]
    a, b, c, d = [v[:, i].astype(np.float64) for i in q.T]
    u, w = c - a, d - b
    n = np.cross(u, w)
    quad = np.cross(u[1:] - u[0], w[1:] - w[0])
    mag = np.linalg.norm(n, axis=-1)
    endpoints = np.minimum(mag[0], mag[1:])
    bound = np.linalg.norm(quad, axis=-1) * 0.25 / steps**2
    lo = endpoints.copy()
    x = n[0]
    for k in range(1, steps + 1):
        t = k / steps
        y = (1.0 - t) * n[0] + t * n[1:] + t * (t - 1.0) * quad
        edge = y - x
        tau = np.clip(-(x * edge).sum(-1) / (edge * edge).sum(-1).clip(1e-24), 0.0, 1.0)
        lo = np.minimum(lo, np.linalg.norm(x + tau[:, :, None] * edge, axis=-1) - bound)
        x = y
    return {
        "lower_bound": float(lo.min()),
        "min_ratio": float((lo / endpoints.clip(1e-16)).min()),
        "unresolved": int((lo <= 1.0e-12).sum()),
        "keys_min": float(mag.min()),
    }


def inspect(path, dental):
    with np.load(path, allow_pickle=False) as z:
        v, f, lid = z["vertices"], z["faces"], z["lid"]
        m = json.loads(z["meta"].item())
    layout = Layout(m, f, lid)
    _, n, count = m["parts"][0]
    tri, owner = layout.geo["Skin"]
    corners = list(map(set, tri))
    frames = {}
    for k, points in series(v, m["poses"]):
        bvh = tree(points[:n], tri)
        pairs = sorted(
            {
                (int(owner[i]), int(owner[j]))
                for i, j in bvh.overlap(bvh)
                if owner[i] < owner[j] and corners[i].isdisjoint(corners[j])
            }
        )
        regions = Counter(
            "/".join(sorted((layout.names[a], layout.names[b]))) for a, b in pairs
        )
        frames[k] = {"count": len(pairs), "regions": dict(regions)}
        if dental:
            frames[k]["teeth"] = classify(layout.inspect(points))
            if pairs:
                frames[k]["pairs"] = pairs
    bounds = area_bound(v[:, :n], f[:count])
    return {"frames": frames, "area": bounds}


def summarize(rows):
    out = {}
    for mode in ("before", "after"):
        for split in ("single", "combined"):
            frames = [
                frame
                for row in rows.values()
                for k, frame in row[mode]["frames"].items()
                if k.startswith("mix_") == (split == "combined")
            ]
            counts = Counter()
            dental = Counter()
            for frame in frames:
                counts.update(frame["regions"])
                dental.update(frame.get("teeth", {}))
            out[mode + "_" + split] = {
                "states": len(frames),
                "intersections": sum(counts.values()),
                "affected": sum(f["count"] > 0 for f in frames),
                "regions": dict(counts),
                "dental": dict(dental),
            }
        out[mode + "_area"] = {
            key: min(row[mode]["area"][key] for row in rows.values())
            for key in ("lower_bound", "min_ratio", "keys_min")
        }
        out[mode + "_area"]["unresolved"] = sum(
            row[mode]["area"]["unresolved"] for row in rows.values()
        )
    return out


if __name__ == "__main__":
    data = read(SOURCE / "audit.json")
    subset = "--front" in sys.argv
    rows = {}
    for row in data:
        key = row["key"]
        if subset and not (key.endswith("_front") or key in ("inspector_0", "sam_0")):
            continue
        path = OUT / "validation" / (key + ".npz")
        if not path.exists():
            raise FileNotFoundError(path)
        prior = OUT / "baseline" / (key + ".json")
        prior.parent.mkdir(exist_ok=True)
        if not prior.exists():
            prior.write_text(
                json.dumps(inspect(SOURCE / "validation" / path.name, False)),
                encoding="utf8",
            )
        rows[key] = {"before": read(prior), "after": inspect(path, True)}
        print(
            key,
            sum(r["count"] for r in rows[key]["after"]["frames"].values()),
            flush=True,
        )
    summary = summarize(rows)
    print(summary, flush=True)
    (OUT / ("front.json" if subset else "audit.json")).write_text(
        json.dumps({"rows": rows, "summary": summary}, indent=2), encoding="utf8"
    )
