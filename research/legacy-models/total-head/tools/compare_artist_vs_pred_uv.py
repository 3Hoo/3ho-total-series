"""Compare Artist GT Seams/UVs vs UVSeamEdgeGNN + Blender LSCM on Unseen Heads."""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import torch
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.uv.unwrap_blender import predict_skin_uv_seams  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
RIG_GRAPH_RAW = (Path(__file__).resolve().parents[3] / "research/rig-graph-head/data/raw")

TARGET_SAMPLES = [
    ("uv_heldout_amarillo", "Held-out | Amarillo", str(RIG_GRAPH_RAW / "native-head-sources/amarillo-blender-chan/blender-chan-free.blend"), "amarillo"),
    ("uv_rig_bf4635e8", "Val Unseen | Kite HxH", None, None),
    ("uv_studio_victoria", "Test Unseen | Victoria", str(RIG_GRAPH_RAW / "native-head-sources/victoria-v1/victoria-v1.blend"), "victoria"),
    ("uv_rig_2d0973f9", "Test Unseen | Dragon", None, None),
]


def compute_seam_metrics(
    verts: np.ndarray,
    edges: np.ndarray,
    gt_seam_mask: np.ndarray,
    pred_seam_edges: np.ndarray,
) -> Dict:
    pred_set = {(min(int(a), int(b)), max(int(a), int(b))) for a, b in pred_seam_edges}
    pred_mask = np.array([(min(int(e[0]), int(e[1])), max(int(e[0]), int(e[1]))) in pred_set for e in edges], dtype=bool)
    yt = gt_seam_mask.astype(bool)

    tp = int((pred_mask & yt).sum())
    fp = int((pred_mask & (~yt)).sum())
    fn = int(((~pred_mask) & yt).sum())
    prec = tp / max(tp + fp, 1)
    rec = tp / max(tp + fn, 1)
    f1 = (2.0 * prec * rec) / max(prec + rec, 1e-8)

    mids = 0.5 * (verts[edges[:, 0]] + verts[edges[:, 1]])
    gt_mids = mids[yt]
    pr_mids = mids[pred_mask]
    if len(gt_mids) > 0 and len(pr_mids) > 0:
        dm = torch.cdist(torch.from_numpy(pr_mids), torch.from_numpy(gt_mids))
        chamfer = float(dm.min(dim=1).values.mean().item() + dm.min(dim=0).values.mean().item())
    else:
        chamfer = 999.0

    # Front-face cleanliness: seams falling visibly on nose/cheeks/forehead (lower is cleaner)
    def _front_ratio(m_arr: np.ndarray) -> float:
        if len(m_arr) == 0:
            return 0.0
        front = (m_arr[:, 1] < -0.35) & (np.abs(m_arr[:, 0]) < 0.35) & (m_arr[:, 2] > -0.35)
        return float(front.mean())

    def _topo_sym(mask_b: np.ndarray, m_arr: np.ndarray) -> Tuple[float, float, float]:
        se = edges[mask_b]
        if len(se) == 0:
            return 1.0, 0.0, 0.0
        from collections import Counter as _Ctr
        deg = _Ctr()
        for a, b in se:
            deg[int(a)] += 1
            deg[int(b)] += 1
        dvals = list(deg.values())
        d1 = sum(1 for x in dvals if x == 1) / max(len(dvals), 1)
        d2 = sum(1 for x in dvals if x == 2) / max(len(dvals), 1)
        mir = m_arr.copy()
        mir[:, 0] = -mir[:, 0]
        sym_r = float((np.linalg.norm(m_arr[:, None, :] - mir[None, :, :], axis=-1).min(axis=1) < 0.06).mean())
        return float(d1), float(d2), sym_r

    pr_d1, pr_d2, pr_sym = _topo_sym(pred_mask, pr_mids)
    gt_d1, gt_d2, gt_sym = _topo_sym(yt, gt_mids)

    return {
        "gt_seam_count": int(yt.sum()),
        "pred_seam_count": int(pred_mask.sum()),
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
        "seam_chamfer_l1": round(chamfer, 4),
        "gt_front_seam_ratio": round(_front_ratio(gt_mids), 4),
        "pred_front_seam_ratio": round(_front_ratio(pr_mids), 4),
        "gt_deg1_ratio": round(gt_d1, 4),
        "pred_deg1_ratio": round(pr_d1, 4),
        "gt_deg2_ratio": round(gt_d2, 4),
        "pred_deg2_ratio": round(pr_d2, 4),
        "gt_sym_ratio": round(gt_sym, 4),
        "pred_sym_ratio": round(pr_sym, 4),
    }


