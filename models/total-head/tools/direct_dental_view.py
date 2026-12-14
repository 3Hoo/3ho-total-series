"""Render matched jaw and intraoral views of saved production predictions."""

import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

BASE = Path(__file__).resolve().parents[1] / "runs/direct"


def camera(scene, center, width, delta):
    camera = scene.camera
    camera.location = Vector(center) + Vector(delta)
    camera.rotation_euler = (-Vector(delta)).to_track_quat("-Z", "Y").to_euler()
    camera.data.ortho_scale = width


def render(scene, path):
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def pair(folder):
    other = BASE / "landmarks/oral" / folder.relative_to(BASE / "dental")
    with np.load(folder / "head.npz", allow_pickle=False) as z:
        v = z["control_vertices"]

        # Authored upper/lower central lip points, retained through refinements.
        center = v[3, [2273, 2281]].mean(0)
    for path, tag in [(other, "prior"), (folder, "new")]:
        bpy.ops.wm.open_mainfile(filepath=str(path / "aligned.blend"), load_ui=False)
        scene = bpy.context.scene
        scene.cycles.samples = 12
        scene.render.resolution_x = 640
        scene.render.resolution_y = 400
        scene["JawOpen"] = 1.0
        scene.update_tag()
        bpy.context.view_layer.update()
        deps = bpy.context.evaluated_depsgraph_get()
        jaw = bpy.data.objects["Skin"]
        if (
            abs(
                jaw.data.shape_keys.evaluated_get(deps).key_blocks["JawOpen"].value
                - 1.0
            )
            > 1.0e-5
        ):
            raise ValueError("Jaw driver mismatch")
        camera(scene, center, 0.93, (0.35, -4, 0.05))
        render(scene, folder / (tag + "_jaw.png"))
        # Leave the predicted transform, camera and light rig intact between
        # versions. Hide overlying tissue for direct inspection of the crowns.
        for obj in scene.objects:
            if obj.type == "MESH":
                obj.hide_render = not obj.name.startswith("Teeth.")
        scene["JawOpen"] = 0.0
        scene.update_tag()
        bpy.context.view_layer.update()
        camera(scene, center + [0, 0.12, 0.05], 1.13, (2.0, -4.0, 0.9))
        render(scene, folder / (tag + "_arch.png"))


for arg in sys.argv[sys.argv.index("--") + 1 :]:
    pair(Path(arg).resolve())
