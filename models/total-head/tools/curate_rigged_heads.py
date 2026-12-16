"""Step 2 & 3 CPU tool:
Surgical bare-head + separated facial part (Skin, Eye_L/R, Brow_Lash, Oral) + UV-seam extraction
from rigged CC0/CC-BY Objaverse characters, exact eye-anchored canonical alignment (+Z up, -Y forward),
and high-res Blender EEVEE verification sheets.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.render_category_showcase import render_showcase  # noqa: E402
from total_head.ar.symmetry import extract_half_head  # noqa: E402
from total_head.ar.tokenizer import QuadStripTokenizer  # noqa: E402
from total_head.contracts import fit_canonical_box  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
RIG_ROOT = ROOT / "data/raw/objaverse_rigged"
STAGE_DIR = RIG_ROOT / "stage_npz"
CURATED_DIR = RIG_ROOT / "curated"

BLENDER_RIG_WORKER = r'''
import bpy, bmesh, json, re, sys
import numpy as np
from pathlib import Path

cfg = json.loads(open(sys.argv[-1], "r", encoding="utf-8").read())
out_records = []

EXCL_RE = re.compile(
    r"(?:^|[^a-z])(hair|bangs?|ponytail|braid|ahoge|hat|helmet|glasses|goggles?|scarf|"
    r"cloth|clothes|shirt|dress|jacket|coat|pants?|skirt|shoe|boot|glove|weapon|sword|"
    r"bag|cape|wings?|tail|collar|necklace|earring|choker|ribbon|crown|mask|visor|"
    r"outline|backface|inverted|cornea|highlight|eye_dot|eyewhite_shine|shadow|"
    r"floor|backdrop|ground|torso|body_cloth)(?:$|[^a-z])"
)
HAIR_BONE_RE = re.compile(
    r"(?:^|[^a-z])(hair|bangs?|ponytail|braid|ahoge|ribbon|hat|glasses|earring|accessory|quill_hair)(?:$|[^a-z])"
)
EYE_WORD_RE = re.compile(r"(eye|iris|pupil|sclera|eyeball)")
BROW_WORD_RE = re.compile(r"(brow|eyebrow|lash|eyelash|eyeline|eyeliner)")
ORAL_WORD_RE = re.compile(r"(teeth|tooth|tongue|mouth|oral|gum|fang)")

HEAD_VG_KEEP = (
    "head", "neck", "face", "eye", "jaw", "ear", "tongue", "brow", "lash",
    "cheek", "lip", "chin", "nose", "mouth", "skull", "cranium", "muzzle", "snout",
)
BODY_VG_EXCL = (
    "hair", "bang", "tail", "breast", "chest", "spine", "hips", "pelvis",
    "shoulder", "upperarm", "upper_arm", "forearm", "hand", "thigh", "calf",
    "leg", "foot", "clavicle", "rib", "quill_hair",
)

def _is_bone_widget(o) -> bool:
    nm = o.name.lower()
    if nm.startswith(("icosphere", "wgt-", "cs_", "bone")):
        if len(o.material_slots) == 0 or (len(o.data.polygons) == 80 and len(o.data.vertices) == 42):
            return True
    return False

def classify_part(name: str) -> int:
    nm = name.lower()
    # Check explicit facial part keywords BEFORE generic exclusions so Plane_Eye_0 etc. survive!
    if BROW_WORD_RE.search(nm):
        if "hair" not in nm:
            return 3
    if ORAL_WORD_RE.search(nm):
        if not any(k in nm for k in ("mouth_mask", "face_mask")):
            return 4
    if EYE_WORD_RE.search(nm):
        if not any(k in nm for k in ("lid", "socket", "brow", "lash", "cornea", "highlight", "eye_dot", "eyewhite_shine", "shadow", "glasses")):
            return -1
    if EXCL_RE.search(nm):
        return -2
    return 0

def _vg_part(vg_name: str) -> int:
    nm = vg_name.lower()
    if BROW_WORD_RE.search(nm):
        return 3
    if ORAL_WORD_RE.search(nm):
        return 4
    if EYE_WORD_RE.search(nm):
        if not any(k in nm for k in ("lid", "socket", "brow", "lash", "cornea", "highlight")):
            return -1
    return 0

def rejoin_quads(bm):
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

def eval_bm(bm):
    nf = len(bm.faces)
    if nf == 0:
        return 0, 0.0, 1.0
    nq = sum(1 for f in bm.faces if len(f.verts) == 4)
    ne = max(len(bm.edges), 1)
    nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
    return nf, nq / nf, nm / ne

def _qkey(co):
    return (round(float(co[0]), 4), round(float(co[1]), 4), round(float(co[2]), 4))

for job in cfg["jobs"]:
    uid = job["uid"]
    glb_path = job["glb_path"]
    out_npz = job["stage_npz"]
    rec = {"uid": uid, "category": job["category"], "license": job["license"], "name": job["name"]}
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=glb_path)

        mesh_objs = [
            o for o in bpy.data.objects
            if o.type == "MESH" and not o.hide_viewport and len(o.data.polygons) >= 6 and not _is_bone_widget(o)
        ]
        if not mesh_objs:
            rec["status"] = "reject:no_meshes"
            out_records.append(rec)
            continue

        all_pts = []
        for o in mesh_objs:
            if any(k in o.name.lower() for k in ("floor", "ground", "backdrop", "shadow")):
                continue
            mw = o.matrix_world
            pts = [list(mw @ v.co) for v in o.data.vertices]
            if pts:
                all_pts.extend(pts)
        if not all_pts:
            rec["status"] = "reject:empty_pts"
            out_records.append(rec)
            continue
        all_pts_arr = np.asarray(all_pts, dtype=np.float32)
        body_lo, body_hi = all_pts_arr.min(0), all_pts_arr.max(0)
        body_h = float(max(body_hi[2] - body_lo[2], 1e-4))
        body_w = float(max(body_hi[0] - body_lo[0], 1e-4))

        # Armature recursive Head bone subtree + neck bones
        head_pos = None
        neck_z = None
        has_armature = False
        head_bone_names = set()
        hair_bone_names = set()
        for ao in bpy.data.objects:
            if ao.type != "ARMATURE":
                continue
            has_armature = True
            amw = ao.matrix_world
            root_heads = []
            for b in ao.data.bones:
                bn = b.name.lower()
                bh = amw @ b.head_local
                if "head" in bn and "end" not in bn:
                    root_heads.append(b)
                    if head_pos is None:
                        head_pos = np.asarray([bh.x, bh.y, bh.z], dtype=np.float32)
                if "neck" in bn:
                    head_bone_names.add(bn)
                    if neck_z is None:
                        neck_z = float(bh.z)
            # Walk recursive descendants of head bone(s)
            stack = list(root_heads)
            seen_b = set()
            while stack:
                cb = stack.pop()
                cbn = cb.name.lower()
                if cbn in seen_b:
                    continue
                seen_b.add(cbn)
                if HAIR_BONE_RE.search(cbn):
                    hair_bone_names.add(cbn)
                    # Descendants of a hair bone are also hair!
                    for ch in cb.children_recursive:
                        hair_bone_names.add(ch.name.lower())
                        seen_b.add(ch.name.lower())
                else:
                    head_bone_names.add(cbn)
                    stack.extend(cb.children)

        is_full_body = has_armature and (body_h > 1.8 * max(body_w * 0.45, 1e-4)) and (head_pos is not None or neck_z is not None)
        has_shapekeys = any(o.data.shape_keys is not None and len(o.data.shape_keys.key_blocks) > 1 for o in mesh_objs)
        rec["has_shapekeys"] = bool(has_shapekeys)

        comb_bm = bmesh.new()
        part_layer = comb_bm.faces.layers.int.new("part_id")
        uv_seam_coord_pairs = set()

        for o in mesh_objs:
            full_obj_label = f"{o.name} {o.data.name} {o.parent.name if o.parent else ''}"
            obj_pid = classify_part(full_obj_label)
            if obj_pid == -2:
                continue

            me = o.data
            mw = o.matrix_world
            verts_w = np.asarray([list(mw @ v.co) for v in me.vertices], dtype=np.float32)
            if len(verts_w) < 6:
                continue
            obj_h = float(verts_w[:, 2].max() - verts_w[:, 2].min())

            mat_pids = []
            for ms in o.material_slots:
                mname = ms.material.name if ms.material else ""
                p_m = classify_part(mname)
                if p_m == -2:
                    mat_pids.append(-2)
                elif p_m != 0:
                    mat_pids.append(p_m)
                else:
                    mat_pids.append(obj_pid)

            # Determine per-vertex head mask + vertex-group facial part override (for single-material UV-baked meshes!)
            keep_vert = np.ones(len(verts_w), dtype=bool)
            head_vg_ids = set()
            excl_vg_ids = set()
            vg_eye_ids, vg_brow_ids, vg_oral_ids = set(), set(), set()
            for vg in o.vertex_groups:
                vgn = vg.name.lower()
                if vgn in hair_bone_names or any(k in vgn for k in BODY_VG_EXCL):
                    excl_vg_ids.add(vg.index)
                elif vgn in head_bone_names or any(k in vgn for k in HEAD_VG_KEEP):
                    head_vg_ids.add(vg.index)
                vp = _vg_part(vgn)
                if vp == -1:
                    vg_eye_ids.add(vg.index)
                elif vp == 3:
                    vg_brow_ids.add(vg.index)
                elif vp == 4:
                    vg_oral_ids.add(vg.index)

            vert_vg_pid = np.zeros(len(verts_w), dtype=np.int32)
            if vg_eye_ids or vg_brow_ids or vg_oral_ids:
                for vi, v in enumerate(me.vertices):
                    we = sum(g.weight for g in v.groups if g.group in vg_eye_ids)
                    wb = sum(g.weight for g in v.groups if g.group in vg_brow_ids)
                    wo = sum(g.weight for g in v.groups if g.group in vg_oral_ids)
                    if we >= 0.50:
                        vert_vg_pid[vi] = -1
                    elif wb >= 0.50:
                        vert_vg_pid[vi] = 3
                    elif wo >= 0.50:
                        vert_vg_pid[vi] = 4

            if is_full_body and obj_h > 0.32 * body_h:
                if head_vg_ids:
                    hw = np.zeros(len(verts_w), dtype=np.float32)
                    ew = np.zeros(len(verts_w), dtype=np.float32)
                    for vi, v in enumerate(me.vertices):
                        for g in v.groups:
                            if g.group in head_vg_ids:
                                hw[vi] += g.weight
                            elif g.group in excl_vg_ids:
                                ew[vi] += g.weight
                    if int((hw >= 0.35).sum()) >= 20:
                        keep_vert = (hw >= 0.35) & (ew < 0.35)
                    elif neck_z is not None or head_pos is not None:
                        zc = (neck_z - 0.04 * body_h) if neck_z is not None else (head_pos[2] - 0.09 * body_h)
                        keep_vert = verts_w[:, 2] >= zc
                        if head_pos is not None:
                            keep_vert &= np.hypot(verts_w[:, 0] - head_pos[0], verts_w[:, 1] - head_pos[1]) <= 0.25 * body_h
                elif neck_z is not None or head_pos is not None:
                    zc = (neck_z - 0.04 * body_h) if neck_z is not None else (head_pos[2] - 0.09 * body_h)
                    keep_vert = verts_w[:, 2] >= zc
                    if head_pos is not None:
                        keep_vert &= np.hypot(verts_w[:, 0] - head_pos[0], verts_w[:, 1] - head_pos[1]) <= 0.25 * body_h

            bm = bmesh.new()
            bm.from_mesh(me)
            bmesh.ops.transform(bm, matrix=mw, verts=bm.verts)
            bm.verts.ensure_lookup_table()
            bm.faces.ensure_lookup_table()

            tmp_pl = bm.faces.layers.int.new("tmp_pid")
            del_faces = []
            for f in bm.faces:
                pid = mat_pids[f.material_index] if (0 <= f.material_index < len(mat_pids)) else obj_pid
                if pid == -2:
                    del_faces.append(f)
                    continue
                if is_full_body and obj_h > 0.32 * body_h:
                    if sum(1 for v in f.verts if keep_vert[v.index]) < 2:
                        del_faces.append(f)
                        continue
                # Vertex-group eye/brow/oral promotion if material/object gave Skin (0)
                if pid == 0 and (vg_eye_ids or vg_brow_ids or vg_oral_ids):
                    v_pids = [int(vert_vg_pid[v.index]) for v in f.verts]
                    if sum(1 for p in v_pids if p == -1) >= max(2, len(v_pids) // 2):
                        pid = -1
                    elif sum(1 for p in v_pids if p == 3) >= max(2, len(v_pids) // 2):
                        pid = 3
                    elif sum(1 for p in v_pids if p == 4) >= max(2, len(v_pids) // 2):
                        pid = 4
                f[tmp_pl] = pid
            if del_faces:
                bmesh.ops.delete(bm, geom=del_faces, context="FACES")

            if len(bm.faces) == 0:
                bm.free()
                continue

            uv_lay = bm.loops.layers.uv.active
            bnd_counts = {}
            for e in bm.edges:
                if e.seam:
                    k0, k1 = _qkey(e.verts[0].co), _qkey(e.verts[1].co)
                    uv_seam_coord_pairs.add((k0, k1) if k0 <= k1 else (k1, k0))
                elif len(e.link_faces) == 1:
                    k0, k1 = _qkey(e.verts[0].co), _qkey(e.verts[1].co)
                    pair = (k0, k1) if k0 <= k1 else (k1, k0)
                    bnd_counts[pair] = bnd_counts.get(pair, 0) + 1
                elif uv_lay is not None and len(e.link_faces) == 2:
                    f0, f1 = e.link_faces[0], e.link_faces[1]
                    v0, v1 = e.verts[0], e.verts[1]
                    uv0a = next(l[uv_lay].uv for l in f0.loops if l.vert == v0)
                    uv0b = next(l[uv_lay].uv for l in f0.loops if l.vert == v1)
                    uv1a = next(l[uv_lay].uv for l in f1.loops if l.vert == v0)
                    uv1b = next(l[uv_lay].uv for l in f1.loops if l.vert == v1)
                    if (uv0a - uv1a).length > 1e-4 or (uv0b - uv1b).length > 1e-4:
                        k0, k1 = _qkey(v0.co), _qkey(v1.co)
                        uv_seam_coord_pairs.add((k0, k1) if k0 <= k1 else (k1, k0))
            for pair, cnt in bnd_counts.items():
                if cnt >= 2:
                    uv_seam_coord_pairs.add(pair)

            bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
            rejoin_quads(bm)
            tmp_pl = bm.faces.layers.int.get("tmp_pid")

            v_map = {}
            for v in bm.verts:
                v_map[v.index] = comb_bm.verts.new(v.co)
            for f in bm.faces:
                if len(f.verts) < 3:
                    continue
                try:
                    nf_new = comb_bm.faces.new([v_map[v.index] for v in f.verts])
                    pid = int(f[tmp_pl]) if tmp_pl is not None else 0
                    nf_new[part_layer] = pid if pid >= -1 else 0
                except ValueError:
                    pass
            bm.free()

        comb_bm.verts.ensure_lookup_table()
        comb_bm.faces.ensure_lookup_table()
        nf, qr, nm_ratio = eval_bm(comb_bm)
        rec["raw_faces"] = nf
        rec["raw_quad_ratio"] = round(qr, 4)

        eye_raw = sum(1 for f in comb_bm.faces if int(f[part_layer]) in (-1, 1, 2))
        if eye_raw < 8:
            comb_bm.free()
            rec["status"] = f"reject:no_separated_eyes(eye_faces={eye_raw})"
            out_records.append(rec)
            continue

        if nf < 300:
            comb_bm.free()
            rec["status"] = f"reject:too_few_faces({nf})"
            out_records.append(rec)
            continue

        if qr < 0.78:
            comb_bm.free()
            rec["status"] = f"reject:low_quad_ratio({qr:.3f})"
            out_records.append(rec)
            continue

        if nf > 5200:
            if nf > 30000:
                comb_bm.free()
                rec["status"] = f"reject:too_dense({nf})"
                out_records.append(rec)
                continue
            comb_bm.verts.index_update()
            # Keep Skin untouched up to 3600 faces; decimate dense Eye/Brow/Oral spheres first!
            part_budgets = {0: 3600, -1: 420, 3: 450, 4: 450}
            new_comb = bmesh.new()
            new_pl = new_comb.faces.layers.int.new("part_id")
            for pid_val in (0, -1, 3, 4):
                p_faces = [f for f in comb_bm.faces if int(f[part_layer]) == pid_val]
                if not p_faces:
                    continue
                used_vs = list({v for f in p_faces for v in f.verts})
                v_rm = {v.index: i for i, v in enumerate(used_vs)}
                me_p = bpy.data.meshes.new(f"part_{pid_val}")
                me_p.from_pydata([list(v.co) for v in used_vs], [], [[v_rm[v.index] for v in f.verts] for f in p_faces])
                o_p = bpy.data.objects.new(f"part_{pid_val}", me_p)
                bpy.context.scene.collection.objects.link(o_p)
                budget = part_budgets.get(pid_val, 450)
                for p_pass in range(2):
                    if len(me_p.polygons) <= budget:
                        break
                    bpy.context.view_layer.objects.active = o_p
                    mod = o_p.modifiers.new(f"Dec_{p_pass}", "DECIMATE")
                    mod.decimate_type = "UNSUBDIV"
                    mod.iterations = 2
                    bpy.ops.object.modifier_apply(modifier=mod.name)
                    bm_p = bmesh.new(); bm_p.from_mesh(me_p)
                    rejoin_quads(bm_p)
                    bm_p.to_mesh(me_p); bm_p.free()

                bm_p = bmesh.new(); bm_p.from_mesh(me_p)
                rejoin_quads(bm_p)
                bm_p.verts.index_update()
                pv_map = {v.index: new_comb.verts.new(v.co) for v in bm_p.verts}
                for pf in bm_p.faces:
                    if len(pf.verts) >= 3:
                        try:
                            nf_p = new_comb.faces.new([pv_map[v.index] for v in pf.verts])
                            nf_p[new_pl] = pid_val
                        except ValueError:
                            pass
                bm_p.free()
                bpy.data.objects.remove(o_p, do_unlink=True)
                bpy.data.meshes.remove(me_p)

            comb_bm.free()
            comb_bm = new_comb
            part_layer = new_pl
            comb_bm.verts.ensure_lookup_table()
            comb_bm.faces.ensure_lookup_table()
            nf, qr, nm_ratio = eval_bm(comb_bm)
            eye_raw = sum(1 for f in comb_bm.faces if int(f[part_layer]) in (-1, 1, 2))
            if eye_raw < 8 or nf > 5200 or nf < 300 or qr < 0.78 or nm_ratio >= 0.04:
                comb_bm.free()
                rec["status"] = f"reject:lod_failed(F={nf},Q={qr:.3f},nm={nm_ratio:.3f},eye={eye_raw})"
                out_records.append(rec)
                continue

        if nf > 5200 or nf < 300 or qr < 0.78 or nm_ratio >= 0.04:
            comb_bm.free()
            rec["status"] = f"reject:post_gate(F={nf},Q={qr:.3f},nm={nm_ratio:.3f})"
            out_records.append(rec)
            continue

        comb_bm.verts.index_update()
        verts = np.asarray([list(v.co) for v in comb_bm.verts], dtype=np.float32)
        faces_list, parts_list = [], []
        for f in comb_bm.faces:
            vs = [v.index for v in f.verts]
            pid = int(f[part_layer])
            if len(vs) == 3:
                faces_list.append([vs[0], vs[1], vs[2], -1]); parts_list.append(pid)
            elif len(vs) == 4:
                faces_list.append(vs); parts_list.append(pid)
            else:
                for ti in range(1, len(vs) - 1):
                    faces_list.append([vs[0], vs[ti], vs[ti + 1], -1]); parts_list.append(pid)

        seam_edges = []
        if uv_seam_coord_pairs:
            v_qkeys = [_qkey(v) for v in verts]
            for e in comb_bm.edges:
                k0, k1 = v_qkeys[e.verts[0].index], v_qkeys[e.verts[1].index]
                pair = (k0, k1) if k0 <= k1 else (k1, k0)
                if pair in uv_seam_coord_pairs:
                    a, b = e.verts[0].index, e.verts[1].index
                    seam_edges.append([a, b] if a < b else [b, a])
        comb_bm.free()

        np.savez_compressed(
            out_npz,
            vertices=verts,
            faces=np.asarray(faces_list, dtype=np.int32),
            face_parts=np.asarray(parts_list, dtype=np.int32),
            uv_seam_edges=np.asarray(seam_edges, dtype=np.int32).reshape(-1, 2),
        )
        rec["status"] = "stage_ok"
        rec["faces"] = len(faces_list)
        rec["quad_ratio"] = round(qr, 4)
        rec["nm_ratio"] = round(nm_ratio, 4)
        rec["num_uv_seams"] = len(seam_edges)
    except Exception as exc:
        rec["status"] = f"reject:err:{type(exc).__name__}:{str(exc)[:80]}"
    out_records.append(rec)

Path(cfg["out_json"]).write_text(json.dumps(out_records, indent=2), encoding="utf-8")
'''


def _filter_detached_components(
    verts: np.ndarray,
    faces: np.ndarray,
    fparts: np.ndarray,
    uv_seams: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Remove disconnected floating torso/cross/hand chunks far from the main Skin head cluster."""
    from collections import deque

    if len(faces) == 0:
        return verts, faces, fparts, uv_seams

    v_to_f: List[List[int]] = [[] for _ in range(len(verts))]
    for fi, f in enumerate(faces):
        for vi in f:
            if vi >= 0:
                v_to_f[int(vi)].append(fi)

    comp_id = np.full(len(faces), -1, dtype=np.int32)
    comps: List[List[int]] = []
    for fi in range(len(faces)):
        if comp_id[fi] != -1:
            continue
        cid = len(comps)
        q = deque([fi])
        comp_id[fi] = cid
        members = []
        while q:
            cur = q.popleft()
            members.append(cur)
            for vi in faces[cur]:
                if vi < 0:
                    continue
                for nb in v_to_f[int(vi)]:
                    if comp_id[nb] == -1:
                        comp_id[nb] = cid
                        q.append(nb)
        comps.append(members)

    if len(comps) <= 1:
        return verts, faces, fparts, uv_seams

    eye_f = (fparts == -1) | (fparts == 1) | (fparts == 2)
    eye_vs = np.unique(faces[eye_f][faces[eye_f] >= 0]) if eye_f.any() else np.arange(len(verts))
    eye_c = verts[eye_vs].mean(axis=0)

    # Pick main Skin head component: largest Skin component whose centroid is reasonably near eyes
    best_cid = -1
    best_score = -1.0
    for cid, flist in enumerate(comps):
        skin_cnt = sum(1 for fi in flist if fparts[fi] == 0)
        if skin_cnt < 20:
            continue
        c_vs = np.unique(faces[flist][faces[flist] >= 0])
        c_center = verts[c_vs].mean(axis=0)
        dist = float(np.linalg.norm(c_center - eye_c))
        score = float(skin_cnt) / (1.0 + dist * dist * 4.0)
        if score > best_score:
            best_score = score
            best_cid = cid

    if best_cid == -1:
        return verts, faces, fparts, uv_seams

    head_vs = np.unique(faces[comps[best_cid]][faces[comps[best_cid]] >= 0])
    c_head = verts[head_vs].mean(axis=0)
    r_head = float(max(np.linalg.norm(verts[head_vs] - c_head[None, :], axis=1).max(), 1e-4))

    keep_faces_mask = np.zeros(len(faces), dtype=bool)
    for cid, flist in enumerate(comps):
        if cid == best_cid:
            keep_faces_mask[flist] = True
            continue
        has_eye = any(fparts[fi] in (-1, 1, 2) for fi in flist)
        if has_eye:
            keep_faces_mask[flist] = True
            continue
        c_vs = np.unique(faces[flist][faces[flist] >= 0])
        c_center = verts[c_vs].mean(axis=0)
        if float(np.linalg.norm(c_center - c_head)) <= 1.45 * r_head:
            keep_faces_mask[flist] = True

    if keep_faces_mask.all():
        return verts, faces, fparts, uv_seams

    kept_f = faces[keep_faces_mask]
    kept_p = fparts[keep_faces_mask]
    used = np.unique(kept_f[kept_f >= 0])
    remap = np.full(len(verts), -1, dtype=np.int32)
    remap[used] = np.arange(len(used), dtype=np.int32)
    new_v = verts[used]
    new_f = np.where(kept_f >= 0, remap[np.maximum(kept_f, 0)], -1)
    if len(uv_seams) > 0:
        m0 = remap[uv_seams[:, 0]]
        m1 = remap[uv_seams[:, 1]]
        valid_s = (m0 >= 0) & (m1 >= 0)
        new_seams = np.column_stack([m0[valid_s], m1[valid_s]]).astype(np.int32)
    else:
        new_seams = uv_seams
    return new_v, new_f, kept_p, new_seams


