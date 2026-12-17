"""Multi-part TotalHead + TotalBody character assembly (7 separated parts, 0.0 mm neck lock, strict clash proof)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

import numpy as np

from total_body.contracts import (
    CANONICAL_HEAD_CONTROLS_18,
    REQUIRED_BODY_TEXTURES_BY_TRACK,
    REQUIRED_HEAD_TEXTURES_CORE,
    SCHEMA_CHARACTER_ASSET,
    SCHEMA_CHARACTER_BINDINGS,
    CharacterAssemblyConfig,
    atomic_write_json,
    extract_glb_world_aabb_m,
    validate_character_asset_manifest,
    validate_verified_body_bundle,
    validate_verified_head_bundle,
)
from total_body.ue59_verify_body import _inspect_character_glb_skin_material
from total_core.paths import resolve_clash_check_py, to_repo_relative_posix
from total_core.sockets import (
    _require_strict_int,
    canonical_frame_dict,
    compute_canonical_normalization,
    resolve_neck_socket_from_manifest,
)

CLASH_CHECK_PY = resolve_clash_check_py()


def validate_character_clash_report(
    clash_doc: dict[str, Any],
    expected_parts_list: list[str],
    hair_mode: str,
) -> tuple[bool, bool, set[tuple[str, str]]]:
    """Strictly validates clash_check.py JSON output and supplemental coverage without dropping malformed pairs."""
    if not isinstance(clash_doc, dict):
        return False, False, set()
    req_keys = ("pass", "checked_objects", "rest_pairs_ignored", "actions_checked", "clash_count", "clashes")
    if not all(k in clash_doc for k in req_keys):
        return False, False, set()
    if not isinstance(clash_doc["pass"], bool):
        return False, False, set()
    checked_objs = clash_doc["checked_objects"]
    if not isinstance(checked_objs, list) or not all(isinstance(x, str) for x in checked_objs):
        return False, False, set()
    if sorted(checked_objs) != sorted(expected_parts_list):
        return False, False, set()
    clashes = clash_doc["clashes"]
    if not isinstance(clashes, list) or not all(isinstance(item, dict) for item in clashes):
        return False, False, set()
    try:
        clash_count = _require_strict_int(clash_doc["clash_count"], "clash_count")
    except ValueError:
        return False, False, set()
    if clash_count < 0 or clash_count != len(clashes):
        return False, False, set()

    actions = clash_doc["actions_checked"]
    if not isinstance(actions, list) or not actions:
        return False, False, set()
    matched_rom = False
    for act in actions:
        if not isinstance(act, dict):
            return False, False, set()
        aname = act.get("name")
        if not isinstance(aname, str) or not aname.strip():
            return False, False, set()
        try:
            fs = _require_strict_int(act.get("frame_start"), "frame_start")
            fe = _require_strict_int(act.get("frame_end"), "frame_end")
            sm = _require_strict_int(act.get("sampled"), "sampled")
        except ValueError:
            return False, False, set()
        if fs < 0 or fe < fs or sm < 1:
            return False, False, set()
        if aname == "Character_ROM_And_Expressions" and fs == 0 and fe == 71 and sm == 72:
            matched_rom = True
    if not matched_rom:
        return False, False, set()

    raw_ignored = clash_doc["rest_pairs_ignored"]
    if not isinstance(raw_ignored, list):
        return False, False, set()
    expected_part_set = set(expected_parts_list)
    ignored_pairs_norm: set[tuple[str, str]] = set()
    for pair in raw_ignored:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            return False, False, set()
        a, b = pair[0], pair[1]
        if not isinstance(a, str) or not isinstance(b, str) or a == b:
            return False, False, set()
        if a not in expected_part_set or b not in expected_part_set:
            return False, False, set()
        ignored_pairs_norm.add((a, b) if a < b else (b, a))

    allowed_supplemental_pairs = {("Body", "Skin")} | ({("Hair", "Skin")} if hair_mode != "none" else set())
    covered = ignored_pairs_norm.issubset(allowed_supplemental_pairs)
    return True, covered, ignored_pairs_norm


def assemble_total_character(cfg: CharacterAssemblyConfig) -> dict[str, Any]:
    """Assembles a verified TotalBody + TotalHead deliverable pair into a unified 6/7-part UE5 character."""
    body_dir = Path(cfg.body_dir).resolve()
    head_dir = Path(cfg.head_dir).resolve()
    out_dir = Path(cfg.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = out_dir / "_asm_work"
    work_dir.mkdir(parents=True, exist_ok=True)

    # Fail-closed verification of both input deliverables (schemas, passed reports, SHA-256 hashes, licenses)
    # BEFORE copying any textures or opening Blender files.
    body_asset, body_bindings, _ = validate_verified_body_bundle(
        body_dir, strict_production_license=cfg.strict_production_license
    )
    head_asset, head_bindings, _, head_lic_info = validate_verified_head_bundle(
        head_dir, cfg.head_license, strict_production_license=cfg.strict_production_license
    )
    body_license = str(body_asset["source_license"])
    hair_mode = str(head_asset.get("hair_mode", "auto_hairdeck"))
    expected_parts_list = (
        ["Body", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral", "Skin"]
        if hair_mode == "none"
        else ["Body", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Hair", "Oral", "Skin"]
    )
    expected_controls = list(CANONICAL_HEAD_CONTROLS_18)
    if list(head_bindings.get("controls", ())) != expected_controls or list(head_asset.get("controls", ())) != expected_controls:
        raise ValueError("TotalHead controls do not match canonical 18-channel contract")

    _, b_sock, b_neck_w, _ = resolve_neck_socket_from_manifest(body_asset)
    _, h_sock, _, _ = resolve_neck_socket_from_manifest(head_asset)
    n_body = int(b_sock["vertex_count"])
    n_head = int(h_sock["vertex_count"])
    if n_body != n_head:
        raise ValueError(f"Neck socket vertex count mismatch: body={n_body} vs head={n_head}")

    body_track = str(body_bindings.get("material_track", body_asset.get("material_track", "npr_anime")))
    body_tex_list = tuple(
        dict.fromkeys([*REQUIRED_BODY_TEXTURES_BY_TRACK[body_track], *body_bindings.get("textures", {}).keys()])
    )
    req_head_core = (
        REQUIRED_HEAD_TEXTURES_CORE
        if hair_mode == "none"
        else (*REQUIRED_HEAD_TEXTURES_CORE, "Hair.png")
    )
    head_tex_list = tuple(dict.fromkeys([*req_head_core, *head_bindings.get("textures", {}).keys()]))
    for fname in body_tex_list:
        if not (body_dir / fname).is_file():
            raise FileNotFoundError(f"Missing required TotalBody texture: {body_dir / fname}")
    for fname in head_tex_list:
        if not (head_dir / fname).is_file():
            raise FileNotFoundError(f"Missing required TotalHead texture: {head_dir / fname}")

    if body_track != "pbr_realistic":
        (out_dir / "ORM.png").unlink(missing_ok=True)
        (out_dir / "Metallic.png").unlink(missing_ok=True)
        (out_dir / "Roughness.png").unlink(missing_ok=True)
    if hair_mode == "none":
        (out_dir / "Hair.png").unlink(missing_ok=True)
    character_textures: dict[str, str] = {}
    for fname in body_tex_list:
        dst_name = "Body_ILM_Mask_Map.png" if fname == "ILM_Mask_Map.png" else fname
        shutil.copyfile(body_dir / fname, out_dir / dst_name)
        character_textures[dst_name] = str(body_bindings.get("textures", {}).get(fname, "Non-Color"))
    for fname in head_tex_list:
        shutil.copyfile(head_dir / fname, out_dir / fname)
        character_textures[fname] = str(head_bindings.get("textures", {}).get(fname, "sRGB"))

    asm_script = r'''
import json
import math
import sys
from pathlib import Path
import bpy
from mathutils import Euler, Matrix, Vector
from mathutils.bvhtree import BVHTree
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1 :]
body_blend = Path(argv[0])
head_blend = Path(argv[1])
body_neck_coords = np.asarray(json.loads(argv[2]), dtype=np.float64)
expected_controls = list(json.loads(argv[3]))
out_dir = Path(argv[4])
out_report = Path(argv[5])

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.preferences.filepaths.save_version = 0
bpy.ops.wm.open_mainfile(filepath=str(body_blend))
scene = bpy.context.scene
scene.frame_set(0)
bpy.context.view_layer.update()

body_arm = bpy.data.objects["RIG_TotalBody"]
body_arm.name = "RIG_TotalCharacter"
body_arm.data.name = "RIG_TotalCharacter"
body_mesh = bpy.data.objects["Body"]

for pb in body_arm.pose.bones:
    pb.location = (0.0, 0.0, 0.0)
    pb.rotation_euler = (0.0, 0.0, 0.0)
    pb.scale = (1.0, 1.0, 1.0)
bpy.context.view_layer.update()

with bpy.data.libraries.load(str(head_blend), link=False) as (data_from, data_to):
    data_to.objects = list(data_from.objects)

appended_objs = []
for obj in data_to.objects:
    if obj is not None:
        bpy.context.collection.objects.link(obj)
        appended_objs.append(obj)
bpy.context.view_layer.update()

head_arm = next(o for o in appended_objs if o.type == "ARMATURE")
head_meshes = [o for o in appended_objs if o.type == "MESH"]
head_skin = next(o for o in head_meshes if o.name.startswith("Skin"))
head_empties = [o for o in appended_objs if o.type == "EMPTY"]

skin_v_w = np.array([(head_skin.matrix_world @ v.co)[:] for v in head_skin.data.vertices], dtype=np.float64)
ec = {}
for p in head_skin.data.polygons:
    vs = list(p.vertices)
    for k in range(len(vs)):
        a, b = vs[k], vs[(k + 1) % len(vs)]
        key = (a, b) if a < b else (b, a)
        ec[key] = ec.get(key, 0) + 1
b_verts = sorted({u for (a, b), c in ec.items() if c == 1 for u in (a, b)})
b_pts = skin_v_w[b_verts]
z_cut = float(b_pts[:, 2].min()) + 0.032
head_neck_vids = [vid for vid in b_verts if skin_v_w[vid, 2] <= z_cut]
assert len(head_neck_vids) == len(body_neck_coords), f"Head neck ring len {len(head_neck_vids)} != {len(body_neck_coords)}"

head_neck_c = skin_v_w[head_neck_vids].mean(axis=0)
body_neck_c = body_neck_coords.mean(axis=0)
delta_t = Vector((body_neck_c - head_neck_c).tolist())

head_bone_specs = []
head_arm_mw = head_arm.matrix_world.copy()
for b in head_arm.data.bones:
    if b.name == "neck":
        continue
    h_w = (head_arm_mw @ b.head_local) + delta_t
    t_w = (head_arm_mw @ b.tail_local) + delta_t
    p_name = b.parent.name if b.parent else "neck_01"
    if p_name == "neck":
        p_name = "neck_01"
    head_bone_specs.append((b.name, p_name, h_w, t_w, bool(b.use_deform)))

bpy.context.view_layer.objects.active = body_arm
bpy.ops.object.mode_set(mode="EDIT")
eb_map = body_arm.data.edit_bones
for bname, pname, h_w, t_w, use_def in head_bone_specs:
    if bname == "head":
        eb_map["head"].head = h_w
        eb_map["head"].tail = t_w
        continue
    if bname in eb_map:
        continue
    eb = eb_map.new(bname)
    eb.head = h_w
    eb.tail = t_w if (t_w - h_w).length > 1.0e-4 else (h_w + Vector((0.0, 0.0, 0.02)))
    eb.use_deform = use_def
    if pname in eb_map:
        eb.parent = eb_map[pname]
        eb.use_connect = False
bpy.ops.object.mode_set(mode="OBJECT")

facial_props = []
for k in list(head_arm.keys()):
    if k.startswith("_"):
        continue
    val = head_arm[k]
    if isinstance(val, (int, float)):
        body_arm[k] = float(val)
        facial_props.append(str(k))

head_part_names = []
for hm in head_meshes:
    clean_name = hm.name.split(".")[0] if hm.name.split(".")[0] in ("Skin", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral", "Hair") else hm.name
    hm.name = clean_name
    head_part_names.append(hm.name)

    mw_target = Matrix.Translation(delta_t) @ hm.matrix_world
    me = hm.data
    if me.shape_keys and me.shape_keys.key_blocks:
        for kb in me.shape_keys.key_blocks:
            for pt in kb.data:
                pt.co = mw_target @ pt.co
        for v in me.vertices:
            v.co = mw_target @ v.co
    else:
        for v in me.vertices:
            v.co = mw_target @ v.co
    me.update()

    hm.parent = body_arm
    hm.matrix_world.identity()
    hm.matrix_parent_inverse.identity()
    hm.location = (0.0, 0.0, 0.0)
    hm.rotation_euler = (0.0, 0.0, 0.0)
    hm.scale = (1.0, 1.0, 1.0)

    for m in hm.modifiers:
        if m.type == "ARMATURE":
            m.object = body_arm

    vg_neck = hm.vertex_groups.get("neck")
    if vg_neck is not None:
        vg_neck.name = "neck_01"

    if me.shape_keys and me.shape_keys.animation_data:
        for fc in me.shape_keys.animation_data.drivers:
            for var in fc.driver.variables:
                for tgt in var.targets:
                    if tgt.id == head_arm:
                        tgt.id = body_arm

for emp in head_empties:
    if emp.name.startswith("SOCKET_Scalp"):
        emp.name = "SOCKET_Scalp"
        world_p = emp.matrix_world.translation + delta_t
        emp.parent = body_arm
        emp.parent_type = "BONE"
        emp.parent_bone = "head"
        bpy.context.view_layer.update()
        emp.matrix_world = Matrix.Translation(world_p)
    else:
        bpy.data.objects.remove(emp, do_unlink=True)
bpy.data.objects.remove(head_arm, do_unlink=True)
bpy.context.view_layer.update()

# Ensure exact topological vertex IDs exist on Head.Skin as _TH_VID for GLB round-trip bijection.
if head_skin.data.attributes.get("_TH_VID") is None:
    head_skin.data.attributes.new("_TH_VID", "FLOAT", "POINT").data.foreach_set(
        "value", np.arange(len(head_skin.data.vertices), dtype=np.float32)
    )

body_v_w = np.array([(body_mesh.matrix_world @ v.co)[:] for v in body_mesh.data.vertices], dtype=np.float64)
body_neck_vids = [int(np.argmin(np.linalg.norm(body_v_w - pt[None, :], axis=1))) for pt in body_neck_coords]
skin_v_now = np.array([v.co[:] for v in head_skin.data.vertices], dtype=np.float64)

pre_snap_residual_mm = 0.0
pair_map = []
used_b = set()
for h_vid in head_neck_vids:
    d_b = [float(np.linalg.norm(skin_v_now[h_vid] - body_v_w[b_vid])) for b_vid in body_neck_vids]
    bi_best = int(np.argmin(d_b))
    b_vid = body_neck_vids[bi_best]
    pre_snap_residual_mm = max(pre_snap_residual_mm, d_b[bi_best] * 1000.0)
    pair_map.append((h_vid, b_vid))
    used_b.add(b_vid)

assert len(used_b) == len(body_neck_vids), "Head<->Body neck socket bijection failed"

vg_n01_skin = head_skin.vertex_groups.get("neck_01") or head_skin.vertex_groups.new(name="neck_01")
for h_vid, b_vid in pair_map:
    tgt = Vector(body_v_w[b_vid].tolist())
    delta_v = tgt - head_skin.data.vertices[h_vid].co
    head_skin.data.vertices[h_vid].co = tgt
    if head_skin.data.shape_keys:
        for kb in head_skin.data.shape_keys.key_blocks:
            kb.data[h_vid].co = kb.data[h_vid].co + delta_v
    for vg in head_skin.vertex_groups:
        vg.remove([h_vid])
    vg_n01_skin.add([h_vid], 1.0, "REPLACE")
head_skin.data.update()

act = body_arm.animation_data.action
act.name = "Character_ROM_And_Expressions"
bpy.context.view_layer.objects.active = body_arm
bpy.ops.object.mode_set(mode="POSE")
for pb in body_arm.pose.bones:
    pb.rotation_mode = "XYZ"

def _prep_pose(frame: int):
    scene.frame_set(frame)
    for pb in body_arm.pose.bones:
        pb.location = (0.0, 0.0, 0.0)
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)

def _rot_world(bname: str, rx: float = 0.0, ry: float = 0.0, rz: float = 0.0):
    pb = body_arm.pose.bones.get(bname)
    if pb is None:
        return
    R_w = Euler((math.radians(rx), math.radians(ry), math.radians(rz)), "XYZ").to_matrix()
    B = pb.bone.matrix_local.to_3x3()
    pb.rotation_euler = (B.inverted() @ R_w @ B).to_euler("XYZ")

def _key_pose(frame: int):
    for pb in body_arm.pose.bones:
        pb.keyframe_insert(data_path="location", frame=frame)
        pb.keyframe_insert(data_path="rotation_euler", frame=frame)

_prep_pose(64)
_key_pose(64)
_prep_pose(67)
_rot_world("head", 6.0, 0.0, 16.0)
_key_pose(67)
_prep_pose(69)
_rot_world("head", -5.0, 0.0, -16.0)
_key_pose(69)
_prep_pose(71)
_key_pose(71)

bpy.ops.object.mode_set(mode="OBJECT")
scene.frame_start = 0
scene.frame_end = 71
scene.frame_set(0)
bpy.context.view_layer.update()

# Strict ALL-triangle non-incident Body <-> Head.Skin BVH check (skips ONLY triangles sharing a welded neck vertex pair)
# plus Hair <-> Skin posed delta sweep (0 new overlaps beyond rest scalp-card root contact).
neck_pair_set = {(b_vid, h_vid) for h_vid, b_vid in pair_map}
body_all_tris = [
    (vs[0], vs[k], vs[k + 1])
    for p in body_mesh.data.polygons
    for vs in [list(p.vertices)]
    for k in range(1, len(vs) - 1)
]
skin_all_tris = [
    (vs[0], vs[k], vs[k + 1])
    for p in head_skin.data.polygons
    for vs in [list(p.vertices)]
    for k in range(1, len(vs) - 1)
]
hair_obj = next((o for o in head_meshes if o.name == "Hair"), None)
hair_all_tris = (
    [
        (vs[0], vs[k], vs[k + 1])
        for p in hair_obj.data.polygons
        for vs in [list(p.vertices)]
        for k in range(1, len(vs) - 1)
    ]
    if hair_obj is not None
    else []
)

max_crack_mm = 0.0
nonseam_clash_frames = {}
hair_rest_skin_pairs = None
new_hair_skin_clashes = {}

def _eval_seam_and_bvh(tag: str, *, capture_hair_rest: bool = False):
    global max_crack_mm, hair_rest_skin_pairs
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    ev_b = body_mesh.evaluated_get(deps)
    me_b = ev_b.to_mesh()
    vb = np.array([(ev_b.matrix_world @ vt.co)[:] for vt in me_b.vertices], dtype=np.float64)
    ev_b.to_mesh_clear()

    ev_s = head_skin.evaluated_get(deps)
    me_s = ev_s.to_mesh()
    vs = np.array([(ev_s.matrix_world @ vt.co)[:] for vt in me_s.vertices], dtype=np.float64)
    ev_s.to_mesh_clear()

    for h_vid, b_vid in pair_map:
        crack = float(np.linalg.norm(vs[h_vid] - vb[b_vid]) * 1000.0)
        if crack > max_crack_mm:
            max_crack_mm = crack

    bvh_b = BVHTree.FromPolygons([Vector(p.tolist()) for p in vb], body_all_tris, all_triangles=True, epsilon=0.0)
    bvh_s = BVHTree.FromPolygons([Vector(p.tolist()) for p in vs], skin_all_tris, all_triangles=True, epsilon=0.0)
    bad_bs = 0
    for ti, tj in bvh_b.overlap(bvh_s):
        if any((bv, sv) in neck_pair_set for bv in body_all_tris[ti] for sv in skin_all_tris[tj]):
            continue
        bad_bs += 1
    if bad_bs > 0:
        nonseam_clash_frames[tag] = bad_bs

    if hair_obj is not None:
        ev_h = hair_obj.evaluated_get(deps)
        me_h = ev_h.to_mesh()
        vh = np.array([(ev_h.matrix_world @ vt.co)[:] for vt in me_h.vertices], dtype=np.float64)
        ev_h.to_mesh_clear()
        bvh_h = BVHTree.FromPolygons([Vector(p.tolist()) for p in vh], hair_all_tris, all_triangles=True, epsilon=0.0)
        ov_hs = set(bvh_h.overlap(bvh_s))
        if capture_hair_rest:
            hair_rest_skin_pairs = ov_hs
        elif hair_rest_skin_pairs is not None:
            new_hs = ov_hs - hair_rest_skin_pairs
            if new_hs:
                new_hair_skin_clashes[tag] = len(new_hs)

for fr in range(0, 72):
    scene.frame_set(fr)
    _eval_seam_and_bvh(f"frame_{fr}", capture_hair_rest=(fr == 0))

scene.frame_set(0)
for ctrl in expected_controls:
    for k in facial_props:
        body_arm[k] = 0.0
    if ctrl in body_arm:
        body_arm[ctrl] = 1.0
    _eval_seam_and_bvh(f"morph_{ctrl}")
for k in facial_props:
    body_arm[k] = 0.0
scene.frame_set(0)
bpy.context.view_layer.update()

# Compute combined character rest-pose AABB for reversible canonical [-1, 1]^3 normalization metadata.
all_pts = []
for obj_p in [body_mesh, *head_meshes]:
    mw_p = obj_p.matrix_world
    all_pts.append(np.array([(mw_p @ vt.co)[:] for vt in obj_p.data.vertices], dtype=np.float64))
all_pts_arr = np.vstack(all_pts)
aabb_min_m = [round(float(x), 6) for x in all_pts_arr.min(axis=0)]
aabb_max_m = [round(float(x), 6) for x in all_pts_arr.max(axis=0)]

# Rebuild head materials as glTF-2.0-compliant Principled BSDF wired directly to the actual sRGB albedo PNGs
# so character.glb exports Skin.png (never FaceSDF_Map) and matches MAT_Body lighting cleanly in Blender & glTF viewers.
if body_mesh.data.materials and body_mesh.data.materials[0] is not None:
    body_mesh.data.materials[0].name = "MAT_Body"

head_mat_specs = {
    "Skin": ("MAT_Head_Skin", "Skin.png", False, "BakeUV"),
    "Eye_L": ("MAT_Eye_L", "Eye_L.png", False, "BakeUV"),
    "Eye_R": ("MAT_Eye_R", "Eye_R.png", False, "BakeUV"),
    "Eyebrow_Eyelash": ("MAT_Eyebrow_Eyelash", "Eyebrow_Eyelash.png", True, "BakeUV"),
    "Oral": ("MAT_Oral", "Oral.png", False, "BakeUV"),
    "Hair": ("MAT_Hair", "Hair.png", False, "BakeUV"),
}

for hm in head_meshes:
    spec = head_mat_specs.get(hm.name)
    if spec is None:
        continue
    mname, tex_fname, use_alpha, pref_uv = spec
    tex_path = out_dir / tex_fname
    assert tex_path.is_file(), f"Missing head texture for GLB material binding: {tex_path}"

    old_mat = bpy.data.materials.get(mname)
    if old_mat is not None:
        bpy.data.materials.remove(old_mat, do_unlink=True)
    mat = bpy.data.materials.new(mname)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out_n = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.72
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.18
    nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])

    img = bpy.data.images.load(str(tex_path), check_existing=False)
    img.name = Path(tex_fname).stem
    img.colorspace_settings.name = "sRGB"
    img.pack()

    tex_n = nt.nodes.new("ShaderNodeTexImage")
    tex_n.image = img
    if pref_uv in hm.data.uv_layers:
        hm.data.uv_layers.active = hm.data.uv_layers[pref_uv]
        uv_n = nt.nodes.new("ShaderNodeUVMap")
        uv_n.uv_map = pref_uv
        nt.links.new(uv_n.outputs["UV"], tex_n.inputs["Vector"])
    nt.links.new(tex_n.outputs["Color"], bsdf.inputs["Base Color"])
    if use_alpha:
        nt.links.new(tex_n.outputs["Alpha"], bsdf.inputs["Alpha"])
        if hasattr(mat, "blend_method"):
            mat.blend_method = "CLIP"
        if hasattr(mat, "alpha_threshold"):
            mat.alpha_threshold = 0.5

    hm.data.materials.clear()
    hm.data.materials.append(mat)

for img in list(bpy.data.images):
    if img.users == 0:
        bpy.data.images.remove(img)
    else:
        try:
            if not img.packed_file and img.filepath:
                img.pack()
        except Exception:
            pass

char_blend = out_dir / "character.blend"
char_glb = out_dir / "character.glb"
bpy.ops.wm.save_as_mainfile(filepath=str(char_blend))
bpy.ops.export_scene.gltf(
    filepath=str(char_glb),
    export_format="GLB",
    export_yup=True,
    export_apply=False,
    export_animations=True,
    export_skins=True,
    export_morph=True,
    export_normals=True,
    export_texcoords=True,
    export_attributes=True,
    export_materials="EXPORT",
    export_extras=True,
)

all_parts = sorted(["Body", *head_part_names])
rep = {
    "parts": all_parts,
    "part_count": len(all_parts),
    "bone_count": len(body_arm.data.bones),
    "facial_morph_controls": facial_props,
    "neck_vertex_count": len(pair_map),
    "neck_pair_cids": [[int(b_vid), int(h_vid)] for h_vid, b_vid in pair_map],
    "pre_snap_neck_residual_mm": round(pre_snap_residual_mm, 5),
    "max_posed_neck_crack_mm": round(max_crack_mm, 6),
    "nonseam_body_skin_clashes": nonseam_clash_frames,
    "hair_rest_skin_attachment_pairs": len(hair_rest_skin_pairs) if hair_rest_skin_pairs is not None else 0,
    "new_hair_skin_clashes": new_hair_skin_clashes,
    "frames_checked": 72,
    "morphs_checked": len(expected_controls),
    "scale_is_one": all(max(abs(s - 1.0) for s in o.scale) < 1e-5 for o in [body_arm, body_mesh, *head_meshes]),
    "aabb_min_m": aabb_min_m,
    "aabb_max_m": aabb_max_m,
}
out_report.write_text(json.dumps(rep, indent=2), encoding="utf-8")
'''

    asm_py = work_dir / "_assemble_char.py"
    asm_rep_json = work_dir / "asm_report.json"
    asm_py.write_text(asm_script, encoding="utf-8")
    env = dict(
        os.environ,
        BLENDER_USER_RESOURCES=str(work_dir / "blender_cpu"),
        BLENDER_USER_EXTENSIONS=str(work_dir / "blender_cpu/extensions"),
    )
    cmd = [
        str(cfg.blender_bin),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "-t",
        "4",
        "--python-exit-code",
        "1",
        "-P",
        str(asm_py),
        "--",
        str(body_dir / "body.blend"),
        str(head_dir / "head.blend"),
        json.dumps(b_neck_w.tolist()),
        json.dumps(expected_controls),
        str(out_dir),
        str(asm_rep_json),
    ]
    with (work_dir / "assemble.log").open("w", encoding="utf-8") as log:
        subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)

    asm_rep = json.loads(asm_rep_json.read_text(encoding="utf-8"))

    # Independent binary GLB material verification before round-trip / UE checks.
    glb_mat_audit = _inspect_character_glb_skin_material(out_dir / "character.glb", out_dir)

    # Complete clean-scene Blender reimport round-trip audit of character.glb across ALL meshes, ALL 72 frames,
    # and EVERY ONE of the 18 required morph controls individually.
    glb_audit_script = r'''
import json
import sys
from pathlib import Path
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1 :]
glb_path = Path(argv[0])
body_neck_coords = np.asarray(json.loads(argv[1]), dtype=np.float64)
expected_parts = list(json.loads(argv[2]))
expected_controls = list(json.loads(argv[3]))
neck_pair_cids_list = json.loads(argv[4])
out_json = Path(argv[5])

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(glb_path))
scene = bpy.context.scene
scene.frame_set(0)
bpy.context.view_layer.update()

arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
assert len(arms) == 1, f"Expected 1 armature in character.glb, got {len(arms)}"
arm = arms[0]

# Inspect ALL scene mesh objects (excluding only Blender io_scene_gltf2 PoseBone.custom_shape display widgets).
bone_shape_objs = {pb.custom_shape for pb in arm.pose.bones if pb.custom_shape is not None}
all_meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and o not in bone_shape_objs]
canonical_names = [o.name.split(".")[0] for o in all_meshes]
assert len(all_meshes) == len(expected_parts), f"Mesh count {len(all_meshes)} != {len(expected_parts)} ({[o.name for o in all_meshes]})"
assert sorted(canonical_names) == sorted(expected_parts), f"Unexpected mesh set: {sorted(canonical_names)} vs {sorted(expected_parts)}"

mesh_by_part = {o.name.split(".")[0]: o for o in all_meshes}
body_obj = mesh_by_part["Body"]
skin_obj = mesh_by_part["Skin"]
hair_obj = mesh_by_part.get("Hair")

scale_ok = all(max(abs(s - 1.0) for s in o.scale) < 1.0e-5 for o in [arm, *all_meshes])

tb_attr = body_obj.data.attributes.get("_TB_VID")
th_attr = skin_obj.data.attributes.get("_TH_VID")
assert tb_attr is not None, "Missing preserved _TB_VID attribute on reimported Body"
assert th_attr is not None, "Missing preserved _TH_VID attribute on reimported Skin"
body_cids = np.array([int(round(d.value)) for d in tb_attr.data], dtype=np.int32)
skin_cids = np.array([int(round(d.value)) for d in th_attr.data], dtype=np.int32)

b_cid_to_vids = {}
for vi, ci in enumerate(body_cids.tolist()):
    b_cid_to_vids.setdefault(ci, []).append(vi)
s_cid_to_vids = {}
for vi, ci in enumerate(skin_cids.tolist()):
    s_cid_to_vids.setdefault(ci, []).append(vi)

def _is_pinned_neck_01(obj_m, vid: int) -> bool:
    vg = obj_m.vertex_groups.get("neck_01")
    if vg is None:
        return False
    n01_idx = vg.index
    n01_w = 0.0
    other_max = 0.0
    for g in obj_m.data.vertices[vid].groups:
        if g.group == n01_idx:
            n01_w = float(g.weight)
        else:
            other_max = max(other_max, float(g.weight))
    return abs(n01_w - 1.0) < 1.0e-4 and other_max < 1.0e-4

neck_pair_cids = {(int(b_c), int(s_c)) for b_c, s_c in neck_pair_cids_list}
matched_neck_record_pairs = []
body_neck_records = 0
skin_neck_records = 0
neck_all_records_pinned = True
for b_c, s_c in neck_pair_cids_list:
    bv_list = b_cid_to_vids.get(int(b_c), [])
    sv_list = s_cid_to_vids.get(int(s_c), [])
    assert bv_list and sv_list, f"Missing topological neck vertex pair ({b_c}, {s_c}) in reimported character.glb"
    body_neck_records += len(bv_list)
    skin_neck_records += len(sv_list)
    for b_vid in bv_list:
        if not _is_pinned_neck_01(body_obj, int(b_vid)):
            neck_all_records_pinned = False
    for s_vid in sv_list:
        if not _is_pinned_neck_01(skin_obj, int(s_vid)):
            neck_all_records_pinned = False
    for b_vid in bv_list:
        for s_vid in sv_list:
            matched_neck_record_pairs.append((int(b_vid), int(s_vid)))
assert len({b_c for b_c, _ in neck_pair_cids_list}) == len(body_neck_coords)
assert len({s_c for _, s_c in neck_pair_cids_list}) == len(body_neck_coords)

deps = bpy.context.evaluated_depsgraph_get()
rest_coords = {}
for pname, obj_m in mesh_by_part.items():
    ev0 = obj_m.evaluated_get(deps)
    me0 = ev0.to_mesh()
    rest_coords[pname] = np.array([(ev0.matrix_world @ vt.co)[:] for vt in me0.vertices], dtype=np.float64)
    ev0.to_mesh_clear()

vb0 = rest_coords["Body"]
body_all_tris = []
body_tri_cids = []
for p in body_obj.data.polygons:
    vs = list(p.vertices)
    cs = [int(body_cids[u]) for u in vs]
    for k in range(1, len(vs) - 1):
        body_all_tris.append((vs[0], vs[k], vs[k + 1]))
        body_tri_cids.append((cs[0], cs[k], cs[k + 1]))

skin_all_tris = []
skin_tri_cids = []
for p in skin_obj.data.polygons:
    vs = list(p.vertices)
    cs = [int(skin_cids[u]) for u in vs]
    for k in range(1, len(vs) - 1):
        skin_all_tris.append((vs[0], vs[k], vs[k + 1]))
        skin_tri_cids.append((cs[0], cs[k], cs[k + 1]))

hair_all_tris = (
    [
        (vs[0], vs[k], vs[k + 1])
        for p in hair_obj.data.polygons
        for vs in [list(p.vertices)]
        for k in range(1, len(vs) - 1)
    ]
    if hair_obj is not None
    else []
)

max_crack_mm = 0.0
max_morph_crack_mm = 0.0
max_disp_mm = 0.0
nonseam_clashes = {}
hair_rest_pairs = None
new_hair_skin_clashes = {}

def _check_eval(tag: str, *, capture_hair_rest: bool = False, is_morph: bool = False):
    global max_crack_mm, max_morph_crack_mm, max_disp_mm, hair_rest_pairs
    bpy.context.view_layer.update()
    d = bpy.context.evaluated_depsgraph_get()
    eb = body_obj.evaluated_get(d)
    mb = eb.to_mesh()
    vb = np.array([(eb.matrix_world @ vt.co)[:] for vt in mb.vertices], dtype=np.float64)
    eb.to_mesh_clear()

    es = skin_obj.evaluated_get(d)
    ms = es.to_mesh()
    vs = np.array([(es.matrix_world @ vt.co)[:] for vt in ms.vertices], dtype=np.float64)
    es.to_mesh_clear()

    disp = float(np.max(np.linalg.norm(vb - vb0, axis=1)) * 1000.0)
    if disp > max_disp_mm:
        max_disp_mm = disp

    for b_vid, s_vid in matched_neck_record_pairs:
        cr = float(np.linalg.norm(vs[s_vid] - vb[b_vid]) * 1000.0)
        if cr > max_crack_mm:
            max_crack_mm = cr
        if is_morph and cr > max_morph_crack_mm:
            max_morph_crack_mm = cr

    bvh_b = BVHTree.FromPolygons([Vector(p.tolist()) for p in vb], body_all_tris, all_triangles=True, epsilon=0.0)
    bvh_s = BVHTree.FromPolygons([Vector(p.tolist()) for p in vs], skin_all_tris, all_triangles=True, epsilon=0.0)
    bad_bs = 0
    for ti, tj in bvh_b.overlap(bvh_s):
        if any((bc, sc) in neck_pair_cids for bc in body_tri_cids[ti] for sc in skin_tri_cids[tj]):
            continue
        bad_bs += 1
    if bad_bs > 0:
        nonseam_clashes[tag] = bad_bs

    if hair_obj is not None:
        eh = hair_obj.evaluated_get(d)
        mh = eh.to_mesh()
        vh = np.array([(eh.matrix_world @ vt.co)[:] for vt in mh.vertices], dtype=np.float64)
        eh.to_mesh_clear()
        bvh_h = BVHTree.FromPolygons([Vector(p.tolist()) for p in vh], hair_all_tris, all_triangles=True, epsilon=0.0)
        ov_hs = set(bvh_h.overlap(bvh_s))
        if capture_hair_rest:
            hair_rest_pairs = ov_hs
        elif hair_rest_pairs is not None:
            new_hs = ov_hs - hair_rest_pairs
            if new_hs:
                new_hair_skin_clashes[tag] = len(new_hs)

for fr in range(0, 72):
    scene.frame_set(fr)
    _check_eval(f"frame_{fr}", capture_hair_rest=(fr == 0))

scene.frame_set(0)
all_morph_names = sorted({
    kb.name
    for m_obj in all_meshes
    if m_obj.data.shape_keys and m_obj.data.shape_keys.key_blocks
    for kb in m_obj.data.shape_keys.key_blocks
    if kb.name != "Basis"
})

# Exercise EVERY SINGLE ONE of the required morph controls individually across all meshes carrying it.
for m_obj in all_meshes:
    if m_obj.data.shape_keys and m_obj.data.shape_keys.key_blocks:
        for kb in m_obj.data.shape_keys.key_blocks:
            if kb.name != "Basis":
                kb.value = 0.0

per_morph_disp_mm = {}
for ctrl in expected_controls:
    touched_parts = []
    for pname, m_obj in mesh_by_part.items():
        if m_obj.data.shape_keys and ctrl in m_obj.data.shape_keys.key_blocks:
            m_obj.data.shape_keys.key_blocks[ctrl].value = 1.0
            touched_parts.append((pname, m_obj))
    _check_eval(f"morph_{ctrl}", is_morph=True)
    d = bpy.context.evaluated_depsgraph_get()
    ctrl_max = 0.0
    for pname, m_obj in touched_parts:
        em = m_obj.evaluated_get(d)
        mm = em.to_mesh()
        vm = np.array([(em.matrix_world @ vt.co)[:] for vt in mm.vertices], dtype=np.float64)
        em.to_mesh_clear()
        md = float(np.max(np.linalg.norm(vm - rest_coords[pname], axis=1)) * 1000.0)
        if md > ctrl_max:
            ctrl_max = md
        m_obj.data.shape_keys.key_blocks[ctrl].value = 0.0
    per_morph_disp_mm[ctrl] = round(ctrl_max, 3)

min_morph_disp_mm = min(per_morph_disp_mm.values()) if per_morph_disp_mm else 0.0
max_morph_disp_mm = max(per_morph_disp_mm.values()) if per_morph_disp_mm else 0.0

rep = {
    "part_count": len(all_meshes),
    "expected_part_count": len(expected_parts),
    "parts": sorted(canonical_names),
    "raw_mesh_names": sorted(o.name for o in all_meshes),
    "bone_count": len(arm.data.bones),
    "scale_is_one": bool(scale_ok),
    "morph_count": len(all_morph_names),
    "morph_names": all_morph_names,
    "exact_controls_match": set(all_morph_names) == set(expected_controls) and len(all_morph_names) == 18,
    "per_morph_displacement_mm": per_morph_disp_mm,
    "min_morph_displacement_mm": round(min_morph_disp_mm, 3),
    "max_morph_displacement_mm": round(max_morph_disp_mm, 3),
    "max_posed_displacement_mm": round(max_disp_mm, 3),
    "max_posed_neck_crack_mm": round(max_crack_mm, 6),
    "max_morph_neck_crack_mm": round(max_morph_crack_mm, 6),
    "neck_topological_ids": len(neck_pair_cids_list),
    "neck_body_exported_records": int(body_neck_records),
    "neck_skin_exported_records": int(skin_neck_records),
    "neck_record_pairs_checked": len(matched_neck_record_pairs),
    "neck_all_records_pinned_neck_01": bool(neck_all_records_pinned),
    "nonseam_body_skin_clashes": nonseam_clashes,
    "new_hair_skin_clashes": new_hair_skin_clashes,
    "frames_checked": 72,
    "morphs_exercised": len(per_morph_disp_mm),
}
out_json.write_text(json.dumps(rep, indent=2), encoding="utf-8")
'''
    glb_audit_py = work_dir / "_audit_character_glb.py"
    glb_audit_json = work_dir / "glb_audit.json"
    glb_audit_py.write_text(glb_audit_script, encoding="utf-8")
    glb_cmd = [
        str(cfg.blender_bin),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "-t",
        "4",
        "--python-exit-code",
        "1",
        "-P",
        str(glb_audit_py),
        "--",
        str(out_dir / "character.glb"),
        json.dumps(b_neck_w.tolist()),
        json.dumps(expected_parts_list),
        json.dumps(expected_controls),
        json.dumps(asm_rep["neck_pair_cids"]),
        str(glb_audit_json),
    ]
    with (work_dir / "audit_glb.log").open("w", encoding="utf-8") as log:
        subprocess.run(glb_cmd, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
    glb_rep = json.loads(glb_audit_json.read_text(encoding="utf-8"))

    clash_json = work_dir / "clash_check.json"
    clash_json.unlink(missing_ok=True)
    clash_cmd = [
        str(cfg.blender_bin),
        "-b",
        str(out_dir / "character.blend"),
        "--factory-startup",
        "--disable-autoexec",
        "-t",
        "4",
        "--python-exit-code",
        "1",
        "-P",
        str(CLASH_CHECK_PY),
        "--",
        "--armature",
        "RIG_TotalCharacter",
        "--step",
        "1",
        "--check-same-bone",
        "--out",
        str(clash_json),
    ]
    clash_proc = subprocess.run(clash_cmd, env=env, capture_output=True, text=True)
    clash_schema_ok = False
    ignored_covered_by_schema = False
    clash_doc: dict[str, Any] = {}
    if clash_json.is_file():
        clash_doc = json.loads(clash_json.read_text(encoding="utf-8"))
        clash_schema_ok, ignored_covered_by_schema, _ = validate_character_clash_report(
            clash_doc, expected_parts_list, hair_mode
        )

    supplemental_covers_all_ignored = (
        clash_schema_ok
        and ignored_covered_by_schema
        and len(asm_rep["nonseam_body_skin_clashes"]) == 0
        and len(asm_rep["new_hair_skin_clashes"]) == 0
        and len(glb_rep["nonseam_body_skin_clashes"]) == 0
        and len(glb_rep["new_hair_skin_clashes"]) == 0
    )

    gates = {
        "parts_separated": sorted(asm_rep["parts"]) == sorted(expected_parts_list),
        "scale_is_one": bool(asm_rep["scale_is_one"]),
        "pre_snap_neck_bijection_lt_1mm": float(asm_rep["pre_snap_neck_residual_mm"]) <= 1.0,
        "neck_seam_crack_lt_0_1mm": float(asm_rep["max_posed_neck_crack_mm"]) < 0.1,
        "nonseam_body_skin_zero": len(asm_rep["nonseam_body_skin_clashes"]) == 0 and len(asm_rep["new_hair_skin_clashes"]) == 0,
        "glb_materials_valid": bool(glb_mat_audit.get("valid", False)),
        "clash_check_zero": (
            clash_proc.returncode == 0
            and clash_schema_ok
            and clash_doc.get("pass") is True
            and clash_doc.get("clash_count") == 0
            and len(clash_doc.get("clashes", [1])) == 0
            and supplemental_covers_all_ignored
        ),
        "glb_roundtrip": (
            sorted(glb_rep["parts"]) == sorted(expected_parts_list)
            and bool(glb_rep["scale_is_one"])
            and bool(glb_rep["exact_controls_match"])
            and float(glb_rep["max_posed_displacement_mm"]) >= 150.0
            and int(glb_rep["morph_count"]) == 18
            and float(glb_rep["min_morph_displacement_mm"]) >= 0.25
            and float(glb_rep["max_morph_displacement_mm"]) >= 5.0
            and float(glb_rep["max_posed_neck_crack_mm"]) < 0.1
            and float(glb_rep["max_morph_neck_crack_mm"]) < 0.1
            and bool(glb_rep["neck_all_records_pinned_neck_01"])
            and len(glb_rep["nonseam_body_skin_clashes"]) == 0
            and len(glb_rep["new_hair_skin_clashes"]) == 0
        ),
    }

    glb_sha = hashlib.sha256((out_dir / "character.glb").read_bytes()).hexdigest()
    blend_sha = hashlib.sha256((out_dir / "character.blend").read_bytes()).hexdigest()
    aabb_pts = np.asarray([asm_rep["aabb_min_m"], asm_rep["aabb_max_m"]], dtype=np.float64)
    norm_meta = compute_canonical_normalization(aabb_pts)

    asset_manifest = {
        "schema": SCHEMA_CHARACTER_ASSET,
        "case_id": cfg.case_id,
        "zero_master_reuse": bool(body_asset["zero_master_reuse"] and head_asset["zero_master_reuse"]),
        "body_license": body_license,
        "head_license": head_lic_info["head_license"],
        "head_source_licenses": head_lic_info["head_source_licenses"],
        "hair_licenses": head_lic_info["hair_licenses"],
        "head_licenses": head_lic_info["all_licenses"],
        "hair_mode": hair_mode,
        "body_source": to_repo_relative_posix(body_dir),
        "head_source": to_repo_relative_posix(head_dir),
        "parts": asm_rep["parts"],
        "neck_vertex_count": asm_rep["neck_vertex_count"],
        "canonical_frame": canonical_frame_dict(
            scale_m_per_unit=1.0, normalized_bounds=False, normalization=norm_meta
        ),
        "engine_status": "pending",
        "verified_engine": None,
        "blend_sha256": blend_sha,
        "glb_sha256": glb_sha,
    }
    char_glb_aabb = extract_glb_world_aabb_m(out_dir / "character.glb")
    validate_character_asset_manifest(
        asset_manifest,
        strict_production_license=cfg.strict_production_license,
        geometry_aabb_m=char_glb_aabb,
    )

    bindings_manifest = {
        "schema": SCHEMA_CHARACTER_BINDINGS,
        "armature": "RIG_TotalCharacter",
        "bone_count": asm_rep["bone_count"],
        "controls": expected_controls,
        "body_track": body_track,
        "textures": character_textures,
        "head_auxiliary_maps": {"FaceSDF_Map": "FaceSDF_Map.png", "ILM_Mask_Map": "ILM_Mask_Map.png"},
        "neck_seam_bone": "neck_01",
        "action": "Character_ROM_And_Expressions",
        "frames": 72,
        "engine_status": "pending",
        "verified_engine": None,
    }

    report = {
        "schema": "total.character.report/1",
        "case_id": cfg.case_id,
        "passed": all(gates.values()),
        "engine_status": "pending",
        "verified_engine": None,
        "gates": gates,
        "assembly": asm_rep,
        "glb_material_audit": glb_mat_audit,
        "glb_audit": glb_rep,
        "clash_check": {
            "pass": bool(clash_doc.get("pass", False)),
            "check_same_bone": True,
            "schema_valid": clash_schema_ok,
            "checked_objects": clash_doc.get("checked_objects", []),
            "actions_checked": clash_doc.get("actions_checked", []),
            "rest_pairs_ignored": clash_doc.get("rest_pairs_ignored", []),
            "supplemental_covers_all_ignored": supplemental_covers_all_ignored,
            "clash_count": clash_doc.get("clash_count"),
            "clashes": list(clash_doc["clashes"]) if isinstance(clash_doc.get("clashes"), list) else [],
            "total_new_clashes": int(clash_doc["clash_count"]) if clash_schema_ok else 999,
            "total_raw": len(clash_doc["clashes"]) if clash_schema_ok else 999,
            "clash_script_returncode": int(clash_proc.returncode),
        },
    }

    atomic_write_json(out_dir / "asset.json", asset_manifest)
    atomic_write_json(out_dir / "bindings.json", bindings_manifest)
    atomic_write_json(out_dir / "report.json", report)

    if cfg.verify_ue59 and report["passed"]:
        from total_body.ue59_verify_body import verify_body_or_character_in_ue59

        ue_rep = verify_body_or_character_in_ue59(
            out_dir,
            glb_name="character.glb",
            case_id=cfg.case_id,
            is_character=True,
            ue_root=cfg.ue_root,
        )
        report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
        report["ue59_verify"] = ue_rep
        report["passed"] = bool(report["passed"] and ue_rep.get("passed"))
        atomic_write_json(out_dir / "report.json", report)

    return report
