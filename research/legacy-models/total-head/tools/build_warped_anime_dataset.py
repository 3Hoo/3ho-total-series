"""Build 3D geometrically warped anime head dataset from Gold Master anime_akane (CC0-1.0)
with randomized 2D shading styles (cel_toon, pale_clay, lineart_ink, soft_pbr) and DINOv2 tokens.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.contracts import CANONICAL_YAWS_DEG, NUM_LANDMARK_PTS, fit_canonical_box  # noqa: E402
from total_head.geometry import encode_dinov2_images, load_dinov2  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
ARCH_PATH = ROOT / "data/archetypes/anime_akane.npz"
OUT_DIR = ROOT / "data/warped_anime"


def _smoothstep(x: np.ndarray) -> np.ndarray:
    t = np.clip(x, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def warp_akane_sample(
    base_verts: np.ndarray,
    base_lm: np.ndarray,
    vert_parts: np.ndarray,
    rng: np.random.Generator,
) -> Tuple[np.ndarray, np.ndarray, Dict]:
    """Apply smooth, anatomically coherent 3D proportion & eye-socket warps to Akane + landmarks."""
    eye_l_m = vert_parts == 1
    eye_r_m = vert_parts == 2
    eye_l_c = base_verts[eye_l_m].mean(axis=0)
    eye_r_c = base_verts[eye_r_m].mean(axis=0)

    # Sample warp parameters
    sx = float(rng.uniform(0.86, 1.14))
    sy = float(rng.uniform(0.90, 1.10))
    sz = float(rng.uniform(0.90, 1.12))

    jaw_taper = float(rng.uniform(-0.22, 0.18))
    chin_dz = float(rng.uniform(-0.08, 0.08))
    chin_dy = float(rng.uniform(-0.06, 0.06))
    cheek_dx = float(rng.uniform(-0.14, 0.14))

    eye_s = float(rng.uniform(0.82, 1.24))
    eye_sz = float(rng.uniform(0.84, 1.22))
    eye_slant_deg = float(rng.uniform(-12.0, 14.0))
    eye_dx = float(rng.uniform(-0.055, 0.055))
    eye_dz = float(rng.uniform(-0.07, 0.07))
    asym_l = float(rng.uniform(0.985, 1.015))
    asym_r = float(rng.uniform(0.985, 1.015))

    nose_dy = float(rng.uniform(-0.08, 0.09))
    nose_dz = float(rng.uniform(-0.04, 0.04))
    mouth_sx = float(rng.uniform(0.84, 1.18))
    mouth_dz = float(rng.uniform(-0.05, 0.05))

    def _apply_pts(pts: np.ndarray, is_eye_l: np.ndarray, is_eye_r: np.ndarray) -> np.ndarray:
        p = pts.copy().astype(np.float32)

        # 1. Coherent Left / Right eye socket + rigid eye card warp (applied before global head stretch)
        for sign, c, exact_m, asym in (
            (+1.0, eye_l_c, is_eye_l, asym_l),
            (-1.0, eye_r_c, is_eye_r, asym_r),
        ):
            rel = p - c[None, :]
            r = np.linalg.norm(rel, axis=1)
            # Inside socket radius 0.13 -> weight 1.0; smooth Gaussian falloff sigma=0.20 outside
            w_sock = np.where(r <= 0.13, 1.0, np.exp(-((r - 0.13) ** 2) / (2.0 * 0.18 * 0.18)))
            # Keep nose bridge center (|X| < 0.09) and mouth (Z < -0.48) minimally disturbed
            w_sock *= _smoothstep((sign * p[:, 0] - 0.05) / 0.12)
            w_sock *= _smoothstep((p[:, 2] + 0.55) / 0.18)
            w_sock = np.where(exact_m, 1.0, w_sock)[:, None]

            th = math.radians(eye_slant_deg * sign)
            ct, st = math.cos(th), math.sin(th)
            # Rotate in XZ plane around eye center + scale
            rx = rel[:, 0] * (eye_s * asym)
            rz = rel[:, 2] * (eye_s * eye_sz * asym)
            rot_x = rx * ct - rz * st
            rot_z = rx * st + rz * ct
            target_rel = np.stack([rot_x, rel[:, 1] * eye_s, rot_z], axis=1)
            shift = np.array([sign * eye_dx, 0.0, eye_dz], dtype=np.float32)[None, :]
            delta_eye = (c[None, :] + target_rel + shift) - p
            p = p + w_sock * delta_eye

        # 2. Jaw & chin taper (Akane jaw/chin sits at Z < -0.45)
        w_jaw = _smoothstep((-0.38 - p[:, 2]) / 0.35) * _smoothstep((-0.12 - p[:, 1]) / 0.35)
        p[:, 0] = p[:, 0] * (1.0 + jaw_taper * w_jaw)
        w_chin = np.exp(-((p[:, 0] / 0.25) ** 2 + ((p[:, 2] + 0.68) / 0.16) ** 2)) * _smoothstep((-0.25 - p[:, 1]) / 0.25)
        p[:, 2] += chin_dz * w_chin
        p[:, 1] += chin_dy * w_chin

        # 3. Cheek width (-0.58 < Z < -0.18, |X| > 0.20)
        w_cheek = (
            np.exp(-(((p[:, 2] + 0.36) / 0.18) ** 2))
            * _smoothstep((np.abs(p[:, 0]) - 0.18) / 0.25)
            * _smoothstep((-0.05 - p[:, 1]) / 0.35)
        )
        p[:, 0] = p[:, 0] * (1.0 + cheek_dx * w_cheek)

        # 4. Nose tip/bridge
        w_nose = np.exp(-(((p[:, 0]) / 0.12) ** 2 + ((p[:, 1] + 0.58) / 0.16) ** 2 + ((p[:, 2] + 0.38) / 0.14) ** 2))
        p[:, 1] += nose_dy * w_nose
        p[:, 2] += nose_dz * w_nose

        # 5. Mouth width & vertical placement
        w_mouth = np.exp(-(((p[:, 0]) / 0.24) ** 2 + ((p[:, 1] + 0.45) / 0.24) ** 2 + ((p[:, 2] + 0.61) / 0.14) ** 2))
        p[:, 0] = p[:, 0] * (1.0 + (mouth_sx - 1.0) * w_mouth)
        p[:, 2] += mouth_dz * w_mouth

        # 6. Global cranium/face proportion stretch
        p[:, 0] *= sx
        p[:, 1] *= sy
        p[:, 2] *= sz
        return p

    v_no_eye = np.zeros(len(base_verts), dtype=bool)
    lm_no_eye = np.zeros(len(base_lm), dtype=bool)
    warped_v = _apply_pts(base_verts, eye_l_m, eye_r_m)
    # Landmarks lie on skin eyelid/brow/mouth curves, so use smooth socket weights (no exact eye_m jump)
    warped_lm = _apply_pts(base_lm, lm_no_eye, lm_no_eye)

    # Re-normalize into canonical [-1, 1]^3 box using margin=1.05
    box = fit_canonical_box(warped_v, margin=1.05)
    warped_v = box.to_canonical(warped_v)
    warped_lm = box.to_canonical(warped_lm)
    _ = v_no_eye  # keep lint clean

    params = {
        "sx": sx, "sy": sy, "sz": sz,
        "jaw_taper": jaw_taper, "chin_dz": chin_dz, "chin_dy": chin_dy, "cheek_dx": cheek_dx,
        "eye_s": eye_s, "eye_sz": eye_sz, "eye_slant_deg": eye_slant_deg, "eye_dx": eye_dx, "eye_dz": eye_dz,
        "nose_dy": nose_dy, "nose_dz": nose_dz, "mouth_sx": mouth_sx, "mouth_dz": mouth_dz,
    }
    return warped_v.astype(np.float32), warped_lm.astype(np.float32), params


def blender_render_warped_batch(jobs_json: Path) -> None:
    script = f"""
