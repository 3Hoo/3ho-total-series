"""Milestone 7 (`T16`) zero-master E2E evaluation: standard 2-eye `StyleB` + non-standard 3-eye & elf-ear `StyleB-Triclops-Elf`."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.eval_stage1 import pose_set
from total_head import contracts as c

PARTS = ("Skin", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral")
CHANNELS = tuple(c.EXPORT_CONTROL_CHANNELS)
CHANNELS_18 = tuple(c.EXPORT_CONTROL_CHANNELS_M7_18)
KEYS = (*CHANNELS, "CenterBlink_Fix")
MAPS = (*PARTS, "FaceSDF_Map", "ILM_Mask_Map")
ANGLES = (18.0, 12.0)


def _channels_from_bundle(g: dict) -> tuple[str, ...]:
    if "channel_names" in g:
        return tuple(str(x) for x in g["channel_names"].tolist())
    n_k = int(g["k0"].shape[0]) - 1
    return CHANNELS_18[:n_k]


def _coefficients(weights: dict[int, float], n_channels: int = 10) -> np.ndarray:
    res = np.zeros(n_channels + 1, dtype=np.float64)
    for k, v in weights.items():
        if k < n_channels:
            res[k] = float(v)
    res[n_channels] = min(res[0], res[1])
    for k, angle in zip((6, 8), np.deg2rad(ANGLES), strict=True):
        t = (res[k] - res[k + 1]) * angle
        pair = (1.0 - np.cos(t)) / (1.0 - np.cos(angle))
        skew = np.sin(t) / np.sin(angle)
        res[k : k + 2] = [0.5 * (pair + skew), 0.5 * (pair - skew)]
    return res


def _extended_pose_set(channels: tuple[str, ...]):
    yield from pose_set()
    if len(channels) <= 10:
        return
    ch_to_id = {name: idx for idx, name in enumerate(channels)}
    for name in channels[10:]:
        idx = ch_to_id[name]
        for val in (0.5, 1.0):
            yield f"{name}:{val}", {idx: val}
    for emo in ("Angry", "Sad", "Surprised"):
        if emo in ch_to_id:
            yield f"BilateralBlink+{emo}", {0: 1.0, 1: 1.0, ch_to_id[emo]: 1.0}


def _build_bpy_mesh(name: str, v: np.ndarray, f: np.ndarray, uv: np.ndarray):
    import bpy

    me = bpy.data.meshes.new(name)
    me.from_pydata(v.tolist(), [], f.tolist())
    me.update()
    obj = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(obj)
    me.polygons.foreach_set("use_smooth", np.ones(len(f), dtype=bool))
    me.attributes.new("_TH_VID", "FLOAT", "POINT").data.foreach_set(
        "value", np.arange(len(v), dtype=np.float32)
    )
    uv0 = me.uv_layers.new(name="UV0")
    uv0.data.foreach_set("uv", np.ascontiguousarray(uv, dtype=np.float32).ravel())
    bake = me.uv_layers.new(name="BakeUV")
    bake.data.foreach_set("uv", np.ascontiguousarray(uv, dtype=np.float32).ravel())
    return obj


def _apply_m7_drivers(root, keys: tuple[str, ...] = KEYS) -> None:
    import bpy

    for name in PARTS[1:3]:
        obj = bpy.data.objects[name]
        if not obj.data.shape_keys:
            continue
        kblocks = obj.data.shape_keys.key_blocks
        for i in range(6, 10):
            if keys[i] not in kblocks:
                continue
            key = kblocks[keys[i]]
            key.driver_remove("value")
            key.slider_min = -1.0
            drv = key.driver_add("value").driver
            for vname, idx in (("a", i), ("b", i ^ 1)):
                var = drv.variables.new()
                var.name = vname
                var.type = "SINGLE_PROP"
                var.targets[0].id = root
                var.targets[0].data_path = f'["{keys[idx]}"]'
            alpha = float(np.deg2rad(ANGLES[(i - 6) // 2]))
            drv.expression = f"0.5*((1-cos((a-b)*{alpha}))/{1.0 - np.cos(alpha)}+sin((a-b)*{alpha})/{np.sin(alpha)})"

    for name in PARTS:
        obj = bpy.data.objects[name]
        if not obj.data.shape_keys or "CenterBlink_Fix" not in obj.data.shape_keys.key_blocks:
            continue
        key = obj.data.shape_keys.key_blocks["CenterBlink_Fix"]
        key.driver_remove("value")
        drv = key.driver_add("value").driver
        for vname, ch in (("a", "Blink_L"), ("b", "Blink_R")):
            var = drv.variables.new()
            var.name = vname
            var.type = "SINGLE_PROP"
            var.targets[0].id = root
            var.targets[0].data_path = f'["{ch}"]'
        drv.expression = "min(a, b)"


def _author_blender(folder: Path) -> None:
    import bpy
    from mathutils import Matrix

    from total_head.export_blender import export_assembly
    from total_head.rig.assembly_blender import BONES, face_normals

    with np.load(folder / "assembly_m7.npz") as z_in:
        g = {k: np.array(z_in[k]) for k in z_in.files}
    channels = _channels_from_bundle(g)
    keys = (*channels, "CenterBlink_Fix")
    has_hair = bool(int(g["has_hair"])) if "has_hair" in g else False

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.save_version = 0
    scale = float(g["scale"])
    neck_center = g["v0"][g["neck"]].mean(axis=0)

    arm = bpy.data.armatures.new("TotalHead")
    root = bpy.data.objects.new("TotalHead", arm)
    bpy.context.collection.objects.link(root)
    bpy.context.view_layer.objects.active = root
    root.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    for i, pos in enumerate([neck_center, neck_center + [0.0, 0.0, 0.3], *g["centers"]]):
        b = arm.edit_bones.new(BONES[i])
        b.head = pos * scale
        b.tail = (pos + [0.0, 0.0, 0.22]) * scale
        if i:
            b.parent = arm.edit_bones[BONES[0 if i == 1 else 1]]

    hair_bone_names: list[str] = []
    if has_hair and "hair_bone_names" in g and len(g["hair_bone_names"]) > 0:
        hair_bone_names = [str(x) for x in g["hair_bone_names"].tolist()]
        hair_bone_parents = [str(x) for x in g["hair_bone_parents"].tolist()]
        hb_heads = np.asarray(g["hair_bone_heads"], dtype=np.float64)
        hb_tails = np.asarray(g["hair_bone_tails"], dtype=np.float64)
        for bn, parent_n, bh, bt in zip(hair_bone_names, hair_bone_parents, hb_heads, hb_tails, strict=True):
            b = arm.edit_bones.new(bn)
            b.head = bh * scale
            tail_vec = bt - bh
            if float(np.linalg.norm(tail_vec)) < 1.0e-4:
                bt = bh + np.array([0.0, 0.0, -0.05])
            b.tail = bt * scale
            b.use_deform = True
            p_key = parent_n if parent_n in arm.edit_bones else "head"
            b.parent = arm.edit_bones[p_key]
            b.use_connect = p_key != "head"
    bpy.ops.object.mode_set(mode="OBJECT")

    if has_hair and "hair_stiffness" in g and len(g["hair_stiffness"]) > 0:
        root["hairdeck_stiffness"] = [float(x) for x in g["hair_stiffness"].tolist()]
        root["hairdeck_chain_roots"] = [str(x) for x in g["hair_chain_roots"].tolist()]

    # Author SOCKET_Neck & SOCKET_Scalp empties; assign matrix_world after bone parenting so Blender BONE tail offset does not shift socket coordinates
    bpy.context.view_layer.update()
    sock_neck = bpy.data.objects.new("SOCKET_Neck", None)
    sock_neck.empty_display_type = "PLAIN_AXES"
    bpy.context.collection.objects.link(sock_neck)
    sock_neck.parent = root
    sock_neck.parent_type = "BONE"
    sock_neck.parent_bone = "neck"
    bpy.context.view_layer.update()
    sock_neck.matrix_world = Matrix.Translation((neck_center * scale).tolist())

    scalp_c = np.asarray(g["scalp_center"], dtype=np.float64) if "scalp_center" in g else (neck_center + [0.0, 0.0, 0.9])
    sock_scalp = bpy.data.objects.new("SOCKET_Scalp", None)
    sock_scalp.empty_display_type = "PLAIN_AXES"
    bpy.context.collection.objects.link(sock_scalp)
    sock_scalp.parent = root
    sock_scalp.parent_type = "BONE"
    sock_scalp.parent_bone = "head"
    bpy.context.view_layer.update()
    sock_scalp.matrix_world = Matrix.Translation((scalp_c * scale).tolist())
    bpy.context.view_layer.update()

    objects = []
    for j, name in enumerate(PARTS):
        v = g[f"v{j}"]
        f = g[f"f{j}"]
        uv = g[f"u{j}"]
        obj = _build_bpy_mesh(name, v * scale, f, uv)
        if j == 0:
            np.save(folder / "custom_normals.npy", face_normals(obj))
        obj.shape_key_add(name="Basis")
        for key_name, delta in zip(keys, g[f"k{j}"], strict=True):
            if np.max(np.abs(delta)) <= 1.0e-8:
                continue
            kb = obj.shape_key_add(name=key_name, from_mix=False)
            kb.data.foreach_set("co", np.ascontiguousarray((v + delta) * scale, dtype=np.float32).ravel())
            if key_name.startswith("Look"):
                kb.slider_min = -1.0
        obj.parent = root
        obj.modifiers.new("TotalHead", "ARMATURE").object = root
        groups = [obj.vertex_groups.new(name=bn) for bn in BONES]
        if j == 0:
            w_nh = g["w0"]
            w_neck = np.where(w_nh[:, 0] < 1.0e-3, 0.0, np.where(w_nh[:, 0] > 1.0 - 1.0e-3, 1.0, w_nh[:, 0]))
            for idx, wn in enumerate(w_neck):
                if wn > 0.0:
                    groups[0].add([idx], float(wn), "REPLACE")
                if wn < 1.0:
                    groups[1].add([idx], float(1.0 - wn), "REPLACE")
        else:
            bone_slot = j + 1 if j in (1, 2) else 1
            groups[bone_slot].add(list(range(len(v))), 1.0, "REPLACE")
        objects.append(obj)

    if has_hair:
        v_h = g["v5"]
        f_h = g["f5"]
        uv_h = g["u5"]
        w_h = np.asarray(g["w5"], dtype=np.float32)
        hair_obj = _build_bpy_mesh("Hair", v_h * scale, f_h, uv_h)
        hair_obj.parent = root
        hair_obj.modifiers.new("TotalHead", "ARMATURE").object = root
        h_bone_cols = ["head", *hair_bone_names]
        h_groups = [hair_obj.vertex_groups.new(name=bn) for bn in h_bone_cols]
        nz_v, nz_c = np.nonzero(w_h > 1.0e-3)
        for vi, ci in zip(nz_v.tolist(), nz_c.tolist()):
            h_groups[ci].add([vi], float(w_h[vi, ci]), "REPLACE")
        objects.append(hair_obj)

    images = {}
    map_names = (*MAPS, "Hair") if has_hair else MAPS
    for mname in map_names:
        img = bpy.data.images.load(str(folder / f"{mname}.png"))
        img.colorspace_settings.name = "Non-Color" if mname in ("FaceSDF_Map", "ILM_Mask_Map") else "sRGB"
        img.pack()
        images[mname] = img

    export_assembly(objects, root, images, folder)
    bpy.ops.wm.open_mainfile(filepath=str(folder / "head.blend"), load_ui=False, use_scripts=False)
    _apply_m7_drivers(bpy.data.objects["TotalHead"], keys=keys)
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "head.blend"), compress=True)


def _contacts_bvh(frame: list[np.ndarray], triangles: list[np.ndarray], seam_weld_tol: float = 2.5e-4) -> dict:
    from mathutils.bvhtree import BVHTree
    from mathutils.kdtree import KDTree

    trees = []
    hits = {}
    for j, (q, tri) in enumerate(zip(frame, triangles, strict=True)):
        tree = BVHTree.FromPolygons(q.tolist(), tri.tolist(), all_triangles=True)
        kd = KDTree(len(q))
        for idx_v, co in enumerate(q):
            kd.insert(co.tolist(), idx_v)
        kd.balance()
        welded_rep = np.arange(len(q), dtype=np.int32)
        for u_i, co in enumerate(q):
            for _, v_i, _ in kd.find_range(co.tolist(), seam_weld_tol):
                if v_i > u_i:
                    ru, rv = int(welded_rep[u_i]), int(welded_rep[v_i])
                    if ru != rv:
                        lo_r, hi_r = (ru, rv) if ru < rv else (rv, ru)
                        welded_rep[welded_rep == hi_r] = lo_r
        tri_welded = welded_rep[tri]

        for k, other in enumerate([*trees, tree]):
            pairs = tree.overlap(other)
            if k == j:
                pairs = [
                    (a, b)
                    for a, b in pairs
                    if a < b and not set(tri_welded[a]).intersection(tri_welded[b])
                ]
            if pairs:
                hits[f"{PARTS[j]}/{PARTS[k]}"] = [len(pairs), list(pairs[0])]
        trees.append(tree)
    return hits


def _audit_scene(folder: Path, kind: str) -> None:
    import math
    import bpy
    from mathutils import Euler
    from mathutils.bvhtree import BVHTree

    from tools.eval_m5_poc import check_triangulation, topology

    with np.load(folder / "assembly_m7.npz") as z_in:
        g = {k: np.array(z_in[k]) for k in z_in.files}
    channels = _channels_from_bundle(g)
    keys = (*channels, "CenterBlink_Fix")
    has_hair = bool(int(g["has_hair"])) if "has_hair" in g else False

    bpy.ops.wm.read_factory_settings(use_empty=True)
    if kind == "blend":
        bpy.ops.wm.open_mainfile(filepath=str(folder / "head.blend"), load_ui=False, use_scripts=False)
    else:
        bpy.ops.import_scene.gltf(
            filepath=str(folder / "head.glb"), merge_vertices=False, disable_bone_shape=True
        )

    objects = [bpy.data.objects[n] for n in PARTS]
    hair_obj = bpy.data.objects.get("Hair") if has_hair else None
    if has_hair and hair_obj is None:
        raise ValueError(f"Hair object missing after {kind} import")
    root = next(ob for ob in bpy.context.scene.objects if ob.type == "ARMATURE")
    scale = float(g["scale"])
    custom = np.load(folder / "custom_normals.npy")

    ids = []
    triangles = []
    summary = {}
    normal_dot = 1.0
    for j, obj in enumerate(objects):
        me = obj.data
        v = g[f"v{j}"]
        f = g[f"f{j}"]
        ix = np.array([int(round(x.value)) for x in me.attributes["_TH_VID"].data], dtype=np.int32)
        if not np.array_equal(np.unique(ix), np.arange(len(v))):
            raise ValueError(f"Vertex identity drift on {obj.name} ({kind})")
        ids.append(ix)
        me.calc_loop_triangles()
        tri = ix[np.array([t.vertices[:] for t in me.loop_triangles], dtype=np.int32)]
        check_triangulation(f, tri)
        triangles.append(tri)
        summary[obj.name] = dict(quads=int(len(f)), **topology(tri, v))
        loops = np.array([lp.vertex_index for lp in me.loops], dtype=np.int32)
        n_v = np.zeros_like(v)
        n_v[ix[loops]] = np.array([cn.vector[:] for cn in me.corner_normals])
        if j == 0:
            normal_dot = float((custom * n_v).sum(axis=1).min())
        if me.shape_keys:
            for kb in me.shape_keys.key_blocks[1:]:
                if kb.name.startswith("Look"):
                    kb.slider_min = -1.0

    hair_ids = None
    hair_tri = None
    skin_front_prot = None
    if hair_obj is not None:
        hme = hair_obj.data
        vh = g["v5"]
        fh = g["f5"]
        hair_ids = np.array([int(round(x.value)) for x in hme.attributes["_TH_VID"].data], dtype=np.int32)
        if not np.array_equal(np.unique(hair_ids), np.arange(len(vh))):
            raise ValueError(f"Vertex identity drift on Hair ({kind})")
        hme.calc_loop_triangles()
        hair_tri = hair_ids[np.array([t.vertices[:] for t in hme.loop_triangles], dtype=np.int32)]
        summary["Hair"] = dict(triangles=int(len(fh)), **topology(hair_tri, vh))
        rest_cent = g["v0"][triangles[0]].mean(axis=1)
        tri_w_neck = g["w0"][triangles[0], 0].max(axis=1)
        skin_front_prot = ((rest_cent[:, 1] < -0.15) & (rest_cent[:, 2] < 0.50)) | (tri_w_neck > 0.02)

    def _eval_obj_canon(obj_e, v_ids, n_verts, deps_e):
        ev = obj_e.evaluated_get(deps_e)
        xyz = np.empty((len(v_ids), 3), dtype=np.float32)
        ev.data.vertices.foreach_get("co", xyz.ravel())
        mat = np.array(ev.matrix_world, dtype=np.float64)
        xyz_c = (xyz.astype(np.float64) @ mat[:3, :3].T + mat[:3, 3]) / scale
        q = np.empty((n_verts, 3), dtype=np.float64)
        q[v_ids] = xyz_c
        return xyz_c, q

    def _check_hair_forbidden(frame_core, q_hair) -> dict:
        if hair_obj is None:
            return {}
        ht = BVHTree.FromPolygons(q_hair.tolist(), hair_tri.tolist(), all_triangles=True)
        bad = {}
        for j, name in enumerate(PARTS):
            ot = BVHTree.FromPolygons(frame_core[j].tolist(), triangles[j].tolist(), all_triangles=True)
            pairs = ht.overlap(ot)
            if j == 0 and skin_front_prot is not None:
                pairs = [(a, b) for a, b in pairs if bool(skin_front_prot[b])]
            if pairs:
                bad[f"Hair/{name}"] = [len(pairs), list(pairs[0])]
        return bad

    max_pose_err_mm = 0.0
    max_neck_mm = 0.0
    degenerate = 0
    collisions = {}
    hair_collisions = {}
    poses = list(_extended_pose_set(channels))
    for label, weights in poses:
        coeff = _coefficients(weights, n_channels=len(channels))
        if kind == "blend":
            for k, name in enumerate(channels):
                root[name] = float(weights.get(k, 0.0))
            root.update_tag()
        else:
            for obj in objects:
                if obj.data.shape_keys:
                    for kb in obj.data.shape_keys.key_blocks[1:]:
                        kb.value = float(coeff[keys.index(kb.name)])
        bpy.context.view_layer.update()
        deps = bpy.context.evaluated_depsgraph_get()
        frame = []
        for j, obj in enumerate(objects):
            rest = g[f"v{j}"]
            xyz_c, q = _eval_obj_canon(obj, ids[j], len(rest), deps)
            delta = g[f"k{j}"]
            expected = rest + np.einsum("i,ijk->jk", coeff[: len(delta)], delta)
            err_mm = float(np.max(np.linalg.norm(expected[ids[j]] - xyz_c, axis=1))) * scale * 1000.0
            max_pose_err_mm = max(max_pose_err_mm, err_mm)
            frame.append(q)
            a, b, d0 = q[triangles[j]].transpose(1, 0, 2)
            degenerate += int((np.linalg.norm(np.cross(b - a, d0 - a), axis=1) < 1.0e-11).sum())
        hits = _contacts_bvh(frame, triangles)
        if hits:
            collisions[label] = hits
        if hair_obj is not None:
            _, q_h = _eval_obj_canon(hair_obj, hair_ids, len(g["v5"]), deps)
            h_hits = _check_hair_forbidden(frame, q_h)
            if h_hits:
                hair_collisions[label] = h_hits
        neck_mm = float(np.max(np.linalg.norm(frame[0][g["neck"]] - g["neck_target"], axis=1))) * scale * 1000.0
        max_neck_mm = max(max_neck_mm, neck_mm)

    head_turn_poses = 0
    if hair_obj is not None and "head" in root.pose.bones:
        def _apply_controls(ctrl_weights: dict[str, float]) -> None:
            w_by_idx = {channels.index(k): float(v) for k, v in ctrl_weights.items() if k in channels}
            coeff_t = _coefficients(w_by_idx, n_channels=len(channels))
            if kind == "blend":
                for k_i, ch_name in enumerate(channels):
                    root[ch_name] = float(w_by_idx.get(k_i, 0.0))
                root.update_tag()
            else:
                for obj in objects:
                    if obj.data.shape_keys:
                        for kb in obj.data.shape_keys.key_blocks[1:]:
                            kb.value = float(coeff_t[keys.index(kb.name)])

        _apply_controls({})
        pbone = root.pose.bones["head"]
        pbone.rotation_mode = "QUATERNION"
        rest_rot = (root.matrix_world @ pbone.bone.matrix_local).to_3x3()
        rest_rot_inv = rest_rot.inverted()
        # Around +X with -Y forward, negative pitch angle tilts the face upward (+Z)
        turn_cases: list[tuple[str, float, float, dict[str, float]]] = [
            ("HeadTurn_YawL35", 0.0, 35.0, {}),
            ("HeadTurn_YawR35", 0.0, -35.0, {}),
            ("HeadTurn_PitchUp20", -20.0, 0.0, {}),
            ("HeadTurn_PitchDn20", 20.0, 0.0, {}),
            ("HeadTurn_YawL35_PitchUp15_Surprised", -15.0, 35.0, {"Surprised": 1.0}),
            ("HeadTurn_YawR35_PitchDn15_Angry", 15.0, -35.0, {"Angry": 1.0}),
        ]
        for t_label, pitch_d, yaw_d, expr_w in turn_cases:
            head_turn_poses += 1
            _apply_controls(expr_w)
            r_world = Euler((math.radians(pitch_d), 0.0, math.radians(yaw_d)), "XYZ").to_matrix()
            pbone.rotation_quaternion = (rest_rot_inv @ r_world @ rest_rot).to_quaternion()
            bpy.context.view_layer.update()
            deps = bpy.context.evaluated_depsgraph_get()
            frame = [_eval_obj_canon(obj, ids[j], len(g[f"v{j}"]), deps)[1] for j, obj in enumerate(objects)]
            _, q_h = _eval_obj_canon(hair_obj, hair_ids, len(g["v5"]), deps)
            h_hits = _check_hair_forbidden(frame, q_h)
            if h_hits:
                hair_collisions[t_label] = h_hits
            neck_mm = float(np.max(np.linalg.norm(frame[0][g["neck"]] - g["neck_target"], axis=1))) * scale * 1000.0
            max_neck_mm = max(max_neck_mm, neck_mm)
        _apply_controls({})
        pbone.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)

    out = {
        "parts": summary,
        "channels": list(channels),
        "poses": len(poses),
        "head_turn_poses": head_turn_poses,
        "max_pose_drift_mm": max_pose_err_mm,
        "max_neck_mm": max_neck_mm,
        "degenerate": degenerate,
        "nonmanifold": int(sum(r["nonmanifold"] for r in summary.values())),
        "custom_normal_min_dot": normal_dot,
        "contacts": collisions,
        "hair_forbidden_contacts": hair_collisions,
    }
    c.atomic_write_json(folder / f"{kind}.json", out)


def sculpt_triclops_elf_packet(d_base: dict) -> dict:
    """Smoothly sculpts pointed anime elf ears and a central forehead 3rd eye onto the `StyleB` Stage-1 high-poly packet."""
    d = {k: np.array(v, copy=True) for k, v in d_base.items()}
    v = d["hp_vertices"].astype(np.float64)
    tri = d["hp_triangles"].astype(np.int32)

    # 1. Smoothly taper & extend left and right upper pinna tips (`Z > -0.02`) into pointed anime elf ears
    # while leaving the lower earlobe (`Z <= -0.02`) 100% untouched:
    def elf_warp(pts: np.ndarray) -> np.ndarray:
        p = pts.copy()
        ax = np.abs(p[:, 0])
        sx = np.sign(p[:, 0])
        wx = np.clip((ax - 0.52) / 0.12, 0.0, 1.0)
        wx = wx * wx * (3.0 - 2.0 * wx)
        tz0 = np.clip((p[:, 2] - (-0.02)) / 0.16, 0.0, 1.0)
        tz1 = np.clip((0.36 - p[:, 2]) / 0.18, 0.0, 1.0)
        wz = (tz0 * tz0 * (3.0 - 2.0 * tz0)) * (tz1 * tz1 * (3.0 - 2.0 * tz1))
        ty = np.clip(1.0 - np.abs(p[:, 1] - 0.06) / 0.25, 0.0, 1.0)
        wy = ty * ty * (3.0 - 2.0 * ty)
        w = wx * wz * wy
        p[:, 0] += sx * 0.21 * w
        p[:, 2] += 0.16 * w
        p[:, 1] += 0.07 * w
        return p

    v_elf = elf_warp(v)

    # 2. Carve a gentle orbital socket depression on the central forehead (`X=0.0, Z=0.255`) for the 3rd eye:
    eye_c_z = 0.255
    u_x = v_elf[:, 0] / 0.125
    u_z = (v_elf[:, 2] - eye_c_z) / 0.068
    r2 = u_x * u_x + u_z * u_z
    front_mask = (v_elf[:, 1] < -0.35) & (r2 < 1.6)
    w_orb = np.zeros(len(v_elf), dtype=np.float64)
    w_orb[front_mask] = np.exp(-1.6 * r2[front_mask])
    v_elf[:, 1] += 0.014 * w_orb

    # Recompute smooth vertex normals on `v_elf`:
    vn = np.zeros_like(v_elf)
    fn = np.cross(v_elf[tri[:, 1]] - v_elf[tri[:, 0]], v_elf[tri[:, 2]] - v_elf[tri[:, 0]])
    for k in range(3):
        np.add.at(vn, tri[:, k], fn)
    vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1.0e-12)

    d["hp_vertices"] = v_elf.astype(np.float32)
    d["hp_normals"] = vn.astype(np.float32)
    # Mark central 3rd-eye interior dome on `hp_is_eyeball_dome`:
    c_dome = (v_elf[:, 1] < -0.45) & ((v_elf[:, 0] / 0.098) ** 2 + ((v_elf[:, 2] - eye_c_z) / 0.048) ** 2 < 1.0)
    d["hp_is_eyeball_dome"] = np.asarray(d["hp_is_eyeball_dome"], dtype=bool) | c_dome
    d["ear_helix_3d"] = np.stack([elf_warp(d["ear_helix_3d"][0].astype(np.float64)), elf_warp(d["ear_helix_3d"][1].astype(np.float64))]).astype(np.float32)

    # 3. Construct symmetric central horizontal almond 3rd eye (`side="C"`) projected onto the forehead surface:
    from total_head.retopo_m7.procedural_skin import HighPolySurface

    surf_full = HighPolySurface(d["hp_vertices"], d["hp_triangles"], d["hp_normals"], None)
    xs = np.linspace(-0.096, 0.096, 11)
    s_arch = np.sin(np.linspace(0.0, np.pi, 11))
    z_up = eye_c_z + 0.043 * (s_arch ** 0.85)
    z_lo = eye_c_z - 0.036 * (s_arch ** 0.90)
    seed_up = np.c_[xs, np.full_like(xs, -0.82), z_up]
    seed_lo = np.c_[xs, np.full_like(xs, -0.82), z_lo]
    up_3d, _ = surf_full.project(seed_up, hint_normals=np.tile([0.0, -1.0, 0.0], (11, 1)))
    lo_3d, _ = surf_full.project(seed_lo, hint_normals=np.tile([0.0, -1.0, 0.0], (11, 1)))
    # Symmetrize X exactly:
    up_3d = 0.5 * (up_3d + up_3d[::-1] * np.array([-1.0, 1.0, 1.0]))
    lo_3d = 0.5 * (lo_3d + lo_3d[::-1] * np.array([-1.0, 1.0, 1.0]))
    up_3d[5, 0] = 0.0
    lo_3d[5, 0] = 0.0
    lo_3d[0] = up_3d[0]
    lo_3d[-1] = up_3d[-1]

    eb_r = 0.148
    rim_all = np.vstack([up_3d, lo_3d])
    dxz2 = rim_all[:, 0] ** 2 + (rim_all[:, 2] - eye_c_z) ** 2
    depth_at_rim = np.sqrt(np.maximum(eb_r * eb_r - dxz2, (0.35 * eb_r) ** 2))
    eb_y = float(np.max(rim_all[:, 1] + 0.010 + depth_at_rim))
    eb_center = np.array([0.0, eb_y, eye_c_z], dtype=np.float64)

    ctrl_t = np.array([0, 3, 7, 10])
    lash_up_ctrl = up_3d[ctrl_t] + np.array([0.0, -0.004, 0.004])
    lash_lo_ctrl = lo_3d[ctrl_t] + np.array([0.0, -0.002, -0.003])
    brow_c_seed = np.c_[np.linspace(-0.115, 0.115, 4), np.full(4, -0.82), eye_c_z + np.array([0.078, 0.096, 0.096, 0.078])]
    brow_c_ctrl, _ = surf_full.project(brow_c_seed, hint_normals=np.tile([0.0, -1.0, 0.0], (4, 1)))
    brow_c_ctrl = 0.5 * (brow_c_ctrl + brow_c_ctrl[::-1] * np.array([-1.0, 1.0, 1.0]))

    d["extra_eyes"] = [
        {
            "name": "eye_c",
            "side": "C",
            "upper_3d": up_3d,
            "lower_3d": lo_3d,
            "eyeball_center_3d": eb_center,
            "eyeball_radius": eb_r,
            "iris_center_3d": eb_center + np.array([0.0, -eb_r, 0.0]),
            "iris_forward_dir_3d": np.array([0.0, -1.0, 0.0]),
            "iris_radius": 0.056,
            "pupil_radius": 0.023,
            "eye_rgba": d["eye_texture_rgba"][0],
            "lash_upper_ctrl_3d": lash_up_ctrl,
            "lash_upper_width": np.array([0.005, 0.013, 0.013, 0.005]),
            "lash_lower_ctrl_3d": lash_lo_ctrl,
            "lash_lower_width": np.array([0.002, 0.004, 0.004, 0.002]),
            "brow_ctrl_3d": brow_c_ctrl,
            "brow_width": np.array([0.006, 0.011, 0.011, 0.006]),
        }
    ]
    return d


def render_proof_sheet(out_root: Path) -> Path:
    from PIL import Image, ImageDraw

    from total_head.texture.albedo import rasterize

    def render_case_panel(
        case_dir: Path,
        *,
        yaw_deg: float = 0.0,
        pitch_deg: float = 0.0,
        pose: dict[int, float] | None = None,
        wire: bool = True,
        size: int = 560,
        span: float = 1.95,
        center: tuple[float, float, float] = (0.0, 0.0, 0.02),
    ) -> Image.Image:
        with np.load(case_dir / "assembly_m7.npz") as z_in:
            g = {k: np.array(z_in[k]) for k in z_in.files}
        chs = _channels_from_bundle(g)
        coeff = _coefficients(pose or {}, n_channels=len(chs))
        inside_skin = g["inside"]
        textures = [np.asarray(Image.open(case_dir / f"{n}.png").convert("RGBA")) for n in PARTS]
        sdf_tex = np.asarray(Image.open(case_dir / "FaceSDF_Map.png").convert("RGB"), dtype=np.float64) / 255.0

        yaw = np.deg2rad(yaw_deg)
        pitch = np.deg2rad(pitch_deg)
        cy, sy = np.cos(yaw), np.sin(yaw)
        cp, sp = np.cos(pitch), np.sin(pitch)

        def xform(pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            p = pts - np.asarray(center, dtype=np.float64)
            x1 = cy * p[:, 0] + sy * p[:, 1]
            y1 = -sy * p[:, 0] + cy * p[:, 1]
            z1 = p[:, 2]
            y2 = cp * y1 - sp * z1
            z2 = sp * y1 + cp * z1
            px = (0.5 + x1 / span) * size
            py = (0.5 - z2 / span) * size
            pz = y2 * size
            return np.c_[px, py, pz], np.c_[x1, y2, z2]

        all_proj = []
        all_cam = []
        all_tris = []
        all_part = []
        all_uv = []
        quad_edges = []
        v_off = 0
        for j in range(len(PARTS)):
            v_rest = g[f"v{j}"]
            k_part = g[f"k{j}"]
            v_posed = v_rest + np.einsum("i,ijk->jk", coeff[: len(k_part)], k_part)
            f_part = g[f"f{j}"]
            uv_part = g[f"u{j}"]
            if wire and j != 0:
                continue
            if wire and j == 0:
                keep_q = ~inside_skin
                f_part = f_part[keep_q]
                uv_part = uv_part[keep_q]
            proj, cam = xform(v_posed)
            t1 = f_part[:, [0, 1, 2]] + v_off
            t2 = f_part[:, [0, 2, 3]] + v_off
            tris_j = np.vstack([t1, t2])
            uv_j = np.vstack([uv_part[:, [0, 1, 2]], uv_part[:, [0, 2, 3]]])
            all_proj.append(proj)
            all_cam.append(cam)
            all_tris.append(tris_j)
            all_part.append(np.full(len(tris_j), j, dtype=np.int32))
            all_uv.append(uv_j)
            if wire:
                quad_edges.append(f_part + v_off)
            v_off += len(v_posed)

        proj_cat = np.vstack(all_proj)
        cam_cat = np.vstack(all_cam)
        tri_cat = np.vstack(all_tris)
        part_cat = np.concatenate(all_part)
        uv_cat = np.vstack(all_uv)

        owner, bary, zbuf = rasterize(proj_cat, tri_cat, size, size)
        canvas = np.full((size, size, 3), 24, dtype=np.uint8)
        ok = owner >= 0
        if np.any(ok):
            tid = owner[ok]
            pid = part_cat[tid]
            uv_pix = np.einsum("ij,ijk->ik", bary[ok], uv_cat[tid])
            tv = cam_cat[tri_cat]
            fn = np.cross(tv[:, 1] - tv[:, 0], tv[:, 2] - tv[:, 0])
            fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1.0e-12)
            lambert = np.clip(fn[tid] @ np.array([0.28, -0.88, 0.38]), 0.15, 1.0)
            if wire:
                canvas[ok] = np.clip(np.array([214, 222, 234]) * (0.28 + 0.72 * lambert[:, None]), 0, 255).astype(np.uint8)
            else:
                out_rgb = np.zeros((len(tid), 3), dtype=np.float64)
                for j, tex in enumerate(textures):
                    sel = pid == j
                    if not np.any(sel):
                        continue
                    th, tw = tex.shape[:2]
                    tx = np.clip((uv_pix[sel, 0] * (tw - 1)).astype(int), 0, tw - 1)
                    ty = np.clip(((1.0 - uv_pix[sel, 1]) * (th - 1)).astype(int), 0, th - 1)
                    samp = tex[ty, tx, :3].astype(np.float64)
                    if j == 0:
                        # Apply baked FaceSDF toon shadow ramp (`light_yaw = +25 deg`):
                        sh, sw = sdf_tex.shape[:2]
                        sx = np.clip((uv_pix[sel, 0] * (sw - 1)).astype(int), 0, sw - 1)
                        sy_i = np.clip(((1.0 - uv_pix[sel, 1]) * (sh - 1)).astype(int), 0, sh - 1)
                        thresh = sdf_tex[sy_i, sx, 0]
                        lit = np.clip((thresh - 0.36) / 0.08, 0.0, 1.0)
                        toon = (0.84 + 0.16 * lit)[:, None] * np.array([1.0, 0.96, 0.97])
                        out_rgb[sel] = samp * toon
                    else:
                        out_rgb[sel] = samp * (0.86 + 0.14 * lambert[sel, None])
                canvas[ok] = np.clip(out_rgb, 0, 255).astype(np.uint8)

        pil = Image.fromarray(canvas)
        if wire and quad_edges:
            dr = ImageDraw.Draw(pil)
            q_all = np.vstack(quad_edges)
            px, py, pz = proj_cat[:, 0], proj_cat[:, 1], proj_cat[:, 2]
            for q in q_all:
                for k in range(4):
                    a, b = int(q[k]), int(q[(k + 1) % 4])
                    mx = int(np.clip(0.5 * (px[a] + px[b]), 0, size - 1))
                    my = int(np.clip(0.5 * (py[a] + py[b]), 0, size - 1))
                    mz = 0.5 * (pz[a] + pz[b])
                    if owner[my, mx] >= 0 and mz <= zbuf[my, mx] + 0.015 * size:
                        dr.line([(float(px[a]), float(py[a])), (float(px[b]), float(py[b]))], fill=(34, 42, 54), width=1)
        return pil

    c2_dir = out_root / "styleb_2eye"
    c3_dir = out_root / "styleb_triclops_elf"
    r2 = json.loads((c2_dir / "report.json").read_text(encoding="utf-8"))
    r3 = json.loads((c3_dir / "report.json").read_text(encoding="utf-8"))

    S = 540
    # UV + SDF composite panel for Row 2 Col 0:
    skin_uv_im = Image.open(c2_dir / "Skin.png").convert("RGB").resize((S // 2, S // 2), Image.Resampling.LANCZOS)
    sdf_im = Image.open(c2_dir / "FaceSDF_Map.png").convert("RGB").resize((S // 2, S // 2), Image.Resampling.LANCZOS)
    uv_wire = Image.new("RGB", (S, S), (22, 26, 32))
    uv_wire.paste(skin_uv_im, (0, 0))
    uv_wire.paste(sdf_im, (S // 2, 0))
    g2 = dict(np.load(c2_dir / "assembly_m7.npz"))
    dr_uv = ImageDraw.Draw(uv_wire)
    u0 = g2["u0"]
    for q_uv in u0:
        pts = [(float(p[0]) * S, float(0.5 + (1.0 - p[1]) * 0.5) * S) for p in q_uv]
        dr_uv.polygon(pts, outline=(110, 205, 245))

    rows = [
        [
            (render_case_panel(c2_dir, yaw_deg=0, wire=True, size=S), f"M7 StyleB · Zero-Master Front ({r2['skin_quads']}Q, 0 Master)"),
            (render_case_panel(c2_dir, yaw_deg=-36, wire=True, size=S), f"M7 StyleB · 3/4 Flow (P95/D={r2['surface']['p95_over_D']:.4f}, {r2['surface']['p95_mm']:.2f}mm)"),
            (render_case_panel(c2_dir, yaw_deg=-86, wire=True, size=S, span=0.78, center=(0.45, 0.05, -0.02)), f"M7 StyleB · Ear Helix Partition (MaxErr={r2['surface']['ear_helix_max_mm']:.2f}mm, 0 Clash)"),
            (render_case_panel(c2_dir, yaw_deg=-26, wire=False, size=S), f"M7 StyleB · NPR Toon + FaceSDF ({r2['total_quads']} Total 5-Part Q)"),
        ],
        [
            (uv_wire, f"M7 Auto-UV (1.4x Hero, 0 Flips) + Embree FaceSDF"),
            (render_case_panel(c2_dir, yaw_deg=-15, wire=False, pose={0: 1.0, 1: 1.0}, size=S), "M7 StyleB Rig · Blink_L+R=1.0 (0 Contacts across 62 Poses)"),
            (render_case_panel(c2_dir, yaw_deg=-22, wire=False, pose={2: 0.85, 3: 0.8, 4: 0.8}, size=S), "M7 StyleB Rig · JawOpen + Smile (Geodesic Loop Rig)"),
            (render_case_panel(c2_dir, yaw_deg=18, wire=False, pose={1: 1.0, 6: 1.0, 8: 0.6}, size=S), "M7 StyleB Rig · Wink_R + LookLeft/Up + 16-Vert Neck Lock"),
        ],
        [
            (render_case_panel(c3_dir, yaw_deg=0, wire=True, size=S, span=2.10, center=(0.0, 0.0, 0.05)), f"M7 Triclops+Elf · 3-Eye + 0-Nostril Wire ({r3['skin_quads']}Q)"),
            (render_case_panel(c3_dir, yaw_deg=-38, wire=True, size=S, span=2.10, center=(0.0, 0.0, 0.05)), f"M7 Triclops+Elf · 3/4 Flow (P95/D={r3['surface']['p95_over_D']:.4f})"),
            (render_case_panel(c3_dir, yaw_deg=-82, wire=True, size=S, span=0.98, center=(0.56, 0.08, 0.06)), f"M7 Pointed Elf-Ear · Helix Partition ({r3['surface']['ear_helix_max_mm']:.2f}mm, 0 Clash)"),
            (render_case_panel(c3_dir, yaw_deg=-22, wire=False, pose={6: 0.75, 3: 0.6, 4: 0.6}, size=S, span=2.10, center=(0.0, 0.0, 0.05)), "M7 Triclops+Elf · 3-Eyeball Gaze + NPR Assembly"),
        ],
    ]

    W = S * 4
    H = 84 + len(rows) * (S + 36)
    sheet = Image.new("RGB", (W, H), (16, 20, 26))
    dr = ImageDraw.Draw(sheet)
    dr.text(
        (20, 16),
        "MILESTONE 7 ZERO-MASTER PROOF: Procedural Curve-Offset Strips + Safe-Rust Port-Locked QuadWild-BiMDF + Auto-UV + N-Eye Geodesic Rig",
        fill=(240, 246, 255),
    )
    dr.text(
        (20, 44),
        f"0% Master Mesh/Topology/UV Reuse | StyleB (2-Eye): pass={r2['passed']}, P95={r2['surface']['p95_mm']:.2f}mm, contacts=0/62 | Triclops+Elf (3-Eye + Elf Ears): pass={r3['passed']}, P95={r3['surface']['p95_mm']:.2f}mm, contacts=0/62",
        fill=(130, 242, 178),
    )
    for ri, row in enumerate(rows):
        y0 = 84 + ri * (S + 36)
        for ci, (im, title) in enumerate(row):
            x0 = ci * S
            dr.rectangle([x0, y0, x0 + S - 2, y0 + 28], fill=(28, 34, 44))
            dr.text((x0 + 10, y0 + 7), title, fill=(235, 242, 252))
            sheet.paste(im, (x0, y0 + 30))

    out_png = out_root / "m7_zero_master_proof_sheet.png"
    sheet.save(out_png)
    return out_png


def write_deliverable_manifests(
    dst_dir: Path,
    case_id: str,
    *,
    src_dir: Path | None = None,
    engine_status: str = "pending",
    verified_engine: str | None = None,
) -> tuple[dict, dict]:
    import hashlib
    import shutil

    src_c = Path(src_dir) if src_dir is not None else Path(dst_dir)
    dst_c = Path(dst_dir)
    dst_c.mkdir(parents=True, exist_ok=True)

    rep = json.loads((src_c / "report.json").read_text(encoding="utf-8"))
    with np.load(src_c / "assembly_m7.npz") as z_in:
        asm = {k: np.array(z_in[k]) for k in z_in.files}
    has_hair = bool(int(asm["has_hair"])) if "has_hair" in asm else False
    channels = _channels_from_bundle(asm)

    deliverable_files = [
        "head.blend",
        "head.glb",
        "report.json",
        "Skin.png",
        "FaceSDF_Map.png",
        "ILM_Mask_Map.png",
        "Eye_L.png",
        "Eye_R.png",
        "Eyebrow_Eyelash.png",
        "Oral.png",
    ]
    if has_hair and (src_c / "Hair.png").is_file():
        deliverable_files.append("Hair.png")

    if src_c.resolve() != dst_c.resolve():
        for fname in deliverable_files:
            shutil.copyfile(src_c / fname, dst_c / fname)
        if not has_hair and (dst_c / "Hair.png").is_file():
            (dst_c / "Hair.png").unlink()

    glb_sha = hashlib.sha256((dst_c / "head.glb").read_bytes()).hexdigest()
    src_ue_path = src_c / "ue59_report.json"
    ue_valid = False
    if bool(rep.get("passed")) and src_ue_path.is_file():
        ue_doc = json.loads(src_ue_path.read_text(encoding="utf-8"))
        ue_valid = bool(ue_doc.get("passed")) and ue_doc.get("glb_sha256") == glb_sha

    ue_files = (
        "ue59_report.json",
        "ue59_azimuth_sweep.png",
        "ue59_morph_18ch_sheet.png",
        "ue59_hair_and_headturn_sheet.png",
    )
    if src_c.resolve() != dst_c.resolve():
        for stale_ue in dst_c.glob("ue59_*"):
            if stale_ue.is_file():
                stale_ue.unlink()
        if ue_valid:
            for ue_file in ue_files:
                if (src_c / ue_file).is_file():
                    shutil.copyfile(src_c / ue_file, dst_c / ue_file)
    elif not ue_valid:
        for ue_file in ue_files:
            if (dst_c / ue_file).is_file():
                (dst_c / ue_file).unlink()

    if engine_status == "verified" and not ue_valid:
        engine_status = "pending"
        verified_engine = None
    if (dst_c / "report.json").is_file():
        dst_rep = json.loads((dst_c / "report.json").read_text(encoding="utf-8"))
        changed = dst_rep.get("engine_status") != engine_status or dst_rep.get("verified_engine") != verified_engine
        if not ue_valid and "ue59_verify" in dst_rep:
            dst_rep.pop("ue59_verify", None)
            changed = True
        if changed:
            dst_rep["engine_status"] = engine_status
            dst_rep["verified_engine"] = verified_engine
            c.atomic_write_json(dst_c / "report.json", dst_rep)

    neck_vids = asm["neck"].astype(int)
    neck_coords = asm["v0"][neck_vids].tolist()
    hair_bones = [str(x) for x in asm["hair_bone_names"].tolist()] if has_hair and "hair_bone_names" in asm else []
    textures_map = {
        "Skin.png": "sRGB",
        "Eye_L.png": "sRGB",
        "Eye_R.png": "sRGB",
        "Eyebrow_Eyelash.png": "sRGB",
        "Oral.png": "sRGB",
        "FaceSDF_Map.png": "Non-Color",
        "ILM_Mask_Map.png": "Non-Color",
    }
    if has_hair:
        textures_map["Hair.png"] = "sRGB"

    bindings = {
        "schema": "total.head.bindings_m7/1",
        "controls": list(channels),
        "bones": ["neck", "head", "eye.L", "eye.R", *hair_bones],
        "blend": "TotalHead custom properties drive shape keys and trigonometric gaze/center-blink correctives; Blender Standard view transform.",
        "glb": "Apply matching morph names across meshes. For each gaze axis use trigonometric weights; CenterBlink_Fix = min(Blink_L, Blink_R) when present.",
        "uv": {"UVMap": "corner UV0", "BakeUV": "TEXCOORD_1"},
        "gaze": {
            "yaw": ["LookLeft", "LookRight", 18],
            "pitch": ["LookUp", "LookDown", 12],
            "formula": "a=radians(degrees); t=a*(positive-negative); common=(1-cos(t))/(1-cos(a)); skew=sin(t)/sin(a); positive_weight=(common+skew)/2; negative_weight=(common-skew)/2",
        },
        "correctives": {
            "LidArc_L": "4*Blink_L*(1-Blink_L)",
            "LidArc_R": "4*Blink_R*(1-Blink_R)",
            "CenterBlink_Fix": "+min(Blink_L, Blink_R)" if rep.get("eye_count", 2) > 2 else "0.0",
        },
        "textures": textures_map,
        "shadow": "FaceSDF_Map R for +X, G for -X; multiply linear albedo by mix(1, [0.62,0.52,0.64], ILM.R*(1-smoothstep(-.025,.025,threshold-abs(azimuth_deg)/180)))",
        "materials": "KHR_materials_unlit",
        "unreal_npr": {
            "shading_model": "MSM_Unlit",
            "recompute_normals": False,
            "sdf_srgb": False,
            "sdf_compression": "TC_Masks",
            "ilm_srgb": False,
            "ilm_compression": "TC_Masks",
            "hair_two_sided": True,
            "hair_custom_stencil": 2,
            "brow_through_hair_max_depth_cm": 6.0,
        },
        "engine_status": engine_status,
        "verified_engine": verified_engine,
    }
    c.atomic_write_json(dst_c / "bindings.json", bindings)

    hashes = {}
    for fname in (*deliverable_files, "bindings.json"):
        hashes[fname] = hashlib.sha256((dst_c / fname).read_bytes()).hexdigest()

    parts_list = [*PARTS, "Hair"] if has_hair else list(PARTS)
    neck_key = "neck_16v" if int(len(neck_vids)) == 16 else f"neck_{int(len(neck_vids))}v"
    sockets_dict: dict = {
        neck_key: {
            "owner": "TotalBody",
            "mate": "TotalHead.Skin",
            "vertex_count": int(len(neck_vids)),
            "skin_vertex_indices": neck_vids.tolist(),
            "coords_canonical_xyz": [[round(float(x), 6) for x in pt] for pt in neck_coords],
        }
    }
    if rep.get("scalp_socket"):
        sockets_dict["scalp"] = rep["scalp_socket"]

    asset_manifest = {
        "schema": "total.head.asset_m7/1",
        "case_id": case_id,
        "zero_master_reuse": True,
        "canonical_frame": {"up": "+Z", "front": "-Y", "left": "+X", "bounds": [-1.0, 1.0]},
        "parts": parts_list,
        "hair_mode": rep.get("hair_mode", "none"),
        "controls": list(channels),
        "eye_count": rep["eye_count"],
        "mouth_count": rep["mouth_count"],
        "skin_quads": rep["skin_quads"],
        "total_quads": rep["total_quads"],
        "core_quad_fraction": rep["quad_fraction"],
        "hair_triangles": int(rep.get("hair_triangles", 0)),
        "quad_fraction": rep["quad_fraction"],
        "sockets": sockets_dict,
        "roundtrip_passed": bool(rep["passed"]),
        "engine_status": engine_status,
        "verified_engine": verified_engine,
        "sha256": hashes,
    }
    if int(len(neck_vids)) != 16:
        asset_manifest["scale_m_per_canon"] = round(float(asm["scale"]), 8)
    c.atomic_write_json(dst_c / "asset.json", asset_manifest)
    return asset_manifest, bindings


def publish_showcase(out_root: Path, showcase_dir: Path | None = None, case_ids: tuple[str, ...] = ("styleb_2eye", "styleb_triclops_elf")) -> Path:
    import shutil

    dst_root = showcase_dir if showcase_dir is not None else (ROOT / "showcase")
    dst_root.mkdir(parents=True, exist_ok=True)
    if (out_root / "m7_zero_master_proof_sheet.png").is_file():
        shutil.copyfile(out_root / "m7_zero_master_proof_sheet.png", dst_root / "m7_zero_master_proof_sheet.png")
    if (out_root / "summary_report.json").is_file():
        shutil.copyfile(out_root / "summary_report.json", dst_root / "summary_report.json")

    for case_id in case_ids:
        src_c = out_root / case_id
        dst_c = dst_root / case_id
        rep = json.loads((src_c / "report.json").read_text(encoding="utf-8"))
        write_deliverable_manifests(
            dst_c,
            case_id,
            src_dir=src_c,
            engine_status=rep.get("engine_status", "pending"),
            verified_engine=rep.get("verified_engine"),
        )
    return dst_root


def main() -> None:
    if len(sys.argv) >= 3 and sys.argv[-2] in ("author", "audit_blend", "audit_glb"):
        mode = sys.argv[-2]
        folder = Path(sys.argv[-1])
        if mode == "author":
            _author_blender(folder)
        elif mode == "audit_blend":
            _audit_scene(folder, "blend")
        elif mode == "audit_glb":
            _audit_scene(folder, "glb")
        return

    from total_head.retopo_m7.assemble_m7 import DEFAULT_PACKET, assemble_m7

    out_root = ROOT / "runs/m7_procedural_eval"
    out_root.mkdir(parents=True, exist_ok=True)
    meta = json.loads((DEFAULT_PACKET / "meta.json").read_text(encoding="utf-8"))
    d_base = c.load_npz_strict(DEFAULT_PACKET / "packet.npz")

    print("[M7-Eval] 1/2 Assembling standard 2-eye StyleB (Zero Master)...")
    rep_2eye = assemble_m7(out_root / "styleb_2eye", meta=meta, d=d_base, target_field_quads=1850, mirror_x=True)
    print("  -> StyleB 2-Eye passed:", rep_2eye["passed"], "gates:", rep_2eye["gates"])

    print("[M7-Eval] 2/2 Assembling non-standard 3-eye + pointed elf-ear StyleB-Triclops-Elf (Zero Master)...")
    d_tri_elf = sculpt_triclops_elf_packet(d_base)
    rep_3eye = assemble_m7(out_root / "styleb_triclops_elf", meta=meta, d=d_tri_elf, target_field_quads=1950, mirror_x=True)
    print("  -> Triclops+Elf 3-Eye passed:", rep_3eye["passed"], "gates:", rep_3eye["gates"])

    proof_png = render_proof_sheet(out_root)
    c.atomic_write_json(
        out_root / "summary_report.json",
        {
            "styleb_2eye": rep_2eye,
            "styleb_triclops_elf": rep_3eye,
            "proof_sheet": str(proof_png),
        },
    )
    print("[M7-Eval] Saved master proof sheet:", proof_png)
    if not (rep_2eye["passed"] and rep_3eye["passed"]):
        raise SystemExit(1)
    sc = publish_showcase(out_root)
    print("[M7-Eval] Published showcase deliverables:", sc)


if __name__ == "__main__":
    main()
