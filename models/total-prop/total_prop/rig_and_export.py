"""Rigging, clash verification, Zstd .blend/.glb export, empty-scene round-trip audit, and preview rendering."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np

from total_prop.contracts import (
    PropBuildConfig,
    build_prop_asset_manifest,
    build_prop_bindings_manifest,
)
from total_prop.retopo import RetopoPart

BLENDER_BIN = os.environ.get(
    "BLENDER_BIN", r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
)
CLASH_CHECK_SCRIPT = Path.home() / ".pi/agent/skills/game-asset-pipeline/3d-pipeline/scripts/clash_check.py"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _compute_articulated_chain(
    v: np.ndarray,
    n_bones: int = 5,
) -> tuple[list[dict], np.ndarray]:
    """Builds an `n_bones` medial-axis chain with `< 1e-3` clamped smooth skin weights."""
    center = v.mean(axis=0)
    centered = v - center
    _, _, vt = np.linalg.svd(centered, full_matrices=False)
    axis = vt[0]
    if abs(axis[1]) >= abs(axis[0]) and axis[1] < 0:
        axis = -axis
    proj = centered @ axis
    p_min, p_max = float(proj.min()), float(proj.max())
    edges_t = np.linspace(p_min, p_max, n_bones + 1)

    joints = []
    for k in range(n_bones + 1):
        band = np.abs(proj - edges_t[k]) <= 0.12 * (p_max - p_min)
        pt = v[band].mean(axis=0) if np.any(band) else center + edges_t[k] * axis
        joints.append(pt)

    bones = []
    mids = []
    for i in range(n_bones):
        head = joints[i]
        tail = joints[i + 1]
        bones.append(
            {
                "name": f"chain_{i:02d}",
                "parent": "root" if i == 0 else f"chain_{i - 1:02d}",
                "head": head.tolist(),
                "tail": tail.tolist(),
            }
        )
        mids.append(0.5 * (edges_t[i] + edges_t[i + 1]))

    sigma = max((p_max - p_min) / (n_bones * 1.15), 1.0e-4)
    w = np.zeros((len(v), n_bones), dtype=np.float64)
    for i in range(n_bones):
        d = (proj - mids[i]) / sigma
        w[:, i] = np.exp(-0.5 * d * d)

    # Keep top-4 influences, prune < 1e-3 to eliminate glTF weight-pruning drift, and renormalize.
    if n_bones > 4:
        order = np.argsort(-w, axis=1)
        for vi in range(len(v)):
            w[vi, order[vi, 4:]] = 0.0
    w[w < 1.0e-3] = 0.0
    row_sum = w.sum(axis=1, keepdims=True)
    zero_rows = row_sum[:, 0] <= 0.0
    if np.any(zero_rows):
        nearest_b = np.argmin(np.abs(proj[zero_rows, None] - np.asarray(mids)[None, :]), axis=1)
        w[zero_rows, nearest_b] = 1.0
        row_sum = w.sum(axis=1, keepdims=True)
    w /= row_sum
    return bones, w


def rig_export_and_audit_prop(
    cfg: PropBuildConfig,
    parts: list[RetopoPart],
    uv_by_part: dict[str, np.ndarray],
    bake_report: dict,
    *,
    blender_bin: str = BLENDER_BIN,
    clash_script: Path = CLASH_CHECK_SCRIPT,
) -> dict:
    """Authors rigged/static `.blend` & `.glb`, runs `clash_check.py`, empty-scene `.glb` round-trip, and renders previews."""
    out_dir = Path(cfg.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    blend_path = out_dir / "prop.blend"
    glb_path = out_dir / "prop.glb"

    # Compute grounding offset only for static_prop (moving/organic keep authored pivots intact).
    all_v = np.vstack([p.vertices for p in parts])
    z_shift = -float(all_v[:, 2].min()) if cfg.profile == "static_prop" else 0.0

    shifted_all = all_v.copy()
    shifted_all[:, 2] += z_shift
    z_max = float(shifted_all[:, 2].max())
    sockets: dict[str, dict] = {
        "SOCKET_Ground": {
            "name": "SOCKET_Ground",
            "kind": "point",
            "owner": "World",
            "mate": f"TotalProp.{cfg.case_id}",
            "coords_xyz": [0.0, 0.0, 0.0],
        }
    }
    if cfg.profile == "static_prop":
        sockets["SOCKET_Top"] = {
            "name": "SOCKET_Top",
            "kind": "point",
            "owner": f"TotalProp.{cfg.case_id}",
            "mate": "World",
            "coords_xyz": [0.0, 0.0, round(z_max, 6)],
        }
    elif cfg.profile == "moving_prop":
        for p in parts:
            if p.name in ("Lid", "Lock", "Handle_L", "Handle_R"):
                sockets[f"SOCKET_Pivot_{p.name}"] = {
                    "name": f"SOCKET_Pivot_{p.name}",
                    "kind": "point",
                    "owner": f"TotalProp.{cfg.case_id}",
                    "mate": p.name,
                    "coords_xyz": [round(float(c), 6) for c in p.pivot_xyz],
                }
    elif cfg.profile == "item_weapon":
        grip = cfg.sockets.get("SOCKET_Grip", [0.0, 0.0, 0.0])
        sockets["SOCKET_Grip"] = {
            "name": "SOCKET_Grip",
            "kind": "point",
            "owner": "Character.Hand",
            "mate": f"TotalProp.{cfg.case_id}",
            "coords_xyz": [round(float(c), 6) for c in grip],
        }

    rig_bones: list[dict] = []
    weights_by_part: dict[str, np.ndarray] = {}
    bone_names: list[str] = []
    actions: list[str] = []

    if cfg.profile in ("moving_prop", "item_weapon"):
        bone_names = ["root"]
        rig_bones.append({"name": "root", "parent": None, "head": [0.0, 0.0, 0.0], "tail": [0.0, 0.0, 0.12], "deform": False})
        part_names = {p.name for p in parts}
        base_bone = "Body" if "Body" in part_names else parts[0].name
        for p in parts:
            # Child inlays (e.g. EnamelInlay parented to Lock) share their parent bone rigidly.
            if p.parent_name and p.parent_name in part_names:
                continue
            head = p.pivot_xyz.copy()
            head[2] += z_shift
            tail = head + np.array([0.0, 0.0, 0.12], dtype=np.float64)
            parent_b = "root" if p.name == base_bone else base_bone
            rig_bones.append(
                {
                    "name": p.name,
                    "parent": parent_b,
                    "head": head.tolist(),
                    "tail": tail.tolist(),
                    "deform": True,
                }
            )
            bone_names.append(p.name)
        actions = ["Open_Prop"]
    elif cfg.profile == "organic_prop":
        chain_bones, w_mat = _compute_articulated_chain(shifted_all, n_bones=5)
        rig_bones.append({"name": "root", "parent": None, "head": [0.0, 0.0, 0.0], "tail": [0.0, 0.0, 0.10], "deform": False})
        for cb in chain_bones:
            cb["deform"] = True
            rig_bones.append(cb)
        bone_names = [b["name"] for b in rig_bones]
        cursor = 0
        for p in parts:
            n_v = len(p.vertices)
            weights_by_part[p.name] = w_mat[cursor : cursor + n_v]
            cursor += n_v
        actions = ["Articulated_Wave"]

    worker = """