import bpy, json, math
import numpy as np
from mathutils import Vector

jobs = json.loads(open({str(jobs_json)!r}, "r", encoding="utf-8").read())
arch = np.load(jobs["arch_path"])
base_v = arch["vertices"].astype(np.float32)
faces = arch["faces"]
face_parts = arch["face_parts"]

# Precompute iris vs sclera inside eye_left (1) and eye_right (2)
poly_list = [[int(x) for x in f if x >= 0] for f in faces]
eye_lc = base_v[arch["vert_parts"] == 1].mean(axis=0)
eye_rc = base_v[arch["vert_parts"] == 2].mean(axis=0)

face_mat_ids = []
for fi, (f, fp) in enumerate(zip(poly_list, face_parts)):
    fp = int(fp)
    if fp in (1, 2):
        fc = base_v[f].mean(axis=0)
        ec = eye_lc if fp == 1 else eye_rc
        r_xz = float(np.linalg.norm(fc[[0, 2]] - ec[[0, 2]]))
        if r_xz < 0.036 and fc[1] < ec[1] - 0.001:
            face_mat_ids.append(6)  # pupil
        elif r_xz < 0.095 and fc[1] < ec[1] - 0.0005:
            face_mat_ids.append(5)  # iris
        else:
            face_mat_ids.append(1)  # sclera
    elif fp == 3:
        face_mat_ids.append(2)  # brow_lash
    elif fp == 4:
        face_mat_ids.append(3)  # oral
    else:
        face_mat_ids.append(0)  # skin

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 16
sc.render.resolution_x = jobs["res"]
sc.render.resolution_y = jobs["res"]
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
bg_node = w.node_tree.nodes["Background"]

