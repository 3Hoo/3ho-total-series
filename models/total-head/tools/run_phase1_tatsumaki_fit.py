"""Phase 1 Multi-Part Tatsumaki Prototype:
  - Extends CC0 anime_akane neck loops + stiffness-weighted non-rigid fit onto v2 Hi3D shell
  - Runs UV Seam GNN v3 + Rig (19 bones) + Artist Shape Key Transfer (Blink / Gaze / JawOpen)
  - Applies ZZZ Ellipsoid Proxy Normal Transfer + Hybrid Anime Texture + Face SDF + HairDeck
  - Renders 3x5 Phase 1 Multi-Part Audit Sheet: runs/phase1_tatsumaki/tatsumaki_phase1_audit_sheet.png
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict

import numpy as np
from PIL import Image, ImageDraw
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.assemble_tatsumaki_with_hair import assemble_head_with_hair  # noqa: E402
from tools.bench_retopo_common import UV_CKPT_V3, load_obj_vf, render_retopo_grid  # noqa: E402
from total_head.retopo.template_fit import extend_bottom_neck_loops, fit_multipart_archetype_to_target  # noqa: E402
from total_head.rig import build_facial_rig_blender  # noqa: E402
from total_head.texture import apply_textures_and_render_blender, bake_hybrid_anime_textures  # noqa: E402
from total_head.uv.unwrap_blender import predict_skin_uv_seams, unwrap_mesh_with_blender  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())


def _paste_labeled(sheet: Image.Image, draw: ImageDraw.ImageDraw, col: int, row: int, im: Image.Image, label: str, sz: int = 256) -> None:
    tile = im.convert("RGB").resize((sz, sz), Image.Resampling.LANCZOS)
    x, y = col * sz, row * sz
    sheet.paste(tile, (x, y))
    draw.rectangle([x + 4, y + 4, x + 215, y + 22], fill=(0, 0, 0))
    draw.text((x + 8, y + 6), label[:32], fill=(240, 240, 240))


def _prepare_uv_and_proxy_normals(
    uv_blend: Path,
    rigged_blend: Path,
    fitted_verts: np.ndarray,
    fitted_deltas: np.ndarray,
    tmp_dir: Path,
) -> None:
    """1) Set symmetric planar eye UVs on Eye_L/Eye_R inside uv_blend;
    2) Transfer artist Shape Keys + apply ZZZ Ellipsoid Proxy Normal Transfer onto Skin + Oral mat in rigged_blend."""
    delta_npz = tmp_dir / "artist_deltas.npz"
    np.savez_compressed(delta_npz, verts=fitted_verts, deltas=fitted_deltas)

    bscript = f"""
import bpy, math
import numpy as np
from mathutils import Vector

# --- Part A: Ensure Eye_L / Eye_R have crisp centered planar UVs inside uv_blend ---
bpy.ops.wm.open_mainfile(filepath={str(uv_blend.resolve())!r})
for ename, flip_x in [("Eye_L", False), ("Eye_R", True)]:
    eo = bpy.data.objects.get(ename)
    if eo is None:
        continue
    me = eo.data
    if not me.uv_layers:
        me.uv_layers.new(name="UVMap")
    uv_l = me.uv_layers.active.data
    pts = np.array([v.co[:] for v in me.vertices], dtype=np.float32)
    cx, cz = float(pts[:, 0].mean()), float(pts[:, 2].mean())
    rx = max(float(0.5 * (pts[:, 0].max() - pts[:, 0].min())), 1e-4)
    rz = max(float(0.5 * (pts[:, 2].max() - pts[:, 2].min())), 1e-4)
    r_eff = max(rx, rz) * 1.15
    for poly in me.polygons:
        for vi, li in zip(poly.vertices, poly.loop_indices):
            co = me.vertices[vi].co
            dx = (co.x - cx) / (2.0 * r_eff)
            dz = (co.z - cz) / (2.0 * r_eff)
            if flip_x:
                dx = -dx
            uv_l[li].uv = (float(np.clip(0.5 + dx, 0.02, 0.98)), float(np.clip(0.5 + dz, 0.02, 0.98)))
bpy.ops.wm.save_as_mainfile(filepath={str(uv_blend.resolve())!r})