import bpy, bmesh, json, math, sys, numpy as np
from pathlib import Path
from mathutils import Vector, Euler

cfg_dir = Path(sys.argv[-2])
out_dir = Path(sys.argv[-1])
spec = json.loads((cfg_dir / "rig_spec.json").read_text(encoding="utf-8"))
data = np.load(cfg_dir / "meshes.npz", allow_pickle=False)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.view_settings.view_transform = "Standard"

# Shared PBR material referencing baked maps
mat = bpy.data.materials.new("M_TotalProp_PBR")
mat.use_nodes = True
nt = mat.node_tree
nt.nodes.clear()
out_node = nt.nodes.new("ShaderNodeOutputMaterial")
bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
nt.links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])

def load_tex(filename, colorspace):
    img = bpy.data.images.load(str(out_dir / filename))
    img.colorspace_settings.name = colorspace
    img.pack()
    node = nt.nodes.new("ShaderNodeTexImage")
    node.image = img
    return node

tex_bc = load_tex("BaseColor.png", "sRGB")
tex_nm = load_tex("Normal.png", "Non-Color")
tex_orm = load_tex("ORM.png", "Non-Color")

nt.links.new(tex_bc.outputs["Color"], bsdf.inputs["Base Color"])
nm_map = nt.nodes.new("ShaderNodeNormalMap")
nt.links.new(tex_nm.outputs["Color"], nm_map.inputs["Color"])
nt.links.new(nm_map.outputs["Normal"], bsdf.inputs["Normal"])

sep = nt.nodes.new("ShaderNodeSeparateColor")
nt.links.new(tex_orm.outputs["Color"], sep.inputs["Color"])
nt.links.new(sep.outputs["Green"], bsdf.inputs["Roughness"])
nt.links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])

