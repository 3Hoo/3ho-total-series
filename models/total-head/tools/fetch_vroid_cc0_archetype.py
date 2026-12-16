"""Fetch & verify CC0 VRoid official beta sample models from madjin/vrm-samples,
extract the cleanest multi-part bare head (Skin, Eye_L, Eye_R, Brow_Lash, Oral) + neck + UVs + Shape Keys,
save data/archetypes/vroid_cc0_base.{npz,blend}, and render runs/phase1_archetypes/vroid_cc0_vs_akane.png.
"""

from __future__ import annotations

import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

import numpy as np
import requests
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head.contracts import EXPR_CHANNELS, fit_canonical_box  # noqa: E402
from total_head.geometry import compute_vertex_normals, extract_edges_from_faces, padded_quads_to_tris  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
RAW_DIR = ROOT / "data/raw/vroid_cc0"
ARCH_DIR = ROOT / "data/archetypes"
CMP_DIR = ROOT / "runs/phase1_archetypes"

VROID_URLS = {
    "Vita": "https://raw.githubusercontent.com/madjin/vrm-samples/master/vroid/beta/Vita.vrm",
    "Sendagaya_Shino": "https://raw.githubusercontent.com/madjin/vrm-samples/master/vroid/beta/Sendagaya_Shino.vrm",
    "Victoria_Rubin": "https://raw.githubusercontent.com/madjin/vrm-samples/master/vroid/beta/Victoria_Rubin.vrm",
}


def verify_vrm_cc0_license(vrm_path: Path) -> Dict:
    buf = vrm_path.read_bytes()
    if len(buf) < 20 or buf[:4] != b"glTF":
        return {"ok": False, "reason": "not_glb"}
    clen, ctype = struct.unpack_from("<II", buf, 12)
    if ctype != 0x4E4F534A:
        return {"ok": False, "reason": "no_json_chunk"}
    gltf = json.loads(buf[20 : 20 + clen].decode("utf-8"))
    meta = gltf.get("extensions", {}).get("VRM", {}).get("meta", {})
    lic = str(meta.get("licenseName") or "").strip()
    comm = str(meta.get("commercialUssageName") or "").strip()
    other_url = str(meta.get("otherLicenseUrl") or "").strip()
    is_cc0 = lic.upper() in ("CC0", "CC0-1.0", "CC_0") and comm.lower() != "disallow"
    return {
        "ok": is_cc0,
        "title": str(meta.get("title") or vrm_path.stem),
        "author": str(meta.get("author") or ""),
        "licenseName": lic,
        "commercialUssageName": comm,
        "otherLicenseUrl": other_url,
    }


