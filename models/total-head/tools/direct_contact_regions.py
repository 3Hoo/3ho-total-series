"""Identify intersections by anatomical region in saved split files, excluding common edges."""

import json
import sys
from collections import Counter
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_ring_contacts import geometry, hits


def inspect(folder):
    meta = json.loads((folder / "head.json").read_text(encoding="utf8"))
    bpy.ops.wm.open_mainfile(filepath=str(folder / "parts.blend"), load_ui=False)
    n = meta["parts"][0][2]
    roles = [""] * n
    for obj in bpy.context.scene.objects:
        if obj.type == "MESH" and "source_face" in obj.data.attributes:
            for t in obj.data.attributes["source_face"].data:
                if roles[t.value]:
                    raise ValueError("Duplicate")
                roles[t.value] = obj.name
    if not all(roles):
        raise ValueError("Incomplete")
    for name, _, m in meta["parts"][1:]:
        roles.extend([name] * m)
    with np.load(folder / "head.npz", allow_pickle=False) as z:
        c = z["control_vertices"]
        data = geometry(meta["parts"], z["faces_local"], np.arange(len(roles)))
    result = {}
    total = Counter()
    for label, v in zip(meta["poses"], c, strict=True):
        cases = hits(data, v)
        count = Counter(
            "/".join(sorted((roles[i], roles[j])))
            for pairs in cases.values()
            for i, j in pairs
        )
        result[label] = dict(count)
        total.update(count)
    (folder / "regions.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    print(folder, total.most_common(8), flush=True)


for f in sys.argv[sys.argv.index("--") + 1 :]:
    inspect(Path(f).resolve())
