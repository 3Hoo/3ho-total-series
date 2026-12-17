"""Reopen and render the real driver outputs under additive controls."""

import json
import sys
from pathlib import Path

import bpy

TESTS = {
    "blink": {"Blink_L": 1.0, "Blink_R": 1.0},
    "smile": {"Smile_L": 1.0, "Smile_R": 1.0, "JawOpen": 0.2},
    "open": {"JawOpen": 1.0, "Smile_L": 0.6, "Smile_R": 0.1},
}


def render(folder):
    bpy.ops.wm.open_mainfile(filepath=str(folder / "aligned.blend"), load_ui=False)
    meta = json.loads((folder / "head.json").read_text(encoding="utf8"))
    scene = bpy.context.scene
    scene.render.resolution_x = scene.render.resolution_y = 512
    scene.cycles.samples = 8
    scene.cycles.device = "CPU"
    for name, values in TESTS.items():
        for label in meta["poses"][1:]:
            scene[label] = values.get(label, 0.0)
        scene.update_tag()
        bpy.context.view_layer.update()
        deps = bpy.context.evaluated_depsgraph_get()
        for part, _, _ in meta["parts"]:
            keys = bpy.data.objects[part].data.shape_keys.evaluated_get(deps).key_blocks
            for k in meta["poses"][1:]:
                if abs(keys[k].value - values.get(k, 0.0)) > 1.0e-5:
                    raise ValueError("Bad driver")
        scene.render.filepath = str(folder / (name + ".png"))
        bpy.ops.render.render(write_still=True)


for path in sys.argv[sys.argv.index("--") + 1 :]:
    render(Path(path).resolve())