gltf_ng = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
gltf_ng.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
gltf_out = nt.nodes.new("ShaderNodeGroup")
gltf_out.node_tree = gltf_ng
nt.links.new(sep.outputs["Red"], gltf_out.inputs["Occlusion"])

arm_obj = None
if spec["bones"]:
    arm_data = bpy.data.armatures.new("RIG_TotalProp")
    arm_obj = bpy.data.objects.new("RIG_TotalProp", arm_data)
    scene.collection.objects.link(arm_obj)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")
    eb_map = {}
    for b in spec["bones"]:
        eb = arm_data.edit_bones.new(b["name"])
        eb.head = Vector(b["head"])
        eb.tail = Vector(b["tail"])
        eb.use_deform = bool(b.get("deform", True))
        eb_map[b["name"]] = eb
    for b in spec["bones"]:
        if b["parent"]:
            eb_map[b["name"]].parent = eb_map[b["parent"]]
    bpy.ops.object.mode_set(mode="OBJECT")

created_meshes = []
part_names = {p["name"] for p in spec["parts"]}
for item in spec["parts"]:
    pname = item["name"]
    idx = item["idx"]
    v = data[f"v_{idx}"]
    f = data[f"f_{idx}"]
    uv = data[f"uv_{idx}"]

    me = bpy.data.meshes.new(pname)
    me.from_pydata(v.tolist(), [], f.tolist())
    me.update()
    for poly in me.polygons:
        poly.use_smooth = True
    uv_layer = me.uv_layers.new(name="UV0")
    for fi, poly in enumerate(me.polygons):
        ls = poly.loop_start
        for ci in range(len(poly.vertices)):
            uv_layer.data[ls + ci].uv = (float(uv[fi, ci, 0]), float(uv[fi, ci, 1]))
    me.materials.append(mat)

    ob = bpy.data.objects.new(pname, me)
    scene.collection.objects.link(ob)
    created_meshes.append(ob)

    if arm_obj is not None:
        ob.parent = arm_obj
        mod = ob.modifiers.new("Armature", "ARMATURE")
        mod.object = arm_obj
        if spec["profile"] in ("moving_prop", "item_weapon"):
            owner_bone = item["parent_name"] if (item["parent_name"] in part_names) else pname
            vg = ob.vertex_groups.new(name=owner_bone)
            vg.add(list(range(len(v))), 1.0, "REPLACE")
        elif spec["profile"] == "organic_prop":
            w_mat = data[f"w_{idx}"]
            chain_names = [b["name"] for b in spec["bones"] if b["name"] != "root"]
            vgs = [ob.vertex_groups.new(name=bn) for bn in chain_names]
            for vi in range(len(v)):
                for bi, vg in enumerate(vgs):
                    wv = float(w_mat[vi, bi])
                    if wv >= 1.0e-3:
                        vg.add([vi], wv, "REPLACE")

# Create explicit socket Empty markers
for sname, sinfo in spec["sockets"].items():
    emp = bpy.data.objects.new(sname, None)
    emp.empty_display_type = "PLAIN_AXES"
    emp.empty_display_size = 0.04
    emp.location = Vector(sinfo["coords_xyz"])
    scene.collection.objects.link(emp)

# Static prop: add LOD1 mesh in separate collection + convex UCX_ collision mesh for every part
collision_names = []
if spec["profile"] == "static_prop":
    col_coll = bpy.data.collections.new("Collision")
    scene.collection.children.link(col_coll)
    lod_coll = None
    for item in spec["parts"]:
        idx = item["idx"]
        pname = item["name"]
        v_p = data[f"v_{idx}"]
        bm = bmesh.new()
        for pt in v_p.tolist():
            bm.verts.new(pt)
        bmesh.ops.convex_hull(bm, input=bm.verts[:])
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        c_name = f"UCX_{pname}"
        c_me = bpy.data.meshes.new(c_name)
        bm.to_mesh(c_me)
        bm.free()
        c_ob = bpy.data.objects.new(c_name, c_me)
        col_coll.objects.link(c_ob)
        if len(c_me.polygons) > 48:
            dec = c_ob.modifiers.new("HullDec", "DECIMATE")
            dec.ratio = 48.0 / float(len(c_me.polygons))
            bpy.context.view_layer.objects.active = c_ob
            bpy.ops.object.modifier_apply(modifier=dec.name)
        c_ob.display_type = "WIRE"
        c_ob.hide_render = True
        collision_names.append(c_name)

        if f"v1_{idx}" in data.files:
            if lod_coll is None:
                lod_coll = bpy.data.collections.new("LOD1")
                scene.collection.children.link(lod_coll)
            me1 = bpy.data.meshes.new(f"{pname}_LOD1")
            me1.from_pydata(data[f"v1_{idx}"].tolist(), [], data[f"f1_{idx}"].tolist())
            me1.update()
            me1.materials.append(mat)
            ob1 = bpy.data.objects.new(f"{pname}_LOD1", me1)
            ob1.hide_render = True
            lod_coll.objects.link(ob1)

