"""Measure the native JawOpen trajectory against the lip seams and teeth."""

import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree


def groups(folder):
    bpy.ops.wm.open_mainfile(filepath=str(folder / "parts.blend"), load_ui=False)
    d = json.loads((folder / "head.json").read_text(encoding="utf8"))
    with np.load(folder / "head.npz") as z:
        v = z["control_vertices"]
        f = z["faces_local"]
    out = {}
    for label in ("Lip.Upper", "Lip.Lower", "Mouth.Inner", "Tongue"):
        obj = bpy.data.objects[label]
        ids = [t.value for t in obj.data.attributes["source_face"].data]
        q = f[ids]
        out[label] = np.vstack([q[:, :3], q[q[:, 3] >= 0][:, [0, 2, 3]]])
    for label in ("Teeth.Upper", "Teeth.Lower"):
        i = j = 0
        for k, n, m in d["parts"]:
            if k == label:
                q = f[j : j + m]
                out[k] = np.vstack([q[:, :3], q[q[:, 3] >= 0][:, [0, 2, 3]]]) + i
            i += n
            j += m
    return v, out


def measure(v, out):
    t = {
        k: BVHTree.FromPolygons(v.tolist(), a.tolist(), all_triangles=True)
        for k, a in out.items()
    }

    def count(a, b):
        return sum(
            set(out[a][i]).isdisjoint(out[b][j]) and (a != b or i < j)
            for i, j in t[a].overlap(t[b])
        )

    return [
        count("Lip.Upper", "Lip.Lower"),
        count("Lip.Upper", "Mouth.Inner") + count("Lip.Lower", "Mouth.Inner"),
        count("Mouth.Inner", "Mouth.Inner"),
        count("Tongue", "Teeth.Upper"),
        count("Tongue", "Teeth.Lower"),
        count("Tongue", "Mouth.Inner"),
    ]


for root in sys.argv[sys.argv.index("--") + 1 :]:
    folder = Path(root).resolve()
    v, out = groups(folder)
    sweep = {}
    for alpha in [0.0, 0.025, 0.05, 0.075, 0.1, 0.125, 0.15, 0.2, 0.25, 0.3, 0.5, 1.0]:
        sweep[alpha] = measure(v[0] + alpha * (v[3] - v[0]), out)
    print(folder, sweep, flush=True)
    (folder / "jaw.json").write_text(json.dumps(sweep, indent=2))
