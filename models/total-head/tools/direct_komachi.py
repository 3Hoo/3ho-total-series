"""Render only the pinned CC BY head component assembly using the original color maps."""

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np

root = Path(__file__).resolve().parents[1] / "runs/direct/komachi"
if "--prediction" in sys.argv:
    out = Path(sys.argv[sys.argv.index("--prediction") + 1]).resolve()
    meta = json.loads((out / "head.json").read_text(encoding="utf8"))
    if meta["id"] != "komachi":
        raise ValueError("These reference textures belong to Komachi")
    with np.load(out / "head.npz", allow_pickle=False) as pack:
        xyz, faces, uv = pack["vertices"], pack["faces_local"], pack["uv"]
    angles = [0, 34, 64]
    prefix = "predicted_uv_source_color"
else:
    out = root
    meta = json.loads((root / "intake.json").read_text(encoding="utf8"))
    with np.load(root / "intake.npz", allow_pickle=False) as pack:
        xyz, faces, uv = pack["vertices"][0], pack["faces"], pack["uv"]
    angles = [*meta["angles"], 135]
    prefix = "view"
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene["credit"] = meta["credit"]
scene["source"] = meta["source_url"]
scene["changes"] = meta["changes"]
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 6
scene.render.resolution_x = scene.render.resolution_y = 448
scene.render.resolution_percentage = 100
scene.render.use_persistent_data = True
scene.view_settings.view_transform = "Standard"
scene.world = bpy.data.worlds.new("Background")
scene.world.color = (0.075, 0.094, 0.12)
mats = {}
for mid in set(meta["materials"]):
    mat = bpy.data.materials.new(str(mid))
    mat.use_nodes = True
    tree = mat.node_tree
    node = tree.nodes.new("ShaderNodeTexImage")
    node.image = bpy.data.images.load(str(root / f"material_{mid}.png"))
    shader = tree.nodes.new("ShaderNodeEmission")
    tree.links.new(node.outputs["Color"], shader.inputs["Color"])
    tree.links.new(shader.outputs[0], tree.nodes.get("Material Output").inputs[0])
    mats[mid] = mat
i = j = 0
for (name, n, m), mid in zip(meta["parts"], meta["materials"], strict=True):
    geo = bpy.data.meshes.new(name)
    t = faces[j : j + m]
    geo.from_pydata(xyz[i : i + n].tolist(), [], [p[p >= 0].tolist() for p in t])
    if geo.validate():
        raise ValueError("Geometry invalid")
    geo.update()
    channel = geo.uv_layers.new()
    channel.data.foreach_set("uv", np.ascontiguousarray(uv[j : j + m][t >= 0]).ravel())
    obj = bpy.data.objects.new(name, geo)
    geo.materials.append(mats[mid])
    scene.collection.objects.link(obj)
    i += n
    j += m
cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
scene.collection.objects.link(cam)
scene.camera = cam
cam.data.type = "ORTHO"
cam.data.ortho_scale = 2.48
for angle in angles:
    a = math.radians(angle)
    cam.location = (4 * math.sin(a), -4 * math.cos(a), 0.04)
    cam.rotation_euler = (-cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = str(out / f"{prefix}_{angle}.png")
    bpy.ops.render.render(write_still=True)
