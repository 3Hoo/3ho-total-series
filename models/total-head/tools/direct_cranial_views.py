"""Studio inspection of the actual control surface, including the original polygon edges."""

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np

BASE = Path(__file__).resolve().parents[1] / "runs/direct"


def material(name, color):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    mat.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value = (
        *color,
        1.0,
    )
    return mat


def wireframe(skin):
    # A review-only per-corner coordinate. Suppress the diagonal on every quad.
    geo = skin.data
    uv = geo.uv_layers.new(name="inspection")
    coords = []
    for face in geo.polygons:
        if len(face.vertices) == 4:
            coords.extend([(0, 0), (1, 0), (1, 1), (0, 1)])
        else:
            coords.extend([(2, 0), (3, 0), (2, 1)])
    uv.data.foreach_set("uv", np.array(coords, dtype=np.float32).ravel())
    mat = material("Control edges", (0.4, 0.45, 0.48))
    tree = mat.node_tree

    def node(t):
        return tree.nodes.new("ShaderNode" + t)

    def op(action, a, b):
        n = node("Math")
        n.operation = action
        for i, k in enumerate((a, b)):
            if isinstance(k, (int, float)):
                n.inputs[i].default_value = k
            else:
                tree.links.new(k, n.inputs[i])
        return n.outputs[0]

    m = node("UVMap")
    m.uv_map = "inspection"
    sep = node("SeparateXYZ")
    tree.links.new(m.outputs[0], sep.inputs[0])
    x, y = sep.outputs[:2]
    tri = op("GREATER_THAN", x, 1.5)
    x = op("SUBTRACT", x, op("MULTIPLY", 2, tri))
    left = op("MINIMUM", x, y)
    right = op("SUBTRACT", 1, op("MAXIMUM", x, y))
    diag = op("SUBTRACT", 1, op("MULTIPLY", tri, op("ADD", x, y)))
    dist = op("MINIMUM", op("MINIMUM", right, left), diag)
    color = node("MixRGB")
    color.inputs[1].default_value = (0.015, 0.022, 0.03, 1.0)
    color.inputs[2].default_value = (0.53, 0.70, 0.70, 1.0)
    tree.links.new(op("GREATER_THAN", dist, 0.023), color.inputs[0])
    tree.links.new(
        color.outputs[0], tree.nodes.get("Principled BSDF").inputs["Base Color"]
    )
    shader = tree.nodes.get("Principled BSDF")
    tree.links.new(color.outputs[0], shader.inputs["Emission Color"])
    shader.inputs["Emission Strength"].default_value = 0.32
    geo.materials.clear()
    geo.materials.append(mat)


def render(folder):
    bpy.ops.wm.open_mainfile(filepath=str(folder / "head.blend"), load_ui=False)
    m = json.loads((folder / "head.json").read_text(encoding="utf8"))
    if not m.get("cranial"):
        raise ValueError("Missing posterior surface")
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 7
    scene.cycles.use_denoising = True
    scene.render.resolution_x = scene.render.resolution_y = 592
    scene.render.resolution_percentage = 100
    scene.render.use_persistent_data = True
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.color = (0.042, 0.060, 0.079)
    palette = {
        "Skin": (0.60, 0.47, 0.39),
        "Lash": (0.03, 0.022, 0.034),
        "Brow": (0.064, 0.034, 0.042),
        "Iris": (0.04, 0.19, 0.27),
        "Highlight": (0.90, 0.92, 0.96),
        "Eye": (0.92, 0.92, 0.95),
        "Teeth": (0.78, 0.72, 0.64),
        "Tongue": (0.47, 0.075, 0.091),
    }
    for name, _, _ in m["parts"]:
        ob = bpy.data.objects[name]
        ob.data.materials.append(material(name, palette[name.split(".")[0]]))
    skin = bpy.data.objects["Skin"]
    skin.data.materials.append(material("Mouth", (0.11, 0.01, 0.018)))
    skin.data.materials.append(material("Lips", (0.53, 0.20, 0.18)))
    for p, role in zip(skin.data.polygons, m["skin_region"], strict=True):
        if role >= 5:
            p.material_index = 1 if role == 7 else 2
    cam = bpy.data.objects.new("Review", bpy.data.cameras.new("Review"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = 2.33
    for xyz, power, size in [
        ((-3, -4, 4), 560, 3),
        ((3, -3, 1), 260, 3),
        ((1, 3, 4), 560, 3),
        ((-3, 2, 0), 155, 2),
    ]:
        lamp = bpy.data.objects.new("Studio", bpy.data.lights.new("Softbox", "AREA"))
        lamp.location = xyz
        lamp.data.energy = power
        lamp.data.size = size
        lamp.rotation_euler = (-lamp.location).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(lamp)
    for name, ang, elev in (
        ("front", 0, 0.05),
        ("profile", 90, 0.04),
        ("rear", 147, 0.13),
        ("motion", 30, 0.02),
        ("edges", 130, 0.45),
    ):
        for k in m["poses"][1:]:
            scene[k] = (
                {
                    "JawOpen": 0.6,
                    "Smile_L": 0.8,
                    "Smile_R": 0.8,
                    "Blink_R": 1.0,
                    "BrowUp_L": 0.45,
                }.get(k, 0.0)
                if name == "motion"
                else 0.0
            )
        scene.update_tag()
        bpy.context.view_layer.update()
        if name == "edges":
            wireframe(skin)
            scene.cycles.samples = 48
            scene.cycles.use_denoising = False
        camera_angle = math.radians(ang)
        cam.location = (
            5 * math.sin(camera_angle),
            -5 * math.cos(camera_angle),
            elev * 5,
        )
        cam.rotation_euler = (-cam.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str(folder / (name + ".png"))
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    for name in sys.argv[sys.argv.index("--") + 1 :]:
        render(Path(name).resolve())