def compute_uv_distortion_metrics(uv_data: Dict) -> Dict:
    uv_polys = uv_data["uv_polys"]
    pts_polys = uv_data["pts_polys"]
    if not uv_polys:
        return {"uv_islands": 0, "flipped_faces": 0, "zero_faces": 0, "uv_coverage": 0.0, "area_distortion_std": 99.0, "conformal_stretch_median": 99.0}

    uv_areas = []
    areas_3d = []
    ratios_s = []
    for uvp, p3 in zip(uv_polys, pts_polys):
        k = len(uvp)
        u_arr = np.asarray(uvp, dtype=np.float64)
        p_arr = np.asarray(p3, dtype=np.float64)
        a2 = 0.5 * sum(u_arr[i, 0] * u_arr[(i + 1) % k, 1] - u_arr[(i + 1) % k, 0] * u_arr[i, 1] for i in range(k))
        uv_areas.append(a2)
        # 3D polygon area + triangle conformal stretch
        a3 = 0.0
        for ti in range(1, k - 1):
            e1 = p_arr[ti] - p_arr[0]
            e2 = p_arr[ti + 1] - p_arr[0]
            a3 += 0.5 * float(np.linalg.norm(np.cross(e1, e2)))
            # Build 2D local orthonormal tangent frame for triangle (p0, p_ti, p_ti+1)
            n1 = float(np.linalg.norm(e1))
            if n1 < 1e-8:
                continue
            t1 = e1 / n1
            fn = np.cross(e1, e2)
            fn_n = float(np.linalg.norm(fn))
            if fn_n < 1e-10:
                continue
            t2 = np.cross(fn / fn_n, t1)
            P = np.array([[n1, float(np.dot(e2, t1))], [0.0, float(np.dot(e2, t2))]], dtype=np.float64)
            du1 = u_arr[ti] - u_arr[0]
            du2 = u_arr[ti + 1] - u_arr[0]
            U = np.column_stack([du1, du2])
            if abs(np.linalg.det(P)) > 1e-10:
                J = U @ np.linalg.inv(P)
                sv = np.linalg.svd(J, compute_uv=False)
                if sv[1] > 1e-8:
                    ratios_s.append(float(sv[0] / sv[1]))
                else:
                    ratios_s.append(50.0)
        areas_3d.append(a3)

    uv_arr = np.asarray(uv_areas, dtype=np.float64)
    a3_arr = np.asarray(areas_3d, dtype=np.float64)
    valid = (uv_arr > 1e-8) & (a3_arr > 1e-8)
    coverage = float(np.clip(uv_arr[uv_arr > 0.0].sum(), 0.0, 2.0))
    if np.any(valid):
        rel = (uv_arr[valid] / uv_arr[valid].sum()) / (a3_arr[valid] / a3_arr[valid].sum())
        area_dist_std = float(np.std(np.log(np.clip(rel, 1e-4, 1e4))))
    else:
        area_dist_std = 99.0
    conf_med = float(np.median(ratios_s)) if ratios_s else 99.0

    return {
        "uv_islands": int(uv_data["uv_islands"]),
        "flipped_faces": int(uv_data["flipped_uv_faces"]),
        "zero_faces": int(uv_data["zero_uv_faces"]),
        "total_faces": int(len(uv_polys)),
        "uv_coverage": round(coverage, 4),
        "area_distortion_std": round(area_dist_std, 4),
        "conformal_stretch_median": round(min(conf_med, 99.0), 4),
        "face_texel_ratio": round(float(uv_data.get("face_texel_ratio", 1.0)), 4),
    }


