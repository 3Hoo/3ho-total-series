"""Decision Gate Pilot for C-HairDeck Architecture on Tatsumaki v2:
  1. Extract 2D facial contours (eyebrows, upper/lower eyelashes, eye lids, mouth) & inpaint mask.
  2. Raycast 2D contours -> 3D Hi3D surface.
  3. Strip akane cheek debris, extend neck along Hi3D neck, run TPS + Hard-Landmark Laplacian fit.
  4. Generate separate parametric quad Eyebrow (emerald) and Eyelash (dark espresso) cards.
  5. Bind UV v3, 19-bone TotalHead_Rig, transferred artist Shape Keys, ZZZ Proxy Normals,
     inpainted Hybrid Anime Texture + Face SDF, and HairDeck green hair cards.
  6. Render 3x5 Decision Gate sheet: runs/c_hairdeck_pilot/tatsumaki_c_pilot_sheet.png.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.assemble_tatsumaki_with_hair import assemble_head_with_hair  # noqa: E402
from tools.bench_retopo_common import UV_CKPT_V3, load_obj_vf, render_retopo_grid  # noqa: E402
from total_head.retopo.facial_cards import generate_facial_cards_from_contours  # noqa: E402
from total_head.retopo.facial_contours import extract_2d_facial_contours, project_2d_contours_to_3d  # noqa: E402
from total_head.retopo.template_fit import (  # noqa: E402
    _extract_submesh,
    extend_bottom_neck_loops,
    fit_multipart_archetype_to_target,
    strip_floating_skin_debris,
)
from total_head.rig import build_facial_rig_blender  # noqa: E402
from total_head.texture import apply_textures_and_render_blender, bake_hybrid_anime_textures  # noqa: E402
from total_head.uv.unwrap_blender import predict_skin_uv_seams, unwrap_mesh_with_blender  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())


def _paste_labeled(sheet: Image.Image, draw: ImageDraw.ImageDraw, col: int, row: int, im: Image.Image, label: str, sz: int = 256) -> None:
    tile = im.convert("RGB").resize((sz, sz), Image.Resampling.LANCZOS)
    x, y = col * sz, row * sz
    sheet.paste(tile, (x, y))
    draw.rectangle([x + 4, y + 4, x + 225, y + 22], fill=(0, 0, 0))
    draw.text((x + 8, y + 6), label[:34], fill=(240, 240, 240))


def _assemble_rig_and_cards_blender(
    uv_blend: Path,
    rigged_blend: Path,
    fitted_verts: np.ndarray,
    fitted_deltas: np.ndarray,
    brow_card: Dict[str, np.ndarray],
    lash_card: Dict[str, np.ndarray],
    brow_col_rgb: tuple,
    tmp_dir: Path,
) -> None:
    """In Blender: set planar Eye UVs, bind Shape Keys onto all parts, add Eyebrow & Eyelash card objects,
    assign separated materials, and apply ZZZ Ellipsoid Proxy Normal Transfer onto Skin."""
    pack_p = tmp_dir / "cards_and_deltas.npz"
    np.savez_compressed(
        pack_p,
        base_v=fitted_verts,
        base_d=fitted_deltas,
        brow_v=brow_card["vertices"],
        brow_f=brow_card["faces"],
        brow_uv=brow_card["uv"],
        brow_d=brow_card["expr_deltas"],
        lash_v=lash_card["vertices"],
        lash_f=lash_card["faces"],
        lash_uv=lash_card["uv"],
        lash_d=lash_card["expr_deltas"],
    )

    bscript = f"""
import bpy
import numpy as np
from mathutils import Vector

# 1) Planar front UVs on Eye_L / Eye_R in uv_blend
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

# 2) Open rigged_blend, copy Eye UVs, rebind Shape Keys, add Eyebrow + Eyelash objects, add Proxy Normals
bpy.ops.wm.open_mainfile(filepath={str(rigged_blend.resolve())!r})
pk = np.load({str(pack_p.resolve())!r}, allow_pickle=False)
base_v = pk["base_v"].astype(np.float32)
base_d = pk["base_d"].astype(np.float32)

sk_idx_map = [
    ("Blink_L", 0),
    ("Blink_R", 1),
    ("JawOpen", 2),
    ("Smile_L", 3),
    ("Smile_R", 4),
    ("BrowUp", 5),
    ("LookLeft", 6),
    ("LookRight", 7),
    ("LookUp", 8),
    ("LookDown", 9),
]

