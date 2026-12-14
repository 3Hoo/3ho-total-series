"""Visibility of the layered eyes at fixed resolutions and viewing directions."""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from total_head.direct.audit_envelope import raster
from total_head.direct.sheet import triangles
from total_head.direct.transfer import BASE, read

OUT = BASE / ("aperture" if "--aperture" in sys.argv else "ocular")
PREVIOUS = BASE / ("profile_fit" if "--aperture" in sys.argv else "cranial")
if "--brow" in sys.argv:
    OUT, PREVIOUS = BASE / "brow", BASE / "sagittal"
elif "--sagittal" in sys.argv:
    OUT, PREVIOUS = BASE / "sagittal", BASE / "orbital"
elif "--orbital" in sys.argv:
    OUT, PREVIOUS = BASE / "orbital", BASE / "canthus"
elif "--canthus" in sys.argv:
    OUT, PREVIOUS = BASE / "canthus", BASE / "aperture"


def visible(m, v, t, angle, res=512):
    co, si = np.cos(np.deg2rad(angle)), np.sin(np.deg2rad(angle))
    x, y, z = v.T
    pixels = np.column_stack(
        [res * 0.5 * (1 + co * x + si * y), res * 0.5 * (1 - z), si * x - co * y]
    )
    n = m["parts"][0][1]
    q = t[t[:, 0] < n]
    a, b, c = pixels[q].transpose(1, 0, 2)
    positive = np.cross(b - a, c - a)[:, 2] < 0
    front = raster(pixels, q[positive], res)
    back = raster(pixels, q[~positive], res)
    layers = {}
    i = 0
    for name, count, _ in m["parts"]:
        k = name.split(".")[0]
        if k in ("Eye", "Iris", "Highlight", "Lash"):
            layer = raster(pixels, t[(t[:, 0] >= i) & (t[:, 0] < i + count)], res)
            if k not in layers:
                layers[k] = layer
            else:
                np.maximum(layers[k], layer, out=layers[k])
        i += count
    ocular = np.maximum.reduce([layers[k] for k in ("Eye", "Iris", "Highlight")])
    # Use the same face band and canonical camera for both editions.
    mask = abs(np.arange(res)[:, None] - res * 0.5) < 0.20 * res
    through = (back > front) & (back > ocular) & (back > layers["Lash"]) & mask
    eye = (ocular > np.maximum(front, back)) & (ocular > layers["Lash"])
    iris = eye & (layers["Iris"] == ocular)
    return {"back": int(through.sum()), "eye": int(eye.sum()), "iris": int(iris.sum())}


def evaluate(v, f, m):
    t = triangles(m["parts"], f)
    result = {}
    for angle in (0, 25, -25, 35, -35, 45, -45, 55, -55):
        result[str(angle)] = visible(m, v[0], t, angle)
    for angle in (0, -25, 25):
        result["shut_" + str(angle)] = visible(m, v[1] + v[2] - v[0], t, angle)
    for i in (6, 7, 8, 9):
        result[m["poses"][i]] = visible(m, v[i], t, 0)
    return result


def run():
    rows = {}
    for name, status in read(OUT / "audit.json").items():
        if "error" in status:
            continue
        rows[name] = {}
        for label, root in (("before", PREVIOUS), ("after", OUT)):
            with np.load(root / "validation" / (name + ".npz")) as z:
                rows[name][label] = evaluate(
                    z["vertices"], z["faces"], json.loads(z["meta"].item())
                )
    stats = {}
    for stage in ("before", "after"):
        cases = [r[stage] for r in rows.values()]
        report = {}
        for a in (0, 25, 35, 45, 55):
            measured = [r[str(k)] for r in cases for k in sorted({a, -a})]
            report[str(a)] = {
                "max_back": max(r["back"] for r in measured),
                "total_back": sum(r["back"] for r in measured),
                "mean_iris": float(np.mean([r["iris"] for r in measured])),
            }
        fracs = [
            r["shut_" + k]["eye"] / max(1, r[k]["eye"])
            for r in cases
            for k in ("0", "25", "-25")
        ]
        report["remaining_eye_max"] = max(fracs)
        report["remaining_eye_mean"] = float(np.mean(fracs))
        stats[stage] = report
    print(stats)
    (OUT / "visibility.json").write_text(
        json.dumps({"summary": stats, "rows": rows}), encoding="utf8"
    )


if __name__ == "__main__":
    run()
