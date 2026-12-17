"""CPU Cycles observation of the reviewed CC BY game assemblies in bind coordinates."""

import hashlib
import json
import math
from pathlib import Path

import bpy
import numpy as np

base = Path(__file__).resolve().parents[1] / "runs/direct/diverse"
for name in ("sam", "inspector"):
    out = base / name
    meta = json.loads((out / "native.json").read_text(encoding="utf8"))
    with np.load(out / "native.npz", allow_pickle=False) as z:
        xyz, faces, uv = z["v"], z["f"], z["uv"]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 5
    scene.cycles.use_denoising = False
    scene.render.resolution_x = scene.render.resolution_y = 448
    scene.render.resolution_percentage = 100
    scene.render.use_persistent_data = True
    scene.view_settings.view_transform = "Standard"
    scene.world = bpy.data.worlds.new("Background")
    scene.world.color = (0.075, 0.094, 0.12)
    mats = {}
    i = j = 0
    for m, k, n, count in meta["parts"]:
        if m not in mats:
            mat = bpy.data.materials.new(str(m))
            mat.use_nodes = True
            tree = mat.node_tree
            node = tree.nodes.new("ShaderNodeTexImage")
            node.image = bpy.data.images.load(str(out / f"{m}.png"))
            shader = tree.nodes.new("ShaderNodeEmission")
            tree.links.new(node.outputs["Color"], shader.inputs["Color"])
            tree.links.new(
                shader.outputs[0], tree.nodes.get("Material Output").inputs[0]
            )
            mats[m] = mat
        geo = bpy.data.meshes.new(f"{m}_{k}")
        geo.from_pydata(xyz[i : i + n].tolist(), [], faces[j : j + count].tolist())
        if geo.validate():
            raise ValueError("Geometry invalid")
        geo.update()
        tex = uv[j : j + count].copy()
        tex[:, :, 1] = 1 - tex[:, :, 1]
        geo.uv_layers.new().data.foreach_set("uv", tex.ravel())
        geo.materials.append(mats[m])
        scene.collection.objects.link(bpy.data.objects.new(geo.name, geo))
        i += n
        j += count
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = 2.56
    for idx, angle in enumerate(meta["angles"] + [80, 145]):
        rad = math.radians(angle)
        cam.location = (4 * math.sin(rad), -4 * math.cos(rad), 0)
        cam.rotation_euler = (-cam.location).to_track_quat("-Z", "Y").to_euler()
        stem = f"frame_{idx:04d}" if idx < len(meta["angles"]) else f"inspect_{angle}"
        img = out / (stem + ".png")
        scene.render.filepath = str(img)
        bpy.ops.render.render(write_still=True)
        np.savez(
            out / (stem + ".npz"),
            yaw=angle,
            zoom=cam.data.ortho_scale,
            source=meta["source_sha256"],
            sha=hashlib.sha256(img.read_bytes()).hexdigest(),
        )
