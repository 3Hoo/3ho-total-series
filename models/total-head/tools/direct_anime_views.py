"""Render the derived control rig with the credited original colour layers for review."""

import json
import sys
from pathlib import Path

import bpy

BASE = Path(__file__).resolve().parents[1] / "runs/direct"
TESTS = {
    "neutral": {},
    "blink": {"Blink_L": 1.0, "Blink_R": 1.0},
    "open": {"JawOpen": 0.98, "LookLeft": 0.7},
    "smile": {
        "Smile_L": 0.85,
        "Smile_R": 0.85,
        "JawOpen": 0.35,
        "Blink_R": 1.0,
        "BrowUp_L": 0.6,
    },
    "gaze": {"LookRight": 1.0, "LookUp": 0.6, "BrowUp_R": 0.4},
}


def render(folder):
    bpy.ops.wm.open_mainfile(filepath=str(folder / "head.blend"), load_ui=False)
    m = json.loads((folder / "head.json").read_text(encoding="utf8"))
    if (
        m["source_sha256"]
        != "99240161060510cbefaa03e19b63ab28c3bd23356316c0edfb493b39a65a6cc1"
    ):
        raise ValueError("Unrecognized UV charts")
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 4
    scene.cycles.use_denoising = False
    scene.render.resolution_x = scene.render.resolution_y = 496
    scene.render.resolution_percentage = 100
    scene.render.use_persistent_data = True
    scene.view_settings.view_transform = "Standard"
    scene.world = bpy.data.worlds.new("Background")
    scene.world.color = (0.065, 0.083, 0.109)
    mats = {}
    for mid in set(m["materials"]):
        mat = bpy.data.materials.new(str(mid))
        mat.use_nodes = True
        tree = mat.node_tree
        tex = tree.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(str(BASE / "komachi" / f"material_{mid}.png"))
        shader = tree.nodes.new("ShaderNodeEmission")
        tree.links.new(tex.outputs["Color"], shader.inputs["Color"])
        tree.links.new(shader.outputs[0], tree.nodes.get("Material Output").inputs[0])
        mats[mid] = mat
    for (name, *_), mid in zip(m["parts"], m["materials"], strict=True):
        bpy.data.objects[name].data.materials.append(mats[mid])
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Review"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.type = "ORTHO"
    bounds = bpy.data.objects["Skin"].bound_box
    from mathutils import Vector

    center = sum((Vector(c) for c in bounds), Vector()) / 8
    cam.data.ortho_scale = (
        max(
            bpy.data.objects["Skin"].dimensions.x, bpy.data.objects["Skin"].dimensions.z
        )
        * 1.22
    )
    cam.location = center + Vector((0, -4, 0.04))
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    for name, pose in TESTS.items():
        for k in m["poses"][1:]:
            scene[k] = pose.get(k, 0.0)
        scene.update_tag()
        bpy.context.view_layer.update()
        scene.render.filepath = str(folder / (name + ".png"))
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    for name in sys.argv[sys.argv.index("--") + 1 :]:
        render(Path(name).resolve())
