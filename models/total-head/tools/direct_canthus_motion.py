"""Sample only the new lower eyelid lining against the three moving eye layers."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import functools
import json
import operator
from collections import Counter
from itertools import product

import numpy as np
from direct_dental_audit import BASE, tree, triangles


def inspect(k):
    with np.load(k) as z:
        a = z["vertices"]
        m = json.loads(z["meta"].item())
        f = z["faces"]
    s = {}
    i = j = 0
    for name, n, c in m["parts"]:
        sel = triangles(f[j : j + c])[0]
        if name == "Skin":
            sel = sel[sel.max(1) >= n - 18]
            if len(sel) != 36:
                raise ValueError("Missing margin")
        s[name] = (a[:, i : i + n], sel.tolist())
        i += n
        j += c
    r = Counter()
    for side, idx in zip(["L", "R"], [1, 2]):
        x, q = s["Skin"]
        lids = [row for row in q if (x[0, row[0], 0] > 0) == (idx == 1)]
        if len(lids) != 18:
            raise ValueError("Missing side")
        active = sorted(set(functools.reduce(operator.iadd, lids, [])))
        lids = [[active.index(j) for j in row] for row in lids]
        states = [
            tree(x[0, active] + t * (x[idx, active] - x[0, active]), lids)
            for t in np.linspace(0, 1, 65)
        ]
        for name in ("Iris", "Highlight", "Eye"):
            v, tri = s[name + "." + side]
            for h, z in (
                product(np.linspace(-1, 1, 7), repeat=2) if name != "Eye" else [(0, 0)]
            ):
                y = (
                    v[0]
                    + abs(h) * (v[6 + (h > 0)] - v[0])
                    + abs(z) * (v[8 + (z > 0)] - v[0])
                )
                b = tree(y, tri)
                for d in states:
                    n = len(b.overlap(d))
                    if n:
                        r[name] += n
    return r


def run():
    root = BASE / (
        "brow"
        if "--brow" in sys.argv
        else "sagittal"
        if "--sagittal" in sys.argv
        else "orbital"
        if "--orbital" in sys.argv
        else "canthus"
    )
    cases = {}
    total = Counter()
    for key in json.loads((root / "audit.json").read_text(encoding="utf8")):
        r = inspect(root / "validation" / (key + ".npz"))
        total.update(r)
        cases[key] = dict(r)
    print(total)
    (root / "grid.json").write_text(
        json.dumps(
            {
                "summary": dict(total),
                "cases": cases,
                "blink_steps": 65,
                "gaze_steps_per_axis": 7,
            }
        ),
        encoding="utf8",
    )


if __name__ == "__main__":
    run()
