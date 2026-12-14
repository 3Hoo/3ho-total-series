"""Re-evaluate the authored lash cages in Blender, preserving all other native parts."""

import sys
from pathlib import Path

import bpy
import numpy as np

root = Path(__file__).resolve().parents[1]
intake = root.parent / "rig-graph-head/runs/sheet-eye-intake"
sys.dont_write_bytecode = True
sys.path.insert(0, str(intake))
import gabby_intake as source

source.setup()  # Includes the source file SHA-256 check.
source.freeze_resolution()
rig = bpy.data.objects["RIG-gabby"]
out = root / "runs/direct/gabby_mid"
out.mkdir(parents=True, exist_ok=True)
for side in "LR":
    obj = bpy.data.objects["CUR-eyelash." + side]
    for m in obj.modifiers:
        if m.type == "SUBSURF":
            m.show_viewport = False
pairs = [(source.NEUTRAL, source.NEUTRAL_SCALES), *source.POSES.values()]
samples = []
for i, pair in enumerate(pairs):
    source.set_pose(rig, *pair)
    if i in (1, 2):
        source.use_eye_hooks(rig, "LR"[i - 1])
    v, f, roles, _, facts = source.pack_neutral(source.snapshot())
    if i == 0:
        base = f
    elif not np.array_equal(f, base):
        raise ValueError("Source changed topology under native controls")
    samples.append(v)
names = list(facts)
np.savez_compressed(
    out / "native.npz",
    vertices=np.stack(samples),
    faces=base,
    names=names,
    ranges=[facts[k]["range_vertex"] for k in names],
)
print("Direct native cage", v.shape, f.shape, 2 * len(f) - np.sum(f[:, 3] < 0))