# --- Part B: Bind artist Shape Keys + ZZZ Ellipsoid Proxy Normal Transfer in rigged_blend ---
bpy.ops.wm.open_mainfile(filepath={str(rigged_blend.resolve())!r})
dd = np.load({str(delta_npz.resolve())!r}, allow_pickle=False)
base_v = dd["verts"].astype(np.float32)
d_arr = dd["deltas"].astype(np.float32)  # (10, N, 3)

# Map EXPR_CHANNELS -> UI Shape Key names matching STANDARD_EXPR_CHANNELS + extra
# Note: in EXPR_CHANNELS: 0=blink_l, 1=blink_r, 2=jaw_open, 3=smile_l, 4=smile_r, 5=brow_up, 6=look_left, 7=look_right, 8=look_up, 9=look_down
sk_defs = [
    ("Blink_L", d_arr[0]),
    ("Blink_R", d_arr[1]),
    ("Blink", d_arr[0] + d_arr[1]),
    ("JawOpen", d_arr[2]),
    ("Smile_L", d_arr[3]),
    ("Smile_R", d_arr[4]),
    ("Smile", d_arr[3] + d_arr[4]),
    ("BrowUp", d_arr[5]),
    ("LookLeft", d_arr[6]),
    ("LookRight", d_arr[7]),
    ("LookUp", d_arr[8]),
    ("LookDown", d_arr[9]),
]

# Transfer planar Eye UVs onto rigged_blend Eye_L/Eye_R too!
for ename, flip_x in [("Eye_L", False), ("Eye_R", True)]:
    eo = bpy.data.objects.get(ename)
    if eo is None:
        continue
    me = eo.data
    if not me.uv_layers:
        me.uv_layers.new(name="UVMap")
    uv_l = me.uv_layers.active.data
    pts = np.array([v.co[:] for v in me.vertices], dtype=np.float32)
    cx, cz = float(pts[:, 0].mean()), float(pts[:, 2].mean())
    rx = max(float(0.5 * (pts[:, 0].max() - pts[:, 0].min())), 1e-4)
    rz = max(float(0.5 * (pts[:, 2].max() - pts[:, 2].min())), 1e-4)
    r_eff = max(rx, rz) * 1.15
    for poly in me.polygons:
        for vi, li in zip(poly.vertices, poly.loop_indices):
            co = me.vertices[vi].co
            dx = (co.x - cx) / (2.0 * r_eff)
            dz = (co.z - cz) / (2.0 * r_eff)
            if flip_x:
                dx = -dx
            uv_l[li].uv = (float(np.clip(0.5 + dx, 0.02, 0.98)), float(np.clip(0.5 + dz, 0.02, 0.98)))

# Match each object vertex to nearest fitted vertex cleanly via squared Euclidean distance
for part_name in ("Skin", "Eye_L", "Eye_R", "Brow_Lash", "Oral"):
    obj = bpy.data.objects.get(part_name)
    if obj is None or obj.type != "MESH":
        continue
    me = obj.data
    # Reset existing shape keys cleanly and rebuild from artist deltas
    if me.shape_keys:
        obj.shape_key_clear()
    ov = np.array([v.co[:] for v in me.vertices], dtype=np.float32)
    # Exact coordinate match against base_v (broadcast diff in chunks if needed)
    idx_map = []
    for pt in ov:
        d2 = np.sum((base_v - pt[None, :]) ** 2, axis=1)
        idx_map.append(int(np.argmin(d2)))
    idx_arr = np.asarray(idx_map, dtype=np.int64)

    obj.shape_key_add(name="Basis", from_mix=False)
    for sk_name, delta_mat in sk_defs:
        kb = obj.shape_key_add(name=sk_name, from_mix=False)
        kb.value = 0.0  # CRITICAL in Blender 5.2!
        sub_d = delta_mat[idx_arr]
        for vi, dxyz in enumerate(sub_d):
            if float(abs(dxyz[0]) + abs(dxyz[1]) + abs(dxyz[2])) > 1e-6:
                kb.data[vi].co = Vector(ov[vi].tolist()) + Vector(dxyz.tolist())

