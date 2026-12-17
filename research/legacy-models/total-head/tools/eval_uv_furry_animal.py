"""Evaluate UVSeamEdgeGNN v3 on 6 Unseen Furry / Mobian / Animal Heads (metrics + 4-col sheet)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.compare_artist_vs_pred_uv import (  # noqa: E402
    BLENDER_EXE,
    compute_seam_metrics,
    compute_uv_distortion_metrics,
    render_uv_layout_2d,
)
from total_head.contracts import fit_canonical_box  # noqa: E402
from total_head.uv.edge_gnn import build_edge_graph  # noqa: E402
from total_head.uv.unwrap_blender import predict_skin_uv_seams  # noqa: E402

CURATED = ROOT / "data/raw/objaverse_cc/curated"
UV_SAMPLES = ROOT / "data/uv_seam_corpus/samples"

TARGET_ANIMALS: List[Tuple[str, str, Path]] = [
    ("uv_rig_832512f4", "Val | Mobian Nazo", UV_SAMPLES / "uv_rig_832512f4.npz"),
    ("uv_rig_2d0973f9", "Test | Furry Dragon", UV_SAMPLES / "uv_rig_2d0973f9.npz"),
    ("b411d069", "Unseen | Minotaur", CURATED / "mobian_cartoon_head__b411d069a463471ebd7f7e9ed56495c9.npz"),
    ("ef8c34a9", "Unseen | Anthro Raccoon", CURATED / "anthro_furry_head__ef8c34a9399c4d9fb484b297c00c1ba1.npz"),
    ("add3156c", "Unseen | Anthro Bunny", CURATED / "anthro_furry_head__add3156c5e5749e2b3269269e211b0ff.npz"),
    ("5b964829", "Unseen | Dragon Base", CURATED / "mobian_cartoon_head__5b96482914194800ae48e697c0d9e431.npz"),
]


def _load_canonical_skin(npz_p: Path) -> Tuple[np.ndarray, np.ndarray, Optional[np.ndarray], Optional[np.ndarray]]:
    d = dict(np.load(npz_p, allow_pickle=False))
    verts = d["vertices"].astype(np.float32)
    faces = d["faces"].astype(np.int32)
    if "face_parts" in d and (d["face_parts"] == 0).any():
        sub_f = faces[d["face_parts"] == 0]
        used = np.unique(sub_f[sub_f >= 0])
        rm = {int(ov): i for i, ov in enumerate(used)}
        skin_v = verts[used]
        skin_f = np.full_like(sub_f, -1)
        for ri, row in enumerate(sub_f):
            for ci, x in enumerate(row):
                if x >= 0:
                    skin_f[ri, ci] = rm[int(x)]
    else:
        skin_v, skin_f = verts, faces

    skin_v = fit_canonical_box(skin_v, margin=1.05).to_canonical(skin_v).astype(np.float32)
    edges = d["edges"].astype(np.int32) if "edges" in d else build_edge_graph(skin_v, skin_f, compute_sym=False)["edges"]
    gt_mask = d["edge_seam"].astype(bool) if "edge_seam" in d else None
    return skin_v, skin_f, edges, gt_mask


def run_blender_animal_eval(jobs: List[Dict], tmp_dir: Path) -> Dict[str, Dict]:
    """Run Blender 5.2 LSCM + average_islands_scale + 1.45x hero boost + front/back/checker renders."""
    cfg_p = tmp_dir / "animal_jobs.json"
    cfg_p.write_text(json.dumps(jobs), encoding="utf-8")
    out_meta_p = tmp_dir / "animal_results.json"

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

mat_seam = bpy.data.materials.new("Seam_Pred"); mat_seam.use_nodes = True
mat_seam.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.10, 0.88, 0.98, 1.0)
mat_seam.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value = (0.10, 0.88, 0.98, 1.0)
mat_seam.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 1.6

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
    uv_polys, pts_polys, face_uv_keys, uv_to_faces = [], [], [], {{}}
    flipped, zero_f = 0, 0
    hero_dens, other_dens = [], []
    for fi, f in enumerate(bm.faces):
        pts_uv = [(float(l[uv_lay].uv.x), float(l[uv_lay].uv.y)) for l in f.loops]
        pts_3d = [[float(l.vert.co.x), float(l.vert.co.y), float(l.vert.co.z)] for l in f.loops]
        area2 = sum(pts_uv[i][0]*pts_uv[(i+1)%len(pts_uv)][1] - pts_uv[(i+1)%len(pts_uv)][0]*pts_uv[i][1] for i in range(len(pts_uv)))
        if abs(area2) < 1e-8:
            zero_f += 1
        elif area2 < 0.0:
            flipped += 1
        dens = abs(area2 * 0.5) / max(float(f.calc_area()), 1e-8)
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

out_all = {{}}
for job in jobs:
    d = np.load(job["mesh_npz"])
    verts = d["vertices"].astype(np.float32)
    polys = [[int(x) for x in f if x >= 0] for f in d["faces"]]
    seam_set = {{(min(int(a), int(b)), max(int(a), int(b))) for a, b in job["pred_seam_edges"]}}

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
    bpy.ops.uv.average_islands_scale()
    bpy.ops.object.mode_set(mode="OBJECT")

    bm_u = bmesh.new(); bm_u.from_mesh(me)
    bm_u.faces.ensure_lookup_table()
    uv_l = bm_u.loops.layers.uv.active
    f_keys, u2f = [], {{}}
    for fi, f in enumerate(bm_u.faces):
        ks = [(round(l[uv_l].uv.x, 4), round(l[uv_l].uv.y, 4)) for l in f.loops]
        f_keys.append(ks)
        for k in ks:
            u2f.setdefault(k, []).append(fi)
    isl_of = [-1] * len(bm_u.faces); isl_faces = []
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
    bpy.ops.uv.pack_islands(margin=0.025, rotate=False)
    bpy.ops.object.mode_set(mode="OBJECT")

    out_all[job["id"]] = _collect_uv_stats(me)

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
        seam_obj.data.materials.append(mat_seam)

    set_cam(30.0, z_pos=0.05)
    sc.render.filepath = job["front_seam_png"]
    bpy.ops.render.render(write_still=True)

    set_cam(135.0, z_pos=0.12)
    sc.render.filepath = job["back_seam_png"]
    bpy.ops.render.render(write_still=True)

    if seam_obj is not None:
        sd = seam_obj.data
        bpy.data.objects.remove(seam_obj, do_unlink=True)
        bpy.data.curves.remove(sd)

    me.materials.clear(); me.materials.append(mat_chk)
    set_cam(30.0, z_pos=0.05)
    sc.render.filepath = job["chk_png"]
    bpy.ops.render.render(write_still=True)

    bpy.data.objects.remove(o, do_unlink=True)
    bpy.data.meshes.remove(me)

Path({str(out_meta_p)!r}).write_text(json.dumps(out_all), encoding="utf-8")
"""
    spy = tmp_dir / "animal_bl.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True)
    return json.loads(out_meta_p.read_text(encoding="utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", type=Path, default=ROOT / "runs/uv-seam-gnn/best.pt")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "runs/uv-seam-gnn")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="uv_animal_"))
    jobs: List[Dict] = []
    seam_metrics_by_id: Dict[str, Dict] = {}

    for sid, label, npz_p in TARGET_ANIMALS:
        skin_v, skin_f, edges, gt_mask = _load_canonical_skin(npz_p)
        fp_zeros = np.zeros(len(skin_f), dtype=np.uint8)
        pred_seams, _ = predict_skin_uv_seams(args.ckpt, skin_v, skin_f, fp_zeros, thresh=None)

        has_gt = gt_mask is not None
        dummy_gt = gt_mask if has_gt else np.zeros(len(edges), dtype=bool)
        sm = compute_seam_metrics(skin_v, edges, dummy_gt, pred_seams)
        if not has_gt:
            sm = {
                "pred_seam_count": sm["pred_seam_count"],
                "pred_front_seam_ratio": sm["pred_front_seam_ratio"],
                "pred_deg1_ratio": sm["pred_deg1_ratio"],
                "pred_deg2_ratio": sm["pred_deg2_ratio"],
                "pred_sym_ratio": sm["pred_sym_ratio"],
            }
        seam_metrics_by_id[sid] = sm

        mesh_npz = tmp / f"{sid}_skin.npz"
        np.savez_compressed(mesh_npz, vertices=skin_v, faces=skin_f)
        jobs.append({
            "id": sid,
            "label": label,
            "mesh_npz": str(mesh_npz.resolve()),
            "pred_seam_edges": pred_seams.tolist(),
            "front_seam_png": str((tmp / f"{sid}_fseam.png").resolve()),
            "back_seam_png": str((tmp / f"{sid}_bseam.png").resolve()),
            "uv_png": str((tmp / f"{sid}_uv.png").resolve()),
            "chk_png": str((tmp / f"{sid}_chk.png").resolve()),
        })

    bl_raw = run_blender_animal_eval(jobs, tmp)
    summary: Dict[str, Dict] = {}
    sz = 256
    cols = 4
    sheet = Image.new("RGB", (cols * sz, len(jobs) * sz), (16, 18, 22))
    draw = ImageDraw.Draw(sheet)

    for r, job in enumerate(jobs):
        sid = job["id"]
        uv_raw = bl_raw[sid]
        render_uv_layout_2d(uv_raw["uv_polys"], uv_raw["island_ids"], Path(job["uv_png"]), sz=sz)
        uv_m = compute_uv_distortion_metrics(uv_raw)
        sm = seam_metrics_by_id[sid]
        summary[sid] = {"label": job["label"], "seam_metrics": sm, "pred_lscm": uv_m}

        f1_txt = f"F1={sm['f1']:.2f}" if "f1" in sm else f"sym={sm['pred_sym_ratio']:.2f}"
        panels = [
            (job["front_seam_png"], f"{job['label']} | fr={sm['pred_front_seam_ratio']:.2f}"),
            (job["back_seam_png"], f"Back Seams ({sm['pred_seam_count']}) | {f1_txt}"),
            (job["uv_png"], f"UV | isl={uv_m['uv_islands']} cov={uv_m['uv_coverage']:.2f} r={uv_m['face_texel_ratio']:.2f}"),
            (job["chk_png"], f"Checker | flip={uv_m['flipped_faces']} str={uv_m['conformal_stretch_median']:.2f}"),
        ]
        for c, (p_png, lbl) in enumerate(panels):
            im = Image.open(p_png).convert("RGB")
            sheet.paste(im, (c * sz, r * sz))
            draw.rectangle([c * sz + 2, r * sz + 2, c * sz + 248, r * sz + 20], fill=(0, 0, 0))
            draw.text((c * sz + 6, r * sz + 4), lbl[:38], fill=(240, 240, 240))

    sheet_p = args.out_dir / "furry_mobian_uv_sheet.png"
    sum_p = args.out_dir / "furry_mobian_uv_summary.json"
    sheet.save(sheet_p)
    sum_p.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Saved animal/furry UV sheet -> {sheet_p}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