BLENDER_EXTRACT_VRM = r'''
import bpy, bmesh, json, math, sys
from pathlib import Path
import numpy as np
from mathutils import Matrix, Vector

cfg = json.loads(open(sys.argv[-1], "r", encoding="utf-8").read())
vrm_path = cfg["vrm_path"]
out_stage = Path(cfg["out_stage"])

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=vrm_path)

# Summarize objects for diagnostics
summary = []
face_o = None
body_o = None
for o in bpy.data.objects:
    if o.type != "MESH":
        continue
    mats = [m.name for m in o.data.materials]
    sks = [k.name for k in o.data.shape_keys.key_blocks] if o.data.shape_keys else []
    summary.append({"name": o.name, "V": len(o.data.vertices), "F": len(o.data.polygons), "mats": mats[:10], "sk": sks[:15]})
    if o.name.lower().startswith("face") or any("face" in m.lower() or "eyeball" in m.lower() or "iris" in m.lower() for m in mats):
        if face_o is None or len(o.data.polygons) > len(face_o.data.polygons):
            face_o = o
    if o.name.lower().startswith("body") or any("body_00" in m.lower() or "skin" in m.lower() for m in mats):
        if len(o.data.shape_keys.key_blocks) == 0 if o.data.shape_keys else True:
            if body_o is None or len(o.data.polygons) > len(body_o.data.polygons):
                body_o = o

if face_o is None:
    raise RuntimeError(f"No Face mesh found in {vrm_path}: {summary}")

# Measure world-space vertices of Face + optionally neck vertices from Body_00
bpy.ops.object.select_all(action="DESELECT")
face_o.select_set(True)
bpy.context.view_layer.objects.active = face_o
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

# Material classification for VRoid Face mesh
# VRoid mats typically contain: F00_000_00_Face_00_SKIN, EyeWhite, EyeIris, EyeHighlight, EyeExtra, FaceBrow, FaceEyelash, Eyeline, FaceMouth
def classify_mat(mname: str, cx: float) -> int:
    nm = mname.lower()
    if any(k in nm for k in ("highlight", "extra", "eyeextra", "shadow", "cornea")):
        return -1  # drop overlay shine cards that occlude iris or break single-layer clarity
    if any(k in nm for k in ("eyewhite", "iris", "eye_00", "eyeball", "sclera", "pupil")):
        return 1 if cx >= 0.0 else 2
    if any(k in nm for k in ("brow", "eyelash", "eyeline", "lash")):
        return 3
    if any(k in nm for k in ("mouth", "teeth", "tongue", "oral", "ear")):
        # Note: VRoid FaceEar is skin! Keep FaceMouth as oral (4), FaceEar as skin (0)
        if "ear" in nm:
            return 0
        return 4
    return 0

me = face_o.data
uv_layer = me.uv_layers.active.data if me.uv_layers.active else None

# Pre-extract Shape Key vertex deltas relative to Basis before bmesh edits
kbs = me.shape_keys.key_blocks if me.shape_keys else []
basis = np.array([v.co[:] for v in kbs[0].data], dtype=np.float32) if kbs else np.array([v.co[:] for v in me.vertices], dtype=np.float32)

def find_kb(patterns):
    for pat in patterns:
        for kb in kbs:
            if pat in kb.name.lower():
                return np.array([v.co[:] for v in kb.data], dtype=np.float32) - basis
    return np.zeros_like(basis)

delta_blink_l = find_kb(["eye_close_l", "blink_l", "fcl_eye_close_l"])
delta_blink_r = find_kb(["eye_close_r", "blink_r", "fcl_eye_close_r"])
delta_blink_both = find_kb(["eye_close", "blink", "fcl_eye_close"])
if np.abs(delta_blink_l).max() < 1e-5:
    delta_blink_l = np.where(basis[:, 0:1] >= 0.0, delta_blink_both, 0.0)
if np.abs(delta_blink_r).max() < 1e-5:
    delta_blink_r = np.where(basis[:, 0:1] < 0.0, delta_blink_both, 0.0)

delta_jaw = find_kb(["mth_a", "jaw", "mouth_a", "open"])
delta_smile_both = find_kb(["mth_joy", "smile", "mth_fun", "happy"])
delta_smile_l = np.where(basis[:, 0:1] >= 0.0, delta_smile_both, 0.0)
delta_smile_r = np.where(basis[:, 0:1] < 0.0, delta_smile_both, 0.0)
delta_brow_up = find_kb(["brw_fun", "brw_surprised", "brow_up", "brw_up"])

# Also crop neck skin from Body if Face stops high at chin/jaw
face_z_min = float(basis[:, 2].min())
face_z_max = float(basis[:, 2].max())
neck_pts = []
neck_polys = []
neck_uvs = []
if body_o is not None:
    bpy.ops.object.select_all(action="DESELECT")
    body_o.select_set(True)
    bpy.context.view_layer.objects.active = body_o
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bme = body_o.data
    buv = bme.uv_layers.active.data if bme.uv_layers.active else None
    neck_z_lo = face_z_min - 0.11
    neck_z_hi = face_z_min + 0.08
    # Keep skin faces of Body within cylindrical radius <= 0.085 and neck Z band (excludes arms/hair/cloth)
    keep_bf = []
    for p in bme.polygons:
        mname = bme.materials[p.material_index].name.lower() if p.material_index < len(bme.materials) else ""
        if not any(k in mname for k in ("body_00_skin", "skin")):
            continue
        if any(k in mname for k in ("cloth", "shirt", "sailor", "jacket", "tie", "ribbon")):
            continue
        vs = [bme.vertices[vi].co for vi in p.vertices]
        cz = sum(v.z for v in vs) / len(vs)
        cx = sum(v.x for v in vs) / len(vs)
        if neck_z_lo <= cz <= neck_z_hi and abs(cx) < 0.085:
            keep_bf.append(p)
    if keep_bf:
        uv_map = {}
        used_bv = sorted({vi for p in keep_bf for vi in p.vertices})
        bv_rm = {ov: i for i, ov in enumerate(used_bv)}
        neck_pts = [bme.vertices[ov].co[:] for ov in used_bv]
        for p in keep_bf:
            neck_polys.append([bv_rm[vi] for vi in p.vertices])
            if buv is not None:
                for vi, li in zip(p.vertices, p.loop_indices):
                    uv_map[bv_rm[vi]] = buv[li].uv[:]
        neck_uvs = [uv_map.get(i, (0.5, 0.5)) for i in range(len(neck_pts))]

# Build combined mesh with original Face quads/tris + Face UV + shape key attributes, rejoin tris cleanly via bmesh
bm = bmesh.new()
bm.from_mesh(me)
bm.verts.ensure_lookup_table()
bm.faces.ensure_lookup_table()

# Store per-vertex UVs from loop before join_triangles
v_uv = {}
if uv_layer is not None:
    for p in me.polygons:
        for vi, li in zip(p.vertices, p.loop_indices):
            if vi not in v_uv:
                v_uv[vi] = uv_layer[li].uv[:]

# Assign face part labels to bmesh faces and drop -1 highlight overlays
part_layer = bm.faces.layers.int.new("part_id")
drop_fs = []
for f in bm.faces:
    mname = me.materials[f.material_index].name if f.material_index < len(me.materials) else ""
    cx = float(sum(v.co.x for v in f.verts) / max(len(f.verts), 1))
    pid = classify_mat(mname, cx)
    if pid < 0:
        drop_fs.append(f)
    else:
        f[part_layer] = pid

if drop_fs:
    bmesh.ops.delete(bm, geom=drop_fs, context="FACES")

# Remove isolated unused vertices
unused_v = [v for v in bm.verts if len(v.link_faces) == 0]
if unused_v:
    bmesh.ops.delete(bm, geom=unused_v, context="VERTS")

bm.verts.ensure_lookup_table()
bm.faces.ensure_lookup_table()

# Add neck skin vertices & faces (part_id = 0) and close any tiny boundary mismatch cleanly (keep separate shell if needed)
old_count = len(bm.verts)
if neck_pts:
    new_bm_verts = [bm.verts.new(pt) for pt in neck_pts]
    for ni, uv_val in enumerate(neck_uvs):
        v_uv[old_count + ni] = uv_val
    for poly in neck_polys:
        try:
            nf = bm.faces.new([new_bm_verts[idx] for idx in poly])
            nf[part_layer] = 0
        except ValueError:
            pass
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()

# Rejoin triangles into clean quads ONLY within identical part_id!
# First temporarily map material_index = part_id so cmp_materials=True respects part boundaries!
for f in bm.faces:
    f.material_index = f[part_layer]

bmesh.ops.join_triangles(
    bm,
    faces=bm.faces[:],
    cmp_seam=False,
    cmp_sharp=False,
    cmp_uvs=False,
    cmp_vcols=False,
    cmp_materials=True,
    angle_face_threshold=1.05,
    angle_shape_threshold=1.05,
)
bm.verts.ensure_lookup_table()
bm.faces.ensure_lookup_table()

# Re-map vertex index -> original index for transferring Shape Key deltas & UVs
# Note: bm.verts retain original indices for surviving vertices (indices < old_count before new verts, but bmesh.delete shifts indices -> use integer custom layer!)
bm.free()

# Rebuild cleanly with vertex origin ID layer preserved BEFORE delete/join_triangles!
bm2 = bmesh.new()
bm2.from_mesh(me)
bm2.verts.ensure_lookup_table()
bm2.faces.ensure_lookup_table()
orig_id_layer = bm2.verts.layers.int.new("orig_id")
for i, v in enumerate(bm2.verts):
    v[orig_id_layer] = i
part_l2 = bm2.faces.layers.int.new("part_id")
drop2 = []
for f in bm2.faces:
    mname = me.materials[f.material_index].name if f.material_index < len(me.materials) else ""
    cx = float(sum(v.co.x for v in f.verts) / max(len(f.verts), 1))
    pid = classify_mat(mname, cx)
    if pid < 0:
        drop2.append(f)
    else:
        f[part_l2] = pid
if drop2:
    bmesh.ops.delete(bm2, geom=drop2, context="FACES")
unused2 = [v for v in bm2.verts if len(v.link_faces) == 0]
if unused2:
    bmesh.ops.delete(bm2, geom=unused2, context="VERTS")
if neck_pts:
    nbv = [bm2.verts.new(pt) for pt in neck_pts]
    for v in nbv:
        v[orig_id_layer] = -1
    for poly in neck_polys:
        try:
            nf = bm2.faces.new([nbv[idx] for idx in poly])
            nf[part_l2] = 0
        except ValueError:
            pass
bm2.verts.ensure_lookup_table()
bm2.faces.ensure_lookup_table()
for f in bm2.faces:
    f.material_index = f[part_l2]
bmesh.ops.join_triangles(
    bm2, faces=bm2.faces[:], cmp_seam=False, cmp_sharp=False, cmp_uvs=False,
    cmp_vcols=False, cmp_materials=True, angle_face_threshold=1.05, angle_shape_threshold=1.05,
)
bm2.verts.ensure_lookup_table()
bm2.faces.ensure_lookup_table()

V = len(bm2.verts)
out_v = np.array([v.co[:] for v in bm2.verts], dtype=np.float32)
out_f = np.full((len(bm2.faces), 4), -1, dtype=np.int32)
out_fp = np.zeros(len(bm2.faces), dtype=np.uint8)
out_uv = np.zeros((V, 2), dtype=np.float32)
out_uv[:] = 0.5
orig_ids = np.array([v[orig_id_layer] for v in bm2.verts], dtype=np.int32)

uv_src = {}
if uv_layer is not None:
    for p in me.polygons:
        for vi, li in zip(p.vertices, p.loop_indices):
            if vi not in uv_src:
                uv_src[vi] = uv_layer[li].uv[:]

for i, oid in enumerate(orig_ids):
    if oid >= 0 and int(oid) in uv_src:
        out_uv[i] = uv_src[int(oid)]

for fi, f in enumerate(bm2.faces):
    vs = [v.index for v in f.verts]
    out_f[fi, :len(vs[:4])] = vs[:4]
    out_fp[fi] = int(f[part_l2])

# Remap vertex deltas + synthesize eyeball gaze deltas for Eye_L(1) and Eye_R(2)
deltas = np.zeros((10, V, 3), dtype=np.float32)
# Channel order: blink_l(0), blink_r(1), jaw_open(2), smile_l(3), smile_r(4), brow_up(5), look_left(6), look_right(7), look_up(8), look_down(9)
for i, oid in enumerate(orig_ids):
    if oid >= 0:
        deltas[0, i] = delta_blink_l[oid]
        deltas[1, i] = delta_blink_r[oid]
        deltas[2, i] = delta_jaw[oid]
        deltas[3, i] = delta_smile_l[oid]
        deltas[4, i] = delta_smile_r[oid]
        deltas[5, i] = delta_brow_up[oid]

# Synthesize true rigid rotation deltas on Eye_L(1) and Eye_R(2) (around orbital eye center)
def rot_z(pts, center, deg):
    th = math.radians(deg)
    c, s = math.cos(th), math.sin(th)
    rel = pts - center[None, :]
    x = rel[:, 0] * c - rel[:, 1] * s
    y = rel[:, 0] * s + rel[:, 1] * c
    return np.column_stack([x, y, rel[:, 2]]) + center[None, :] - pts

def rot_x(pts, center, deg):
    th = math.radians(deg)
    c, s = math.cos(th), math.sin(th)
    rel = pts - center[None, :]
    y = rel[:, 1] * c - rel[:, 2] * s
    z = rel[:, 1] * s + rel[:, 2] * c
    return np.column_stack([rel[:, 0], y, z]) + center[None, :] - pts

for pid in (1, 2):
    eye_fs = out_f[out_fp == pid]
    if len(eye_fs) == 0:
        continue
    e_vi = np.unique(eye_fs[eye_fs >= 0])
    pts = out_v[e_vi]
    # Center slightly behind front iris plane so curved VRoid iris sweeps left/right naturally inside socket
    ctr = np.array([pts[:, 0].mean(), pts[:, 1].max() + 0.014, pts[:, 2].mean()], dtype=np.float32)
    deltas[6, e_vi] = rot_z(pts, ctr, -14.0)  # LookLeft (+X in anatomical left)
    deltas[7, e_vi] = rot_z(pts, ctr, +14.0)  # LookRight
    deltas[8, e_vi] = rot_x(pts, ctr, -10.0)  # LookUp (+Z)
    deltas[9, e_vi] = rot_x(pts, ctr, +10.0)  # LookDown

bm2.free()

quads = int((out_f[:, 3] >= 0).sum())
np.savez_compressed(
    out_stage,
    vertices=out_v,
    faces=out_f,
    face_parts=out_fp,
    uv=out_uv,
    expr_deltas=deltas,
)
print("STAGE_DONE", json.dumps({
    "V": int(V),
    "F": int(len(out_f)),
    "quad_ratio": round(quads / max(len(out_f), 1), 4),
    "part_counts": {int(k): int(v) for k, v in zip(*np.unique(out_fp, return_counts=True))},
    "neck_verts_added": len(neck_pts),
    "kbs_found": [k.name for k in kbs[:12]],
}))
'''

