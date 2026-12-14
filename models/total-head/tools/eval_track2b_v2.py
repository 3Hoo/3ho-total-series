"""Evaluate Track 2B v2 E2E on 4 Unseen Real Heads (amarillo, rain, snow, raccoon):
Stage 1B PartSegGNN + 1-Edge Feature-Loop Thinning + Cavity-Clean QuadriFlow vs QuadWild-BiMDF + Multi-Part + UV v3.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bench_retopo_common import (  # noqa: E402
    BENCH_DIR,
    BLENDER_EXE,
    INPUTS_DIR,
    UV_CKPT_V3,
    compute_mesh_metrics,
    load_obj_vf,
    prepare_benchmark_inputs,
    run_e2e_uv_v3,
    save_obj_vf,
)
from total_head.ar.stage1_bridge import triangulate_padded_faces  # noqa: E402
from total_head.contracts import PART_LABELS, fit_canonical_box  # noqa: E402
from total_head.retopo.quad_remesh import (  # noqa: E402
    assemble_multipart_head,
    predict_thinned_loops_for_skin,
    prepare_stage1b_skin_and_parts,
    remesh_secondary_part_blender,
    remesh_skin_quadriflow,
    remesh_skin_quadwild,
)
from total_head.uv.unwrap_blender import predict_skin_uv_seams, unwrap_mesh_with_blender  # noqa: E402

PART_CKPT = ROOT / "runs/retopo_v2/part_seg_gnn/best.pt"
LOOP_CKPT = ROOT / "runs/retopo_bench/track2b/feature_loop_gnn/best.pt"
OUT_DIR = ROOT / "runs/retopo_v2"


def _ensure_snow_input(inputs: Dict[str, Dict]) -> Dict[str, Dict]:
    """Export heldout_snow_hp.obj alongside amarillo, rain, raccoon if not already present."""
    snow_obj = INPUTS_DIR / "snow_hp.obj"
    if "snow" not in inputs or not snow_obj.exists():
        snow_npz = ROOT / "data/ar_corpus_v2/samples/heldout_snow.npz"
        d = np.load(snow_npz, allow_pickle=False)
        v = fit_canonical_box(d["hp_verts"].astype(np.float32), margin=1.05).to_canonical(d["hp_verts"].astype(np.float32))
        tris = triangulate_padded_faces(d["hp_faces"])
        save_obj_vf(snow_obj, v, tris)
        m = compute_mesh_metrics(v, tris, v, tris, n_pts=2048)
        m["obj"] = str(snow_obj)
        m["label"] = "Held-out | Snow (Stylized Human CC-BY)"
        inputs["snow"] = m
    return inputs


def _render_partseg_tile(seg_npz: Path, out_png: Path, sz: int = 256) -> None:
    """Render colored Stage 1B PartSeg proxy cleanly in Blender 5.2."""
    tmp = Path(tempfile.mkdtemp(prefix="seg_tile_"))
    bscript = f"""