# Author animation actions
if arm_obj is not None and spec["actions"]:
    act_name = spec["actions"][0]
    arm_obj.animation_data_create()
    act = bpy.data.actions.new(act_name)
    arm_obj.animation_data.action = act

    if spec["profile"] in ("moving_prop", "item_weapon"):
        scene.frame_start = 1
        scene.frame_end = 30
        pb_lock = arm_obj.pose.bones.get("Lock")
        pb_lid = arm_obj.pose.bones.get("Lid")
        if pb_lock or pb_lid:
            if pb_lock:
                pb_lock.rotation_mode = "XYZ"
                for fr, deg in ((1, 0.0), (4, -18.0), (10, -58.0), (30, -58.0)):
                    pb_lock.rotation_euler = Euler((math.radians(deg), 0.0, 0.0), "XYZ")
                    pb_lock.keyframe_insert("rotation_euler", frame=fr)
            if pb_lid:
                pb_lid.rotation_mode = "XYZ"
                for fr, deg in ((1, 0.0), (10, 0.0), (25, -90.0), (30, -88.0)):
                    pb_lid.rotation_euler = Euler((math.radians(deg), 0.0, 0.0), "XYZ")
                    pb_lid.keyframe_insert("rotation_euler", frame=fr)
        else:
            deform_pbs = [arm_obj.pose.bones[b["name"]] for b in spec["bones"] if b["name"] != "root"]
            target_pb = deform_pbs[-1] if deform_pbs else arm_obj.pose.bones[0]
            target_pb.rotation_mode = "XYZ"
            for fr, deg in ((1, 0.0), (15, -25.0), (30, 0.0)):
                target_pb.rotation_euler = Euler((math.radians(deg), 0.0, 0.0), "XYZ")
                target_pb.keyframe_insert("rotation_euler", frame=fr)
    elif spec["profile"] == "organic_prop":
        scene.frame_start = 1
        scene.frame_end = 24
        chain_pbs = [arm_obj.pose.bones[b["name"]] for b in spec["bones"] if b["name"] != "root"]
        for pb in chain_pbs:
            pb.rotation_mode = "XYZ"
        for fr in (1, 5, 9, 13, 17, 21, 24):
            t_norm = (fr - 1) / 23.0
            phase = 2.0 * math.pi * t_norm
            env = math.sin(math.pi * t_norm)
            for bi, pb in enumerate(chain_pbs):
                if bi == 0 or fr in (1, 24):
                    yaw = 0.0
                else:
                    amp = math.radians(6.5 + 2.5 * bi)
                    yaw = env * amp * math.sin(phase - 0.65 * bi)
                pb.rotation_euler = Euler((0.0, 0.0, yaw), "XYZ")
                pb.keyframe_insert("rotation_euler", frame=fr)

    scene.frame_set(1)

# Save native Zstd-compressed .blend
bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "prop.blend"), compress=True)

# Export .glb (excluding LOD1 collection)
bpy.ops.object.select_all(action="DESELECT")
for ob in scene.objects:
    if any(c.name == "LOD1" for c in ob.users_collection):
        continue
    ob.select_set(True)

bpy.ops.export_scene.gltf(
    filepath=str(out_dir / "prop.glb"),
    export_format="GLB",
    use_selection=True,
    export_apply=False,
    export_texcoords=True,
    export_normals=True,
    export_materials="EXPORT",
    export_skins=True,
    export_animations=True,
    export_def_bones=False,
)

# Render clean 3/4 preview & wireframe + animated pose frame panels for proof sheet
scene.render.engine = "BLENDER_EEVEE" if "BLENDER_EEVEE" in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items.keys() else "CYCLES"
if scene.render.engine == "CYCLES":
    scene.cycles.device = "CPU"
    scene.cycles.samples = 16
scene.render.resolution_x = 512
scene.render.resolution_y = 512
scene.render.film_transparent = False
if scene.world is None:
    scene.world = bpy.data.worlds.new("PrevWorld")
scene.world.use_nodes = True
bg = scene.world.node_tree.nodes.get("Background")
if bg:
    bg.inputs[0].default_value = (0.14, 0.15, 0.18, 1.0)
    bg.inputs[1].default_value = 1.0

