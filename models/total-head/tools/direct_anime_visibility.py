"""Z-buffer visibility counts for layered eye closures in 3 views, before subdivision."""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from total_head.direct.audit_envelope import raster
from total_head.direct.sheet import OUT
from total_head.direct.transfer import read


def visible(v, f, m, angle, res=768):
    i = j = 0
    depth = np.full((res, res), -np.inf)
    owner = np.full((res, res), -1)
    co, si = np.cos(np.deg2rad(angle)), np.sin(np.deg2rad(angle))
    for k, (name, n, r) in enumerate(m["parts"]):
        t = f[j : j + r]
        tri = np.vstack([t[:, :3], t[t[:, 3] != -1][:, [0, 2, 3]]])
        x, y, z = v[i : i + n].T
        frame = np.column_stack(
            [res * (1 + co * x + si * y) * 0.5, res * (1 - z) * 0.5, si * x - co * y]
        )
        image = raster(frame.astype(float), tri.astype(np.int64), res)
        owner[image > depth] = k
        np.maximum(depth, image, out=depth)
        i += n
        j += r
    return {
        name: int((owner == k).sum())
        for k, (name, _, _) in enumerate(m["parts"])
        if name.startswith(("Eye.", "Iris.", "Highlight."))
    }


def run():
    m = read(OUT / "inspector/head.json")
    rows = []
    for row in read(OUT / "audit.json")["rows"]:
        if "error" in row:
            continue
        with np.load(OUT / "validation" / (row["key"] + ".npz")) as z:
            a = z["vertices"]
            f = z["faces"]
        for yaw in (0, -25, 25):
            before = visible(a[0], f, m, yaw)
            after = visible(a[1] + a[2] - a[0], f, m, yaw)
            rows.append(
                {
                    "image": row["key"],
                    "angle": yaw,
                    "open": before,
                    "closed": after,
                    "fraction": sum(after.values()) / sum(before.values()),
                }
            )
    stats = {}
    for name, part in (
        ("front", [r for r in rows if r["angle"] == 0]),
        ("side", [r for r in rows if r["angle"] != 0]),
    ):
        stats[name] = {
            "count": len(part),
            "maximum": max(r["fraction"] for r in part),
            "mean": float(np.mean([r["fraction"] for r in part])),
            "visible_pixels": sum(sum(r["closed"].values()) for r in part),
        }
    print(stats)
    (OUT / "visibility.json").write_text(
        json.dumps({"summary": stats, "rows": rows}, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    run()