BLENDER_CMP_RENDER = r'''
import bpy, json, math, sys
from pathlib import Path
import numpy as np
from mathutils import Vector

cfg = json.loads(open(sys.argv[-1], "r", encoding="utf-8").read())
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 16
sc.render.resolution_x = 256
sc.render.resolution_y = 256
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
for nm, loc, en in [("Key", (-1.8, -2.6, 1.8), 185.0), ("Fill", (2.0, -2.0, 0.6), 100.0), ("Rim", (0.0, 2.2, 1.6), 110.0)]:
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.2
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0, 0, 0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 50.0
cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o

def set_cam(yaw_deg):
    rad = math.radians(yaw_deg)
    cam_o.location = (3.25 * math.sin(rad), -3.25 * math.cos(rad), 0.05)
    cam_o.rotation_euler = (Vector((0, 0, 0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()

clay_mat = bpy.data.materials.new("Clay"); clay_mat.use_nodes = True
clay_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.85, 0.83, 0.81, 1.0)
wire_mat = bpy.data.materials.new("Wire"); wire_mat.use_nodes = True
wire_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.04, 0.05, 0.07, 1.0)
part_defs = [
    (0, "Skin", (0.89, 0.78, 0.71, 1.0)),
    (1, "Eye_L", (0.20, 0.54, 0.92, 1.0)),
    (2, "Eye_R", (0.20, 0.54, 0.92, 1.0)),
    (3, "Brow_Lash", (0.12, 0.72, 0.44, 1.0)),
    (4, "Oral", (0.78, 0.25, 0.28, 1.0)),
]
part_mats = {}
for pid, pname, col in part_defs:
    m = bpy.data.materials.new(pname + "_Mat"); m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = col
    part_mats[pid] = m

for job in cfg["jobs"]:
    sdir = Path(job["shots_dir"]); sdir.mkdir(parents=True, exist_ok=True)
    pd = np.load(job["npz"], allow_pickle=False)
    verts = pd["vertices"].astype(np.float32)
    faces = pd["faces"]
    fp = pd["face_parts"].astype(np.int32)
    deltas = pd["expr_deltas"].astype(np.float32)

    objs = []
    # Map part vertices cleanly back to global vertices for morph updates
    for pid, pname, _ in part_defs:
        mask = fp == pid
        if not mask.any():
            continue
        sub_f = faces[mask]
        used_v = np.unique(sub_f[sub_f >= 0])
        rm = {int(ov): i for i, ov in enumerate(used_v)}
        polys = [[rm[int(x)] for x in f if x >= 0] for f in sub_f]
        me = bpy.data.meshes.new(pname)
        me.from_pydata(verts[used_v].tolist(), [], polys)
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        o = bpy.data.objects.new(pname, me); sc.collection.objects.link(o)
        objs.append((pid, o, used_v))

    def apply_pose(d_arr):
        for _, o, uv in objs:
            pts = verts[uv] + d_arr[uv]
            for i, v in enumerate(o.data.vertices):
                v.co = Vector(pts[i].tolist())
            o.data.update()

    # 0: Front Clay
    for _, o, _ in objs:
        o.data.materials.clear(); o.data.materials.append(clay_mat)
    set_cam(0.0); sc.render.filepath = str(sdir / "Front.png"); bpy.ops.render.render(write_still=True)

    # 1: Wire Front
    mods = []
    for _, o, _ in objs:
        o.data.materials.append(wire_mat)
        m = o.modifiers.new("Wire", "WIREFRAME"); m.thickness = 0.0032; m.use_replace = False
        m.material_offset = len(o.data.materials) - 1; mods.append((o, m))
    sc.render.filepath = str(sdir / "Wire.png"); bpy.ops.render.render(write_still=True)
    for o, m in mods:
        o.modifiers.remove(m); o.data.materials.pop()

    # 2..6: Parts, Blink, GazeL, JawOpen, Side/Neck (all in Parts colors)
    for pid, o, _ in objs:
        o.data.materials.clear(); o.data.materials.append(part_mats.get(pid, part_mats[0]))

    set_cam(0.0); sc.render.filepath = str(sdir / "Parts.png"); bpy.ops.render.render(write_still=True)
    apply_pose(deltas[0] + deltas[1]); sc.render.filepath = str(sdir / "Blink.png"); bpy.ops.render.render(write_still=True)
    apply_pose(deltas[6]); sc.render.filepath = str(sdir / "GazeL.png"); bpy.ops.render.render(write_still=True)
    apply_pose(deltas[2]); set_cam(18.0); sc.render.filepath = str(sdir / "JawOpen.png"); bpy.ops.render.render(write_still=True)
    apply_pose(np.zeros_like(deltas[0])); set_cam(68.0); sc.render.filepath = str(sdir / "SideNeck.png"); bpy.ops.render.render(write_still=True)

    if job.get("save_blend"):
        apply_pose(np.zeros_like(deltas[0]))
        bpy.ops.wm.save_as_mainfile(filepath=job["save_blend"])

    for _, o, _ in objs:
        me = o.data; bpy.data.objects.remove(o, do_unlink=True); bpy.data.meshes.remove(me)
'''