def apply_shape_keys_from_arrays(obj, src_v, d_arr):
    me = obj.data
    if me.shape_keys:
        obj.shape_key_clear()
    ov = np.array([v.co[:] for v in me.vertices], dtype=np.float32)
    if len(ov) == len(src_v) and np.allclose(ov, src_v, atol=1e-4):
        idx_arr = np.arange(len(ov), dtype=np.int64)
    else:
        idx_arr = np.array([int(np.argmin(np.sum((src_v - pt[None, :])**2, axis=1))) for pt in ov], dtype=np.int64)

    obj.shape_key_add(name="Basis", from_mix=False)
    def add_kb(nm, d_sub):
        kb = obj.shape_key_add(name=nm, from_mix=False)
        kb.value = 0.0  # Critical Blender 5.2 default override
        for vi, dxyz in enumerate(d_sub):
            if float(abs(dxyz[0]) + abs(dxyz[1]) + abs(dxyz[2])) > 1e-6:
                kb.data[vi].co = Vector(ov[vi].tolist()) + Vector(dxyz.tolist())

    for sk_nm, ch_i in sk_idx_map:
        add_kb(sk_nm, d_arr[ch_i, idx_arr])
    add_kb("Blink", d_arr[0, idx_arr] + d_arr[1, idx_arr])
    add_kb("Smile", d_arr[3, idx_arr] + d_arr[4, idx_arr])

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

for pnm in ("Skin", "Eye_L", "Eye_R", "Oral"):
    o = bpy.data.objects.get(pnm)
    if o is not None:
        apply_shape_keys_from_arrays(o, base_v, base_d)

# Remove any leftover Brow_Lash from generic rig builder, then create Eyebrow & Eyelash cards
if "Brow_Lash" in bpy.data.objects:
    bo = bpy.data.objects["Brow_Lash"]
    bm = bo.data
    bpy.data.objects.remove(bo, do_unlink=True)
    bpy.data.meshes.remove(bm)

arm_o = bpy.data.objects.get("TotalHead_Rig")
for card_nm, vk, fk, uvk, dk, rgba in [
    ("Eyebrow", "brow_v", "brow_f", "brow_uv", "brow_d", {list(brow_col_rgb) + [1.0]!r}),
    ("Eyelash", "lash_v", "lash_f", "lash_uv", "lash_d", [0.11, 0.07, 0.07, 1.0]),
]:
    cv = pk[vk].astype(np.float32)
    cf = pk[fk].astype(np.int32)
    cuv = pk[uvk].astype(np.float32)
    cd = pk[dk].astype(np.float32)
    me = bpy.data.meshes.new(card_nm)
    me.from_pydata(cv.tolist(), [], cf.tolist())
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    uv_l = me.uv_layers.new(name="UVMap").data
    for poly in me.polygons:
        for vi, li in zip(poly.vertices, poly.loop_indices):
            uv_l[li].uv = (float(cuv[vi, 0]), float(cuv[vi, 1]))
    mat = bpy.data.materials.new(card_nm + "_Mat")
    mat.use_nodes = True
    bs = mat.node_tree.nodes["Principled BSDF"]
    bs.inputs["Base Color"].default_value = tuple(rgba)
    bs.inputs["Roughness"].default_value = 0.72
    if "Specular IOR Level" in bs.inputs:
        bs.inputs["Specular IOR Level"].default_value = 0.12
    me.materials.append(mat)
    co = bpy.data.objects.new(card_nm, me)
    bpy.context.scene.collection.objects.link(co)
    if arm_o is not None:
        co.parent = arm_o
        vg = co.vertex_groups.new(name="Head")
        vg.add(list(range(len(cv))), 1.0, "REPLACE")
        am = co.modifiers.new("Armature", "ARMATURE")
        am.object = arm_o
    apply_shape_keys_from_arrays(co, cv, cd)

oral_o = bpy.data.objects.get("Oral")
if oral_o is not None:
    omat = bpy.data.materials.new("Oral_Mat")
    omat.use_nodes = True
    obs = omat.node_tree.nodes["Principled BSDF"]
    obs.inputs["Base Color"].default_value = (0.78, 0.30, 0.34, 1.0)
    obs.inputs["Roughness"].default_value = 0.65
    oral_o.data.materials.clear()
    oral_o.data.materials.append(omat)

# Apply ZZZ Ellipsoid Proxy Normal Transfer onto Skin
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

bpy.ops.wm.save_as_mainfile(filepath={str(rigged_blend.resolve())!r})
"""
    spy = tmp_dir / "asm_c_pilot.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )


def _render_c_pilot_shots(
    final_blend: Path,
    hair_blend: Path,
    out_dir: Path,
) -> Dict[str, str]:
    shots_dir = out_dir / "shots_audit"
    shots_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="cp_rnd_"))

    bscript = f"""
