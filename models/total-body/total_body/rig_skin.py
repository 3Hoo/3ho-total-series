"""54-bone UE5 rigging, geodesic anatomical skinning, 65-frame ROM stress test, and .blend/.glb round-trip audit."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from typing import Any

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from total_body.contracts import (
    FINGER_NAMES,
    UE5_HUMANOID_BONES_54,
    UE5_HUMANOID_PARENTS,
)
from total_body.retopo_body import BodyRetopoResult
from total_body.skintokens_bridge import compute_skintokens_hybrid_weights
from total_core.geometry import REFLECT_X
from total_core.uv_unwrap import BLENDER


def _point_to_segment_dist(pts: np.ndarray, a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    ab = b - a
    len2 = max(float(np.dot(ab, ab)), 1.0e-12)
    t = np.clip(((pts - a[None, :]) @ ab) / len2, 0.0, 1.0)
    proj = a[None, :] + t[:, None] * ab[None, :]
    return np.linalg.norm(pts - proj, axis=1), t


def compute_anatomical_loop_weights(retopo: BodyRetopoResult) -> np.ndarray:
    """Computes deterministic region-isolated geodesic + Hermite UE5 54-bone skin weights.

    Zero Euclidean bleed between left/right thighs or adjacent fingers; `root` is strictly weightless;
    top-4 influences (`>= 1e-3`) sum to `1.0`; neck socket ring is hard-pinned to `neck_01 = 1.0`.
    """
    v = retopo.v
    f = retopo.f
    n_v = len(v)
    n_b = len(UE5_HUMANOID_BONES_54)
    b2i = {b: i for i, b in enumerate(UE5_HUMANOID_BONES_54)}
    heads = retopo.landmarks.bone_heads
    tails = retopo.landmarks.bone_tails

    # Map each vertex to its primary anatomical region via incident face part_labels.
    # 0=torso, 1=arm_l, 2=hand_l, 3=leg_l, 4=foot_l, 5=arm_r, 6=hand_r, 7=leg_r, 8=foot_r
    v_regions: list[set[int]] = [set() for _ in range(n_v)]
    for fi, q in enumerate(f.tolist()):
        lbl = int(retopo.part_labels[fi])
        for vid in q:
            v_regions[vid].add(lbl)

    # Build allowed bone subsets per region so arms cannot influence torso, legs cannot cross X=0, etc.
    torso_bones = ["pelvis", "spine_01", "spine_02", "spine_03", "neck_01", "clavicle_l", "clavicle_r"]
    arm_l_bones = ["clavicle_l", "upperarm_l", "lowerarm_l", "hand_l"]
    arm_r_bones = ["clavicle_r", "upperarm_r", "lowerarm_r", "hand_r"]
    hand_l_bones = ["hand_l"] + [f"{fn}_{p:02d}_l" for fn in FINGER_NAMES for p in (1, 2, 3)]
    hand_r_bones = ["hand_r"] + [f"{fn}_{p:02d}_r" for fn in FINGER_NAMES for p in (1, 2, 3)]
    leg_l_bones = ["pelvis", "thigh_l", "calf_l", "foot_l"]
    leg_r_bones = ["pelvis", "thigh_r", "calf_r", "foot_r"]
    foot_l_bones = ["calf_l", "foot_l", "ball_l"]
    foot_r_bones = ["calf_r", "foot_r", "ball_r"]

    reg_bones = {
        0: torso_bones,
        1: arm_l_bones,
        2: hand_l_bones,
        3: leg_l_bones,
        4: foot_l_bones,
        5: arm_r_bones,
        6: hand_r_bones,
        7: leg_r_bones,
        8: foot_r_bones,
    }

    # Precompute point-to-bone-segment distances for all non-root, non-head bones.
    seg_dists = np.full((n_v, n_b), 1.0e6, dtype=np.float64)
    for bname in UE5_HUMANOID_BONES_54:
        if bname in ("root", "neck_02", "head"):
            continue
        d, _ = _point_to_segment_dist(v, heads[bname], tails[bname])
        seg_dists[:, b2i[bname]] = d

    # For hands, use geodesic Voronoi across the 5 finger tips + wrist so fingers never bleed into neighbors.
    # Compute mesh-edge geodesic Voronoi from each fingertip so adjacent fingers never bleed bones across narrow gaps.
    edges_g = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 3]], f[:, [3, 0]]])
    edges_g = np.unique(np.sort(edges_g, axis=1), axis=0)
    elens = np.linalg.norm(v[edges_g[:, 0]] - v[edges_g[:, 1]], axis=1)
    mesh_graph = csr_matrix(
        (np.concatenate([elens, elens]), (np.concatenate([edges_g[:, 0], edges_g[:, 1]]), np.concatenate([edges_g[:, 1], edges_g[:, 0]]))),
        shape=(n_v, n_v),
    )
    geod_best_finger: dict[str, np.ndarray] = {}
    for side, reg_id in (("l", 2), ("r", 6)):
        h_vids = np.unique(f[retopo.part_labels == reg_id].ravel())
        if len(h_vids) > 0:
            tip_vids = [
                int(h_vids[np.argmin(np.linalg.norm(v[h_vids] - tails[f"{fn}_03_{side}"][None, :], axis=1))])
                for fn in FINGER_NAMES
            ]
            d_geod = dijkstra(mesh_graph, directed=False, indices=tip_vids)
            geod_best_finger[side] = np.argmin(d_geod, axis=0).astype(np.int32)
        else:
            geod_best_finger[side] = np.zeros(n_v, dtype=np.int32)

    w = np.zeros((n_v, n_b), dtype=np.float64)
    finger_chain_id = np.full(n_v, -1, dtype=np.int32)
    neck_z_min = float(retopo.neck_socket_coords[:, 2].min())
    cervical_collar_mask = np.zeros(n_v, dtype=bool)
    for vid in range(n_v):
        regs = v_regions[vid]
        allowed: set[str] = set()
        for r in regs:
            allowed.update(reg_bones[r])
        if 0 in regs and 1 not in regs and 5 not in regs and 3 not in regs and 7 not in regs:
            if v[vid, 2] > neck_z_min - 0.038 and abs(float(v[vid, 0])) < 0.095:
                allowed = {"neck_01"}
                cervical_collar_mask[vid] = True
            else:
                if v[vid, 0] > 0.01:
                    allowed.discard("clavicle_r")
                elif v[vid, 0] < -0.01:
                    allowed.discard("clavicle_l")
                if v[vid, 2] < float(heads["pelvis"][2]) + 0.085:
                    if v[vid, 0] > 0.015:
                        allowed.add("thigh_l")
                    elif v[vid, 0] < -0.015:
                        allowed.add("thigh_r")
                if v[vid, 2] > float(heads["spine_02"][2]):
                    if v[vid, 0] > 0.085:
                        allowed.add("upperarm_l")
                    elif v[vid, 0] < -0.085:
                        allowed.add("upperarm_r")
        if 2 in regs and 1 not in regs:
            best_idx = int(geod_best_finger["l"][vid])
            best_fn = FINGER_NAMES[best_idx]
            allowed = {"hand_l", f"{best_fn}_01_l", f"{best_fn}_02_l", f"{best_fn}_03_l"}
            finger_chain_id[vid] = best_idx
        elif 6 in regs and 5 not in regs:
            best_idx = int(geod_best_finger["r"][vid])
            best_fn = FINGER_NAMES[best_idx]
            allowed = {"hand_r", f"{best_fn}_01_r", f"{best_fn}_02_r", f"{best_fn}_03_r"}
            finger_chain_id[vid] = 10 + best_idx

        cand_ids = [b2i[b] for b in allowed]
        ds = seg_dists[vid, cand_ids]
        # Sharp inverse-power kernel gives crisp anatomical joint falloffs inside the 3-row joint bands.
        sigma = 0.018 if (2 in regs or 6 in regs) else 0.042
        d_min = float(np.min(ds))
        scores = np.exp(-(((ds - d_min) / sigma) ** 2))
        # Soft distance attenuation so distant bones drop cleanly below 1e-3.
        scores *= 1.0 / (1.0 + (ds / (sigma * 2.5)) ** 4)
        for ci, sc in zip(cand_ids, scores, strict=True):
            w[vid, ci] = float(sc)

    edges = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 3]], f[:, [3, 0]]])
    edges = np.unique(np.sort(edges, axis=1), axis=0)
    digit_faces = np.isin(retopo.part_labels, (2, 4, 6, 8))
    locked = np.zeros(n_v, dtype=bool)
    locked[f[digit_faces].ravel()] = True
    locked[retopo.neck_socket_ids] = True
    locked |= cervical_collar_mask
    free = ~locked

    for _ in range(3):
        acc = np.zeros_like(w)
        deg = np.zeros(n_v, dtype=np.float64)
        np.add.at(acc, edges[:, 0], w[edges[:, 1]])
        np.add.at(acc, edges[:, 1], w[edges[:, 0]])
        np.add.at(deg, edges[:, 0], 1.0)
        np.add.at(deg, edges[:, 1], 1.0)
        w[free] = 0.68 * w[free] + 0.32 * (acc[free] / np.maximum(deg[free, None], 1.0))

    # 1-pass intra-finger smoothing strictly within edges sharing the same finger chain (zero cross-finger bleed).
    same_chain = (finger_chain_id[edges[:, 0]] >= 0) & (finger_chain_id[edges[:, 0]] == finger_chain_id[edges[:, 1]])
    f_edges = edges[same_chain]
    if len(f_edges) > 0:
        acc_f = np.zeros_like(w)
        deg_f = np.zeros(n_v, dtype=np.float64)
        np.add.at(acc_f, f_edges[:, 0], w[f_edges[:, 1]])
        np.add.at(acc_f, f_edges[:, 1], w[f_edges[:, 0]])
        np.add.at(deg_f, f_edges[:, 0], 1.0)
        np.add.at(deg_f, f_edges[:, 1], 1.0)
        has_f = deg_f > 0.0
        w[has_f] = 0.70 * w[has_f] + 0.30 * (acc_f[has_f] / deg_f[has_f, None])

    w[:, b2i["root"]] = 0.0
    w[:, b2i["neck_02"]] = 0.0
    w[:, b2i["head"]] = 0.0
    for i in range(n_v):
        row = w[i]
        row[row < 0.0] = 0.0
        if np.count_nonzero(row) > 4:
            keep = np.argpartition(row, -4)[-4:]
            mask = np.zeros_like(row, dtype=bool)
            mask[keep] = True
            row[~mask] = 0.0
        s = float(row.sum())
        if s > 1.0e-12:
            row /= s
            # Prune AFTER normalizing so float32 GLB quantization never emits weights < 1e-3.
            row[row < 1.05e-3] = 0.0
            s2 = float(row.sum())
            if s2 > 1.0e-12:
                row /= s2
            else:
                row[:] = 0.0
                row[b2i["pelvis"]] = 1.0
        else:
            row[:] = 0.0
            row[b2i["pelvis"]] = 1.0

    w[retopo.neck_socket_ids, :] = 0.0
    w[retopo.neck_socket_ids, b2i["neck_01"]] = 1.0
    return w


def author_and_audit_body_rig(
    out_dir: Path,
    retopo: BodyRetopoResult,
    uv_corners: np.ndarray,
    *,
    material_track: str = "npr_anime",
    skinning_backend: str = "anatomical_loop",
    blender_bin: str | Path = BLENDER,
) -> dict[str, Any]:
    """Authors `body.blend` & `body.glb` with 54-bone UE5 rig, sockets, 65-frame ROM, and runs 2-stage round-trip audit."""
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = out_dir / "_rig_work"
    work_dir.mkdir(parents=True, exist_ok=True)

    weights = compute_anatomical_loop_weights(retopo)
    skin_meta: dict[str, Any] = {
        "backend": "anatomical_loop",
        "digit_bleed_protected": True,
        "neck_01_pinned": True,
    }
    if skinning_backend == "skintokens_hybrid":
        weights, skin_meta = compute_skintokens_hybrid_weights(retopo, weights)

    heads = retopo.landmarks.bone_heads
    tails = retopo.landmarks.bone_tails
    bone_names = list(UE5_HUMANOID_BONES_54)
    bone_parents = [UE5_HUMANOID_PARENTS[b] or "" for b in bone_names]
    bone_heads_arr = np.asarray([heads[b] for b in bone_names], dtype=np.float64)
    bone_tails_arr = np.asarray([tails[b] for b in bone_names], dtype=np.float64)

    neck_c = retopo.neck_socket_coords.mean(axis=0)
    sockets_world = {
        "SOCKET_Ground": {"bone": "root", "pos": [0.0, 0.0, 0.0]},
        "SOCKET_Neck": {"bone": "neck_01", "pos": neck_c.tolist()},
        "SOCKET_Pelvis": {"bone": "pelvis", "pos": heads["pelvis"].tolist()},
        "SOCKET_Hand_L": {"bone": "hand_l", "pos": heads["hand_l"].tolist()},
        "SOCKET_Hand_R": {"bone": "hand_r", "pos": heads["hand_r"].tolist()},
        "SOCKET_Foot_L": {"bone": "foot_l", "pos": heads["foot_l"].tolist()},
        "SOCKET_Foot_R": {"bone": "foot_r", "pos": heads["foot_r"].tolist()},
    }

    rig_npz = work_dir / "body_rig_input.npz"
    np.savez(
        rig_npz,
        v=retopo.v.astype(np.float64),
        f=retopo.f.astype(np.int32),
        uv=uv_corners.astype(np.float32),
        weights=weights.astype(np.float32),
        neck_ids=retopo.neck_socket_ids.astype(np.int32),
        neck_coords=retopo.neck_socket_coords.astype(np.float64),
        bone_names=np.array(bone_names, dtype="<U32"),
        bone_parents=np.array(bone_parents, dtype="<U32"),
        bone_heads=bone_heads_arr,
        bone_tails=bone_tails_arr,
    )
    sockets_json = work_dir / "sockets.json"
    sockets_json.write_text(json.dumps(sockets_world, indent=2), encoding="utf-8")

    author_script = r'''
import json, math, sys
from pathlib import Path
import bpy
from mathutils import Euler, Matrix, Vector
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1 :]
rig_npz = Path(argv[0])
sockets_json = Path(argv[1])
out_dir = Path(argv[2])
track = argv[3]

data = np.load(rig_npz)
v = data["v"]
f = data["f"]
uv = data["uv"]
weights = data["weights"]
neck_ids = data["neck_ids"].astype(int)
bone_names = [str(x) for x in data["bone_names"].tolist()]
bone_parents = [str(x) for x in data["bone_parents"].tolist()]
bone_heads = data["bone_heads"]
bone_tails = data["bone_tails"]
sockets_cfg = json.loads(sockets_json.read_text(encoding="utf-8"))

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.preferences.filepaths.save_version = 0
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
scene.view_settings.view_transform = "Standard"
scene.view_settings.look = "None"

arm_data = bpy.data.armatures.new("RIG_TotalBody")
arm_obj = bpy.data.objects.new("RIG_TotalBody", arm_data)
bpy.context.collection.objects.link(arm_obj)
arm_obj.location = (0.0, 0.0, 0.0)
arm_obj.rotation_euler = (0.0, 0.0, 0.0)
arm_obj.scale = (1.0, 1.0, 1.0)

bpy.context.view_layer.objects.active = arm_obj
bpy.ops.object.mode_set(mode="EDIT")
eb_map = {}
for name, h, t in zip(bone_names, bone_heads, bone_tails):
    eb = arm_data.edit_bones.new(name)
    eb.head = Vector(h.tolist())
    tail_v = Vector(t.tolist())
    if (tail_v - eb.head).length < 1.0e-4:
        tail_v = eb.head + Vector((0.0, 0.0, 0.02))
    eb.tail = tail_v
    eb.use_deform = (name != "root")
    eb_map[name] = eb

for name, pname in zip(bone_names, bone_parents):
    if pname and pname in eb_map:
        eb_map[name].parent = eb_map[pname]
        eb_map[name].use_connect = False

bpy.ops.object.mode_set(mode="OBJECT")

me = bpy.data.meshes.new("Body")
me.from_pydata(v.tolist(), [], f.tolist())
me.update()
me.polygons.foreach_set("use_smooth", np.ones(len(f), dtype=bool))
me.attributes.new("_TB_VID", "FLOAT", "POINT").data.foreach_set("value", np.arange(len(v), dtype=np.float32))
uv_layer = me.uv_layers.new(name="UVMap")
uv_layer.data.foreach_set("uv", np.ascontiguousarray(uv, dtype=np.float32).ravel())
me.uv_layers.active = uv_layer

body_obj = bpy.data.objects.new("Body", me)
bpy.context.collection.objects.link(body_obj)
body_obj.parent = arm_obj
body_obj.matrix_parent_inverse.identity()
mod = body_obj.modifiers.new(name="Armature", type="ARMATURE")
mod.object = arm_obj

vgroups = [body_obj.vertex_groups.new(name=bn) for bn in bone_names]
for bi, vg in enumerate(vgroups):
    col = weights[:, bi]
    nz = np.where(col > 0.0)[0]
    for vid in nz.tolist():
        vg.add([int(vid)], float(col[vid]), "REPLACE")

# Wire NPR or PBR material (glTF Material Output Occlusion for PBR so occlusionTexture is emitted).
mat = bpy.data.materials.new("MAT_TotalBody")
mat.use_nodes = True
nt = mat.node_tree
nt.nodes.clear()
out_n = nt.nodes.new("ShaderNodeOutputMaterial")
bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])

def _load_tex(fname: str, colorspace: str):
    p = out_dir / fname
    img = bpy.data.images.load(str(p), check_existing=True)
    img.colorspace_settings.name = colorspace
    try:
        img.pack()
    except Exception:
        pass
    node = nt.nodes.new("ShaderNodeTexImage")
    node.image = img
    return node

bc_n = _load_tex("BaseColor.png", "sRGB")
nt.links.new(bc_n.outputs["Color"], bsdf.inputs["Base Color"])

norm_tex = _load_tex("Normal.png", "Non-Color")
nmap = nt.nodes.new("ShaderNodeNormalMap")
nmap.inputs["Strength"].default_value = 0.35 if track == "npr_anime" else 1.0
nt.links.new(norm_tex.outputs["Color"], nmap.inputs["Color"])
nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])

if track == "pbr_realistic":
    orm_tex = _load_tex("ORM.png", "Non-Color")
    sep = nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(orm_tex.outputs["Color"], sep.inputs["Color"])
    nt.links.new(sep.outputs["Green"], bsdf.inputs["Roughness"])
    nt.links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])

    # Standard Blender glTF Material Output node so glTF exporter writes occlusionTexture.
    grp = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
    grp.interface.new_socket(name="Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
    gnode = nt.nodes.new("ShaderNodeGroup")
    gnode.node_tree = grp
    nt.links.new(sep.outputs["Red"], gnode.inputs["Occlusion"])
else:
    bsdf.inputs["Roughness"].default_value = 0.85
    bsdf.inputs["Metallic"].default_value = 0.0
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.05
    if "Emission Color" in bsdf.inputs and "Emission Strength" in bsdf.inputs:
        nt.links.new(bc_n.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = 0.82

me.materials.append(mat)

for sname, scfg in sockets_cfg.items():
    emp = bpy.data.objects.new(sname, None)
    emp.empty_display_type = "PLAIN_AXES"
    emp.empty_display_size = 0.04
    bpy.context.collection.objects.link(emp)
    emp.parent = arm_obj
    emp.parent_type = "BONE"
    emp.parent_bone = scfg["bone"]
    bpy.context.view_layer.update()
    emp.matrix_world = Matrix.Translation(Vector(scfg["pos"]))
bpy.context.view_layer.update()

bpy.context.view_layer.objects.active = arm_obj
bpy.ops.object.mode_set(mode="POSE")
for pb in arm_obj.pose.bones:
    pb.rotation_mode = "XYZ"

act = bpy.data.actions.new("ROM_StressTest")
arm_obj.animation_data_create()
arm_obj.animation_data.action = act

def _prep_frame(frame: int):
    # Set timeline frame BEFORE assigning pose transforms so Blender never overwrites edits before keyframe_insert.
    scene.frame_set(frame)
    for pb in arm_obj.pose.bones:
        pb.location = (0.0, 0.0, 0.0)
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)

def _rot_deg(bname: str, rx: float = 0.0, ry: float = 0.0, rz: float = 0.0):
    pb = arm_obj.pose.bones.get(bname)
    if pb is None:
        return
    R_w = Euler((math.radians(rx), math.radians(ry), math.radians(rz)), "XYZ").to_matrix()
    B = pb.bone.matrix_local.to_3x3()
    pb.rotation_euler = (B.inverted() @ R_w @ B).to_euler("XYZ")

def _key_all(frame: int):
    for pb in arm_obj.pose.bones:
        pb.keyframe_insert(data_path="location", frame=frame)
        pb.keyframe_insert(data_path="rotation_euler", frame=frame)

_prep_frame(0); _key_all(0)

_prep_frame(5)
_rot_deg("clavicle_l", 0, -6, 0); _rot_deg("clavicle_r", 0, 6, 0)
_rot_deg("upperarm_l", 0, -28, -8); _rot_deg("upperarm_r", 0, 28, 8)
_rot_deg("lowerarm_l", 0, 0, -14); _rot_deg("lowerarm_r", 0, 0, 14)
_key_all(5)

_prep_frame(8)
_rot_deg("upperarm_l", -12, 8, 0); _rot_deg("upperarm_r", -12, -8, 0)
_key_all(8)
_prep_frame(11); _key_all(11)

_prep_frame(16)
_rot_deg("upperarm_l", -14, -12, 0); _rot_deg("upperarm_r", -14, 12, 0)
_rot_deg("lowerarm_l", -10, 0, -40); _rot_deg("lowerarm_r", -10, 0, 40)
_rot_deg("hand_l", -10, 8, 0); _rot_deg("hand_r", -10, -8, 0)
for side in ("l", "r"):
    sgn = 1.0 if side == "l" else -1.0
    for fn in ("index", "middle", "ring", "pinky"):
        _rot_deg(f"{fn}_01_{side}", 0, sgn * 4, 0)
        _rot_deg(f"{fn}_02_{side}", 0, sgn * 5, 0)
        _rot_deg(f"{fn}_03_{side}", 0, sgn * 3, 0)
_key_all(16)
_prep_frame(22); _key_all(22)

_prep_frame(28)
_rot_deg("thigh_l", -24, -4, 0)
_rot_deg("calf_l", 32, 0, 0)
_rot_deg("foot_l", -10, 0, 0)
_rot_deg("upperarm_l", 10, -8, 0); _rot_deg("upperarm_r", -10, 8, 0)
_key_all(28)
_prep_frame(34); _key_all(34)

_prep_frame(40)
_rot_deg("thigh_l", -20, -4, 0); _rot_deg("thigh_r", -20, 4, 0)
_rot_deg("calf_l", 36, 0, 0); _rot_deg("calf_r", 36, 0, 0)
_rot_deg("foot_l", -12, 0, 0); _rot_deg("foot_r", -12, 0, 0)
_rot_deg("upperarm_l", 0, -14, 0); _rot_deg("upperarm_r", 0, 14, 0)
_key_all(40)
_prep_frame(46); _key_all(46)

_prep_frame(52)
arm_obj.pose.bones["pelvis"].location = Vector((0.0, 0.02, -0.10))
_rot_deg("spine_01", 8, 0, 0); _rot_deg("spine_02", 6, 0, 0)
_rot_deg("thigh_l", -26, -5, 0); _rot_deg("thigh_r", -26, 5, 0)
_rot_deg("calf_l", 42, 0, 0); _rot_deg("calf_r", 42, 0, 0)
_rot_deg("foot_l", -14, 0, 0); _rot_deg("foot_r", -14, 0, 0)
_rot_deg("upperarm_l", -16, -14, 0); _rot_deg("upperarm_r", -16, 14, 0)
_rot_deg("lowerarm_l", 0, 0, -26); _rot_deg("lowerarm_r", 0, 0, 26)
_key_all(52)
_prep_frame(56); _key_all(56)

_prep_frame(60)
_rot_deg("spine_01", 0, 0, 9)
_rot_deg("spine_02", 0, 0, 10)
_rot_deg("spine_03", 0, 0, 10)
_rot_deg("neck_01", 6, 0, 16)
_rot_deg("upperarm_l", 0, -14, -10); _rot_deg("upperarm_r", 0, 14, 10)
_key_all(60)
_prep_frame(64); _key_all(64)

bpy.ops.object.mode_set(mode="OBJECT")
scene.frame_start = 0
scene.frame_end = 64
scene.frame_set(0)
bpy.context.view_layer.update()

blend_path = out_dir / "body.blend"
glb_path = out_dir / "body.glb"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))

bpy.ops.export_scene.gltf(
    filepath=str(glb_path),
    export_format="GLB",
    export_yup=True,
    export_apply=False,
    export_animations=True,
    export_skins=True,
    export_normals=True,
    export_texcoords=True,
    export_attributes=True,
    export_materials="EXPORT",
    export_extras=True,
)
'''

    audit_script = r'''
import json, sys
from pathlib import Path
import bpy
import bmesh
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1 :]
mode = argv[0]  # "blend" or "glb"
asset_path = Path(argv[1])
rig_npz = Path(argv[2])
sockets_json = Path(argv[3])
out_json = Path(argv[4])

data = np.load(rig_npz)
neck_ids_orig = data["neck_ids"].astype(int)
neck_coords_orig = data["neck_coords"].astype(np.float64)
sockets_cfg = json.loads(sockets_json.read_text(encoding="utf-8"))

bpy.ops.wm.read_factory_settings(use_empty=True)
if mode == "blend":
    bpy.ops.wm.open_mainfile(filepath=str(asset_path))
else:
    bpy.ops.import_scene.gltf(filepath=str(asset_path))

scene = bpy.context.scene
scene.frame_start = 0
scene.frame_end = 64
scene.frame_set(0)
bpy.context.view_layer.update()

arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
meshes = [o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("Body")]
assert len(arms) == 1 and len(meshes) == 1, f"Expected 1 armature & 1 Body mesh, got {len(arms)}/{len(meshes)}"
arm = arms[0]
body = meshes[0]

scale_ok = (
    max(abs(s - 1.0) for s in arm.scale) < 1.0e-5
    and max(abs(s - 1.0) for s in body.scale) < 1.0e-5
)
bone_names = [b.name for b in arm.data.bones]
root_bone = arm.data.bones.get("root")
root_at_origin = root_bone is not None and (arm.matrix_world @ root_bone.head_local).length < 1.0e-5

root_vg = body.vertex_groups.get("root")
root_weighted_verts = 0
min_nonzero_weight = 1.0
for v in body.data.vertices:
    for g in v.groups:
        if g.weight > 1.0e-7:
            if g.weight < min_nonzero_weight:
                min_nonzero_weight = float(g.weight)
            if root_vg is not None and g.group == root_vg.index and g.weight > 1.0e-6:
                root_weighted_verts += 1

# Reconstruct exact topological vertex identity from preserved `_TB_VID` custom attribute (zero distance welding).
me_rest = body.data
tb_vid_attr = me_rest.attributes.get("_TB_VID")
assert tb_vid_attr is not None, f"Missing preserved _TB_VID attribute on {mode} Body mesh"
n_rv = len(me_rest.vertices)
v_to_cid = np.array([int(round(d.value)) for d in tb_vid_attr.data], dtype=np.int32)
assert len(v_to_cid) == n_rv, f"_TB_VID length {len(v_to_cid)} != vertex count {n_rv}"

# Nonmanifold audit directly on reconstructed topological polygon edges (zero distance-based remove_doubles).
topo_edge_faces = {}
for p in me_rest.polygons:
    c_vs = [int(v_to_cid[u]) for u in p.vertices]
    for k in range(len(c_vs)):
        a, b = c_vs[k], c_vs[(k + 1) % len(c_vs)]
        ek = (a, b) if a < b else (b, a)
        topo_edge_faces[ek] = topo_edge_faces.get(ek, 0) + 1
nonmanifold = sum(1 for cnt in topo_edge_faces.values() if cnt > 2)

# Check SOCKET_* empty world drifts at rest pose.
socket_drifts_mm = {}
for sname, scfg in sockets_cfg.items():
    emp = bpy.data.objects.get(sname)
    if emp is None:
        socket_drifts_mm[sname] = 999.0
    else:
        obs = np.array(emp.matrix_world.translation[:], dtype=np.float64)
        exp = np.array(scfg["pos"], dtype=np.float64)
        socket_drifts_mm[sname] = round(float(np.linalg.norm(obs - exp) * 1000.0), 5)

# Match neck ring vertices deterministically via exact topological _TB_VID identity.
deps = bpy.context.evaluated_depsgraph_get()
ev0 = body.evaluated_get(deps)
me0 = ev0.to_mesh()
mw0 = ev0.matrix_world
v0_world = np.array([(mw0 @ vt.co)[:] for vt in me0.vertices], dtype=np.float64)
ev0.to_mesh_clear()

cid_to_vids = {}
for vid_i, cid_i in enumerate(v_to_cid.tolist()):
    cid_to_vids.setdefault(cid_i, []).append(vid_i)
neck_vids = []
for orig_nid in neck_ids_orig.tolist():
    matches = cid_to_vids.get(int(orig_nid), [])
    assert matches, f"Missing neck vertex _TB_VID={orig_nid} in {mode}"
    neck_vids.append(int(matches[0]))
neck_vids = np.asarray(neck_vids, dtype=np.int32)
rest_neck_drift_mm = float(np.max(np.linalg.norm(v0_world[neck_vids] - neck_coords_orig, axis=1)) * 1000.0)

tris_idx = []
tris_cids = []
for p in me_rest.polygons:
    vs = list(p.vertices)
    c_vs = [int(v_to_cid[u]) for u in vs]
    for k in range(1, len(vs) - 1):
        tris_idx.append((vs[0], vs[k], vs[k + 1]))
        tris_cids.append((c_vs[0], c_vs[k], c_vs[k + 1]))

neck_pb = arm.pose.bones["neck_01"]
M_neck_rest_inv = (arm.matrix_world @ neck_pb.matrix).inverted()

max_posed_neck_drift_mm = 0.0
max_posed_vertex_displacement_mm = 0.0
self_clash_frames = {}

for frame in range(0, 65):
    scene.frame_set(frame)
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    ev = body.evaluated_get(deps)
    me_f = ev.to_mesh()
    mw = ev.matrix_world
    vf = np.array([(mw @ vt.co)[:] for vt in me_f.vertices], dtype=np.float64)
    ev.to_mesh_clear()

    disp_mm = float(np.max(np.linalg.norm(vf - v0_world, axis=1)) * 1000.0)
    if disp_mm > max_posed_vertex_displacement_mm:
        max_posed_vertex_displacement_mm = disp_mm

    M_delta = (arm.matrix_world @ neck_pb.matrix) @ M_neck_rest_inv
    exp_neck = np.array([(M_delta @ Vector(p.tolist()))[:] for p in neck_coords_orig], dtype=np.float64)
    drift_mm = float(np.max(np.linalg.norm(vf[neck_vids] - exp_neck, axis=1)) * 1000.0)
    if drift_mm > max_posed_neck_drift_mm:
        max_posed_neck_drift_mm = drift_mm

    # Strict non-incident intra-mesh BVH check: skip ONLY triangles sharing a welded vertex.
    bvh_verts = [Vector(p.tolist()) for p in vf]
    bvh = BVHTree.FromPolygons(bvh_verts, tris_idx, all_triangles=True, epsilon=0.0)
    overlaps = bvh.overlap(bvh)
    bad_pairs = 0
    for ti, tj in overlaps:
        if ti >= tj:
            continue
        ci = tris_cids[ti]
        cj = tris_cids[tj]
        if (ci[0] in cj) or (ci[1] in cj) or (ci[2] in cj):
            continue
        bad_pairs += 1
    if bad_pairs > 0:
        self_clash_frames[str(frame)] = bad_pairs

report = {
    "mode": mode,
    "bone_count": len(bone_names),
    "scale_is_one": bool(scale_ok),
    "root_at_origin": bool(root_at_origin),
    "root_weighted_verts": int(root_weighted_verts),
    "min_nonzero_weight": round(float(min_nonzero_weight), 6),
    "nonmanifold": int(nonmanifold),
    "rest_neck_drift_mm": round(rest_neck_drift_mm, 5),
    "max_posed_neck_drift_mm": round(max_posed_neck_drift_mm, 5),
    "max_posed_vertex_displacement_mm": round(max_posed_vertex_displacement_mm, 3),
    "socket_drifts_mm": socket_drifts_mm,
    "max_socket_drift_mm": round(max(socket_drifts_mm.values()), 5),
    "self_clash_frames": self_clash_frames,
    "total_self_clash_frames": len(self_clash_frames),
    "frames_checked": 65,
}
out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
'''

    auth_py = work_dir / "_author_body.py"
    audit_py = work_dir / "_audit_body.py"
    auth_py.write_text(author_script, encoding="utf-8")
    audit_py.write_text(audit_script, encoding="utf-8")

    env = dict(
        os.environ,
        BLENDER_USER_RESOURCES=str(work_dir / "blender_cpu"),
        BLENDER_USER_EXTENSIONS=str(work_dir / "blender_cpu/extensions"),
    )

    def _run_bl(script: Path, log_name: str, extra_args: list[str]) -> None:
        cmd = [
            str(blender_bin),
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "-t",
            "4",
            "--python-exit-code",
            "1",
            "-P",
            str(script),
            "--",
            *extra_args,
        ]
        with (work_dir / log_name).open("w", encoding="utf-8") as log:
            subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)

    _run_bl(auth_py, "author.log", [str(rig_npz), str(sockets_json), str(out_dir), material_track])

    blend_audit_json = work_dir / "audit_blend.json"
    glb_audit_json = work_dir / "audit_glb.json"
    _run_bl(audit_py, "audit_blend.log", ["blend", str(out_dir / "body.blend"), str(rig_npz), str(sockets_json), str(blend_audit_json)])
    _run_bl(audit_py, "audit_glb.log", ["glb", str(out_dir / "body.glb"), str(rig_npz), str(sockets_json), str(glb_audit_json)])

    blend_rep = json.loads(blend_audit_json.read_text(encoding="utf-8"))
    glb_rep = json.loads(glb_audit_json.read_text(encoding="utf-8"))

    # Inspect glTF JSON header for occlusionTexture when pbr_realistic.
    glb_bytes = (out_dir / "body.glb").read_bytes()
    json_len = int.from_bytes(glb_bytes[12:16], "little")
    gltf_doc = json.loads(glb_bytes[20 : 20 + json_len].decode("utf-8"))
    mats_gltf = gltf_doc.get("materials", [])
    has_occlusion_tex = any("occlusionTexture" in m for m in mats_gltf)

    return {
        "skinning": skin_meta,
        "bone_count": len(bone_names),
        "sockets_world": sockets_world,
        "gltf_has_occlusion_texture": bool(has_occlusion_tex),
        "blend": blend_rep,
        "glb": glb_rep,
    }
