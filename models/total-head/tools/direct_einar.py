"""Blender background capture from Blender Studio's CC BY Einar rig (Charge)."""

import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs/direct/einar"
OUT.mkdir(parents=True, exist_ok=True)
SHA = "1c6663da0a2e9d6822978467c244e9186edc76083bae2414e02f9e695e711f7b"
if hashlib.sha256(Path(bpy.data.filepath).read_bytes()).hexdigest() != SHA:
    raise ValueError("Expected original Einar release v1")
scene = bpy.context.scene
objects = bpy.data.objects
surfaces = {
    "Skin": "GEO-einar_head",
    "Tongue": "GEO-einar_tongue",
    "Teeth.Upper": "GEO-einar_teeth_upper",
    "Teeth.Lower": "GEO-einar_teeth_lower",
}
for side in "LR":
    for label, suffix in (
        ("Eye", ""),
        ("Cornea", ".cornea"),
        ("Meniscus", ".meniscus"),
        ("Plica", ".plica_semilunaris"),
    ):
        surfaces[label + "." + side] = "GEO-eye" + suffix + "." + side
hair = {"Brow": "GEO-einar_eyebrows", "Lash": "GEO-einar_eyelashes"}
for o in scene.objects:
    if o.type in ("MESH", "CURVES", "LIGHT", "CURVE", "VOLUME"):
        if o.animation_data:
            for driver in o.animation_data.drivers:
                if driver.data_path == "hide_render":
                    driver.mute = True
        o.hide_render = o.name not in (*surfaces.values(), *hair.values())
rig = objects["RIG-einar"]
skin = objects[surfaces["Skin"]]
# Independent lid groups on shared native skin. Keep the seam welded.
labels = [f"Lid.{level}.{side}" for side in "LR" for level in ("Upper", "Lower")]
lid = np.zeros((len(skin.data.vertices), 4), np.float32)
for v in skin.data.vertices:
    for g in v.groups:
        name = skin.vertex_groups[g.group].name
        if name.startswith("DEF-Eyelid"):
            lid[
                v.index,
                labels.index(
                    "Lid." + ("Upper" if "Upper" in name else "Lower") + "." + name[-1]
                ),
            ] += g.weight


def pose(side):
    for s in "LR":
        rig.pose.bones["Blink." + s].location.y = -0.006 if s == side else 0
    bpy.context.view_layer.update()


def world(o, data, attr):
    a = np.empty(len(data) * 3, np.float32)
    data.foreach_get(attr, a)
    m = np.asarray(o.matrix_world, dtype=np.float32)
    return a.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


def snapshot():
    dg = bpy.context.evaluated_depsgraph_get()
    vs, fs, parts = [], [], []
    for label, name in surfaces.items():
        o = objects[name].evaluated_get(dg)
        xyz = world(o, o.data.vertices, "co")
        faces = np.asarray(
            [
                tuple(p.vertices) + (-1,) * (4 - len(p.vertices))
                for p in o.data.polygons
            ],
            np.int64,
        )
        if not len(xyz) or len(np.unique(faces[faces >= 0])) != len(xyz):
            raise ValueError(name)
        vs.append(xyz)
        fs.append(faces)
        parts.append((label, len(xyz), len(faces)))
    curves = {}
    radii = []
    for label, name in hair.items():
        o = objects[name].evaluated_get(dg)
        xyz = world(o, o.data.points, "position")
        radius = np.array([p.radius for p in o.data.points], np.float32)
        lengths = np.array([len(c.points) for c in o.data.curves])
        offsets = np.cumsum(lengths) - lengths
        for sign, side in ((1, "L"), (-1, "R")):
            ids = sign * xyz[offsets, 0] > 0
            strands = xyz[np.repeat(ids, lengths)]
            radii.append(radius[np.repeat(ids, lengths)])
            key = label + "." + side
            curves[key] = lengths[ids].tolist()
            parts.append((key, len(strands), 0))
            vs.append(strands)
    return np.concatenate(vs), np.concatenate(fs), parts, curves, np.concatenate(radii)


def extract():
    for name in surfaces.values():
        if objects[name].animation_data:
            for driver in objects[name].animation_data.drivers:
                if driver.data_path == "hide_viewport":
                    driver.mute = True
        objects[name].hide_viewport = False
        objects[name].hide_set(False)
        for m in objects[name].modifiers:
            if m.type in ("SUBSURF", "NODES", "DATA_TRANSFER"):
                m.show_viewport = False
    pose(None)
    base, f, parts, curves, radius = snapshot()
    if parts[0][1] != len(lid) or not np.isfinite(base).all():
        raise ValueError("Cage mismatch")
    print("DIRECT", parts, flush=True)
    start = 0
    for name, n, _ in parts:
        x = base[start : start + n]
        print("DIRECT", name, x.min(0), x.max(0), flush=True)
        start += n
    poses = [base]
    for side in "LR":
        pose(side)
        v, other, p, c, r = snapshot()
        if not np.allclose(r, radius):
            raise ValueError("Groom radius changed")
        if p != parts or c != curves or not np.array_equal(f, other):
            raise ValueError("Unstable control topology")
        poses.append(v)
        print(
            "DIRECT",
            side,
            [
                (
                    k,
                    np.round(
                        np.mean((v - base)[: len(lid)][lid[:, i] > 0.5], axis=0), 5
                    ).tolist(),
                )
                for i, k in enumerate(labels)
            ],
            flush=True,
        )
    vs = np.stack(poses)
    center = (base.max(0) + base.min(0)) / 2
    scale = float(np.ptp(vs - center, axis=(0, 1)).max() / 2)
    np.savez_compressed(
        OUT / "native.npz",
        vertices=(vs - center) / scale,
        faces=f,
        lid=lid,
        radius=radius / scale,
    )
    meta = {
        "id": "einar-v1",
        "family": "studio-charge",
        "source_sha256": SHA,
        "license": "CC-BY-4.0",
        "source_url": "https://studio.blender.org/characters/einar/v1/",
        "credit": "Einar Rig (CC-BY) Blender Foundation | studio.blender.org",
        "changes": "Native cage, grouped lid weights, original brow/lash strands and sampled controls. Cropped and normalized.",
        "center": center.tolist(),
        "scale": scale,
        "parts": parts,
        "curves": curves,
        "lid_groups": labels,
        "poses": ["Neutral", "Blink_L", "Blink_R"],
    }
    (OUT / "native.json").write_text(json.dumps(meta), encoding="utf8")


def render():
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 5
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 5
    scene.render.resolution_x = scene.render.resolution_y = 448
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.use_compositing = False
    scene.render.film_transparent = False
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.color = (0.45, 0.45, 0.45)
    cam = bpy.data.objects.new("DirectCamera", bpy.data.cameras.new("DirectCamera"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.lens = 85
    target = Vector((0, -0.054, 1.65))
    light = bpy.data.objects.new("Key", bpy.data.lights.new("Key", "AREA"))
    scene.collection.objects.link(light)
    light.data.energy = 12
    light.data.size = 0.55
    light.location = (0.36, -0.62, 2.12)
    light.rotation_euler = (target - light.location).to_track_quat("-Z", "Y").to_euler()
    for side, angle in [
        (None, 0),
        (None, 33),
        (None, -33),
        ("L", 0),
        ("R", 0),
        (None, 64),
    ]:
        pose(side)
        a = math.radians(angle)
        cam.location = target + Vector((math.sin(a), -math.cos(a), 0.04)) * 0.97
        cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str(OUT / f"{side or 'N'}_{angle}.png")
        bpy.ops.render.render(write_still=True)


if "--render" in sys.argv:
    render()
else:
    extract()