# Apply ZZZ Ellipsoid Proxy Normal Transfer onto Skin (smooth cel-shaded face normals)
skin_o = bpy.data.objects.get("Skin")
if skin_o is not None:
    sv = np.array([v.co[:] for v in skin_o.data.vertices], dtype=np.float32)
    cran = sv[sv[:, 2] >= float(sv[:, 2].min() + 0.35 * (sv[:, 2].max() - sv[:, 2].min()))]
    cx, cy, cz = float(cran[:, 0].mean()), float(cran[:, 1].mean()), float(cran[:, 2].mean())
    rx = max(float(0.55 * (cran[:, 0].max() - cran[:, 0].min())), 0.3)
    ry = max(float(0.55 * (cran[:, 1].max() - cran[:, 1].min())), 0.3)
    rz = max(float(0.55 * (cran[:, 2].max() - cran[:, 2].min())), 0.3)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=32, radius=1.0, location=(cx, cy, cz))
    proxy = bpy.context.view_layer.objects.active
    proxy.scale = (rx, ry, rz)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    for p in proxy.data.polygons:
        p.use_smooth = True

    bpy.ops.object.select_all(action="DESELECT")
    skin_o.select_set(True)
    bpy.context.view_layer.objects.active = skin_o
    dt = skin_o.modifiers.new("ZZZ_ProxyNormals", "DATA_TRANSFER")
    dt.object = proxy
    dt.use_loop_data = True
    dt.data_types_loops = {{"CUSTOM_NORMAL"}}
    dt.loop_mapping = "NEAREST_POLYNOR"
    dt.mix_factor = 0.85
    bpy.ops.object.modifier_apply(modifier=dt.name)

    pdata = proxy.data
    bpy.data.objects.remove(proxy, do_unlink=True)
    bpy.data.meshes.remove(pdata)

oral_o = bpy.data.objects.get("Oral")
if oral_o is not None:
    omat = bpy.data.materials.new("Oral_Mat")
    omat.use_nodes = True
    obs = omat.node_tree.nodes["Principled BSDF"]
    obs.inputs["Base Color"].default_value = (0.78, 0.32, 0.36, 1.0)
    obs.inputs["Roughness"].default_value = 0.65
    oral_o.data.materials.clear()
    oral_o.data.materials.append(omat)

bpy.ops.wm.save_as_mainfile(filepath={str(rigged_blend.resolve())!r})
"""
    spy = tmp_dir / "prep_p1.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )


def _render_phase1_shots(
    multipart_blend: Path,
    with_hair_blend: Path,
    out_dir: Path,
) -> Dict[str, str]:
    """Render Wireframe/Parts/SideNeck/Poses/Hair shots of the fitted Phase 1 real meshes."""
    shots_dir = out_dir / "shots_audit"
    shots_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="p1_render_"))

    bscript = f"""
import bpy, json, math
from pathlib import Path
from mathutils import Vector

sc_shots = {str(shots_dir.resolve())!r}