def _eye_anchored_align_and_save(rec: Dict, meta: Dict, st_npz: Path, out_npz: Path) -> Dict:
    d = dict(np.load(st_npz, allow_pickle=False))
    verts = d["vertices"].astype(np.float32)
    faces = d["faces"].astype(np.int32)
    fparts = d["face_parts"].astype(np.int32)
    uv_seams = d["uv_seam_edges"].astype(np.int32)
    verts, faces, fparts, uv_seams = _filter_detached_components(verts, faces, fparts, uv_seams)

    eye_f_mask = (fparts == -1) | (fparts == 1) | (fparts == 2)
    eye_vs = np.unique(faces[eye_f_mask][faces[eye_f_mask] >= 0])
    if len(eye_vs) < 4:
        return {**rec, "status": "reject:few_eye_verts"}

    eye_pts = verts[eye_vs]
    skin_mask = fparts == 0
    skin_vs = np.unique(faces[skin_mask][faces[skin_mask] >= 0]) if skin_mask.any() else np.arange(len(verts))
    skin_center = verts[skin_vs].mean(axis=0)
    eye_center = eye_pts.mean(axis=0)

    # PCA on XY coordinates of eye vertices -> principal axis separates left vs right eye
    xy = eye_pts[:, :2] - eye_pts[:, :2].mean(axis=0, keepdims=True)
    cov = np.cov(xy.T) if len(xy) > 2 else np.eye(2)
    eigvals, eigvecs = np.linalg.eigh(cov)
    lr_axis = eigvecs[:, int(np.argmax(eigvals))]  # unit vector in XY along eye-to-eye line
    lr_axis = lr_axis / max(float(np.linalg.norm(lr_axis)), 1e-8)
    # Candidate forward direction orthogonal to lr_axis in XY: (-lr_y, lr_x)
    fwd = np.array([-lr_axis[1], lr_axis[0]], dtype=np.float32)
    # Pick sign of fwd so (eye_center_xy - skin_center_xy) has positive dot with fwd (eyes point forward = -Y)
    if float(np.dot(eye_center[:2] - skin_center[:2], fwd)) < 0:
        fwd = -fwd
    # Right-handed rotation mapping lr_axis -> +X, -fwd -> +Y (so +fwd -> -Y forward!)
    # Check determinant (+X, +Y): new_x = [lr_axis], new_y = [-fwd]
    lr_final = np.array([-fwd[1], fwd[0]], dtype=np.float32)  # cross(new_y, +Z) = +X = (-(-fwd_y), -fwd_x) = (fwd_y, -fwd_x)? Wait: det([lr, -fwd]) = +1 => lr_x*(-fwd_y) - lr_y*(-fwd_x) = +1 => lr_x = -fwd_y, lr_y = fwd_x!
    lr_final = np.array([-fwd[1], fwd[0]], dtype=np.float32)
    # Wait: let's verify: cross((lr_final), (-fwd))_z = (-fwd_y)*( -fwd_y) - (fwd_x)*(-fwd_x) = +1 > 0! Right-handed!
    v_rot = verts.copy()
    v_rot[:, 0] = verts[:, 0] * lr_final[0] + verts[:, 1] * lr_final[1]
    v_rot[:, 1] = verts[:, 0] * (-fwd[0]) + verts[:, 1] * (-fwd[1])

    box = fit_canonical_box(v_rot, margin=1.05)
    v_canon = box.to_canonical(v_rot)

    # Split Eye_L (+X >= 0 -> 1) and Eye_R (-X < 0 -> 2)
    final_parts = np.where(fparts < 0, 0, fparts).astype(np.uint8)
    for fi, fp in enumerate(fparts):
        if fp in (-1, 1, 2):
            vs = [int(x) for x in faces[fi] if x >= 0]
            cx = float(v_canon[vs, 0].mean()) if vs else 0.0
            final_parts[fi] = 1 if cx >= 0.0 else 2

    cnt_l = int((final_parts == 1).sum())
    cnt_r = int((final_parts == 2).sum())
    if cnt_l < 4 or cnt_r < 4:
        return {**rec, "status": f"reject:unbalanced_eyes(L={cnt_l},R={cnt_r})"}

    # Estimate eye style (flat_sheet vs globe) from Eye_L depth/width ratio
    el_vs = np.unique(faces[final_parts == 1][faces[final_parts == 1] >= 0])
    el_ext = v_canon[el_vs].max(0) - v_canon[el_vs].min(0)
    eye_style = "flat_sheet" if float(el_ext[1]) / max(float(el_ext[0]), 1e-5) < 0.50 else "globe"

    # Reject bad head proportions (e.g. half torso accidentally leaked)
    ext = v_canon.max(0) - v_canon.min(0)
    if float(ext[2]) / max(float(ext[0]), 1e-5) > 2.4 or float(ext[2]) / max(float(ext[0]), 1e-5) < 0.45:
        return {**rec, "status": f"reject:post_aspect(z/x={ext[2]/max(ext[0],1e-5):.2f})"}

    quad_ratio = float((faces[:, 3] >= 0).sum()) / max(len(faces), 1)
    tok_len_half = -1
    try:
        hv, hf, hp = extract_half_head(v_canon, faces, final_parts, seam_tol=0.004)
        tok = QuadStripTokenizer(resolution=128, half_mode=True)
        tok_len_half = len(tok.encode(hv, hf, hp))
    except Exception:
        tok_len_half = -1

    out_npz.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_npz,
        vertices=v_canon.astype(np.float32),
        faces=faces,
        face_parts=final_parts,
        uv_seam_edges=uv_seams,
        has_shapekeys=np.asarray(bool(rec.get("has_shapekeys", False))),
        eye_style=np.asarray(eye_style),
        category=np.asarray(rec["category"]),
        license=np.asarray(rec["license"]),
        uid=np.asarray(rec["uid"]),
        name=np.asarray(rec["name"]),
    )
    return {
        **rec,
        "status": "ok",
        "npz": str(out_npz),
        "V": int(len(v_canon)),
        "F": int(len(faces)),
        "quad_ratio": round(quad_ratio, 4),
        "eye_style": eye_style,
        "eye_l_faces": cnt_l,
        "eye_r_faces": cnt_r,
        "has_brow": bool((final_parts == 3).any()),
        "has_oral": bool((final_parts == 4).any()),
        "brow_faces": int((final_parts == 3).sum()),
        "oral_faces": int((final_parts == 4).sum()),
        "tok_len_half": tok_len_half,
        "user": meta.get("user", ""),
        "viewerUrl": meta.get("viewerUrl", ""),
        "likeCount": meta.get("likeCount", 0),
    }