import bpy, math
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

# 1) Wirefront + 6-Parts Colored shots
bpy.ops.wm.open_mainfile(filepath={str(final_blend.resolve())!r})
sc = bpy.context.scene
cam = setup_studio(sc)
part_objs = [bpy.data.objects[nm] for nm in ("Skin", "Eye_L", "Eye_R", "Eyebrow", "Eyelash", "Oral") if nm in bpy.data.objects]

clay_mat = bpy.data.materials.new("Clay"); clay_mat.use_nodes = True
clay_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.85, 0.83, 0.81, 1.0)
wire_mat = bpy.data.materials.new("Wire"); wire_mat.use_nodes = True
wire_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.03, 0.04, 0.06, 1.0)

for o in part_objs:
    o.data.materials.clear(); o.data.materials.append(clay_mat); o.data.materials.append(wire_mat)
    m = o.modifiers.new("Wire", "WIREFRAME"); m.thickness = 0.0028; m.use_replace = False; m.material_offset = 1
set_cam(cam, 20.0)
sc.render.filepath = str(Path(sc_shots) / "cp_wire.png"); bpy.ops.render.render(write_still=True)
for o in part_objs:
    for mod in list(o.modifiers):
        if mod.name == "Wire":
            o.modifiers.remove(mod)

pcols = {{
    "Skin": (0.89, 0.78, 0.71, 1.0),
    "Eye_L": (0.20, 0.54, 0.92, 1.0),
    "Eye_R": (0.20, 0.54, 0.92, 1.0),
    "Eyebrow": (0.14, 0.78, 0.44, 1.0),
    "Eyelash": (0.12, 0.08, 0.08, 1.0),
    "Oral": (0.82, 0.25, 0.28, 1.0),
}}
for o in part_objs:
    m = bpy.data.materials.new("PC_" + o.name); m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = pcols[o.name]
    o.data.materials.clear(); o.data.materials.append(m)
set_cam(cam, 20.0); sc.render.filepath = str(Path(sc_shots) / "cp_parts.png"); bpy.ops.render.render(write_still=True)

# 2) Textured Pose Strip (Neutral / Blink / LookLeft / LookRight / JawOpen)
bpy.ops.wm.open_mainfile(filepath={str(final_blend.resolve())!r})
sc = bpy.context.scene
cam = setup_studio(sc)
part_objs = [bpy.data.objects[nm] for nm in ("Skin", "Eye_L", "Eye_R", "Eyebrow", "Eyelash", "Oral") if nm in bpy.data.objects]

def render_pose(sk_name, yaw, fname):
    for o in part_objs:
        if o.data.shape_keys:
            for kb in o.data.shape_keys.key_blocks:
                if kb.name != "Basis":
                    kb.value = 1.0 if kb.name == sk_name else 0.0
    set_cam(cam, yaw, dist=3.05, z=0.03)
    sc.render.filepath = str(Path(sc_shots) / fname)
    bpy.ops.render.render(write_still=True)

render_pose("", 0.0, "pose_neutral.png")
render_pose("Blink", 0.0, "pose_blink.png")
render_pose("LookLeft", 0.0, "pose_lookleft.png")
render_pose("LookRight", 0.0, "pose_lookright.png")
render_pose("JawOpen", 18.0, "pose_jawopen.png")