# Key + Fill + Rim studio lights
for lname, loc, energy in (
    ("Key", (1.6, -1.8, 1.8), 180.0),
    ("Fill", (-1.8, -1.2, 1.0), 80.0),
    ("Rim", (0.2, 2.0, 1.6), 120.0),
):
    ldata = bpy.data.lights.new(lname, type="AREA")
    ldata.energy = energy
    ldata.size = 1.2
    lob = bpy.data.objects.new(lname, ldata)
    lob.location = Vector(loc)
    direction = Vector(spec["bbox_center"]) - lob.location
    lob.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(lob)

cam_data = bpy.data.cameras.new("Cam")
cam_data.lens = 50.0
cam_ob = bpy.data.objects.new("Cam", cam_data)
scene.collection.objects.link(cam_ob)
scene.camera = cam_ob

center = Vector(spec["bbox_center"])
diag = max(float(spec["bbox_diag"]), 0.1)
cam_loc = center + Vector((0.92 * diag, -1.35 * diag, 0.68 * diag))
cam_ob.location = cam_loc
cam_ob.rotation_euler = (center - cam_loc).to_track_quat("-Z", "Y").to_euler()

scene.frame_set(1)
scene.render.filepath = str(out_dir / "preview_rest.png")
bpy.ops.render.render(write_still=True)

if spec["actions"]:
    pose_fr = 30 if spec["profile"] in ("moving_prop", "item_weapon") else 13
    scene.frame_set(pose_fr)
    scene.render.filepath = str(out_dir / "preview_posed.png")
    bpy.ops.render.render(write_still=True)
    scene.frame_set(1)

# Clean wireframe render (Freestyle or Wireframe modifier on copies)
wire_mat = bpy.data.materials.new("WireEdge")
wire_mat.use_nodes = True
wbsdf = wire_mat.node_tree.nodes.get("Principled BSDF")
if wbsdf:
    wbsdf.inputs["Base Color"].default_value = (0.08, 0.12, 0.20, 1.0)
    wbsdf.inputs["Roughness"].default_value = 0.8
clay_mat = bpy.data.materials.new("ClayMat")
clay_mat.use_nodes = True
cbsdf = clay_mat.node_tree.nodes.get("Principled BSDF")
if cbsdf:
    cbsdf.inputs["Base Color"].default_value = (0.76, 0.80, 0.86, 1.0)
    cbsdf.inputs["Roughness"].default_value = 0.55

for ob in created_meshes:
    ob.data.materials.clear()
    ob.data.materials.append(clay_mat)
    ob.data.materials.append(wire_mat)
    wf = ob.modifiers.new("WireOverlay", "WIREFRAME")
    wf.thickness = max(diag * 0.0022, 0.0005)
    wf.use_replace = False
    wf.material_offset = 1
scene.render.filepath = str(out_dir / "preview_wire.png")
bpy.ops.render.render(write_still=True)

# Stage-2 empty-scene GLB round-trip audit
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(out_dir / "prop.glb"))
expected_part_names = {p["name"] for p in spec["parts"]}
for helper_ob in list(bpy.context.scene.objects):
    if helper_ob.type == "MESH" and helper_ob.name not in expected_part_names and not helper_ob.name.startswith("UCX_"):
        bpy.data.objects.remove(helper_ob, do_unlink=True)
rt_meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and o.name in expected_part_names]
rt_ucx = [o for o in bpy.context.scene.objects if o.type == "MESH" and o.name.startswith("UCX_")]
rt_arms = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
rt_sockets = {}
for o in bpy.context.scene.objects:
    if o.name.startswith("SOCKET_"):
        rt_sockets[o.name] = [float(c) for c in o.matrix_world.translation]
rt_scale_ok = all(max(abs(s - 1.0) for s in o.scale) < 1e-4 for o in rt_meshes + rt_arms)
rt_bones = [b.name for b in rt_arms[0].data.bones] if rt_arms else []
rt_root_bones = [b.name for b in rt_arms[0].data.bones if b.parent is None] if rt_arms else []
rt_actions = [a.name for a in bpy.data.actions]

if rt_arms and rt_arms[0].animation_data and rt_arms[0].animation_data.action:
    fr_lo, fr_hi = rt_arms[0].animation_data.action.frame_range
    bpy.context.scene.frame_start = int(round(fr_lo))
    bpy.context.scene.frame_end = max(bpy.context.scene.frame_start, int(round(fr_hi)))
    if len(rt_meshes) >= 2:
        bpy.ops.wm.save_as_mainfile(filepath=str(cfg_dir / "roundtrip_glb.blend"), compress=True)

