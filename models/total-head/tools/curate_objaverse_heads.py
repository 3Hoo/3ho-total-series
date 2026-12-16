"""Step 3 CPU tool:
Headless Blender quad recovery, canonical alignment (+Z up, -Y forward), strict quality
gates (quad_ratio >= 0.78, non_manifold < 3%, face count 250..3000), and visual curation sheets.
Also supports applying post-inspection 180-deg Z flips & writing curated_manifest.json.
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
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.ar.symmetry import extract_half_head  # noqa: E402
from total_head.ar.tokenizer import QuadStripTokenizer  # noqa: E402
from total_head.contracts import fit_canonical_box  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
OBJ_ROOT = ROOT / "data/raw/objaverse_cc"
CURATED_DIR = OBJ_ROOT / "curated"
STAGE_DIR = OBJ_ROOT / "stage_npz"

BLENDER_WORKER_CODE = r'''
import bpy, bmesh, json, sys
import numpy as np
from pathlib import Path

cfg = json.loads(open(sys.argv[-1], "r", encoding="utf-8").read())
out_records = []

IGNORE_NAMES = (
    "floor", "plane", "ground", "backdrop", "shadow", "wgt", "cs_", "cage",
    "light", "camera", "rig_helper", "cornea", "highlight", "eye_dot", "backdrop",
)

def classify_part(name: str) -> int:
    nm = name.lower()
    if any(k in nm for k in ("brow", "lash", "eyebrow", "eyelash")):
        return 3
    if any(k in nm for k in ("teeth", "tooth", "tongue", "mouth", "gum", "oral", "jaw_inner")):
        return 4
    if any(k in nm for k in ("eye", "iris", "pupil", "sclera")):
        if not any(k in nm for k in ("lid", "socket", "brow", "lash")):
            return -1  # assign L/R after canonical alignment
    return 0

def rejoin_quads(bm):
    # Do not restrict by cmp_uvs since glTF splits UVs along islands; preserve material boundaries only.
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

def eval_mesh(bm):
    nf = len(bm.faces)
    if nf == 0:
        return 0, 0.0, 1.0
    nq = sum(1 for f in bm.faces if len(f.verts) == 4)
    ne = max(len(bm.edges), 1)
    nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
    return nf, nq / nf, nm / ne

for job in cfg["jobs"]:
    uid = job["uid"]
    glb_path = job["glb_path"]
    out_npz = job["stage_npz"]
    rec = {"uid": uid, "category": job["category"], "license": job["license"], "name": job["name"]}
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=glb_path)

        mesh_objs = [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_viewport]
        valid_objs = []
        for o in mesh_objs:
            if any(k in o.name.lower() for k in IGNORE_NAMES):
                continue
            if len(o.data.polygons) < 12:
                continue
            mw = o.matrix_world
            pts = np.asarray([list(mw @ v.co) for v in o.data.vertices], dtype=np.float32)
            if len(pts) < 8:
                continue
            ext = pts.max(0) - pts.min(0)
            if float(ext.max()) < 1e-6:
                continue
            # Reject flat planes/cards
            if float(ext.min()) < 0.03 * float(ext.max()) and len(o.data.polygons) < 80:
                continue
            valid_objs.append((o, pts))

        if not valid_objs:
            rec["status"] = "reject:no_valid_mesh"
            out_records.append(rec)
            continue

        all_pts = np.concatenate([pts for _, pts in valid_objs], axis=0)
        lo, hi = all_pts.min(0), all_pts.max(0)
        ext = hi - lo
        width_x = float(max(ext[0], 1e-6))
        depth_y = float(max(ext[1], 1e-6))
        height_z = float(max(ext[2], 1e-6))
        horiz = max(width_x, depth_y)

        # Reject full-body rigs or overly elongated/flat objects
        has_head_bone = False
        for ao in bpy.data.objects:
            if ao.type == "ARMATURE":
                if any("head" in b.name.lower() for b in ao.data.bones):
                    has_head_bone = True
                    break
        if has_head_bone and height_z > 2.2 * horiz:
            rec["status"] = f"reject:full_body_armature(hz={height_z/horiz:.2f})"
            out_records.append(rec)
            continue
        # Reject long snout exclusions? Allow slightly deeper D/W for dragons/canines/ears, still reject flat planes & giant full bodies
        if not (0.50 <= height_z / max(width_x, 1e-6) <= 2.35 and 0.45 <= depth_y / max(width_x, 1e-6) <= 3.10):
            rec["status"] = f"reject:bbox_ratio(h/w={height_z/width_x:.2f},d/w={depth_y/width_x:.2f})"
            out_records.append(rec)
            continue

        # Merge into combined bmesh preserving per-face part ids
        comb_bm = bmesh.new()
        part_layer = comb_bm.faces.layers.int.new("part_id")
        for o, _ in valid_objs:
            bm = bmesh.new()
            bm.from_mesh(o.data)
            bmesh.ops.transform(bm, matrix=o.matrix_world, verts=bm.verts)
            # glTF duplicates vertices along UV/normal seams; weld coincident verts before quad recovery
            bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
            rejoin_quads(bm)

            # Determine per-material part id
            mat_pids = []
            for ms in o.material_slots:
                mname = ms.material.name if ms.material else ""
                p_mat = classify_part(mname)
                mat_pids.append(p_mat if p_mat != 0 else classify_part(o.name))
            obj_pid = classify_part(o.name)

            v_map = {}
            for v in bm.verts:
                v_map[v.index] = comb_bm.verts.new(v.co)
            for f in bm.faces:
                if len(f.verts) < 3:
                    continue
                try:
                    nf = comb_bm.faces.new([v_map[v.index] for v in f.verts])
                    pid = mat_pids[f.material_index] if (0 <= f.material_index < len(mat_pids)) else obj_pid
                    nf[part_layer] = pid
                except ValueError:
                    pass
            bm.free()

        comb_bm.verts.ensure_lookup_table()
        comb_bm.faces.ensure_lookup_table()
        nf, qr, nm_ratio = eval_mesh(comb_bm)
        rec["raw_faces"] = nf
        rec["raw_quad_ratio"] = round(qr, 4)

        if nf < 250:
            comb_bm.free()
            rec["status"] = f"reject:too_few_faces({nf})"
            out_records.append(rec)
            continue

        if qr < 0.78:
            comb_bm.free()
            rec["status"] = f"reject:low_quad_ratio({qr:.3f})"
            out_records.append(rec)
            continue

        # If > 3000 faces, test UNSUBDIV LOD preserving part_id via face centroid nearest match
        if nf > 3000:
            me_hi = bpy.data.meshes.new("hi_tmp")
            comb_bm.to_mesh(me_hi)
            # Store original face centroids & part ids
            hi_centers = np.asarray([list(f.calc_center_median()) for f in comb_bm.faces], dtype=np.float32)
            hi_pids = np.asarray([int(f[part_layer]) for f in comb_bm.faces], dtype=np.int32)
            o_hi = bpy.data.objects.new("hi_tmp_o", me_hi)
            bpy.context.scene.collection.objects.link(o_hi)

            lod_ok = False
            for iters in (2, 1):
                me_test = me_hi.copy()
                o_test = bpy.data.objects.new("lod_test", me_test)
                bpy.context.scene.collection.objects.link(o_test)
                bpy.context.view_layer.objects.active = o_test
                mod = o_test.modifiers.new("Dec", "DECIMATE")
                mod.decimate_type = "UNSUBDIV"
                mod.iterations = iters
                bpy.ops.object.modifier_apply(modifier="Dec")
                bm_lod = bmesh.new()
                bm_lod.from_mesh(me_test)
                rejoin_quads(bm_lod)
                nf_l, qr_l, nm_l = eval_mesh(bm_lod)
                bpy.data.objects.remove(o_test, do_unlink=True)
                bpy.data.meshes.remove(me_test)
                if 250 <= nf_l <= 3000 and qr_l >= 0.80 and nm_l < 0.03:
                    comb_bm.free()
                    comb_bm = bm_lod
                    part_layer = comb_bm.faces.layers.int.new("part_id")
                    comb_bm.faces.ensure_lookup_table()
                    lo_centers = np.asarray([list(f.calc_center_median()) for f in comb_bm.faces], dtype=np.float32)
                    dmat = np.linalg.norm(lo_centers[:, None, :] - hi_centers[None, :, :], axis=-1)
                    nn = dmat.argmin(axis=1)
                    for fi, f in enumerate(comb_bm.faces):
                        f[part_layer] = int(hi_pids[nn[fi]])
                    nf, qr, nm_ratio = nf_l, qr_l, nm_l
                    lod_ok = True
                    break
                bm_lod.free()

            bpy.data.objects.remove(o_hi, do_unlink=True)
            bpy.data.meshes.remove(me_hi)
            if not lod_ok:
                comb_bm.free()
                rec["status"] = f"reject:too_dense_or_lod_failed(raw={nf})"
                out_records.append(rec)
                continue

        if nf > 3000 or nf < 250 or qr < 0.78 or nm_ratio >= 0.03:
            comb_bm.free()
            rec["status"] = f"reject:post_gate(F={nf},Q={qr:.3f},nm={nm_ratio:.3f})"
            out_records.append(rec)
            continue

        # Triangulate any >4-gon only, keep tris & quads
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
        comb_bm.free()

        np.savez_compressed(
            out_npz,
            vertices=verts,
            faces=np.asarray(faces_list, dtype=np.int32),
            face_parts=np.asarray(parts_list, dtype=np.int32),
        )
        rec["status"] = "stage_ok"
        rec["faces"] = len(faces_list)
        rec["quad_ratio"] = round(qr, 4)
        rec["nm_ratio"] = round(nm_ratio, 4)
    except Exception as exc:
        rec["status"] = f"reject:err:{type(exc).__name__}:{str(exc)[:80]}"
    out_records.append(rec)

Path(cfg["out_json"]).write_text(json.dumps(out_records, indent=2), encoding="utf-8")
'''


def _canonical_align_and_save(rec: Dict, meta: Dict, stage_npz: Path, out_npz: Path) -> Dict:
    d = dict(np.load(stage_npz, allow_pickle=False))
    verts = d["vertices"].astype(np.float32)
    faces = d["faces"].astype(np.int32)
    fparts = d["face_parts"].astype(np.int32)

    # Initial centering to [-1, 1]^3 for clean symmetry check
    box0 = fit_canonical_box(verts, margin=1.05)
    v0 = box0.to_canonical(verts)

    # Check bilateral symmetry X=0 vs Y=0
    tree = cKDTree(v0)
    dx, _ = tree.query(np.column_stack([-v0[:, 0], v0[:, 1], v0[:, 2]]))
    dy, _ = tree.query(np.column_stack([v0[:, 0], -v0[:, 1], v0[:, 2]]))
    sym_x = float(np.median(dx))
    sym_y = float(np.median(dy))
    if sym_y < 0.75 * sym_x:
        # Rotate +90 deg around Z: (x, y, z) -> (-y, x, z)
        verts = np.column_stack([-verts[:, 1], verts[:, 0], verts[:, 2]]).astype(np.float32)
        v0 = box0.to_canonical(verts)

    # Front (-Y) vs Back (+Y) orientation heuristic
    flip_180 = False
    eye_mask = (fparts == -1) | (fparts == 1) | (fparts == 2)
    if eye_mask.any():
        eye_vs = np.unique(faces[eye_mask][faces[eye_mask] >= 0])
        if float(v0[eye_vs, 1].mean()) > 0.0:
            flip_180 = True
    else:
        # Nose/muzzle sticks out along forward axis near middle Z band
        band = (v0[:, 2] >= -0.35) & (v0[:, 2] <= 0.35) & (np.abs(v0[:, 0]) <= 0.35)
        if band.any():
            vb = v0[band, 1]
            # Compare 98th percentile protrusion magnitude (-Y vs +Y)
            neg_ext = float(np.percentile(-vb, 98))
            pos_ext = float(np.percentile(vb, 98))
            if pos_ext > neg_ext + 0.03:
                flip_180 = True

    if flip_180:
        verts = np.column_stack([-verts[:, 0], -verts[:, 1], verts[:, 2]]).astype(np.float32)

    box = fit_canonical_box(verts, margin=1.05)
    verts = box.to_canonical(verts)

    # Assign Eye_L (1, +X) / Eye_R (2, -X) cleanly after orientation
    final_parts = np.where(fparts < 0, 0, fparts).astype(np.uint8)
    for fi, fp in enumerate(fparts):
        if fp == -1:
            vs = [int(x) for x in faces[fi] if x >= 0]
            cx = float(verts[vs, 0].mean()) if vs else 0.0
            final_parts[fi] = 1 if cx >= 0.0 else 2

    quad_ratio = float((faces[:, 3] >= 0).sum()) / max(len(faces), 1)
    # Check AR tokenizer half/full compatibility
    tok_half_ok = False
    tok_len_half = -1
    try:
        hv, hf, hp = extract_half_head(verts, faces, final_parts, seam_tol=0.004)
        tok = QuadStripTokenizer(resolution=128, half_mode=True)
        t_seq = tok.encode(hv, hf, hp)
        tok_len_half = len(t_seq)
        tok_half_ok = tok_len_half <= 6144
    except Exception:
        tok_half_ok = False

    out_npz.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_npz,
        vertices=verts,
        faces=faces,
        face_parts=final_parts,
        category=np.asarray(rec["category"]),
        license=np.asarray(rec["license"]),
        uid=np.asarray(rec["uid"]),
        name=np.asarray(rec["name"]),
        quad_ratio=np.asarray(quad_ratio, dtype=np.float32),
    )

    return {
        **rec,
        "npz": str(out_npz),
        "V": int(len(verts)),
        "F": int(len(faces)),
        "quad_ratio": round(quad_ratio, 4),
        "tok_len_half": tok_len_half,
        "tok_half_ok": tok_half_ok,
        "flipped_init": flip_180,
        "user": meta.get("user", ""),
        "viewerUrl": meta.get("viewerUrl", ""),
        "likeCount": meta.get("likeCount", 0),
    }


def _render_panel(verts: np.ndarray, faces: np.ndarray, face_parts: np.ndarray, title: str, w: int = 440, h: int = 230) -> Image.Image:
    img = Image.new("RGB", (w, h), (242, 244, 248))
    draw = ImageDraw.Draw(img)
    part_colors = {
        0: (218, 198, 182),
        1: (108, 155, 224),
        2: (108, 155, 224),
        3: (88, 72, 68),
        4: (212, 118, 128),
    }
    hw = w // 2
    for pi, yaw_deg in enumerate((0.0, 34.0)):
        yaw = math.radians(yaw_deg)
        pitch = math.radians(-8.0 if pi == 1 else 0.0)
        cy, sy = math.cos(yaw), math.sin(yaw)
        cp, sp = math.cos(pitch), math.sin(pitch)
        x0, y0, z0 = verts[:, 0], verts[:, 1], verts[:, 2]
        xr = x0 * cy - y0 * sy
        yr = x0 * sy + y0 * cy
        zr = z0 * cp - yr * sp
        depth = yr * cp + z0 * sp
        scale = min(hw, h) * 0.38
        ox = pi * hw + hw * 0.5
        oy = h * 0.55
        px = ox + xr * scale
        py = oy - zr * scale
        order = []
        for fi, f in enumerate(faces):
            vs = [int(x) for x in f if x >= 0]
            if len(vs) >= 3:
                order.append((-float(depth[vs].mean()), fi, vs))
        order.sort(key=lambda t: t[0])
        for _, fi, vs in order:
            pts = [(float(px[v]), float(py[v])) for v in vs]
            draw.polygon(pts, fill=part_colors.get(int(face_parts[fi]), (200, 200, 200)), outline=(36, 40, 48))
    draw.text((6, 5), title, fill=(18, 22, 28))
    return img


def render_curation_sheets(passed: List[Dict], cols: int = 4, rows: int = 5) -> List[Path]:
    per_page = cols * rows
    pw, ph = 440, 230
    sheets: List[Path] = []
    # Sort by category then quad_ratio desc
    ordered = sorted(passed, key=lambda r: (r["category"], -r["quad_ratio"], r["uid"]))
    for page_idx in range(0, max(len(ordered), 1), per_page):
        chunk = ordered[page_idx : page_idx + per_page]
        if not chunk:
            break
        canvas = Image.new("RGB", (cols * pw, rows * ph), (242, 244, 248))
        for idx, rec in enumerate(chunk):
            r, c = divmod(idx, cols)
            d = np.load(rec["npz"], allow_pickle=False)
            cid = f"{rec['category'].split('_')[0]}_{rec['uid'][:8]}"
            title = f"{cid} | {rec['license']} | Q={rec['quad_ratio']:.2f} F={rec['F']} | {rec['name'][:22]}"
            panel = _render_panel(d["vertices"], d["faces"], d["face_parts"], title, pw, ph)
            canvas.paste(panel, (c * pw, r * ph))
        out_p = OBJ_ROOT / f"curation_sheet_{len(sheets) + 1:02d}.png"
        canvas.save(out_p)
        sheets.append(out_p)
    return sheets


VERIFIED_ACCEPT_PREFIXES = {
    # anime_head (3)
    "42842068": "anime_head",
    "d049b6a8": "anime_head",
    "5afff812": "anime_head",
    # anthro_furry_head (7)
    "add3156c": "anthro_furry_head",
    "e3e0348c": "anthro_furry_head",
    "40acb1a2": "anthro_furry_head",
    "51c1d7d9": "anthro_furry_head",
    "77a35b2d": "anthro_furry_head",
    "ef8c34a9": "anthro_furry_head",
    "6301b1b6": "anthro_furry_head",
    # game_stylized_head (8)
    "530191ef": "game_stylized_head",
    "44f05170": "game_stylized_head",
    "4e342baf": "game_stylized_head",
    "95a439d4": "game_stylized_head",
    "7cfb1928": "game_stylized_head",
    "1435e172": "game_stylized_head",
    "359ea48b": "game_stylized_head",
    "e472fa3f": "game_stylized_head",
    # human_real_head (9)
    "de3ec306": "human_real_head",
    "c1021efd": "human_real_head",
    "24a9f520": "human_real_head",
    "1e0855b2": "human_real_head",
    "bc6db2d7": "human_real_head",
    "0247a25a": "human_real_head",
    "2c544a61": "human_real_head",
    "f5c0bc1a": "human_real_head",
    "de8237b1": "human_real_head",
    # mobian_cartoon_head (9)
    "a20e03dd": "mobian_cartoon_head",
    "b8ac4c93": "mobian_cartoon_head",
    "5b964829": "mobian_cartoon_head",
    "5a6cbfd5": "mobian_cartoon_head",
    "d4cf88e5": "mobian_cartoon_head",
    "1af917cf": "mobian_cartoon_head",
    "b411d069": "mobian_cartoon_head",
    "c7ba3350": "mobian_cartoon_head",
    "01732756": "mobian_cartoon_head",
}

VISUAL_REJECT_REASONS = {
    "78578ae2": "too_primitive_blocky",
    "9ce0fc22": "full_body",
    "716bf79c": "full_body",
    "d1ab30ad": "full_body",
    "11769b72": "full_body",
    "124a4c00": "full_body",
    "39ba45ab": "full_body",
    "a2bd9666": "full_body",
    "ffb46306": "full_body",
    "c6bef34c": "too_primitive_sphere_blob",
    "509c61a2": "non_head_blob",
    "fe08e8a4": "duplicate_of_5afff812",
    "5be90122": "full_body",
    "c6472444": "full_body",
    "03887e00": "full_body_torso_arms",
    "9347cbbb": "has_trophy_plaque",
    "190b691e": "wire_guide_not_solid",
    "5b1a6aec": "duplicate_of_1435e172",
    "6172e063": "duplicate_of_1435e172",
    "647f4e54": "duplicate_of_1435e172",
    "68e96cdd": "duplicate_of_1435e172",
    "7db25326": "duplicate_of_1435e172",
    "8b52693b": "duplicate_of_1435e172",
    "b2d1cd8e": "duplicate_of_1435e172",
    "b9718170": "duplicate_of_1435e172",
    "d7523939": "duplicate_of_1435e172",
    "db531d13": "duplicate_of_1435e172",
    "e4f8e7f8": "duplicate_of_1435e172",
    "e6b621b4": "duplicate_of_1435e172",
    "fa04288e": "duplicate_of_1435e172",
    "18775829": "loomis_construction_guide",
    "07153daa": "non_head_treasure_chest",
    "4cb4d6cf": "too_primitive_uv_sphere",
    "e2a84e23": "too_primitive",
    "35dbd670": "full_body",
    "d47a946d": "featureless_planar_block",
    "d525db53": "non_head_mech_armor",
    "16789611": "extra_detached_hand",
    "88ed6191": "full_body",
    "acf56725": "deformed_icosphere",
    "1b37af00": "has_large_pedestal",
    "201dce60": "duplicate_of_d4cf88e5",
}


def run_finalize(rotate_90cw_uids: List[str]) -> None:
    pre_path = OBJ_ROOT / "curation_pre_visual.json"
    pre = json.loads(pre_path.read_text(encoding="utf-8"))
    accepted: List[Dict] = []
    rejected_visual: List[Dict] = []

    for rec in pre["passed_items"]:
        uid = rec["uid"]
        pfx = uid[:8]
        if pfx not in VERIFIED_ACCEPT_PREFIXES:
            rejected_visual.append(
                {
                    "uid": uid,
                    "name": rec["name"],
                    "category": rec["category"],
                    "reason": VISUAL_REJECT_REASONS.get(pfx, "visual_reject"),
                }
            )
            continue

        npz_p = Path(rec["npz"])
        if pfx in rotate_90cw_uids:
            d = dict(np.load(npz_p, allow_pickle=False))
            v = d["vertices"].astype(np.float32)
            # Rotate -90 deg around Z: (x, y, z) -> (y, -x, z) so +X faces -Y
            v_rot = np.column_stack([v[:, 1], -v[:, 0], v[:, 2]]).astype(np.float32)
            d["vertices"] = fit_canonical_box(v_rot, margin=1.05).to_canonical(v_rot)
            np.savez_compressed(npz_p, **d)
        accepted.append(rec)

    by_cat: Dict[str, int] = {}
    for rec in accepted:
        by_cat[rec["category"]] = by_cat.get(rec["category"], 0) + 1

    # Render curated_accepted sheets
    per_page = 20
    pw, ph = 440, 230
    ordered = sorted(accepted, key=lambda r: (r["category"], -r["quad_ratio"], r["uid"]))
    sheet_paths: List[str] = []
    for si, start in enumerate(range(0, len(ordered), per_page), 1):
        chunk = ordered[start : start + per_page]
        rows = math.ceil(len(chunk) / 4)
        canvas = Image.new("RGB", (4 * pw, rows * ph), (242, 244, 248))
        for idx, rec in enumerate(chunk):
            r, c = divmod(idx, 4)
            d = np.load(rec["npz"], allow_pickle=False)
            cid = f"{rec['category'].split('_')[0]}_{rec['uid'][:8]}"
            title = f"{cid} | {rec['license']} | Q={rec['quad_ratio']:.2f} F={rec['F']} | {rec['name'][:22]}"
            panel = _render_panel(d["vertices"], d["faces"], d["face_parts"], title, pw, ph)
            canvas.paste(panel, (c * pw, r * ph))
        sp = OBJ_ROOT / f"curated_accepted_{si:02d}.png"
        canvas.save(sp)
        sheet_paths.append(str(sp))

    manifest = {
        "schema": 1,
        "accepted_count": len(accepted),
        "accepted_by_category": by_cat,
        "visual_rejected_count": len(rejected_visual),
        "accepted_sheets": sheet_paths,
        "accepted": accepted,
        "visual_rejected": rejected_visual,
    }
    man_p = OBJ_ROOT / "curated_manifest.json"
    man_p.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Finalized curated manifest: accepted={len(accepted)} by_cat={by_cat} -> {man_p}")
    print("Sheets:", sheet_paths)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-size", type=int, default=30)
    ap.add_argument("--flip-uids", nargs="*", default=[], help="UIDs to rotate 180 deg around Z after visual check")
    ap.add_argument("--finalize", action="store_true", help="Apply visual curation whitelist and write curated_manifest.json")
    ap.add_argument("--rot90-uids", nargs="*", default=["1435e172"], help="UID prefixes to rotate -90 deg Z during finalize")
    args = ap.parse_args()

    if args.finalize:
        run_finalize(args.rot90_uids)
        return

    prov_path = OBJ_ROOT / "provenance.json"
    if not prov_path.exists():
        raise FileNotFoundError(f"Missing {prov_path}. Run fetch_objaverse_cc_heads.py first.")
    prov: Dict[str, Dict] = json.loads(prov_path.read_text(encoding="utf-8"))

    if args.flip_uids:
        for uid in args.flip_uids:
            hits = list(CURATED_DIR.glob(f"*__{uid}*.npz"))
            for p in hits:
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
        return

    STAGE_DIR.mkdir(parents=True, exist_ok=True)
    CURATED_DIR.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="curate_obj_"))
    worker_py = tmp_dir / "blender_curate.py"
    worker_py.write_text(BLENDER_WORKER_CODE, encoding="utf-8")

    items = list(prov.values())
    all_records: List[Dict] = []
    for i in range(0, len(items), args.batch_size):
        batch = items[i : i + args.batch_size]
        jobs = []
        for m in batch:
            jobs.append(
                {
                    "uid": m["uid"],
                    "category": m["category"],
                    "license": m["license"],
                    "name": m["name"],
                    "glb_path": m["glb_path"],
                    "stage_npz": str(STAGE_DIR / f"{m['category']}__{m['uid']}.npz"),
                }
            )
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
        all_records.extend(batch_recs)
        ok_cnt = sum(1 for r in all_records if r.get("status") == "stage_ok")
        print(f"[blender] {min(i + len(batch), len(items))}/{len(items)} processed | stage_ok={ok_cnt}", flush=True)

    passed: List[Dict] = []
    rejected: List[Dict] = []
    for r in all_records:
        if r.get("status") != "stage_ok":
            rejected.append(r)
            continue
        uid = r["uid"]
        st_npz = STAGE_DIR / f"{r['category']}__{uid}.npz"
        cur_npz = CURATED_DIR / f"{r['category']}__{uid}.npz"
        fin = _canonical_align_and_save(r, prov[uid], st_npz, cur_npz)
        passed.append(fin)

    sheets = render_curation_sheets(passed)
    by_cat = {}
    for r in passed:
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
    rej_reasons = {}
    for r in rejected:
        k = r.get("status", "unknown").split("(")[0]
        rej_reasons[k] = rej_reasons.get(k, 0) + 1

    summary = {
        "total_downloaded": len(items),
        "stage_passed": len(passed),
        "rejected": len(rejected),
        "passed_by_category": by_cat,
        "rejected_reasons": rej_reasons,
        "sheets": [str(s) for s in sheets],
        "passed_items": passed,
        "rejected_items": rejected,
    }
    (OBJ_ROOT / "curation_pre_visual.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Curation complete: passed={len(passed)}/{len(items)} | by_cat={by_cat}")
    print("Rejected reasons:", rej_reasons)
    print("Sheets:", [str(s) for s in sheets])


if __name__ == "__main__":
    main()