# 3) With HairDeck Front & 3/4
bpy.ops.wm.open_mainfile(filepath={str(hair_blend.resolve())!r})
sc = bpy.context.scene
cam = setup_studio(sc)
set_cam(cam, 0.0, dist=3.55, z=0.10); sc.render.filepath = str(Path(sc_shots) / "hair_front.png"); bpy.ops.render.render(write_still=True)
set_cam(cam, 28.0, dist=3.55, z=0.10); sc.render.filepath = str(Path(sc_shots) / "hair_3q.png"); bpy.ops.render.render(write_still=True)
"""
    spy = tmp / "render_cp.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )
    return {
        k: str((shots_dir / f"{k}.png").resolve())
        for k in ("cp_wire", "cp_parts", "pose_neutral", "pose_blink", "pose_lookleft", "pose_lookright", "pose_jawopen", "hair_front", "hair_3q")
    }


def main() -> None:
    out_dir = ROOT / "runs/c_hairdeck_pilot"
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="c_pilot_"))

    bald_png = ROOT / "runs/tatsumaki_e2e/input/tatsumaki_bald_head_front.png"
    tgt_obj = ROOT / "runs/tatsumaki_e2e/totalhead_v2/tatsumaki_v2/stage1b/skin_manifold_tri.obj"
    lm_json = ROOT / "runs/tatsumaki_e2e/totalhead_v2/tatsumaki_v2/rig/tatsumaki_v2_landmarks.json"
    tgt_v, tgt_f = load_obj_vf(tgt_obj)
    tgt_lm = json.loads(lm_json.read_text(encoding="utf-8"))

    # 1) 2D Contours + 3D Raycast Projection onto Hi3D
    c2d = extract_2d_facial_contours(bald_png, debug_out=out_dir / "contour_2d_debug.png")
    c3d = project_2d_contours_to_3d(c2d, tgt_v, tgt_f)

    # 2) Clean akane base, extend neck toward Hi3D collar, TPS + Hard Landmark Fit
    akane_raw = dict(np.load(ROOT / "data/archetypes/anime_akane.npz", allow_pickle=False))
    src_lm58 = akane_raw["landmarks"].astype(np.float32)
    akane_clean = strip_floating_skin_debris(akane_raw, min_comp_verts=30)
    akane_ext = extend_bottom_neck_loops(akane_clean, n_rings=6, ring_step=0.085, target_verts=tgt_v)

    fit_res = fit_multipart_archetype_to_target(
        akane_ext,
        tgt_v,
        tgt_f,
        target_landmarks=tgt_lm,
        n_iters=6,
        src_landmarks_58=src_lm58,
        tgt_landmarks_58=c3d["landmarks_58"],
        drop_base_brow_lash=True,
    )
    print("C-Pilot Fit Metrics:", json.dumps(fit_res["metrics"], indent=2))

    # 3) Build parametric Eyebrow & Eyelash quad cards directly from Tatsumaki's 3D contours
    skin_v_fit, _, skin_gidx = _extract_submesh(fit_res["vertices"], fit_res["faces"], fit_res["face_parts"], 0)
    skin_d_fit = fit_res["expr_deltas"][:, skin_gidx, :]
    cards = generate_facial_cards_from_contours(c3d, skin_v_fit, skin_d_fit)

    # 4) Unwrap Skin/Oral via UV v3 + build 19-bone rig
    asm_npz = out_dir / "tatsumaki_c_pilot_base_parts.npz"
    np.savez_compressed(
        asm_npz,
        vertices=fit_res["vertices"],
        faces=fit_res["faces"],
        face_parts=fit_res["face_parts"],
    )
    seams, _ = predict_skin_uv_seams(UV_CKPT_V3, fit_res["vertices"], fit_res["faces"], fit_res["face_parts"])
    uv_dir = out_dir / "uv"
    uv_stats = unwrap_mesh_with_blender(fit_res["vertices"], fit_res["faces"], fit_res["face_parts"], seams, uv_dir, "tatsumaki_c_pilot", render_checker=True)
    uv_blend = uv_dir / "tatsumaki_c_pilot_uv.blend"

    rig_dir = out_dir / "rig"
    rig_stats = build_facial_rig_blender(asm_npz, rig_dir, "tatsumaki_c_pilot", uv_blend_path=uv_blend, render_poses=False)
    rigged_blend = Path(rig_stats["rigged_blend"])
    rig_lm_json = Path(rig_stats["landmarks_json"])

    # 5) Bake Inpainted Hybrid Skin Albedo + Emerald Eye + Face SDF
    tex_dir = out_dir / "texture"
    tex_info = bake_hybrid_anime_textures(
        uv_blend_path=uv_blend,
        front_image_path=bald_png,
        out_dir=tex_dir,
        stem="tatsumaki_c_pilot",
        landmarks_json=rig_lm_json,
        tex_size=1024,
        inpaint_mask_2d=c2d["skin_inpaint_mask"],
    )
    # Overwrite cropped eye texture with contour-aligned left eye crop
    c2d["eye_crop"].save(tex_info["eye_albedo_png"])

    _assemble_rig_and_cards_blender(
        uv_blend=uv_blend,
        rigged_blend=rigged_blend,
        fitted_verts=fit_res["vertices"],
        fitted_deltas=fit_res["expr_deltas"],
        brow_card=cards["eyebrow"],
        lash_card=cards["eyelash"],
        brow_col_rgb=tuple(tex_info["brow_col"]),
        tmp_dir=tmp_dir,
    )

    final_stats = apply_textures_and_render_blender(
        rigged_blend_path=rigged_blend,
        tex_info=tex_info,
        out_dir=tex_dir,
        stem="tatsumaki_c_pilot",
    )

    # 6) Attach HairDeck green hair cards onto Head bone
    hair_dir = out_dir / "with_hair"
    hair_stats = assemble_head_with_hair(
        head_blend=Path(final_stats["final_blend"]),
        hair_glb=ROOT / "runs/tatsumaki_e2e/hairdeck/hair_cards_00001_.glb",
        landmarks_json=rig_lm_json,
        out_dir=hair_dir,
        stem="tatsumaki_c_pilot_hair",
    )

    # 7) Render C-Pilot shots + crop comparison reference tiles
    cp_shots = _render_c_pilot_shots(Path(final_stats["final_blend"]), Path(hair_stats["out_blend"]), out_dir)

    v2_cmp = Image.open(ROOT / "runs/tatsumaki_e2e/tatsumaki_v2_compare_sheet.png").convert("RGB")
    v2_hp_tile = v2_cmp.crop((256, 0, 512, 256))
    v2_tex_tile = v2_cmp.crop((256, 256, 512, 512))
    old_p1 = Image.open(ROOT / "runs/phase1_tatsumaki/tatsumaki_phase1_audit_sheet.png").convert("RGB")
    old_p1_tile = old_p1.crop((0, 512, 256, 768))  # Textured Front of Old Phase 1

    sheet = Image.new("RGB", (5 * 256, 3 * 256), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)

    # Row 1: v2 Hi3D HP | v2 Textured (1-Part Best) | Old Phase 1 (akane look) | C-Pilot Quad Wire (Snapped) | C-Pilot 6-Parts
    _paste_labeled(sheet, draw, 0, 0, v2_hp_tile, "v2 Hi3D HP")
    _paste_labeled(sheet, draw, 1, 0, v2_tex_tile, "v2 Textured (1-Part Best)")
    _paste_labeled(sheet, draw, 2, 0, old_p1_tile, "Old Phase 1 (akane look)")
    _paste_labeled(sheet, draw, 3, 0, Image.open(cp_shots["cp_wire"]), "C-Pilot Quad Wire (Snapped)")
    _paste_labeled(sheet, draw, 4, 0, Image.open(cp_shots["cp_parts"]), "C-Pilot 6-Parts (S/E/Br/La/O)")

    # Row 2: Neutral | Blink (Lashes Close!) | LookLeft | LookRight | JawOpen
    _paste_labeled(sheet, draw, 0, 1, Image.open(cp_shots["pose_neutral"]), "Neutral (Inpainted Skin)")
    _paste_labeled(sheet, draw, 1, 1, Image.open(cp_shots["pose_blink"]), "Blink (Lashes Close!)")
    _paste_labeled(sheet, draw, 2, 1, Image.open(cp_shots["pose_lookleft"]), "LookLeft (Real Gaze)")
    _paste_labeled(sheet, draw, 3, 1, Image.open(cp_shots["pose_lookright"]), "LookRight (Real Gaze)")
    _paste_labeled(sheet, draw, 4, 1, Image.open(cp_shots["pose_jawopen"]), "JawOpen (Oral Cavity)")

    # Row 3: Textured Front | Textured 3/4 | SDF Cel +45 | With HairDeck Front | With HairDeck 3/4
    _paste_labeled(sheet, draw, 0, 2, Image.open(final_stats["final_front_png"]), "Textured Front")
    _paste_labeled(sheet, draw, 1, 2, Image.open(final_stats["final_3q_png"]), "Textured 3/4")
    _paste_labeled(sheet, draw, 2, 2, Image.open(final_stats["sdf_L45_png"]), "SDF Cel +45")
    _paste_labeled(sheet, draw, 3, 2, Image.open(cp_shots["hair_front"]), "With HairDeck Front")
    _paste_labeled(sheet, draw, 4, 2, Image.open(cp_shots["hair_3q"]), "With HairDeck 3/4")

    sheet_p = out_dir / "tatsumaki_c_pilot_sheet.png"
    sheet.save(sheet_p)

    summary = {
        "fit_metrics": fit_res["metrics"],
        "card_counts": {
            "eyebrow_quads": int(len(cards["eyebrow"]["faces"])),
            "eyelash_quads": int(len(cards["eyelash"]["faces"])),
        },
        "uv_stats": uv_stats,
        "texture_palette": tex_info,
        "final_stats": final_stats,
        "hair_stats": hair_stats,
        "contour_debug_png": str((out_dir / "contour_2d_debug.png").resolve()),
        "pilot_sheet_png": str(sheet_p.resolve()),
    }
    sum_p = out_dir / "c_pilot_summary.json"
    sum_p.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("Saved C-Pilot Sheet:", sheet_p)
    print("Saved Summary:", sum_p)


if __name__ == "__main__":
    main()