# Check per-mesh deformed self-intersection across every frame (step=1) on empty-scene GLB round-trip
intra_total = 0
novel_inter_total = 0
if spec["profile"] in ("organic_prop", "moving_prop", "item_weapon") and rt_arms and rt_meshes:
    from collections import deque
    from mathutils.bvhtree import BVHTree

    arm_rt = rt_arms[0]
    fr_start = bpy.context.scene.frame_start
    fr_end = bpy.context.scene.frame_end
    for m_rt in rt_meshes:
        canon_lookup = {}
        v_canon = []
        for rv in m_rt.data.vertices:
            key = (round(rv.co.x * 1e6), round(rv.co.y * 1e6), round(rv.co.z * 1e6))
            cid = canon_lookup.get(key)
            if cid is None:
                cid = len(canon_lookup)
                canon_lookup[key] = cid
            v_canon.append(cid)
        n_canon = len(canon_lookup)

        rest_inter_comp_pairs = set()
        fcomp = None
        for fr in range(fr_start, fr_end + 1):
            bpy.context.scene.frame_set(fr)
            deps = bpy.context.evaluated_depsgraph_get()
            eo = m_rt.evaluated_get(deps)
            me_e = eo.to_mesh()
            bm = bmesh.new()
            bm.from_mesh(me_e)
            bmesh.ops.triangulate(bm, faces=bm.faces[:])
            bm.verts.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            verts_e = [eo.matrix_world @ v.co for v in bm.verts]
            polys_e = [[v.index for v in f.verts] for f in bm.faces]
            cpolys = [[v_canon[v.index] for v in f.verts] for f in bm.faces]
            if fcomp is None:
                adj_v = [set() for _ in range(n_canon)]
                for cp in cpolys:
                    adj_v[cp[0]].update((cp[1], cp[2]))
                    adj_v[cp[1]].update((cp[0], cp[2]))
                    adj_v[cp[2]].update((cp[0], cp[1]))
                vcomp = [-1] * n_canon
                cid = 0
                for start_v in range(n_canon):
                    if vcomp[start_v] >= 0:
                        continue
                    dq = deque([start_v])
                    vcomp[start_v] = cid
                    while dq:
                        u = dq.popleft()
                        for w_nb in adj_v[u]:
                            if vcomp[w_nb] < 0:
                                vcomp[w_nb] = cid
                                dq.append(w_nb)
                    cid += 1
                fcomp = [vcomp[cp[0]] for cp in cpolys]
            tree = BVHTree.FromPolygons(verts_e, polys_e)
            all_h = {(i, j) for i, j in tree.overlap(tree) if i < j and set(cpolys[i]).isdisjoint(cpolys[j])}
            intra_h = {(i, j) for i, j in all_h if fcomp[i] == fcomp[j]}
            inter_comp_pairs = {
                (min(fcomp[i], fcomp[j]), max(fcomp[i], fcomp[j]))
                for i, j in all_h
                if fcomp[i] != fcomp[j]
            }
            intra_total += len(intra_h)
            if fr == fr_start:
                rest_inter_comp_pairs = inter_comp_pairs
            else:
                novel_inter_total += len(inter_comp_pairs - rest_inter_comp_pairs)
            bm.free()
            eo.to_mesh_clear()
self_intersections = intra_total + novel_inter_total

