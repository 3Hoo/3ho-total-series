"""Measure visible oral area through the lips, with a shared camera per comparison."""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from total_head.direct.audit_envelope import raster
from total_head.direct.oral import OUT
from total_head.direct.sheet import triangles
from total_head.direct.transfer import BASE, read


def evaluate(m, b, f, origin, width):
    n = m["parts"][0][1]
    region = np.asarray(m["skin_region"])
    external = f[: len(region)][region != 7]
    outer = triangles([["Skin", n, len(external)]], external)
    lining = f[: len(region)][region == 7]
    inside = triangles([["Skin", n, len(lining)]], lining)
    all_t = triangles(m["parts"], f)
    end = sum(p[1] for p in m["parts"][:4])
    oral = all_t[(all_t[:, 0] >= n) & (all_t[:, 0] < end)]
    internal = np.vstack([inside, oral])
    results = {}
    for key, x in [
        ("rest", b[0]),
        ("smile", b[4] + b[5] - b[0]),
        ("jaw25", 0.75 * b[0] + 0.25 * b[3]),
        ("jaw50", 0.5 * (b[0] + b[3])),
        ("jaw75", 0.25 * b[0] + 0.75 * b[3]),
        ("open", b[3]),
    ]:
        results[key] = []
        for angle in (-35, 0, 35):
            co, si = np.cos(np.deg2rad(angle)), np.sin(np.deg2rad(angle))
            u, v, w = (x - origin).T
            view = np.column_stack(
                [
                    256 + (u * co + v * si) * 512 / width,
                    256 - w * 512 / width,
                    u * si - v * co,
                ]
            )
            front = raster(view, outer, 512)
            back = raster(view, internal, 512)
            results[key].append(int((back > front).sum()))
    return results


def run():
    cases = {}
    for key in read(OUT / "audit.json"):
        cases[key] = {}
        for name, folder in [("before", BASE / "ocular"), ("after", OUT)]:
            with np.load(folder / "validation" / (key + ".npz")) as z:
                b = z["vertices"]
                if name == "before":
                    origin = b[0, 1176].astype(float)
                    origin[2] -= 0.04
                    width = max(0.49, b[0, 1518, 0] * 4.75)
                cases[key][name] = evaluate(
                    json.loads(z["meta"].item()), b, z["faces"], origin, width
                )
    summary = {}
    for name in ("before", "after"):

        def area(k, stage=name):
            return np.array([c[stage][k] for c in cases.values()])

        opened = area("open")
        if opened.min() <= 0:
            raise ValueError("No visible mouth")
        stats = {}
        for key in ["rest", "smile"]:
            ratio = area(key) / opened
            stats[key] = {"median": float(np.median(ratio)), "max": float(ratio.max())}
        stats["non_increasing"] = int(
            (
                np.diff(
                    np.stack(
                        [area(k) for k in ["rest", "jaw25", "jaw50", "jaw75", "open"]]
                    ),
                    axis=0,
                )
                <= 0
            ).sum()
        )
        summary[name] = stats
    print(summary)
    (OUT / "visibility.json").write_text(
        json.dumps({"summary": summary, "cases": cases}), encoding="utf8"
    )


if __name__ == "__main__":
    run()
