"""Reopen a Vincent review file and check individual drivers under the authored shaders."""

import json
import sys
from pathlib import Path

import bpy

folder = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
meta = json.loads((folder / "head.json").read_text(encoding="utf8"))
bpy.ops.wm.open_mainfile(filepath=str(folder / "review.blend"), load_ui=False)
scene = bpy.context.scene
scene.render.resolution_x = scene.render.resolution_y = 400
scene.cycles.samples = 6
for label in meta["poses"]:
    for channel in meta["poses"][1:]:
        scene[channel] = float(channel == label)
    scene.update_tag()
    bpy.context.view_layer.update()
    scene.render.filepath = str(folder / "controls" / (label + ".png"))
    bpy.ops.render.render(write_still=True)