def render_uv_layout_2d(uv_polys: List[List[List[float]]], island_ids: List[int], out_png: Path, sz: int = 256) -> None:
    """Rasterize [0, 1]^2 UV layout cleanly with distinct island tints and crisp white/blue edges."""
    img = Image.new("RGB", (sz, sz), (16, 20, 30))
    draw = ImageDraw.Draw(img, "RGBA")
    palette = [
        (56, 130, 214, 95),
        (72, 184, 168, 95),
        (214, 146, 68, 95),
        (178, 98, 212, 95),
        (106, 194, 96, 95),
        (216, 92, 126, 95),
    ]
    margin = 10
    span = sz - 2 * margin
    for poly, iid in zip(uv_polys, island_ids):
        pts = [(margin + float(u) * span, sz - margin - float(v) * span) for u, v in poly]
        if len(pts) < 3:
            continue
        col = palette[int(iid) % len(palette)]
        draw.polygon(pts, fill=col, outline=(220, 232, 248, 210))
    img.convert("RGB").save(out_png)


def run_blender_comparison(jobs: List[Dict], tmp_dir: Path) -> Dict[str, Dict]:
    """Run one headless Blender batch comparing Artist_LSCM vs Pred_LSCM (plus Artist_Orig from .blend)."""
    cfg_p = tmp_dir / "cmp_jobs.json"
    cfg_p.write_text(json.dumps(jobs), encoding="utf-8")
    out_meta_p = tmp_dir / "blender_results.json"

    bscript = f"""
import bpy, bmesh, json, math
import numpy as np
from pathlib import Path
from mathutils import Vector
from collections import deque

jobs = json.loads(open({str(cfg_p)!r}, "r", encoding="utf-8").read())
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 12
sc.render.resolution_x = 256
sc.render.resolution_y = 256
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 165.0), ("Fill", (2.0, -2.0, 0.5), 95.0), ("Back", (-1.5, 2.6, 1.6), 150.0)]:
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.2
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0,0,0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 52.0
cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o

def set_cam(yaw_deg, z_pos=0.06):
    rad = math.radians(yaw_deg)
    cam_o.location = (3.05 * math.sin(rad), -3.05 * math.cos(rad), z_pos)
    cam_o.rotation_euler = (Vector((0,0,0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()

mat_skin = bpy.data.materials.new("Skin_Gray"); mat_skin.use_nodes = True
mat_skin.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.78, 0.76, 0.75, 1.0)
mat_skin.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.75

mat_gt_seam = bpy.data.materials.new("Seam_GT"); mat_gt_seam.use_nodes = True
mat_gt_seam.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.95, 0.16, 0.18, 1.0)
mat_gt_seam.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value = (0.95, 0.16, 0.18, 1.0)
mat_gt_seam.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 1.6

mat_pr_seam = bpy.data.materials.new("Seam_Pred"); mat_pr_seam.use_nodes = True
mat_pr_seam.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.10, 0.88, 0.98, 1.0)
mat_pr_seam.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value = (0.10, 0.88, 0.98, 1.0)
mat_pr_seam.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 1.6

mat_chk = bpy.data.materials.new("UV_Checker"); mat_chk.use_nodes = True
nt = mat_chk.node_tree; nt.nodes.clear()
out_n = nt.nodes.new("ShaderNodeOutputMaterial")
bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
tex_chk = nt.nodes.new("ShaderNodeTexChecker")
tex_chk.inputs["Scale"].default_value = 24.0
tex_chk.inputs["Color1"].default_value = (0.90, 0.88, 0.84, 1.0)
tex_chk.inputs["Color2"].default_value = (0.22, 0.36, 0.62, 1.0)
tc = nt.nodes.new("ShaderNodeTexCoord")
nt.links.new(tc.outputs["UV"], tex_chk.inputs["Vector"])
nt.links.new(tex_chk.outputs["Color"], bsdf.inputs["Base Color"])
nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])

def _collect_uv_stats(me):
    bm = bmesh.new(); bm.from_mesh(me)
    uv_lay = bm.loops.layers.uv.active
    uv_polys = []
    pts_polys = []
    face_uv_keys = []
    uv_to_faces = {{}}
    flipped = 0
    zero_f = 0
    hero_dens, other_dens = [], []
    for fi, f in enumerate(bm.faces):
        pts_uv = [(float(l[uv_lay].uv.x), float(l[uv_lay].uv.y)) for l in f.loops]
        pts_3d = [[float(l.vert.co.x), float(l.vert.co.y), float(l.vert.co.z)] for l in f.loops]
        area2 = sum(pts_uv[i][0]*pts_uv[(i+1)%len(pts_uv)][1] - pts_uv[(i+1)%len(pts_uv)][0]*pts_uv[i][1] for i in range(len(pts_uv)))
        if abs(area2) < 1e-8:
            zero_f += 1
        elif area2 < 0.0:
            flipped += 1
        a3 = max(float(f.calc_area()), 1e-8)
        dens = abs(area2 * 0.5) / a3
        cm = f.calc_center_median()
        if cm.y < -0.25 and abs(cm.x) < 0.45:
            hero_dens.append(dens)
        else:
            other_dens.append(dens)
        uv_polys.append([[px, py] for px, py in pts_uv])
        pts_polys.append(pts_3d)
        keys = [(round(px, 4), round(py, 4)) for px, py in pts_uv]
        face_uv_keys.append(keys)
        for k in keys:
            uv_to_faces.setdefault(k, []).append(fi)
    face_texel_ratio = float(np.mean(hero_dens) / max(np.mean(other_dens), 1e-8)) if (hero_dens and other_dens) else 1.0
    island_ids = [-1] * len(bm.faces)
    islands = 0
    for fi in range(len(bm.faces)):
        if island_ids[fi] >= 0: continue
        q = deque([fi]); island_ids[fi] = islands
        while q:
            cur = q.popleft()
            for k in face_uv_keys[cur]:
                for nb in uv_to_faces.get(k, ()):
                    if island_ids[nb] < 0:
                        island_ids[nb] = islands; q.append(nb)
        islands += 1
    bm.free()
    return {{
        "uv_islands": islands,
        "flipped_uv_faces": flipped,
        "zero_uv_faces": zero_f,
        "uv_polys": uv_polys,
        "pts_polys": pts_polys,
        "island_ids": island_ids,
        "face_texel_ratio": face_texel_ratio,
    }}

def _eval_and_render_variant(verts, polys, seam_set, seam_mat, seam_png, checker_png, apply_hero_face=False):
    me = bpy.data.meshes.new("Skin_Eval")
    me.from_pydata(verts.tolist(), [], polys)
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.uv_layers.new(name="UVMap")
    o = bpy.data.objects.new("Skin_Eval", me)
    sc.collection.objects.link(o)

    bm = bmesh.new(); bm.from_mesh(me); bm.verts.index_update()
    seam_edge_pairs = []
    for e in bm.edges:
        k = (min(int(e.verts[0].index), int(e.verts[1].index)), max(int(e.verts[0].index), int(e.verts[1].index)))
        if k in seam_set:
            e.seam = True
            seam_edge_pairs.append([k[0], k[1]])
    bm.to_mesh(me); bm.free()

    bpy.context.view_layer.objects.active = o
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.unwrap(method="CONFORMAL", margin=0.025)
    if apply_hero_face:
        bpy.ops.uv.average_islands_scale()
    bpy.ops.object.mode_set(mode="OBJECT")

    if apply_hero_face:
        bm_u = bmesh.new(); bm_u.from_mesh(me)
        bm_u.faces.ensure_lookup_table()
        uv_l = bm_u.loops.layers.uv.active
        f_keys = []
        u2f = {{}}
        for fi, f in enumerate(bm_u.faces):
            ks = [(round(l[uv_l].uv.x, 4), round(l[uv_l].uv.y, 4)) for l in f.loops]
            f_keys.append(ks)
            for k in ks:
                u2f.setdefault(k, []).append(fi)
        isl_of = [-1] * len(bm_u.faces)
        isl_faces = []
        for fi in range(len(bm_u.faces)):
            if isl_of[fi] >= 0: continue
            cid = len(isl_faces); comp = []; q = deque([fi]); isl_of[fi] = cid
            while q:
                cur = q.popleft(); comp.append(cur)
                for k in f_keys[cur]:
                    for nb in u2f.get(k, ()):
                        if isl_of[nb] < 0: isl_of[nb] = cid; q.append(nb)
            isl_faces.append(comp)
        if isl_faces:
            best_cid = max(range(len(isl_faces)), key=lambda cid: sum(1 for fi in isl_faces[cid] if bm_u.faces[fi].calc_center_median().y < -0.25 and abs(bm_u.faces[fi].calc_center_median().x) < 0.45))
            hero_loops = [l for fi in set(isl_faces[best_cid]) for l in bm_u.faces[fi].loops]
            if hero_loops:
                cu = sum(l[uv_l].uv.x for l in hero_loops) / len(hero_loops)
                cv = sum(l[uv_l].uv.y for l in hero_loops) / len(hero_loops)
                sdu, sdv = 0.0, 0.0
                for fi in set(isl_faces[best_cid]):
                    ls = list(bm_u.faces[fi].loops)
                    for i in range(len(ls)):
                        l0, l1 = ls[i], ls[(i + 1) % len(ls)]
                        dz = float(l1.vert.co.z - l0.vert.co.z)
                        if abs(dz) > 0.35 * max((l1.vert.co - l0.vert.co).length, 1e-6):
                            sgn = 1.0 if dz > 0 else -1.0
                            sdu += sgn * float(l1[uv_l].uv.x - l0[uv_l].uv.x)
                            sdv += sgn * float(l1[uv_l].uv.y - l0[uv_l].uv.y)
                ang = math.atan2(sdu, sdv) if (abs(sdu) + abs(sdv)) > 1e-6 else 0.0
                ca, sa = math.cos(ang), math.sin(ang)
                for l in hero_loops:
                    du = (l[uv_l].uv.x - cu) * 1.45
                    dv = (l[uv_l].uv.y - cv) * 1.45
                    l[uv_l].uv = (cu + ca * du - sa * dv, cv + sa * du + ca * dv)
        bm_u.to_mesh(me); bm_u.free()

    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.pack_islands(margin=0.025, rotate=(not apply_hero_face))
    bpy.ops.object.mode_set(mode="OBJECT")

    uv_data = _collect_uv_stats(me)

    # Render seam view (Back-3Q 135 deg) with glowing curve tubes along seam edges
    me.materials.clear(); me.materials.append(mat_skin)
    seam_obj = None
    if seam_edge_pairs:
        sme = bpy.data.meshes.new("Seams_Curve_M")
        sme.from_pydata(verts.tolist(), seam_edge_pairs, [])
        seam_obj = bpy.data.objects.new("Seams_Curve_O", sme)
        sc.collection.objects.link(seam_obj)
        bpy.ops.object.select_all(action="DESELECT")
        seam_obj.select_set(True)
        bpy.context.view_layer.objects.active = seam_obj
        bpy.ops.object.convert(target="CURVE")
        seam_obj.data.bevel_depth = 0.008
        seam_obj.data.materials.append(seam_mat)

    set_cam(135.0, z_pos=0.12)
    sc.render.filepath = seam_png
    bpy.ops.render.render(write_still=True)

    if seam_obj is not None:
        sd = seam_obj.data
        bpy.data.objects.remove(seam_obj, do_unlink=True)
        bpy.data.curves.remove(sd)

    # Render checker view (Front-3Q 30 deg)
    me.materials.clear(); me.materials.append(mat_chk)
    set_cam(30.0, z_pos=0.05)
    sc.render.filepath = checker_png
    bpy.ops.render.render(write_still=True)

    bpy.data.objects.remove(o, do_unlink=True)
    bpy.data.meshes.remove(me)
    return uv_data

out_all = {{}}
for job in jobs:
    d = np.load(job["npz"])
    verts = d["vertices"].astype(np.float32)
    faces = d["faces"]
    polys = [[int(x) for x in f if x >= 0] for f in faces]
    gt_seams = {{(min(int(a), int(b)), max(int(a), int(b))) for a, b in job["gt_seam_edges"]}}
    pr_seams = {{(min(int(a), int(b)), max(int(a), int(b))) for a, b in job["pred_seam_edges"]}}

    gt_res = _eval_and_render_variant(verts, polys, gt_seams, mat_gt_seam, job["gt_seam_png"], job["gt_chk_png"], apply_hero_face=False)
    pr_res = _eval_and_render_variant(verts, polys, pr_seams, mat_pr_seam, job["pr_seam_png"], job["pr_chk_png"], apply_hero_face=True)

    res_entry = {{"artist_lscm": gt_res, "pred_lscm": pr_res}}

    # Also measure Artist Original Hand-Authored UV directly from .blend if provided
    if job.get("blend_path"):
        bpy.ops.wm.open_mainfile(filepath=job["blend_path"])
        obj = None
        if job["blend_tag"] == "amarillo" and "Body Top" in bpy.data.objects:
            obj = bpy.data.objects["Body Top"]
            bm = bmesh.new(); bm.from_mesh(obj.data)
            bmesh.ops.transform(bm, matrix=obj.matrix_world, verts=bm.verts)
            bmesh.ops.delete(bm, geom=[ff for ff in bm.faces if min(vv.co.z for vv in ff.verts) < 1.38], context="FACES")
            cme = bpy.data.meshes.new("am_uv"); bm.to_mesh(cme); bm.free()
            res_entry["artist_orig"] = _collect_uv_stats(cme)
            bpy.data.meshes.remove(cme)
        elif job["blend_tag"] == "victoria" and "GEO-victoria_body_upper" in bpy.data.objects:
            obj = bpy.data.objects["GEO-victoria_body_upper"]
            bm = bmesh.new(); bm.from_mesh(obj.data)
            bmesh.ops.transform(bm, matrix=obj.matrix_world, verts=bm.verts)
            zs = [vv.co.z for vv in bm.verts]; z_cut = max(zs) - 0.36 * (max(zs) - min(zs))
            bmesh.ops.delete(bm, geom=[ff for ff in bm.faces if min(vv.co.z for vv in ff.verts) < z_cut], context="FACES")
            cme = bpy.data.meshes.new("vic_uv"); bm.to_mesh(cme); bm.free()
            res_entry["artist_orig"] = _collect_uv_stats(cme)
            bpy.data.meshes.remove(cme)

        # Re-establish clean empty scene with lights/cam/mats for next job
        bpy.ops.wm.read_factory_settings(use_empty=True)
        sc = bpy.context.scene
        sc.render.engine = "BLENDER_EEVEE"
        sc.eevee.taa_render_samples = 12
        sc.render.resolution_x = 256
        sc.render.resolution_y = 256
        sc.render.image_settings.file_format = "PNG"
        w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
        w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
        for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 165.0), ("Fill", (2.0, -2.0, 0.5), 95.0), ("Back", (-1.5, 2.6, 1.6), 150.0)]:
            ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.2
            lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
            lo.rotation_euler = (Vector((0,0,0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
        cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 52.0
        cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o
        mat_skin = bpy.data.materials.new("Skin_Gray"); mat_skin.use_nodes = True
        mat_skin.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.78, 0.76, 0.75, 1.0)
        mat_skin.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.75
        mat_gt_seam = bpy.data.materials.new("Seam_GT"); mat_gt_seam.use_nodes = True
        mat_gt_seam.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.95, 0.16, 0.18, 1.0)
        mat_gt_seam.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value = (0.95, 0.16, 0.18, 1.0)
        mat_gt_seam.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 1.6
        mat_pr_seam = bpy.data.materials.new("Seam_Pred"); mat_pr_seam.use_nodes = True
        mat_pr_seam.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.10, 0.88, 0.98, 1.0)
        mat_pr_seam.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value = (0.10, 0.88, 0.98, 1.0)
        mat_pr_seam.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 1.6
        mat_chk = bpy.data.materials.new("UV_Checker"); mat_chk.use_nodes = True
        nt = mat_chk.node_tree; nt.nodes.clear()
        out_n = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        tex_chk = nt.nodes.new("ShaderNodeTexChecker")
        tex_chk.inputs["Scale"].default_value = 24.0
        tex_chk.inputs["Color1"].default_value = (0.90, 0.88, 0.84, 1.0)
        tex_chk.inputs["Color2"].default_value = (0.22, 0.36, 0.62, 1.0)
        tc = nt.nodes.new("ShaderNodeTexCoord")
        nt.links.new(tc.outputs["UV"], tex_chk.inputs["Vector"])
        nt.links.new(tex_chk.outputs["Color"], bsdf.inputs["Base Color"])
        nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])

    out_all[job["id"]] = res_entry

Path({str(out_meta_p)!r}).write_text(json.dumps(out_all), encoding="utf-8")
"""
    spy = tmp_dir / "cmp_bl.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True)
    return json.loads(out_meta_p.read_text(encoding="utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", type=Path, default=ROOT / "runs/uv-seam-gnn/best.pt")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "runs/uv-seam-gnn")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="uv_cmp_"))
    jobs = []
    seam_metrics_by_id: Dict[str, Dict] = {}

    for sid, label, blend_p, btag in TARGET_SAMPLES:
        npz_p = ROOT / "data/uv_seam_corpus/samples" / f"{sid}.npz"
        d = dict(np.load(npz_p, allow_pickle=False))
        verts = d["vertices"].astype(np.float32)
        faces = d["faces"].astype(np.int32)
        edges = d["edges"].astype(np.int32)
        gt_mask = d["edge_seam"].astype(bool)
        gt_seam_edges = edges[gt_mask].tolist()

        fp_zeros = np.zeros(len(faces), dtype=np.uint8)
        pred_seams, _ = predict_skin_uv_seams(args.ckpt, verts, faces, fp_zeros, thresh=None)
        seam_metrics_by_id[sid] = compute_seam_metrics(verts, edges, gt_mask, pred_seams)

        jobs.append({
            "id": sid,
            "label": label,
            "npz": str(npz_p.resolve()),
            "gt_seam_edges": gt_seam_edges,
            "pred_seam_edges": pred_seams.tolist(),
            "blend_path": blend_p,
            "blend_tag": btag,
            "gt_seam_png": str((tmp / f"{sid}_gt_seam.png").resolve()),
            "gt_uv_png": str((tmp / f"{sid}_gt_uv.png").resolve()),
            "gt_chk_png": str((tmp / f"{sid}_gt_chk.png").resolve()),
            "pr_seam_png": str((tmp / f"{sid}_pr_seam.png").resolve()),
            "pr_uv_png": str((tmp / f"{sid}_pr_uv.png").resolve()),
            "pr_chk_png": str((tmp / f"{sid}_pr_chk.png").resolve()),
        })

    bl_raw = run_blender_comparison(jobs, tmp)
    summary: Dict[str, Dict] = {}
    sz = 256
    cols = 6
    sheet = Image.new("RGB", (cols * sz, len(jobs) * sz), (16, 18, 22))
    draw = ImageDraw.Draw(sheet)

    for r, job in enumerate(jobs):
        sid = job["id"]
        bl = bl_raw[sid]
        gt_uv = bl["artist_lscm"]
        pr_uv = bl["pred_lscm"]
        render_uv_layout_2d(gt_uv["uv_polys"], gt_uv["island_ids"], Path(job["gt_uv_png"]), sz=sz)
        render_uv_layout_2d(pr_uv["uv_polys"], pr_uv["island_ids"], Path(job["pr_uv_png"]), sz=sz)

        gt_m = compute_uv_distortion_metrics(gt_uv)
        pr_m = compute_uv_distortion_metrics(pr_uv)
        sm = seam_metrics_by_id[sid]

        entry = {
            "label": job["label"],
            "seam_metrics": sm,
            "artist_lscm": gt_m,
            "pred_lscm": pr_m,
        }
        if "artist_orig" in bl:
            entry["artist_orig"] = compute_uv_distortion_metrics(bl["artist_orig"])
        summary[sid] = entry

        panels = [
            (job["gt_seam_png"], f"{job['label']} | GT Seams ({sm['gt_seam_count']})"),
            (job["gt_uv_png"], f"GT LSCM UV | isl={gt_m['uv_islands']} cov={gt_m['uv_coverage']:.2f}"),
            (job["gt_chk_png"], f"GT Checker | flip={gt_m['flipped_faces']} str={gt_m['conformal_stretch_median']:.2f}"),
            (job["pr_seam_png"], f"Pred Seams ({sm['pred_seam_count']}) | F1={sm['f1']:.2f}"),
            (job["pr_uv_png"], f"Pred LSCM UV | isl={pr_m['uv_islands']} cov={pr_m['uv_coverage']:.2f}"),
            (job["pr_chk_png"], f"Pred Checker | flip={pr_m['flipped_faces']} str={pr_m['conformal_stretch_median']:.2f}"),
        ]
        for c, (p_png, lbl) in enumerate(panels):
            im = Image.open(p_png).convert("RGB")
            sheet.paste(im, (c * sz, r * sz))
            draw.rectangle([c * sz + 2, r * sz + 2, c * sz + 248, r * sz + 20], fill=(0, 0, 0))
            draw.text((c * sz + 6, r * sz + 4), lbl[:38], fill=(240, 240, 240))

    sheet_p = args.out_dir / "artist_vs_pred_uv_sheet.png"
    sum_p = args.out_dir / "artist_vs_pred_uv_summary.json"
    sheet.save(sheet_p)
    sum_p.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Saved comparison sheet -> {sheet_p}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