rt_report = {
    "mesh_count": len(rt_meshes),
    "collision_count": len(rt_ucx),
    "armature_count": len(rt_arms),
    "bones": rt_bones,
    "root_bones": rt_root_bones,
    "actions": rt_actions,
    "scale_unit_ok": rt_scale_ok,
    "sockets": rt_sockets,
    "organic_intra_self_intersections": intra_total,
    "organic_novel_inter_clashes": novel_inter_total,
    "organic_self_intersections": self_intersections,
    "collision_names": collision_names,
}
(out_dir / "roundtrip_report.json").write_text(json.dumps(rt_report, indent=2), encoding="utf-8")
"""

    bbox_min = shifted_all.min(axis=0)
    bbox_max = shifted_all.max(axis=0)
    bbox_center = (0.5 * (bbox_min + bbox_max)).tolist()
    bbox_diag = float(np.linalg.norm(bbox_max - bbox_min))

    with tempfile.TemporaryDirectory(prefix="prop_rig_") as td:
        tdir = Path(td)
        arrays = {}
        part_specs = []
        for idx, p in enumerate(parts):
            v_sh = p.vertices.copy()
            v_sh[:, 2] += z_shift
            arrays[f"v_{idx}"] = v_sh
            arrays[f"f_{idx}"] = p.faces
            arrays[f"uv_{idx}"] = uv_by_part[p.name]
            if p.name in weights_by_part:
                arrays[f"w_{idx}"] = weights_by_part[p.name]
            if p.lod1_vertices is not None and p.lod1_faces is not None:
                v1_sh = p.lod1_vertices.copy()
                v1_sh[:, 2] += z_shift
                arrays[f"v1_{idx}"] = v1_sh
                arrays[f"f1_{idx}"] = p.lod1_faces
            part_specs.append({"idx": idx, "name": p.name, "parent_name": p.parent_name})
        np.savez(tdir / "meshes.npz", **arrays)
        (tdir / "rig_spec.json").write_text(
            json.dumps(
                {
                    "profile": cfg.profile,
                    "parts": part_specs,
                    "bones": rig_bones,
                    "actions": actions,
                    "sockets": sockets,
                    "bbox_center": bbox_center,
                    "bbox_diag": bbox_diag,
                }
            ),
            encoding="utf-8",
        )
        script = tdir / "rig_worker.py"
        script.write_text(worker, encoding="utf-8")
        run = subprocess.run(
            [
                str(blender_bin),
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "-P",
                str(script),
                "--",
                str(tdir),
                str(out_dir),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=240,
            check=False,
        )
        if run.returncode != 0:
            raise RuntimeError(run.stdout.decode(errors="replace")[-3000:])

        rt_report = json.loads((out_dir / "roundtrip_report.json").read_text(encoding="utf-8"))

        missing_sockets = sorted(set(sockets.keys()) - set(rt_report["sockets"].keys()))
        if missing_sockets:
            raise RuntimeError(f"Missing sockets after empty-scene GLB round-trip: {missing_sockets}")
        max_socket_drift_mm = 0.0
        for sname, sinfo in sockets.items():
            exp = np.asarray(sinfo["coords_xyz"], dtype=np.float64)
            obs = np.asarray(rt_report["sockets"][sname], dtype=np.float64)
            max_socket_drift_mm = max(max_socket_drift_mm, float(np.linalg.norm(exp - obs)) * 1000.0)
        if max_socket_drift_mm >= 0.1:
            raise RuntimeError(f"Socket round-trip drift {max_socket_drift_mm:.4f} mm >= 0.1 mm")
        if not rt_report["scale_unit_ok"]:
            raise RuntimeError("Round-trip scale != (1, 1, 1)")
        if int(rt_report["mesh_count"]) != len(parts):
            raise RuntimeError(f"Round-trip mesh count mismatch: expected {len(parts)}, got {rt_report['mesh_count']}")
        if cfg.profile == "static_prop":
            if int(rt_report["collision_count"]) != len(parts):
                raise RuntimeError(
                    f"Round-trip UCX collision count mismatch: expected {len(parts)}, got {rt_report['collision_count']}"
                )
        else:
            if int(rt_report["armature_count"]) != 1:
                raise RuntimeError(f"Expected 1 armature on round-trip, got {rt_report['armature_count']}")
            if rt_report["root_bones"] != ["root"]:
                raise RuntimeError(f"Expected single root bone ['root'], got {rt_report['root_bones']}")
            if set(rt_report["bones"]) != set(bone_names):
                raise RuntimeError(f"Round-trip bone set mismatch: expected {bone_names}, got {rt_report['bones']}")
            if len(rt_report["actions"]) < 1 or actions[0] not in rt_report["actions"]:
                raise RuntimeError(
                    f"Expected action {actions[0]!r} on GLB round-trip, got {rt_report['actions']}"
                )

        clash_report: dict = {"status": "not_applicable", "novel_clashes": 0}
        if cfg.profile in ("moving_prop", "item_weapon", "organic_prop"):
            self_hits = int(rt_report.get("organic_self_intersections", 0))
            if self_hits > 0:
                raise RuntimeError(f"Per-mesh self-intersections detected across animation frames: {self_hits}")
            if len(parts) >= 2:
                if not Path(clash_script).is_file():
                    raise FileNotFoundError(f"clash_check.py not found at {clash_script}")
                rt_blend_path = tdir / "roundtrip_glb.blend"
                if not rt_blend_path.is_file():
                    raise RuntimeError("Missing stage-2 roundtrip_glb.blend for GLB clash verification")
                blend_clashes = {}
                for tag, target_blend, out_json in (
                    ("blend", blend_path, out_dir / "clash_report.json"),
                    ("glb_roundtrip", rt_blend_path, out_dir / "clash_report_glb.json"),
                ):
                    c_run = subprocess.run(
                        [
                            str(blender_bin),
                            "-b",
                            str(target_blend),
                            "--factory-startup",
                            "--disable-autoexec",
                            "--python-exit-code",
                            "1",
                            "-P",
                            str(clash_script),
                            "--",
                            "--armature",
                            "RIG_TotalProp",
                            "--step",
                            "1",
                            "--out",
                            str(out_json),
                        ],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        timeout=180,
                        check=False,
                    )
                    clash_data = json.loads(out_json.read_text(encoding="utf-8")) if out_json.is_file() else {}
                    if c_run.returncode != 0:
                        raise RuntimeError(f"clash_check.py failed on {tag} (exit {c_run.returncode}): {c_run.stdout[-2000:]}")
                    blend_clashes[tag] = clash_data
                clash_report = {
                    "status": "pass",
                    "novel_clashes": int(blend_clashes["blend"].get("novel_clashes", 0))
                    + int(blend_clashes["glb_roundtrip"].get("novel_clashes", 0)),
                    "blend": blend_clashes["blend"],
                    "glb_roundtrip": blend_clashes["glb_roundtrip"],
                }
            else:
                clash_report = {
                    "status": "pass",
                    "novel_clashes": 0,
                    "mode": "single_mesh_bvh_self_intersection",
                }

    total_faces = sum(int(len(p.faces)) for p in parts)
    total_tris = sum(int(len(p.faces) * (2 if p.faces.shape[1] == 4 else 1)) for p in parts)
    quad_faces = sum(int(len(p.faces)) for p in parts if p.faces.shape[1] == 4)
    quad_fraction = float(quad_faces) / float(max(total_faces, 1))
    max_p95_d = max(float(p.p95_over_d) for p in parts)

    parts_summary = [
        {
            "name": p.name,
            "faces": int(len(p.faces)),
            "face_arity": int(p.faces.shape[1]),
            "nonmanifold_edges": int(p.manifold.nonmanifold_edges),
            "degenerate_faces": int(p.manifold.degenerate_faces),
            "p95_over_d": round(float(p.p95_over_d), 6),
            "mean_err_mm": round(float(p.mean_err_mm), 4),
            "p95_err_mm": round(float(p.p95_err_mm), 4),
            "crease_strip_count": int(p.crease_strip_count),
        }
        for p in parts
    ]
    lods_meta = {}
    if cfg.profile == "static_prop" and all(p.lod1_faces is not None for p in parts):
        lods_meta = {
            "LOD0": {
                "tris": sum(int(len(p.faces)) for p in parts),
                "p95_over_d": round(max(float(p.p95_over_d) for p in parts), 6),
            },
            "LOD1": {
                "tris": sum(int(len(p.lod1_faces)) for p in parts if p.lod1_faces is not None),
                "p95_over_d": round(max(float(p.lod1_p95_over_d or 0.0) for p in parts), 6),
            },
        }

    uc_center = (0.5 * (bbox_min + bbox_max)).tolist()
    uc_half = float(0.5 * np.max(bbox_max - bbox_min))
    canonical_bounds = {
        "physical_bbox_min_m": [round(float(c), 6) for c in bbox_min],
        "physical_bbox_max_m": [round(float(c), 6) for c in bbox_max],
        "unit_cube_center_m": [round(float(c), 6) for c in uc_center],
        "unit_cube_half_extent_m": round(uc_half, 6),
        "within_unit_cube": bool(np.max(np.abs(shifted_all)) <= 1.0),
    }

    asset_manifest = build_prop_asset_manifest(
        case_id=cfg.case_id,
        profile=cfg.profile,
        license_id=cfg.license_id,
        source_sha256=_sha256_file(cfg.source_path),
        parts=parts_summary,
        sockets=sockets,
        quad_fraction=quad_fraction,
        total_faces=total_faces,
        total_tris=total_tris,
        p95_over_d=max_p95_d,
        canonical_bounds=canonical_bounds,
        lods=lods_meta,
        collision_meshes=rt_report["collision_names"],
    )
    bindings_manifest = build_prop_bindings_manifest(
        profile=cfg.profile,
        bones=bone_names,
        actions=actions,
        sockets=sorted(sockets.keys()),
        textures=bake_report["textures"],
        collision_meshes=rt_report["collision_names"],
        engine_status="pending",
    )

    (out_dir / "asset.json").write_text(json.dumps(asset_manifest, indent=2), encoding="utf-8")
    (out_dir / "bindings.json").write_text(json.dumps(bindings_manifest, indent=2), encoding="utf-8")

    return {
        "blend": str(blend_path),
        "glb": str(glb_path),
        "asset": asset_manifest,
        "bindings": bindings_manifest,
        "roundtrip": rt_report,
        "max_socket_drift_mm": max_socket_drift_mm,
        "clash": clash_report,
    }
