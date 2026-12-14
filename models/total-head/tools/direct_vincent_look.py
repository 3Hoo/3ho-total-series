"""Bind only authored Vincent v1 materials to a verified network export, in Blender."""

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
ASSET = ROOT / "data/raw/direct_studio/vincent_v1.blend"
SHA = "4b616d0f39c1e9b7547218d481c2b3486562005b35594ab8488735d47b2b79c0"
if hashlib.sha256(ASSET.read_bytes()).hexdigest() != SHA:
    raise ValueError("Vincent source mismatch")
with np.load(ROOT / "runs/direct/vincent/topology.npz", allow_pickle=False) as t:
    materials = t["material"]
    template = t["faces"]
labels = [
    "vincent_skin",
    "vincent_hair",
    "vincent_teeth",
    "vincent_eyeball",
    "vincent_cornea_eyeball",
    "vincent_cornea_iris",
    "vincent_cornea_pupil",
]


def review(folder):
    meta = json.loads((folder / "head.json").read_text(encoding="utf8"))
    if meta.get("source_sha256") != SHA or not meta.get("globe_step"):
        raise ValueError("Expected globe prediction from Vincent")
    with np.load(folder / "head.npz", allow_pickle=False) as pred:
        target = pred["faces_local"]
        plan = meta.get("ring_policy", {})
        assigned = materials
        if plan.get("added", 0):
            base = meta["parts"][0][2] - plan["added"]
            digest = hashlib.sha256(target.astype("<i8").tobytes()).hexdigest()
            if (
                digest != plan["digest"]
                or hashlib.sha256(template.astype("<i8").tobytes()).hexdigest()
                != plan["base_digest"]
            ):
                raise ValueError("Invalid ring correspondence")
            assigned = np.insert(materials, base, materials[plan["parents"]])
        elif not np.array_equal(template, target):
            raise ValueError("Authored shader layout does not match prediction")
    bpy.ops.wm.open_mainfile(filepath=str(folder / "head.blend"), load_ui=False)
    with bpy.data.libraries.load(str(ASSET), link=False) as (src, dst):
        if not set(labels).issubset(src.materials):
            raise ValueError("Unrecognized source")
        dst.materials = labels.copy()
    scene = bpy.context.scene
    fixed = "orbit_adjustment" in meta
    aligned = "--align-iris" in sys.argv
    corrected = "--isotropic" in sys.argv or aligned
    if aligned:
        with np.load(folder / "head.npz", allow_pickle=False) as pred:
            neutral = pred["control_vertices"][0]
            weights = pred["lid"]
        if meta["lid_groups"][:4] != [
            "Lid.Upper.L",
            "Lid.Lower.L",
            "Lid.Upper.R",
            "Lid.Lower.R",
        ]:
            raise ValueError("Unknown eyelids")
        points = np.asarray(
            json.loads((ROOT / "runs/direct/ring_policy/local.json").read_text())[
                "iris_indices"
            ]
        )
        iris = neutral[points + plan.get("added", 0)].mean(1)
    bound = dict(zip(labels, dst.materials, strict=True))
    scene["changes"] = (
        meta["changes"]
        + " Original Vincent CC BY 4.0 materials assigned for review. Display subdivision added."
    )
    i = 0
    for name, n, m in meta["parts"]:
        obj = bpy.data.objects[name]
        if name.startswith("Cornea"):
            shaders = labels[4:]
        elif name.startswith("Eye"):
            shaders = labels[3:4]
            if fixed and corrected:
                geo = obj.data
                center = geo.texspace_location[:]
                rx, ry, rz = geo.texspace_size[:]
                geo.use_auto_texspace = False
                if aligned:
                    side = 0 if name == "Eye.L" else 1
                    rim = weights[:, 2 * side : 2 * side + 2].max(1) > 0.35
                    pivot = neutral[: len(rim)][rim].mean(0)
                    center = (
                        float((iris[side, 0] + pivot[0]) * 0.5),
                        center[1],
                        float((iris[side, 2] + pivot[2]) * 0.5),
                    )
                    scene["changes"] += (
                        " Rest iris shader positioned from the predicted cornea and lid weights."
                    )
                geo.texspace_location = center
                geo.texspace_size = ((rx * rz) ** 0.5, ry, (rx * rz) ** 0.5)
                scene["changes"] += (
                    " Equal lateral and vertical eye shader scales on " + name + "."
                )
        else:
            shaders = labels[:3]
        for key in shaders:
            obj.data.materials.append(bound[key])
        idx = assigned[i : i + m]
        if idx.max() >= len(shaders):
            raise ValueError(name)
        obj.data.polygons.foreach_set(
            "material_index", np.ascontiguousarray(idx, dtype=np.int32)
        )
        i += m
        mod = obj.modifiers.new("Display only", "SUBSURF")
        mod.levels = 1
        mod.render_levels = 2
    camera = bpy.data.objects.new("Review camera", bpy.data.cameras.new("Portrait"))
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 2.25
    camera.location = (0, -6, 0.32)
    camera.rotation_euler = (
        (Vector((0, 0, 0)) - camera.location).to_track_quat("-Z", "Y").to_euler()
    )
    for j, (pos, power, size) in enumerate(
        [((-3, -4, 4), 570, 3), ((2, -3, 1), 160, 3), ((1, 2, 3), 550, 3)]
    ):
        lamp = bpy.data.objects.new(
            f"Review {j}", bpy.data.lights.new(f"Review {j}", "AREA")
        )
        scene.collection.objects.link(lamp)
        lamp.location = pos
        lamp.rotation_euler = (-lamp.location).to_track_quat("-Z", "Y").to_euler()
        lamp.data.energy = power
        lamp.data.size = size
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 12
    scene.cycles.max_bounces = 6
    scene.cycles.use_denoising = True
    scene.render.resolution_x = scene.render.resolution_y = 640
    scene.render.resolution_percentage = 100
    scene.world = bpy.data.worlds.new("Review World")
    scene.world.color = (0.14, 0.16, 0.18)
    scene.render.filepath = str(
        folder
        / (
            "aligned.png"
            if aligned
            else "isotropic.png"
            if corrected
            else "authored.png"
        )
    )
    bpy.ops.wm.save_as_mainfile(
        filepath=str(
            folder
            / (
                "aligned.blend"
                if aligned
                else "isotropic.blend"
                if corrected
                else "review.blend"
            )
        )
    )
    bpy.ops.render.render(write_still=True)


for name in sys.argv[sys.argv.index("--") + 1 :]:
    if name not in ("--isotropic", "--align-iris"):
        review(Path(name).resolve())