def add_light(name, loc, energy, size=2.0):
    ld = bpy.data.lights.new(name, "AREA"); ld.energy = energy; ld.size = size
    lo = bpy.data.objects.new(name, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0, 0, 0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
    return lo

key_l = add_light("Key", (-1.8, -2.6, 1.7), 160.0, 2.0)
fill_l = add_light("Fill", (2.0, -2.2, 0.5), 85.0, 2.5)
rim_l = add_light("Rim", (0.1, 2.3, 1.5), 95.0, 2.0)

cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 55.0
cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o

me = bpy.data.meshes.new("WarpedAkane")
me.from_pydata(base_v.tolist(), [], poly_list)
me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))

# Material slots: 0=Skin, 1=Sclera, 2=Lash, 3=Oral, 4=InkOutline, 5=Iris, 6=Pupil
def make_toon_mat(name, base_col, shadow_scale=0.72, threshold=0.38):
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (*base_col, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.85
    s2r = nt.nodes.new("ShaderNodeShaderToRGB")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (base_col[0]*shadow_scale, base_col[1]*shadow_scale, base_col[2]*shadow_scale, 1.0)
    ramp.color_ramp.elements[1].position = threshold
    ramp.color_ramp.elements[1].color = (*base_col, 1.0)
    nt.links.new(bsdf.outputs["BSDF"], s2r.inputs["Shader"])
    nt.links.new(s2r.outputs["Color"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], out.inputs["Surface"])
    return m, bsdf, ramp

def make_pbr_mat(name, base_col, rough=0.45):
    m = bpy.data.materials.new(name); m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*base_col, 1.0)
    bsdf.inputs["Roughness"].default_value = rough
    return m, bsdf