def setup_studio(sc):
    sc.render.engine = "BLENDER_EEVEE"
    sc.eevee.taa_render_samples = 16
    sc.render.resolution_x = 256
    sc.render.resolution_y = 256
    sc.render.image_settings.file_format = "PNG"
    if not sc.world:
        sc.world = bpy.data.worlds.new("W")
    sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
    for nm in [x.name for x in bpy.data.objects if x.type == "LIGHT"]:
        bpy.data.objects.remove(bpy.data.objects[nm], do_unlink=True)
    for nm, loc, en in [("Key", (-1.8, -2.6, 1.8), 195.0), ("Fill", (2.0, -2.0, 0.6), 115.0), ("Rim", (0.0, 2.2, 1.6), 115.0)]:
        ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.2
        lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
        lo.rotation_euler = (Vector((0, 0, 0.05)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
    cd = bpy.data.cameras.new("AuditCam"); cd.lens = 50.0
    cam_o = bpy.data.objects.new("AuditCam", cd); sc.collection.objects.link(cam_o); sc.camera = cam_o
    return cam_o

def set_cam(cam_o, yaw_deg, dist=3.25, z=0.04):
    rad = math.radians(yaw_deg)
    cam_o.location = (dist * math.sin(rad), -dist * math.cos(rad), z)
    cam_o.rotation_euler = (Vector((0, 0, z)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()

# 1) Multipart Clay / Wire / Parts / SideNeck / 5 Expression Poses
bpy.ops.wm.open_mainfile(filepath={str(multipart_blend.resolve())!r})
sc = bpy.context.scene
cam = setup_studio(sc)
meshes = [bpy.data.objects[nm] for nm in ("Skin", "Eye_L", "Eye_R", "Brow_Lash", "Oral") if nm in bpy.data.objects]

clay_mat = bpy.data.materials.new("Clay"); clay_mat.use_nodes = True
clay_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.85, 0.83, 0.81, 1.0)
wire_mat = bpy.data.materials.new("Wire"); wire_mat.use_nodes = True
wire_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.03, 0.04, 0.06, 1.0)

part_cols = {{
    "Skin": (0.89, 0.78, 0.71, 1.0),
    "Eye_L": (0.20, 0.54, 0.92, 1.0),
    "Eye_R": (0.20, 0.54, 0.92, 1.0),
    "Brow_Lash": (0.12, 0.72, 0.44, 1.0),
    "Oral": (0.78, 0.25, 0.28, 1.0),
}}
pmats = {{}}
for nm, col in part_cols.items():
    m = bpy.data.materials.new("P_" + nm); m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = col
    pmats[nm] = m

# Wirefront (yaw=20 matching Row 1 retopo tiles)
for o in meshes:
    o.data.materials.clear(); o.data.materials.append(clay_mat); o.data.materials.append(wire_mat)
    m = o.modifiers.new("Wire", "WIREFRAME"); m.thickness = 0.0030; m.use_replace = False; m.material_offset = 1
set_cam(cam, 20.0)
sc.render.filepath = str(Path(sc_shots) / "p1_wire.png"); bpy.ops.render.render(write_still=True)
for o in meshes:
    for mod in list(o.modifiers):
        if mod.name == "Wire":
            o.modifiers.remove(mod)

# Parts colored Front (yaw=20) & SideNeck (yaw=68)
for o in meshes:
    o.data.materials.clear(); o.data.materials.append(pmats[o.name])
set_cam(cam, 20.0); sc.render.filepath = str(Path(sc_shots) / "p1_parts.png"); bpy.ops.render.render(write_still=True)
set_cam(cam, 68.0); sc.render.filepath = str(Path(sc_shots) / "p1_sideneck.png"); bpy.ops.render.render(write_still=True)

# Close Open/Reopen Textured final_blend for Neutral / Blink / LookLeft / LookRight / JawOpen
bpy.ops.wm.open_mainfile(filepath={str(multipart_blend.resolve())!r})
sc = bpy.context.scene
cam = setup_studio(sc)
meshes = [bpy.data.objects[nm] for nm in ("Skin", "Eye_L", "Eye_R", "Brow_Lash", "Oral") if nm in bpy.data.objects]

def set_sk(sk_name, yaw=0.0):
    for o in meshes:
        if o.data.shape_keys:
            for kb in o.data.shape_keys.key_blocks:
                if kb.name != "Basis":
                    kb.value = 1.0 if kb.name == sk_name else 0.0
    set_cam(cam, yaw, dist=3.05, z=0.03)

set_sk("", yaw=0.0); sc.render.filepath = str(Path(sc_shots) / "pose_neutral.png"); bpy.ops.render.render(write_still=True)
set_sk("Blink", yaw=0.0); sc.render.filepath = str(Path(sc_shots) / "pose_blink.png"); bpy.ops.render.render(write_still=True)
set_sk("LookLeft", yaw=0.0); sc.render.filepath = str(Path(sc_shots) / "pose_lookleft.png"); bpy.ops.render.render(write_still=True)
set_sk("LookRight", yaw=0.0); sc.render.filepath = str(Path(sc_shots) / "pose_lookright.png"); bpy.ops.render.render(write_still=True)
set_sk("JawOpen", yaw=18.0); sc.render.filepath = str(Path(sc_shots) / "pose_jawopen.png"); bpy.ops.render.render(write_still=True)

# 2) With HairDeck Front & 3/4
bpy.ops.wm.open_mainfile(filepath={str(with_hair_blend.resolve())!r})
sc = bpy.context.scene
cam = setup_studio(sc)
set_cam(cam, 0.0, dist=3.55, z=0.10); sc.render.filepath = str(Path(sc_shots) / "hair_front.png"); bpy.ops.render.render(write_still=True)
set_cam(cam, 28.0, dist=3.55, z=0.10); sc.render.filepath = str(Path(sc_shots) / "hair_3q.png"); bpy.ops.render.render(write_still=True)
"""
    spy = tmp / "render_p1.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )
    return {
        k: str((shots_dir / f"{k}.png").resolve())
        for k in ("p1_wire", "p1_parts", "p1_sideneck", "pose_neutral", "pose_blink", "pose_lookleft", "pose_lookright", "pose_jawopen", "hair_front", "hair_3q")
    }


def main() -> None:
    out_dir = ROOT / "runs/phase1_tatsumaki"
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="p1_tat_"))

    base_raw = dict(np.load(ROOT / "data/archetypes/anime_akane.npz", allow_pickle=False))
    base_ext = extend_bottom_neck_loops(base_raw, n_rings=5, ring_step=0.085)

    tgt_obj = ROOT / "runs/tatsumaki_e2e/totalhead_v2/tatsumaki_v2/stage1b/skin_manifold_tri.obj"
    lm_json = ROOT / "runs/tatsumaki_e2e/totalhead_v2/tatsumaki_v2/rig/tatsumaki_v2_landmarks.json"
    tgt_v, tgt_f = load_obj_vf(tgt_obj)
    tgt_lm = json.loads(lm_json.read_text(encoding="utf-8"))

    fit_res = fit_multipart_archetype_to_target(base_ext, tgt_v, tgt_f, target_landmarks=tgt_lm, n_iters=6)
    print("Phase 1 Fit Metrics:", json.dumps(fit_res["metrics"], indent=2))

    asm_npz = out_dir / "tatsumaki_phase1_multipart.npz"
    np.savez_compressed(
        asm_npz,
        vertices=fit_res["vertices"],
        faces=fit_res["faces"],
        face_parts=fit_res["face_parts"],
    )

    # UV v3 Unwrap on multi-part fitted head
    seams, _ = predict_skin_uv_seams(UV_CKPT_V3, fit_res["vertices"], fit_res["faces"], fit_res["face_parts"])
    uv_dir = out_dir / "uv"
    uv_stats = unwrap_mesh_with_blender(fit_res["vertices"], fit_res["faces"], fit_res["face_parts"], seams, uv_dir, "tatsumaki_phase1", render_checker=True)
    uv_blend = uv_dir / "tatsumaki_phase1_uv.blend"

    # Rig (19 bones) using UV-mapped blend
    rig_dir = out_dir / "rig"
    rig_stats = build_facial_rig_blender(asm_npz, rig_dir, "tatsumaki_phase1", uv_blend_path=uv_blend, render_poses=False)
    rigged_blend = Path(rig_stats["rigged_blend"])
    rig_lm_json = Path(rig_stats["landmarks_json"])

    # Transfer artist Shape Keys + Planar Eye UVs + ZZZ Proxy Normal Transfer onto Skin
    _prepare_uv_and_proxy_normals(uv_blend, rigged_blend, fit_res["vertices"], fit_res["expr_deltas"], tmp_dir)

    # Bake Hybrid Anime Texture + Face SDF + Emerald Eye crop & bind onto rigged_blend -> final.blend/.glb
    bald_png = ROOT / "runs/tatsumaki_e2e/input/tatsumaki_bald_head_front.png"
    tex_dir = out_dir / "texture"
    tex_info = bake_hybrid_anime_textures(
        uv_blend_path=uv_blend,
        front_image_path=bald_png,
        out_dir=tex_dir,
        stem="tatsumaki_phase1",
        landmarks_json=rig_lm_json,
        tex_size=1024,
    )
    final_stats = apply_textures_and_render_blender(
        rigged_blend_path=rigged_blend,
        tex_info=tex_info,
        out_dir=tex_dir,
        stem="tatsumaki_phase1",
    )

    # Attach HairDeck green hair cards onto TotalHead_Rig Head bone
    hair_dir = out_dir / "with_hair"
    hair_stats = assemble_head_with_hair(
        head_blend=Path(final_stats["final_blend"]),
        hair_glb=ROOT / "runs/tatsumaki_e2e/hairdeck/hair_cards_00001_.glb",
        landmarks_json=rig_lm_json,
        out_dir=hair_dir,
        stem="tatsumaki_phase1_hair",
    )

    # Render Row 1 comparison tiles for v2 Hi3D HP and v2 QF Wire (1-part)
    v2_hp = ROOT / "runs/tatsumaki_e2e/stage1_refined/tatsumaki_refined_canon.obj"
    v2_qf = ROOT / "runs/tatsumaki_e2e/totalhead_v2/tatsumaki_v2/tatsumaki_v2_qf_skin.obj"
    v2_pair_png = out_dir / "v2_ref_pair.png"
    render_retopo_grid(
        [
            {
                "cells": [
                    {"type": "mesh", "path": str(v2_hp), "yaw": 20, "wire": False, "smooth": True, "label": "v2 Hi3D HP"},
                    {"type": "mesh", "path": str(v2_qf), "yaw": 20, "wire": True, "smooth": True, "label": "v2 QF Wire (1-Part)"},
                ]
            }
        ],
        v2_pair_png,
        cell_size=256,
    )
    v2_im = Image.open(v2_pair_png).convert("RGB")
    v2_hp_tile = v2_im.crop((0, 0, 256, 256))
    v2_qf_tile = v2_im.crop((256, 0, 512, 256))

    p1_shots = _render_phase1_shots(Path(final_stats["final_blend"]), Path(hair_stats["out_blend"]), out_dir)

    # Compose 3x5 Phase 1 Audit Sheet
    sheet = Image.new("RGB", (5 * 256, 3 * 256), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)

    # Row 1: v2 Hi3D HP | v2 QF Wire (1-Part) | Phase 1 Quad Wire (Loops) | Phase 1 5-Parts (S/E/B/O) | Phase 1 Side/Neck
    sheet.paste(v2_hp_tile, (0, 0))
    sheet.paste(v2_qf_tile, (256, 0))
    _paste_labeled(sheet, draw, 2, 0, Image.open(p1_shots["p1_wire"]), "Phase 1 Quad Wire (Loops)")
    _paste_labeled(sheet, draw, 3, 0, Image.open(p1_shots["p1_parts"]), "Phase 1 5-Parts (S/E/B/O)")
    _paste_labeled(sheet, draw, 4, 0, Image.open(p1_shots["p1_sideneck"]), "Phase 1 Side/Neck")

    # Row 2: Neutral | Blink (Eyelids) | LookLeft (Real Gaze) | LookRight (Real Gaze) | JawOpen (Oral Cavity)
    _paste_labeled(sheet, draw, 0, 1, Image.open(p1_shots["pose_neutral"]), "Neutral")
    _paste_labeled(sheet, draw, 1, 1, Image.open(p1_shots["pose_blink"]), "Blink (Eyelids)")
    _paste_labeled(sheet, draw, 2, 1, Image.open(p1_shots["pose_lookleft"]), "LookLeft (Real Gaze)")
    _paste_labeled(sheet, draw, 3, 1, Image.open(p1_shots["pose_lookright"]), "LookRight (Real Gaze)")
    _paste_labeled(sheet, draw, 4, 1, Image.open(p1_shots["pose_jawopen"]), "JawOpen (Oral Cavity)")

    # Row 3: Textured Front | Textured 3/4 | SDF Cel +45 (Proxy Nrm) | With HairDeck Front | With HairDeck 3/4
    _paste_labeled(sheet, draw, 0, 2, Image.open(final_stats["final_front_png"]), "Textured Front")
    _paste_labeled(sheet, draw, 1, 2, Image.open(final_stats["final_3q_png"]), "Textured 3/4")
    _paste_labeled(sheet, draw, 2, 2, Image.open(final_stats["sdf_L45_png"]), "SDF Cel +45 (Proxy Nrm)")
    _paste_labeled(sheet, draw, 3, 2, Image.open(p1_shots["hair_front"]), "With HairDeck Front")
    _paste_labeled(sheet, draw, 4, 2, Image.open(p1_shots["hair_3q"]), "With HairDeck 3/4")

    sheet_p = out_dir / "tatsumaki_phase1_audit_sheet.png"
    sheet.save(sheet_p)

    summary = {
        "fit_metrics": fit_res["metrics"],
        "uv_stats": uv_stats,
        "texture_palette": tex_info,
        "final_stats": final_stats,
        "hair_stats": hair_stats,
        "audit_sheet_png": str(sheet_p.resolve()),
    }
    sum_p = out_dir / "phase1_summary.json"
    sum_p.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("Saved Phase 1 Audit Sheet:", sheet_p)
    print("Saved Summary:", sum_p)


if __name__ == "__main__":
    main()
