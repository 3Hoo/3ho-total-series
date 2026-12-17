"""Render the actual eye geometry in the saved Blender rig. No display subdivision."""

import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_cranial_views import material

VIEWS = {
    "front": (0, {}),
    "oblique": (35, {}),
    "closed": (0, {"Blink_L": 1.0, "Blink_R": 1.0}),
    "wink": (
        -23,
        {
            "Blink_R": 1.0,
            "Smile_L": 0.75,
            "Smile_R": 0.75,
            "JawOpen": 0.26,
            "BrowUp_L": 0.5,
        },
    ),
    "gaze": (0, {"LookLeft": 1.0, "LookUp": 0.6}),
    "half": (0, {"Blink_L": 0.55, "Blink_R": 0.55}),
}


def render(folder, views=VIEWS, output=None):
    m = json.loads((folder / "head.json").read_text(encoding="utf8"))
    if (
        m["source_sha256"]
        != "99240161060510cbefaa03e19b63ab28c3bd23356316c0edfb493b39a65a6cc1"
    ):
        raise ValueError("Eye UV mismatch")
    bpy.ops.wm.open_mainfile(filepath=str(folder / "head.blend"), load_ui=False)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 5
    scene.cycles.use_denoising = True
    scene.render.resolution_x = 704
    scene.render.resolution_y = 592
    scene.render.resolution_percentage = 100
    scene.render.use_persistent_data = True
    scene.world = bpy.data.worlds.new("Study")
    scene.world.color = (0.085, 0.11, 0.15)
    sheet = material("Artist colour layers", (0.5, 0.5, 0.5))
    tree = sheet.node_tree
    image = tree.nodes.new("ShaderNodeTexImage")
    image.image = bpy.data.images.load(
        str(Path(__file__).resolve().parents[1] / "runs/direct/komachi/material_21.png")
    )
    emitter = tree.nodes.new("ShaderNodeEmission")
    tree.links.new(image.outputs["Color"], emitter.inputs["Color"])
    tree.links.new(emitter.outputs[0], tree.nodes.get("Material Output").inputs[0])
    palette = {
        "Skin": (0.65, 0.47, 0.39),
        "Teeth": (0.77, 0.71, 0.65),
        "Tongue": (0.48, 0.12, 0.12),
    }
    for (name, _, _), mid in zip(m["parts"], m["materials"], strict=True):
        ob = bpy.data.objects[name]
        ob.data.materials.append(
            sheet if mid == 21 else material(name, palette[name.split(".")[0]])
        )
    skin = bpy.data.objects["Skin"]
    skin.data.materials.append(material("Lining", (0.082, 0.015, 0.02)))
    skin.data.materials.append(material("Lips", (0.55, 0.20, 0.17)))
    for p, role in zip(skin.data.polygons, m["skin_region"], strict=True):
        if role >= 5:
            p.material_index = 1 if role == 7 else 2
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Inspection"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.type = "ORTHO"
    iris = bpy.data.objects["Iris.L"]
    pivot = sum((Vector(v) for v in iris.bound_box), Vector()) / 8
    target = Vector((0, pivot[1], pivot[2]))
    for xyz, power, size in [
        ((-2, -4, 3), 380, 3),
        ((3, -3, 1), 260, 3),
        ((1, 3, 4), 510, 3),
    ]:
        lamp = bpy.data.objects.new("Softbox", bpy.data.lights.new("Studio", "AREA"))
        lamp.location = xyz
        lamp.data.energy = power
        lamp.data.size = size
        lamp.rotation_euler = (-lamp.location).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(lamp)
    for name, (angle, values) in views.items():
        for key in m["poses"][1:]:
            scene[key] = values.get(key, 0.0)
        scene.update_tag()
        bpy.context.view_layer.update()
        close = name in ("closed", "half", "gaze", "oblique")
        center = target if close else Vector((0, 0, 0))
        cam.data.ortho_scale = max(0.9, 3.9 * pivot[0]) if close else 2.55
        if name.startswith("mouth_"):
            lip = skin.data.vertices[1176].co
            center = Vector((0, lip.y, lip.z - 0.048))
            cam.data.ortho_scale = max(0.47, 4.6 * skin.data.vertices[1518].co.x)
        if name.startswith("brow_"):
            center=Vector((0,pivot.y,pivot.z+.15))
            cam.data.ortho_scale=max(1.18,3.95*pivot.x)
        if name.startswith("corner_"):
            far = bpy.data.objects["Iris.R"]
            center = sum((Vector(v) for v in far.bound_box), Vector()) / 8
            cam.data.ortho_scale = 0.59
        a = math.radians(angle)
        cam.location = center + Vector((5 * math.sin(a), -5 * math.cos(a), 0.02))
        cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str((output or folder) / (name + ".png"))
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    for key in sys.argv[sys.argv.index("--") + 1 :]:
        render(Path(key).resolve())