def _flip_uids_180z(uids: List[str]) -> None:
    for pfx in uids:
        for p in CURATED_DIR.glob(f"*__{pfx}*.npz"):
            d = dict(np.load(p, allow_pickle=False))
            v = d["vertices"].astype(np.float32)
            d["vertices"] = np.column_stack([-v[:, 0], -v[:, 1], v[:, 2]]).astype(np.float32)
            fp = d["face_parts"].astype(np.uint8)
            fp_new = fp.copy()
            fp_new[fp == 1] = 2
            fp_new[fp == 2] = 1
            d["face_parts"] = fp_new
            np.savez_compressed(p, **d)
            print(f"Flipped 180Z: {p.name}")


def _finalize_manifest(accept_prefixes: List[str]) -> None:
    pre = json.loads((RIG_ROOT / "curation_pre_visual.json").read_text(encoding="utf-8"))
    acc_set = set(accept_prefixes)
    accepted: List[Dict] = []
    rejected_visual: List[Dict] = []
    for x in pre["passed_items"]:
        if x["uid"][:8] in acc_set:
            accepted.append(x)
        else:
            rejected_visual.append({"uid": x["uid"], "name": x["name"], "category": x["category"]})

    by_cat: Dict[str, int] = {}
    eye_styles: Dict[str, int] = {}
    for x in accepted:
        by_cat[x["category"]] = by_cat.get(x["category"], 0) + 1
        eye_styles[x["eye_style"]] = eye_styles.get(x["eye_style"], 0) + 1

    ordered = sorted(accepted, key=lambda r: (r["category"], -int(r["has_brow"]), -r["quad_ratio"], r["uid"]))
    sheet_paths: List[str] = []
    for page_i, start in enumerate(range(0, len(ordered), 10), 1):
        chunk = ordered[start : start + 10]
        recs_show = [
            {
                "key": f"{x['category']}_{x['uid'][:8]}",
                "npz": x["npz"],
                "label": (
                    f"[{x['category']}] {x['uid'][:8]} | {x['name'][:26]} | "
                    f"Q={x['quad_ratio']:.2f} F={x['F']} | {x['eye_style']} "
                    f"B={'Y' if x['has_brow'] else 'N'} O={'Y' if x['has_oral'] else 'N'} "
                    f"SK={'Y' if x['has_shapekeys'] else 'N'} UV={x.get('num_uv_seams',0)}"
                ),
            }
            for x in chunk
        ]
        sp = RIG_ROOT / f"verified_rigged_showcase_{page_i:02d}.png"
        render_showcase(recs_show, sp)
        sheet_paths.append(str(sp))

    manifest = {
        "schema": 1,
        "accepted_count": len(accepted),
        "accepted_by_category": by_cat,
        "eye_styles": eye_styles,
        "with_brow": sum(1 for x in accepted if x["has_brow"]),
        "with_oral": sum(1 for x in accepted if x["has_oral"]),
        "with_shapekeys": sum(1 for x in accepted if x["has_shapekeys"]),
        "with_uv_seams": sum(1 for x in accepted if x.get("num_uv_seams", 0) > 0),
        "showcase_sheets": sheet_paths,
        "accepted": accepted,
        "visual_rejected": rejected_visual,
    }
    mp = RIG_ROOT / "curated_rigged_manifest.json"
    mp.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Finalized rigged manifest: accepted={len(accepted)} by_cat={by_cat} -> {mp}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-size", type=int, default=25)
    ap.add_argument("--retry-candidates", action="store_true", help="Re-run only prior passed + lod_failed/too_dense/post_aspect GLBs")
    ap.add_argument("--new-only", action="store_true", help="Process only newly downloaded GLBs not yet in curation_pre_visual.json and render rigged_r2_sheet_*.png")
    ap.add_argument("--flip-uids", nargs="*", default=[], help="UID prefixes to flip 180Z")
    ap.add_argument("--finalize-uids", nargs="*", default=[], help="UID prefixes to keep in curated_rigged_manifest.json")
    args = ap.parse_args()

    if args.flip_uids:
        _flip_uids_180z(args.flip_uids)
        if not args.finalize_uids:
            return
    if args.finalize_uids:
        _finalize_manifest(args.finalize_uids)
        return

    prov_p = RIG_ROOT / "provenance.json"
    if not prov_p.exists():
        raise FileNotFoundError(f"Missing {prov_p}")
    prov: Dict[str, Dict] = json.loads(prov_p.read_text(encoding="utf-8"))

    STAGE_DIR.mkdir(parents=True, exist_ok=True)
    CURATED_DIR.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="rig_curate_"))
    worker_py = tmp_dir / "rig_worker.py"
    worker_py.write_text(BLENDER_RIG_WORKER, encoding="utf-8")

    prior_passed: List[Dict] = []
    prior_rejected: List[Dict] = []
    sheet_prefix = "rigged_sheet"
    if args.retry_candidates and (RIG_ROOT / "curation_pre_visual.json").exists():
        pre = json.loads((RIG_ROOT / "curation_pre_visual.json").read_text(encoding="utf-8"))
        retry_uids = {x["uid"] for x in pre.get("passed_items", [])}
        for x in pre.get("rejected_items", []):
            st = x.get("status", "")
            if any(k in st for k in ("lod_failed", "too_dense", "post_aspect", "unbalanced_eyes")):
                retry_uids.add(x["uid"])
            else:
                prior_rejected.append(x)
        items = [prov[u] for u in retry_uids if u in prov]
        print(f"Retrying {len(items)} high-potential GLBs (keeping {len(prior_rejected)} prior non-retry rejects)")
    elif args.new_only and (RIG_ROOT / "curation_pre_visual.json").exists():
        pre = json.loads((RIG_ROOT / "curation_pre_visual.json").read_text(encoding="utf-8"))
        prior_passed = list(pre.get("passed_items", []))
        prior_rejected = list(pre.get("rejected_items", []))
        done_uids = {x["uid"] for x in prior_passed} | {x["uid"] for x in prior_rejected}
        items = [m for u, m in prov.items() if u not in done_uids]
        sheet_prefix = "rigged_r2_sheet"
        print(f"Processing {len(items)} newly added GLBs (existing passed={len(prior_passed)}, rejected={len(prior_rejected)})")
    else:
        items = list(prov.values())
    all_recs: List[Dict] = []
    for i in range(0, len(items), args.batch_size):
        batch = items[i : i + args.batch_size]
        jobs = [
            {
                "uid": m["uid"],
                "category": m["category"],
                "license": m["license"],
                "name": m["name"],
                "glb_path": m["glb_path"],
                "stage_npz": str(STAGE_DIR / f"{m['category']}__{m['uid']}.npz"),
            }
            for m in batch
        ]
        cfg_p = tmp_dir / f"cfg_{i}.json"
        out_p = tmp_dir / f"out_{i}.json"
        cfg_p.write_text(json.dumps({"jobs": jobs, "out_json": str(out_p)}), encoding="utf-8")
        subprocess.run(
            [str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(worker_py), "--", str(cfg_p)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        batch_recs = json.loads(out_p.read_text(encoding="utf-8"))
        all_recs.extend(batch_recs)
        ok_cnt = sum(1 for r in all_recs if r.get("status") == "stage_ok")
        print(f"[blender-rig] {min(i + len(batch), len(items))}/{len(items)} processed | stage_ok={ok_cnt}", flush=True)

    passed: List[Dict] = []
    rejected: List[Dict] = []
    for r in all_recs:
        if r.get("status") != "stage_ok":
            rejected.append(r)
            continue
        uid = r["uid"]
        fin = _eye_anchored_align_and_save(
            r,
            prov[uid],
            STAGE_DIR / f"{r['category']}__{uid}.npz",
            CURATED_DIR / f"{r['category']}__{uid}.npz",
        )
        if fin.get("status") == "ok":
            passed.append(fin)
        else:
            rejected.append(fin)

    all_passed = prior_passed + passed
    all_rejected = prior_rejected + rejected
    by_cat: Dict[str, int] = {}
    rej_reasons: Dict[str, int] = {}
    for r in all_passed:
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
    for r in all_rejected:
        k = r.get("status", "unknown").split("(")[0]
        rej_reasons[k] = rej_reasons.get(k, 0) + 1

    # Render paged Blender EEVEE showcase sheets (10 heads per page)
    ordered = sorted(passed, key=lambda r: (r["category"], -int(r["has_brow"]), -r["quad_ratio"], r["uid"]))
    sheet_paths: List[str] = []
    for page_i, start in enumerate(range(0, len(ordered), 10), 1):
        chunk = ordered[start : start + 10]
        recs_show = [
            {
                "key": f"{x['category']}_{x['uid'][:8]}",
                "npz": x["npz"],
                "label": (
                    f"[{x['category']}] {x['uid'][:8]} | {x['name'][:26]} | "
                    f"Q={x['quad_ratio']:.2f} F={x['F']} | {x['eye_style']} "
                    f"B={'Y' if x['has_brow'] else 'N'} O={'Y' if x['has_oral'] else 'N'} "
                    f"SK={'Y' if x['has_shapekeys'] else 'N'} UV={x.get('num_uv_seams',0)}"
                ),
            }
            for x in chunk
        ]
        sp = RIG_ROOT / f"{sheet_prefix}_{page_i:02d}.png"
        render_showcase(recs_show, sp)
        sheet_paths.append(str(sp))

    summary = {
        "total_downloaded": len(prov),
        "passed_count": len(all_passed),
        "rejected_count": len(all_rejected),
        "passed_by_category": by_cat,
        "rejected_reasons": rej_reasons,
        "sheets": sheet_paths,
        "passed_items": all_passed,
        "rejected_items": all_rejected,
    }
    (RIG_ROOT / "curation_pre_visual.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Rigged curation complete: batch_passed={len(passed)}/{len(items)}, total_passed={len(all_passed)}/{len(prov)} | by_cat={by_cat}")
    print("Rejected reasons:", rej_reasons)
    print("Sheets:", sheet_paths)


if __name__ == "__main__":
    main()