import bpy, math
import numpy as np
from mathutils import Vector

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 12
sc.render.resolution_x = {int(sz)}
sc.render.resolution_y = {int(sz)}
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.12, 0.14, 0.18, 1.0)
for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 165.0), ("Fill", (2.0, -2.0, 0.5), 95.0), ("Rim", (0.0, 2.2, 1.6), 95.0)]:
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.0
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0,0,0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 54.0
cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o
rad = math.radians(22.0)
cam_o.location = (3.0 * math.sin(rad), -3.0 * math.cos(rad), 0.04)
cam_o.rotation_euler = (Vector((0,0,0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()

d = np.load({str(seg_npz.resolve())!r}, allow_pickle=False)
v, f, fp = d["vertices"], d["faces"], d["face_parts"]
part_defs = [
    (0, "Skin", (0.85, 0.72, 0.65, 1.0)),
    (1, "Eye_L", (0.20, 0.52, 0.90, 1.0)),
    (2, "Eye_R", (0.20, 0.52, 0.90, 1.0)),
    (3, "Brow_Lash", (0.09, 0.06, 0.06, 1.0)),
    (4, "Oral", (0.64, 0.20, 0.22, 1.0)),
]
for pid, pname, col in part_defs:
    mask = fp == pid
    if not np.any(mask): continue
    sub_f = f[mask]
    used = np.unique(sub_f[sub_f >= 0])
    rm = {{int(ov): i for i, ov in enumerate(used)}}
    polys = [[rm[int(x)] for x in r if x >= 0] for r in sub_f]
    me = bpy.data.meshes.new(pname)
    me.from_pydata(v[used].tolist(), [], polys)
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    m = bpy.data.materials.new(pname + "_M"); m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = col
    me.materials.append(m)
    o = bpy.data.objects.new(pname, me); sc.collection.objects.link(o)

sc.render.filepath = {str(out_png.resolve())!r}
bpy.ops.render.render(write_still=True)
"""
    spy = tmp / "seg.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--part-ckpt", type=Path, default=PART_CKPT)
    ap.add_argument("--loop-ckpt", type=Path, default=LOOP_CKPT)
    ap.add_argument("--uv-ckpt", type=Path, default=UV_CKPT_V3)
    ap.add_argument("--target-faces", type=int, default=2400)
    ap.add_argument("--qw-scale-fact", type=float, default=3.5)
    ap.add_argument("--cases", type=str, default="amarillo,rain,snow,raccoon")
    args = ap.parse_args()

    inputs = _ensure_snow_input(prepare_benchmark_inputs(force=False))
    selected = [c.strip() for c in args.cases.split(",") if c.strip()]
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Load Track 2B v1 summary for side-by-side comparison if available
    v1_p = BENCH_DIR / "track2b/track2b_summary.json"
    v1_sum = json.loads(v1_p.read_text(encoding="utf-8")) if v1_p.exists() else {}

    results: Dict[str, Dict] = {}
    sheet_rows: List[Dict] = []

    for cid in selected:
        cdir = OUT_DIR / cid
        cdir.mkdir(parents=True, exist_ok=True)
        hp_obj = Path(inputs[cid]["obj"])
        hp_v, hp_f = load_obj_vf(hp_obj)

        t0 = time.perf_counter()
        st1b = prepare_stage1b_skin_and_parts(hp_v, hp_f, args.part_ckpt, cdir / "stage1b")
        st1b_dt = time.perf_counter() - t0

        seg_tile = cdir / "stage1b_parts.png"
        _render_partseg_tile(st1b["seg_proxy_npz"], seg_tile)

        clean_skin_tgt = st1b["clean_skin_target_obj"]
        skin_tri_man = st1b["skin_manifold_tri_obj"]
        skin_ref_v, skin_ref_f = load_obj_vf(clean_skin_tgt)

        overlay_obj = cdir / "thinned_loops.obj"
        sharp_path = cdir / "skin.sharp"
        loop_info = predict_thinned_loops_for_skin(
            args.loop_ckpt,
            skin_tri_man,
            overlay_obj=overlay_obj,
            sharp_path=sharp_path,
        )

        # Remesh secondary parts cleanly once
        part_mid_objs: Dict[str, Path] = {}
        for pname, p_hp in st1b["part_hp_objs"].items():
            p_mid = cdir / f"mid_{pname}.obj"
            remesh_secondary_part_blender(p_hp, p_mid, target_faces=180)
            part_mid_objs[pname] = p_mid

        # Backend B: Cavity-Clean Guided QuadriFlow + Multi-Part Assembly + UV v3
        qf_skin_obj = cdir / f"{cid}_v2_qf_skin.obj"
        qf_info = remesh_skin_quadriflow(
            skin_tri_man,
            loop_info["selected_edges"],
            clean_skin_tgt,
            qf_skin_obj,
            target_faces=args.target_faces,
        )
        qv, qf = load_obj_vf(qf_skin_obj)
        qf_skin_m = compute_mesh_metrics(qv, qf, skin_ref_v, skin_ref_f)
        qf_skin_m["runtime_s"] = round(st1b_dt + qf_info["runtime_s"], 2)

        qf_asm_v, qf_asm_f, qf_asm_p = assemble_multipart_head(qf_skin_obj, part_mid_objs, cdir / f"{cid}_v2_qf_multipart.npz")
        qf_asm_m = compute_mesh_metrics(qf_asm_v, qf_asm_f, hp_v, hp_f)
        seams_qf, _ = predict_skin_uv_seams(args.uv_ckpt, qf_asm_v, qf_asm_f, qf_asm_p)
        qf_uv_stats = unwrap_mesh_with_blender(qf_asm_v, qf_asm_f, qf_asm_p, seams_qf, cdir / "uv_qf", f"v2_qf_{cid}", render_checker=True)
        qf_skin_uv = run_e2e_uv_v3(qf_skin_obj, cdir / "uv_qf_skin_dist", f"v2_qf_skin_{cid}", ckpt_path=args.uv_ckpt)

        # Backend A: QuadWild-BiMDF + Thinned Loops + Shrinkwrap onto clean Skin + UV v3
        qw_skin_obj = cdir / f"{cid}_v2_qw_skin.obj"
        qw_ok = True
        try:
            qw_info = remesh_skin_quadwild(
                skin_tri_man,
                sharp_path,
                clean_skin_tgt,
                qw_skin_obj,
                cdir,
                scale_fact=args.qw_scale_fact,
                do_remesh=1,
                use_sharp=False,
            )
            wv, wf = load_obj_vf(qw_skin_obj)
            qw_skin_m = compute_mesh_metrics(wv, wf, skin_ref_v, skin_ref_f)
            qw_skin_m["runtime_s"] = round(st1b_dt + qw_info["runtime_s"], 2)
            qw_asm_v, qw_asm_f, qw_asm_p = assemble_multipart_head(qw_skin_obj, part_mid_objs, cdir / f"{cid}_v2_qw_multipart.npz")
            qw_asm_m = compute_mesh_metrics(qw_asm_v, qw_asm_f, hp_v, hp_f)
            qw_skin_uv = run_e2e_uv_v3(qw_skin_obj, cdir / "uv_qw_skin_dist", f"v2_qw_skin_{cid}", ckpt_path=args.uv_ckpt)
        except Exception as exc:
            qw_ok = False
            qw_skin_m = {"error": str(exc), "faces": 0, "quad_ratio": 0.0, "non_manifold_edges": -1, "chamfer_l1": 999.0}
            qw_asm_m = {}
            qw_skin_uv = {"uv_ok": False}

        results[cid] = {
            "case_id": cid,
            "present_parts": st1b["present_parts"],
            "thinned_sharp_edges": loop_info["num_sharp_edges"],
            "v1_guided_qf": v1_sum.get(cid, {}).get("guided"),
            "v1_guided_uv": v1_sum.get(cid, {}).get("guided_uv"),
            "v2_qf_skin": qf_skin_m,
            "v2_qf_multipart": qf_asm_m,
            "v2_qf_uv": qf_skin_uv,
            "v2_qf_multipart_uv_islands": int(qf_uv_stats["skin_uv_islands"]),
            "v2_qf_multipart_uv_flipped": int(qf_uv_stats["skin_flipped_uv_faces"]),
            "v2_qw_ok": qw_ok,
            "v2_qw_skin": qw_skin_m,
            "v2_qw_multipart": qw_asm_m,
            "v2_qw_uv": qw_skin_uv,
        }
        print(
            f"[Track2B-v2 | {cid}] parts={st1b['present_parts']} sharp={loop_info['num_sharp_edges']} | "
            f"v2-QF: f={qf_skin_m['faces']} qr={qf_skin_m['quad_ratio']} nm={qf_skin_m['non_manifold_edges']} ch={qf_skin_m['chamfer_l1']} "
            f"uv_flip={qf_skin_uv.get('uv_flipped', '-')} isl={qf_skin_uv.get('uv_islands', '-')} | "
            f"v2-QW({qw_ok}): f={qw_skin_m.get('faces')} qr={qw_skin_m.get('quad_ratio')} nm={qw_skin_m.get('non_manifold_edges')} ch={qw_skin_m.get('chamfer_l1')} uv_flip={qw_skin_uv.get('uv_flipped', '-')}",
            flush=True,
        )

        # Render multi-part assembled mesh + UV checker tile cleanly
        from tools.bench_retopo_common import render_retopo_grid

        cells = [
            {"type": "mesh", "path": str(hp_obj), "yaw": 22, "wire": False, "smooth": True, "label": f"{cid} | Input HP"},
            {"type": "image", "path": str(seg_tile), "label": "Stage 1B: " + ",".join(p[:3] for p in st1b["present_parts"])},
            {"type": "mesh", "path": str(skin_tri_man), "sharp_obj": str(overlay_obj), "yaw": 18, "wire": False, "smooth": True, "label": f"1-Edge Loops ({loop_info['num_sharp_edges']})"},
            {"type": "mesh", "path": str(qf_skin_obj), "yaw": 22, "wire": True, "label": f"v2-QF f={qf_skin_m['faces']} nm={qf_skin_m['non_manifold_edges']}"},
            {"type": "mesh", "path": str(qw_skin_obj) if qw_ok else str(qf_skin_obj), "yaw": 22, "wire": True, "label": f"v2-QW f={qw_skin_m.get('faces')} nm={qw_skin_m.get('non_manifold_edges')}" if qw_ok else "v2-QW Failed"},
            {"type": "image", "path": qf_uv_stats["checker_png"], "label": f"UV v3 isl={qf_skin_uv.get('uv_islands')} flip={qf_skin_uv.get('uv_flipped')}"},
        ]
        sheet_rows.append({"cells": cells})

    (OUT_DIR / "track2b_v2_summary.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    from tools.bench_retopo_common import render_retopo_grid

    sheet_p = OUT_DIR / "track2b_v2_sheet.png"
    render_retopo_grid(sheet_rows, sheet_p)
    print("Saved:", OUT_DIR / "track2b_v2_summary.json", "and", sheet_p)


if __name__ == "__main__":
    main()
