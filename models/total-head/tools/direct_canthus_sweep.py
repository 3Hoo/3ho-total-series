"""Independent 1024x1024 depth test of the projected eye windows at yaw and pitch."""

import json
import sys
from pathlib import Path

import numpy as np
from numba import njit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from total_head.direct.canthus import OUT as CANTHUS
from total_head.direct.sheet import triangles
from total_head.direct.transfer import BASE, read


@njit
def window(p, tri, role, ids, size):
    xs = p[ids, 0]
    ys = p[ids, 1]
    lo = max(0, int(xs.min()) - 1)
    hi = min(size, int(xs.max()) + 2)
    top = max(0, int(ys.min()) - 1)
    bottom = min(size, int(ys.max()) + 2)
    depth = np.full((bottom - top, hi - lo), -np.inf)
    face = np.zeros((bottom - top, hi - lo), np.uint8)
    for index in range(len(tri)):
        i, j, k = tri[index]
        ax, ay, az = p[i]
        bx, by, bz = p[j]
        cx, cy, cz = p[k]
        if (
            max(ax, bx, cx) < lo
            or min(ax, bx, cx) >= hi
            or max(ay, by, cy) < top
            or min(ay, by, cy) >= bottom
        ):
            continue
        dx = bx - ax
        dy = by - ay
        ex = cx - ax
        ey = cy - ay
        det = dx * ey - dy * ex
        if abs(det) < 1.0e-10:
            continue
        r = role[index]
        if r == 1 and det > 0:
            r = 2
        for y in range(
            max(top, int(min(ay, by, cy))), min(bottom, int(max(ay, by, cy)) + 1)
        ):
            for x in range(
                max(lo, int(min(ax, bx, cx))), min(hi, int(max(ax, bx, cx)) + 1)
            ):
                u = ((x + 0.5 - ax) * ey - (y + 0.5 - ay) * ex) / det
                v = ((y + 0.5 - ay) * dx - (x + 0.5 - ax) * dy) / det
                if u >= 0 and v >= 0 and u + v <= 1:
                    z = az + u * (bz - az) + v * (cz - az)
                    if z > depth[y - top, x - lo]:
                        face[y - top, x - lo] = r
                        depth[y - top, x - lo] = z
    return np.sum(face == 2), np.sum(face == 3)


def evaluate(a, f, l, m, grid):
    tri = triangles(m["parts"], f)
    labels = []
    for k, n, c in m["parts"]:
        role = (
            1
            if k == "Skin"
            else 3
            if k.startswith(("Eye.", "Iris.", "Highlight."))
            else 4
            if k.startswith("Lash.")
            else 0
        )
        labels.extend([role] * n)
    roles = np.array(labels)[tri[:, 0]]
    active = roles != 0
    tri = tri[active]
    roles = roles[active]
    rims = [np.flatnonzero(l[:, i : i + 2].max(1) > 0.5) for i in (0, 2)]
    results = []
    for yaw, pitch, blink in grid:
        cy, sy = np.cos(np.deg2rad(yaw)), np.sin(np.deg2rad(yaw))
        cp, sp = np.cos(np.deg2rad(pitch)), np.sin(np.deg2rad(pitch))
        x, y, z = (a[0].astype(float) + blink * (a[1] + a[2] - 2 * a[0])).T
        forward = sy * x - cy * y
        p = np.column_stack(
            [
                512 * (1 + cy * x + sy * y),
                512 * (1 - cp * z + sp * forward),
                cp * forward + sp * z,
            ]
        )
        results.append(
            [list(map(int, window(p, tri, roles, ids, 1024))) for ids in rims]
        )
    return results


def run():
    OUT = BASE / "orbital" if "--orbital" in sys.argv else CANTHUS
    previous = CANTHUS if "--orbital" in sys.argv else BASE / "aperture"
    if "--brow" in sys.argv:
        OUT, previous = BASE / "brow", BASE / "sagittal"
    elif "--sagittal" in sys.argv:
        OUT, previous = BASE / "sagittal", BASE / "orbital"
    grid = [
        (yaw, pitch, blink)
        for pitch in (0, -10, 10)
        for yaw in (0, 35, -35, 45, -45, 50, -50, 55, -55, 60, -60)
        for blink in (0.0, 0.5, 1.0)
    ]
    cases = {}
    for k, status in read(previous / "audit.json").items():
        if "error" in status:
            continue
        cases[k] = {}
        for name, folder in [
            ("before", previous / "validation"),
            ("after", OUT / ("graft" if "--trial" in sys.argv else "validation")),
        ]:
            with np.load(folder / (k + ".npz")) as z:
                cases[k][name] = evaluate(
                    z["vertices"],
                    z["faces"],
                    z["lid"],
                    json.loads(z["meta"].item()),
                    grid,
                )
    report = {}
    for name in ["before", "after"]:
        records = np.array([d[name] for d in cases.values()])
        report[name] = {}
        for p in (0, -10, 10):
            for yaw in [0, 35, 45, 50, 55, 60]:
                sel = [i for i, r in enumerate(grid) if abs(r[0]) == yaw and r[1] == p]
                x = records[:, sel, :, 0].sum(2)
                report[name][f"{yaw}_{p}"] = {
                    "total": int(x.sum()),
                    "max": int(x.max()),
                    "open": int(x[:, ::3].sum()),
                    "frames": int(np.count_nonzero(x)),
                }
        print(
            name,
            [(k, d["total"], d["max"]) for k, d in report[name].items() if d["total"]],
            flush=True,
        )
    (OUT / ("pilot.json" if "--trial" in sys.argv else "sweep.json")).write_text(
        json.dumps({"grid": grid, "summary": report, "cases": cases}), encoding="utf8"
    )


if __name__ == "__main__":
    run()