def _canonicalize_and_build_archetype(stage_npz: Path, out_npz: Path) -> Dict:
    d = np.load(stage_npz, allow_pickle=False)
    v_raw = d["vertices"].astype(np.float32)
    f = d["faces"].astype(np.int32)
    fp = d["face_parts"].astype(np.uint8)
    uv = d["uv"].astype(np.float32)
    deltas_raw = d["expr_deltas"].astype(np.float32)

    box = fit_canonical_box(v_raw, margin=1.05)
    v_can = box.to_canonical(v_raw).astype(np.float32)
    deltas_can = (deltas_raw / np.float32(box.scale)).astype(np.float32)

    tris = padded_quads_to_tris(f)
    edges = extract_edges_from_faces(f)
    normals = compute_vertex_normals(v_can, tris)

    vert_parts = np.zeros(len(v_can), dtype=np.uint8)
    # Assign vertex parts cleanly with higher-ID parts taking priority for shared verts
    for pid in (0, 4, 3, 2, 1):
        sub = f[fp == pid]
        if len(sub):
            vert_parts[np.unique(sub[sub >= 0])] = pid

    np.savez_compressed(
        out_npz,
        archetype_id=np.asarray(0, dtype=np.int32),
        vertices=v_can,
        normals=normals,
        faces=f,
        tris=tris,
        edges=edges,
        uv=uv,
        face_parts=fp,
        vert_parts=vert_parts,
        expr_deltas=deltas_can,
        box_center=box.center,
        box_scale=np.asarray(box.scale, dtype=np.float32),
    )

    quads = int((f[:, 3] >= 0).sum())
    u, c = np.unique(fp, return_counts=True)
    return {
        "V": int(len(v_can)),
        "F": int(len(f)),
        "quad_ratio": round(quads / max(len(f), 1), 4),
        "parts": {int(k): int(val) for k, val in zip(u.tolist(), c.tolist())},
        "expr_max": [round(float(np.abs(deltas_can[i]).max()), 4) for i in range(10)],
    }


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    ARCH_DIR.mkdir(parents=True, exist_ok=True)
    CMP_DIR.mkdir(parents=True, exist_ok=True)

    verified: Dict[str, Dict] = {}
    for name, url in VROID_URLS.items():
        dst = RAW_DIR / f"{name}.vrm"
        if not dst.exists() or dst.stat().st_size < 1024:
            print(f"Downloading {name}.vrm...")
            r = requests.get(url, timeout=60)
            r.raise_for_status()
            dst.write_bytes(r.content)
        lic_info = verify_vrm_cc0_license(dst)
        print(f"License check {name}: {lic_info}")
        if lic_info.get("ok"):
            verified[name] = {"path": dst, **lic_info}

    if not verified:
        raise RuntimeError("No verified CC0 VRM found!")

    tmp_dir = Path(tempfile.mkdtemp(prefix="vroid_cc0_"))
    ext_py = tmp_dir / "ext.py"
    ext_py.write_text(BLENDER_EXTRACT_VRM, encoding="utf-8")

    candidates: List[Dict] = []
    for name, meta in verified.items():
        st_p = tmp_dir / f"{name}_stage.npz"
        cfg_p = tmp_dir / f"{name}_cfg.json"
        cfg_p.write_text(json.dumps({"vrm_path": str(meta["path"]), "out_stage": str(st_p)}), encoding="utf-8")
        out = subprocess.run(
            [str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(ext_py), "--", str(cfg_p)],
            capture_output=True, text=True, check=True,
        )
        can_p = tmp_dir / f"{name}_canon.npz"
        stats = _canonicalize_and_build_archetype(st_p, can_p)
        print(f"Extracted {name}: {stats}")
        candidates.append({"name": name, "meta": {k: str(v) for k, v in meta.items()}, "canon_npz": str(can_p), **stats})

    # Rank by: all 5 parts present + highest quad_ratio + cleanest face count
    def _rank(c):
        pts = c["parts"]
        all5 = int(all(pid in pts for pid in (0, 1, 2, 3, 4)))
        blink_ok = int(c["expr_max"][0] > 0.005 and c["expr_max"][1] > 0.005)
        jaw_ok = int(c["expr_max"][2] > 0.005)
        return (all5, blink_ok, jaw_ok, c["quad_ratio"], c["F"])

    best = max(candidates, key=_rank)
    out_npz = ARCH_DIR / "vroid_cc0_base.npz"
    out_blend = ARCH_DIR / "vroid_cc0_base.blend"
    Path(out_npz).write_bytes(Path(best["canon_npz"]).read_bytes())
    print(f"Selected Gold CC0 VRoid base: {best['name']} -> {out_npz}")

    # Render comparison strip: vroid_cc0_base vs anime_akane across 7 views
    akane_npz = ARCH_DIR / "anime_akane.npz"
    cmp_py = tmp_dir / "cmp.py"
    cmp_py.write_text(BLENDER_CMP_RENDER, encoding="utf-8")
    jobs = [
        {"id": f"vroid_cc0 ({best['name']})", "npz": str(out_npz), "shots_dir": str(tmp_dir / "s_vr"), "save_blend": str(out_blend), "stats": best},
    ]
    if akane_npz.exists():
        ak_d = np.load(akane_npz, allow_pickle=False)
        ak_stats = {
            "V": int(len(ak_d["vertices"])),
            "F": int(len(ak_d["faces"])),
            "quad_ratio": round(float((ak_d["faces"][:, 3] >= 0).mean()), 4),
            "parts": {int(k): int(v) for k, v in zip(*np.unique(ak_d["face_parts"], return_counts=True))},
        }
        jobs.append({"id": "anime_akane (CC0)", "npz": str(akane_npz), "shots_dir": str(tmp_dir / "s_ak"), "stats": ak_stats})

    cmp_cfg = tmp_dir / "cmp_cfg.json"
    cmp_cfg.write_text(json.dumps({"jobs": jobs}), encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(cmp_py), "--", str(cmp_cfg)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )

    cols = ["Front", "Wire", "Parts", "Blink", "GazeL", "JawOpen", "SideNeck"]
    row_h = 28 + 256
    sheet = Image.new("RGB", (len(cols) * 256, len(jobs) * row_h), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)
    for r_i, job in enumerate(jobs):
        y0 = r_i * row_h
        st = job["stats"]
        draw.rectangle([0, y0, len(cols) * 256, y0 + 27], fill=(28, 32, 38))
        draw.text((8, y0 + 7), f"{job['id']} | V={st['V']} F={st['F']} Q={st['quad_ratio']:.2f} | parts={st['parts']}", fill=(235, 240, 245))
        for c_i, cn in enumerate(cols):
            im = Image.open(Path(job["shots_dir"]) / f"{cn}.png").convert("RGB")
            x, y = c_i * 256, y0 + 28
            sheet.paste(im, (x, y))
            draw.rectangle([x + 4, y + 4, x + 115, y + 20], fill=(0, 0, 0))
            draw.text((x + 8, y + 6), cn, fill=(220, 225, 230))

    sheet_p = CMP_DIR / "vroid_cc0_vs_akane.png"
    sheet.save(sheet_p)
    (CMP_DIR / "vroid_cc0_summary.json").write_text(json.dumps({"best": best, "all_candidates": candidates}, indent=2), encoding="utf-8")
    print("Saved comparison sheet:", sheet_p)


if __name__ == "__main__":
    main()