# Two sets of 7 materials? Simpler: update Principled/Ramp nodes in place on one 7-slot mesh + Solidify for ink!
# Slot 0=Skin, 1=Sclera, 2=Lash, 3=Oral, 4=Ink, 5=Iris, 6=Pupil
slot_defs = [
    ("Skin", (0.94, 0.80, 0.72), 0.76, 0.34),
    ("Sclera", (0.97, 0.97, 0.98), 0.88, 0.25),
    ("Lash", (0.07, 0.05, 0.06), 0.70, 0.30),
    ("Oral", (0.68, 0.26, 0.28), 0.75, 0.34),
]
nodes_by_slot = {{}}
for nm, col, sh, th in slot_defs:
    m = bpy.data.materials.new(nm); m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (*col, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.55
    s2r = nt.nodes.new("ShaderNodeShaderToRGB")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[1].position = th
    mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = "RGBA"
    nt.links.new(bsdf.outputs["BSDF"], s2r.inputs["Shader"])
    nt.links.new(s2r.outputs["Color"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], mix.inputs["A"])
    nt.links.new(s2r.outputs["Color"], mix.inputs["B"])
    nt.links.new(mix.outputs["Result"], out.inputs["Surface"])
    me.materials.append(m)
    nodes_by_slot[nm] = (bsdf, ramp, mix, sh)

# Slot 4: Ink outline
ink_m = bpy.data.materials.new("Ink"); ink_m.use_nodes = True
ink_m.use_backface_culling = True
ink_nt = ink_m.node_tree; ink_nt.nodes.clear()
ink_out = ink_nt.nodes.new("ShaderNodeOutputMaterial")
ink_em = ink_nt.nodes.new("ShaderNodeEmission")
ink_em.inputs["Color"].default_value = (0.05, 0.03, 0.04, 1.0)
ink_nt.links.new(ink_em.outputs["Emission"], ink_out.inputs["Surface"])
me.materials.append(ink_m)

# Slot 5: Iris, Slot 6: Pupil
for nm, col, sh, th in [("Iris", (0.20, 0.45, 0.85), 0.78, 0.28), ("Pupil", (0.04, 0.03, 0.05), 0.75, 0.25)]:
    m = bpy.data.materials.new(nm); m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (*col, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.20
    s2r = nt.nodes.new("ShaderNodeShaderToRGB")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[1].position = th
    mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = "RGBA"
    nt.links.new(bsdf.outputs["BSDF"], s2r.inputs["Shader"])
    nt.links.new(s2r.outputs["Color"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], mix.inputs["A"])
    nt.links.new(s2r.outputs["Color"], mix.inputs["B"])
    nt.links.new(mix.outputs["Result"], out.inputs["Surface"])
    me.materials.append(m)
    nodes_by_slot[nm] = (bsdf, ramp, mix, sh)

for pi, p in enumerate(me.polygons):
    p.material_index = face_mat_ids[pi]

obj = bpy.data.objects.new("WarpedAkane", me)
sc.collection.objects.link(obj)
solid = obj.modifiers.new("InkOutline", "SOLIDIFY")
solid.thickness = 0.0085
solid.offset = -1.0
solid.use_flip_normals = True
solid.use_rim = False
solid.material_offset = 4
solid.show_render = False

def set_mat_colors(slot_colors, toon_fac):
    for nm, col in slot_colors.items():
        bsdf, ramp, mix, sh = nodes_by_slot[nm]
        bsdf.inputs["Base Color"].default_value = (*col, 1.0)
        ramp.color_ramp.elements[0].color = (col[0]*sh, col[1]*sh, col[2]*sh, 1.0)
        ramp.color_ramp.elements[1].color = (*col, 1.0)
        mix.inputs["Factor"].default_value = toon_fac

yaws = jobs["yaws"]
for item in jobs["items"]:
    d = np.load(item["npz_path"])
    v = d["vertices"].astype(np.float32)
    me.vertices.foreach_set("co", v.reshape(-1).tolist())
    me.update()

    style = item["style"]
    bg_node.inputs["Color"].default_value = (*item["bg_color"], 1.0)
    bg_node.inputs["Strength"].default_value = 1.0 if style in ("cel_toon", "lineart_ink") else 0.9
    key_l.location = item["key_loc"]
    key_l.rotation_euler = (Vector((0, 0, 0)) - key_l.location).normalized().to_track_quat("-Z", "Y").to_euler()
    key_l.data.energy = item["key_energy"]

    if style == "pale_clay":
        solid.show_render = False
        clay = item["clay_color"]
        set_mat_colors({{
            "Skin": clay,
            "Sclera": (clay[0]*1.04, clay[1]*1.04, clay[2]*1.04),
            "Lash": (clay[0]*0.38, clay[1]*0.36, clay[2]*0.38),
            "Oral": (clay[0]*0.78, clay[1]*0.72, clay[2]*0.72),
            "Iris": (clay[0]*0.60, clay[1]*0.62, clay[2]*0.68),
            "Pupil": (clay[0]*0.28, clay[1]*0.28, clay[2]*0.30),
        }}, toon_fac=1.0)
    elif style == "lineart_ink":
        solid.show_render = True
        ink_em.inputs["Color"].default_value = (*item["ink_color"], 1.0)
        set_mat_colors({{
            "Skin": item["skin_color"],
            "Sclera": (0.98, 0.98, 0.99),
            "Lash": item["lash_color"],
            "Oral": item["oral_color"],
            "Iris": item["iris_color"],
            "Pupil": (0.04, 0.03, 0.05),
        }}, toon_fac=0.05)
    elif style == "cel_toon":
        solid.show_render = False
        set_mat_colors({{
            "Skin": item["skin_color"],
            "Sclera": (0.97, 0.97, 0.98),
            "Lash": item["lash_color"],
            "Oral": item["oral_color"],
            "Iris": item["iris_color"],
            "Pupil": (0.04, 0.03, 0.05),
        }}, toon_fac=0.12)
    else:  # soft_pbr
        solid.show_render = False
        set_mat_colors({{
            "Skin": item["skin_color"],
            "Sclera": (0.96, 0.96, 0.97),
            "Lash": item["lash_color"],
            "Oral": item["oral_color"],
            "Iris": item["iris_color"],
            "Pupil": (0.04, 0.03, 0.05),
        }}, toon_fac=1.0)

    dist = float(item["cam_dist"])
    for vi, yaw in enumerate(yaws):
        rad = math.radians(yaw)
        cam_o.location = (dist * math.sin(rad), -dist * math.cos(rad), 0.05)
        cam_o.rotation_euler = (Vector((0, 0, 0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = item["render_paths"][vi]
        bpy.ops.render.render(write_still=True)
"""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(script)
        py_path = Path(f.name)
    try:
        subprocess.run(
            [str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(py_path)],
            check=True,
        )
    finally:
        py_path.unlink(missing_ok=True)


def build_sanity_sheet(items: List[Dict], out_png: Path) -> None:
    cols, rows = 5, 4
    w = 224
    sheet = Image.new("RGB", (cols * w, rows * w), (20, 22, 26))
    draw = ImageDraw.Draw(sheet)
    for idx in range(min(cols * rows, len(items))):
        it = items[idx]
        im = Image.open(it["render_paths"][0]).convert("RGB").resize((w, w), Image.Resampling.LANCZOS)
        r, c = divmod(idx, cols)
        sheet.paste(im, (c * w, r * w))
        draw.rectangle([c * w + 4, r * w + 4, c * w + 150, r * w + 22], fill=(0, 0, 0))
        draw.text((c * w + 8, r * w + 6), f"{it['id']} ({it['style']})", fill=(240, 240, 240))
    sheet.save(out_png)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--seed", type=int, default=202604)
    ap.add_argument("--res", type=int, default=384)
    ap.add_argument("--skip-tokens", action="store_true")
    args = ap.parse_args()

    arch = dict(np.load(ARCH_PATH, allow_pickle=False))
    base_verts = arch["vertices"].astype(np.float32)
    base_lm = arch["landmarks"].astype(np.float32)
    vert_parts = arch["vert_parts"].astype(np.int64)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    samples_dir = OUT_DIR / "samples"
    renders_dir = OUT_DIR / "renders"
    tokens_dir = OUT_DIR / "tokens"
    samples_dir.mkdir(exist_ok=True)
    renders_dir.mkdir(exist_ok=True)
    tokens_dir.mkdir(exist_ok=True)

    rng = np.random.default_rng(args.seed)
    yaws = [float(y) for y in CANONICAL_YAWS_DEG[:3]]  # 0, -35, +35
    styles = ["cel_toon", "pale_clay", "lineart_ink", "soft_pbr"]
    style_probs = [0.35, 0.20, 0.25, 0.20]

    skin_pal = [
        [0.98, 0.87, 0.80],
        [0.95, 0.79, 0.70],
        [0.92, 0.75, 0.64],
        [0.86, 0.66, 0.54],
        [0.74, 0.52, 0.42],
        [0.97, 0.89, 0.87],
    ]
    iris_pal = [
        [0.18, 0.46, 0.88],
        [0.18, 0.62, 0.46],
        [0.52, 0.28, 0.76],
        [0.82, 0.48, 0.18],
        [0.72, 0.18, 0.24],
        [0.34, 0.22, 0.14],
    ]
    bg_light = [
        [0.92, 0.93, 0.95],
        [0.86, 0.90, 0.94],
        [0.94, 0.89, 0.88],
        [0.75, 0.78, 0.82],
    ]
    bg_studio = [
        [0.14, 0.16, 0.20],
        [0.24, 0.26, 0.30],
        [0.82, 0.84, 0.87],
        [0.32, 0.26, 0.34],
    ]

    render_items = []
    manifest = {
        "schema": 1,
        "source": "anime_akane_warped (CC0-1.0)",
        "license": "CC0-1.0",
        "yaws": yaws,
        "samples": [],
    }

    n_total = args.count
    n_train = int(round(n_total * 0.85))  # 170
    n_val = (n_total - n_train) // 2      # 15

    for idx in range(n_total):
        cid = f"warp_{idx:04d}"
        split = "train" if idx < n_train else ("val" if idx < n_train + n_val else "test")
        wv, wlm, wparams = warp_akane_sample(base_verts, base_lm, vert_parts, rng)
        npz_path = samples_dir / f"{cid}.npz"
        np.savez_compressed(
            npz_path,
            vertices=wv,
            landmarks=wlm,
            warp_params=np.asarray(list(wparams.values()), dtype=np.float32),
        )

        style = str(rng.choice(styles, p=style_probs))
        skin_c = np.clip(np.asarray(skin_pal[int(rng.integers(len(skin_pal)))]) + rng.normal(0, 0.025, 3), 0.15, 0.99).tolist()
        iris_c = np.clip(np.asarray(iris_pal[int(rng.integers(len(iris_pal)))]) + rng.normal(0, 0.04, 3), 0.08, 0.95).tolist()
        lash_c = [float(rng.uniform(0.03, 0.16)), float(rng.uniform(0.02, 0.10)), float(rng.uniform(0.02, 0.12))]
        oral_c = [0.68, 0.25, 0.28]
        clay_v = float(rng.uniform(0.76, 0.92))
        clay_c = [clay_v, clay_v * float(rng.uniform(0.95, 1.0)), clay_v * float(rng.uniform(0.92, 1.0))]
        ink_c = [float(rng.uniform(0.02, 0.12)), float(rng.uniform(0.02, 0.08)), float(rng.uniform(0.03, 0.12))]
        bg_c = bg_light[int(rng.integers(len(bg_light)))] if style == "lineart_ink" else bg_studio[int(rng.integers(len(bg_studio)))]
        key_loc = [float(rng.uniform(-2.4, 2.4)), float(rng.uniform(-2.9, -2.1)), float(rng.uniform(1.0, 2.2))]
        key_en = float(rng.uniform(135.0, 195.0))
        cam_dist = float(rng.uniform(2.95, 3.35))

        rpaths = [str((renders_dir / f"{cid}_v{vi}.png").resolve()) for vi in range(len(yaws))]
        render_items.append(
            {
                "id": cid,
                "style": style,
                "npz_path": str(npz_path.resolve()),
                "render_paths": rpaths,
                "skin_color": skin_c,
                "iris_color": iris_c,
                "lash_color": lash_c,
                "oral_color": oral_c,
                "clay_color": clay_c,
                "ink_color": ink_c,
                "bg_color": bg_c,
                "key_loc": key_loc,
                "key_energy": key_en,
                "cam_dist": cam_dist,
            }
        )
        manifest["samples"].append(
            {
                "id": cid,
                "split": split,
                "archetype": "anime_sheet",
                "style": style,
                "npz": f"data/warped_anime/samples/{cid}.npz",
                "renders": [f"data/warped_anime/renders/{cid}_v{vi}.png" for vi in range(len(yaws))],
                "warp_params": wparams,
            }
        )

    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as jf:
        json.dump(
            {
                "arch_path": str(ARCH_PATH.resolve()),
                "res": args.res,
                "yaws": yaws,
                "items": render_items,
            },
            jf,
        )
        jobs_json = Path(jf.name)
    try:
        print(f"Rendering {len(render_items)} warped anime heads x {len(yaws)} views in Blender...")
        blender_render_warped_batch(jobs_json)
    finally:
        jobs_json.unlink(missing_ok=True)

    build_sanity_sheet(render_items, OUT_DIR / "sanity_sheet.png")
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("Saved manifest and sanity_sheet.png")

    if not args.skip_tokens:
        print("Encoding DINOv2 tokens...")
        dino = load_dinov2("cuda")
        all_paths = [Path(p) for it in render_items for p in it["render_paths"]]
        patches, cls_tok = encode_dinov2_images(dino, all_paths, batch_size=32)
        n_v = len(yaws)
        y_arr = np.asarray(yaws, dtype=np.float32)
        for i, it in enumerate(render_items):
            s = i * n_v
            np.savez_compressed(
                tokens_dir / f"{it['id']}.npz",
                patches=patches[s : s + n_v],
                cls=cls_tok[s : s + n_v],
                yaws=y_arr,
            )
        print(f"Encoded {len(all_paths)} warped anime views -> {tokens_dir}")


if __name__ == "__main__":
    main()
