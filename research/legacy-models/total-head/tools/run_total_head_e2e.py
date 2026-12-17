"""Unified TotalHead E2E Pipeline (Stage 1B PartSeg -> Stage 2B Retopo v2.2 -> Stage 3 UV v3 -> Stage 4 Facial Rig)."""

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
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bench_retopo_common import (  # noqa: E402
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
from total_head.contracts import fit_canonical_box  # noqa: E402
from total_head.retopo.quad_remesh import (  # noqa: E402
    assemble_multipart_head,
    predict_thinned_loops_for_skin,
    prepare_stage1b_skin_and_parts,
    remesh_secondary_part_blender,
    remesh_skin_quadriflow,
    remesh_skin_quadwild,
)
from total_head.rig import build_facial_rig_blender  # noqa: E402
from total_head.uv.unwrap_blender import predict_skin_uv_seams, unwrap_mesh_with_blender  # noqa: E402

PART_CKPT = ROOT / "runs/retopo_v2/part_seg_gnn/best.pt"
LOOP_CKPT = ROOT / "runs/retopo_bench/track2b/feature_loop_gnn/best.pt"
DEFAULT_OUT = ROOT / "runs/e2e_v2_2"


def _ensure_snow_input(inputs: Dict[str, Dict]) -> Dict[str, Dict]:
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


def _build_fused_real_head_obj(src_hp_obj: Path, out_obj: Path, voxel_size: float = 0.014) -> Path:
    """Create a true 1-component voxel-fused version of a real commercial-grade head (simulating Stage 1 TRELLIS output)."""
    out_obj.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="fuse_real_"))
    bscript = f"""
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath={str(src_hp_obj.resolve())!r}, up_axis="Z", forward_axis="Y")
objs = [x for x in bpy.context.scene.objects if x.type == "MESH"]
bpy.ops.object.select_all(action="DESELECT")
for x in objs:
    x.select_set(True)
bpy.context.view_layer.objects.active = objs[0]
if len(objs) > 1:
    bpy.ops.object.join()
o = bpy.context.view_layer.objects.active
o.data.remesh_voxel_size = {float(voxel_size)}
bpy.ops.object.voxel_remesh()
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.separate(type="LOOSE")
bpy.ops.object.mode_set(mode="OBJECT")
parts = sorted([x for x in bpy.context.scene.objects if x.type == "MESH"], key=lambda x: len(x.data.polygons), reverse=True)
for x in parts[1:]:
    bpy.data.objects.remove(x, do_unlink=True)
best = parts[0]
best.select_set(True)
bpy.context.view_layer.objects.active = best
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.quads_convert_to_tris()
bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.wm.obj_export(filepath={str(out_obj.resolve())!r}, export_selected_objects=True, up_axis="Z", forward_axis="Y", export_materials=False, export_uv=False, export_normals=False)
"""
    spy = tmp / "fuse.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    return out_obj


def run_single_head(
    case_id: str,
    hp_obj: Path,
    out_dir: Path,
    part_ckpt: Path,
    loop_ckpt: Path,
    uv_ckpt: Path,
    backend: str = "qf",
    target_faces: int = 2400,
    qw_scale_fact: float = 2.8,
) -> Dict:
    cdir = out_dir / case_id
    cdir.mkdir(parents=True, exist_ok=True)
    hp_v, hp_f = load_obj_vf(hp_obj)
    hp_canon = fit_canonical_box(hp_v, margin=1.05).to_canonical(hp_v).astype(np.float32)

    t0 = time.perf_counter()
    st1b = prepare_stage1b_skin_and_parts(hp_canon, hp_f, part_ckpt, cdir / "stage1b", detect_fused_parts=True)
    clean_skin_tgt = st1b["clean_skin_target_obj"]
    skin_tri_man = st1b["skin_manifold_tri_obj"]
    skin_ref_v, skin_ref_f = load_obj_vf(clean_skin_tgt)
    clean_skin_m = compute_mesh_metrics(skin_ref_v, skin_ref_f, skin_ref_v, skin_ref_f, n_pts=2048)

    sharp_path = cdir / "skin.sharp"
    loop_info = predict_thinned_loops_for_skin(loop_ckpt, skin_tri_man, overlay_obj=None, sharp_path=sharp_path)

    part_mid_objs: Dict[str, Path] = {}
    for pname, p_hp in st1b["part_hp_objs"].items():
        p_mid = cdir / f"mid_{pname}.obj"
        remesh_secondary_part_blender(p_hp, p_mid, target_faces=180)
        part_mid_objs[pname] = p_mid

    skin_obj = cdir / f"{case_id}_{backend}_skin.obj"
    if backend == "qw":
        rem_info = remesh_skin_quadwild(
            skin_tri_man,
            sharp_path,
            clean_skin_tgt,
            skin_obj,
            cdir,
            scale_fact=qw_scale_fact,
            target_faces=target_faces,
            do_remesh=1,
            use_sharp=False,
        )
    else:
        rem_info = remesh_skin_quadriflow(
            skin_tri_man,
            loop_info["selected_edges"],
            clean_skin_tgt,
            skin_obj,
            target_faces=target_faces,
        )

    sv, sf = load_obj_vf(skin_obj)
    skin_m = compute_mesh_metrics(sv, sf, skin_ref_v, skin_ref_f)

    asm_npz = cdir / f"{case_id}_multipart.npz"
    asm_v, asm_f, asm_p = assemble_multipart_head(skin_obj, part_mid_objs, asm_npz)
    asm_m = compute_mesh_metrics(asm_v, asm_f, hp_canon, hp_f)

    seams, _ = predict_skin_uv_seams(uv_ckpt, asm_v, asm_f, asm_p)
    uv_dir = cdir / "uv"
    uv_stats = unwrap_mesh_with_blender(asm_v, asm_f, asm_p, seams, uv_dir, case_id, render_checker=True)
    uv_blend = uv_dir / f"{case_id}_uv.blend"

    rig_stats = build_facial_rig_blender(
        asm_npz,
        cdir / "rig",
        case_id,
        uv_blend_path=uv_blend,
        render_poses=True,
    )
    total_dt = round(time.perf_counter() - t0, 2)

    return {
        "case_id": case_id,
        "backend": backend,
        "runtime_s": total_dt,
        "present_parts": st1b["present_parts"],
        "clean_skin_target": {
            "faces": clean_skin_m["faces"],
            "boundary_edges": clean_skin_m["boundary_edges"],
            "components": clean_skin_m["components"],
        },
        "remesh_info": rem_info,
        "skin_metrics": skin_m,
        "multipart_metrics": asm_m,
        "uv_stats": uv_stats,
        "rig_stats": rig_stats,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", type=str, default="amarillo,rain,snow,raccoon")
    ap.add_argument("--input", type=Path, default=None, help="Optional single custom OBJ input path.")
    ap.add_argument("--stem", type=str, default="custom_head")
    ap.add_argument("--backend", type=str, choices=("qf", "qw"), default="qf")
    ap.add_argument("--target-faces", type=int, default=2400)
    ap.add_argument("--qw-scale-fact", type=float, default=2.8)
    ap.add_argument("--verify-qw-calib", action="store_true")
    ap.add_argument("--also-test-fused-snow", action="store_true")
    ap.add_argument("--part-ckpt", type=Path, default=PART_CKPT)
    ap.add_argument("--loop-ckpt", type=Path, default=LOOP_CKPT)
    ap.add_argument("--uv-ckpt", type=Path, default=UV_CKPT_V3)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    results: Dict[str, Dict] = {}
    pose_rows: List[Image.Image] = []

    if args.input is not None:
        res = run_single_head(
            args.stem,
            args.input,
            args.out_dir,
            args.part_ckpt,
            args.loop_ckpt,
            args.uv_ckpt,
            backend=args.backend,
            target_faces=args.target_faces,
            qw_scale_fact=args.qw_scale_fact,
        )
        results[args.stem] = res
        im = Image.open(res["rig_stats"]["rig_poses_png"]).convert("RGB")
        pose_rows.append(im)
    else:
        inputs = _ensure_snow_input(prepare_benchmark_inputs(force=False))
        selected = [c.strip() for c in args.cases.split(",") if c.strip()]
        for cid in selected:
            res = run_single_head(
                cid,
                Path(inputs[cid]["obj"]),
                args.out_dir,
                args.part_ckpt,
                args.loop_ckpt,
                args.uv_ckpt,
                backend=args.backend,
                target_faces=args.target_faces,
                qw_scale_fact=args.qw_scale_fact,
            )
            results[cid] = res
            pose_rows.append(Image.open(res["rig_stats"]["rig_poses_png"]).convert("RGB"))
            sk = res["skin_metrics"]
            uv = res["uv_stats"]
            rg = res["rig_stats"]
            print(
                f"[E2E | {cid}] parts={res['present_parts']} f={sk['faces']} qr={sk['quad_ratio']} nm={sk['non_manifold_edges']} "
                f"ch={sk['chamfer_l1']} | uv_isl={uv['skin_uv_islands']} flip={uv['skin_flipped_uv_faces']} | "
                f"bones={rg['num_bones']} glb={rg['glb_bytes']//1024}KB disp={rg['channel_max_disp']} t={res['runtime_s']}s",
                flush=True,
            )

        if args.also_test_fused_snow and "snow" in inputs:
            fused_obj = _build_fused_real_head_obj(Path(inputs["snow"]["obj"]), args.out_dir / "fused_snow/fused_snow_hp.obj")
            f_res = run_single_head(
                "fused_snow",
                fused_obj,
                args.out_dir,
                args.part_ckpt,
                args.loop_ckpt,
                args.uv_ckpt,
                backend=args.backend,
                target_faces=args.target_faces,
                qw_scale_fact=args.qw_scale_fact,
            )
            results["fused_snow"] = f_res
            pose_rows.append(Image.open(f_res["rig_stats"]["rig_poses_png"]).convert("RGB"))
            print(
                f"[E2E | fused_snow] parts={f_res['present_parts']} clean_bnd={f_res['clean_skin_target']['boundary_edges']} "
                f"f={f_res['skin_metrics']['faces']} nm={f_res['skin_metrics']['non_manifold_edges']} flip={f_res['uv_stats']['skin_flipped_uv_faces']}",
                flush=True,
            )

        if args.verify_qw_calib:
            qw_calib: Dict[str, Dict] = {}
            for qid in ("amarillo", "raccoon"):
                if qid not in inputs:
                    continue
                qdir = args.out_dir / f"qw_calib_{qid}"
                qdir.mkdir(parents=True, exist_ok=True)
                hv, hf = load_obj_vf(Path(inputs[qid]["obj"]))
                hv_c = fit_canonical_box(hv, margin=1.05).to_canonical(hv).astype(np.float32)
                st1b = prepare_stage1b_skin_and_parts(hv_c, hf, args.part_ckpt, qdir / "stage1b", detect_fused_parts=False)
                clean_tgt = st1b["clean_skin_target_obj"]
                skin_man = st1b["skin_manifold_tri_obj"]
                ref_v, ref_f = load_obj_vf(clean_tgt)
                q_obj = qdir / f"{qid}_qw_calib.obj"
                q_info = remesh_skin_quadwild(
                    skin_man,
                    qdir / "unused.sharp",
                    clean_tgt,
                    q_obj,
                    qdir,
                    scale_fact=args.qw_scale_fact,
                    target_faces=args.target_faces,
                    do_remesh=1,
                    use_sharp=False,
                )
                wv, wf = load_obj_vf(q_obj)
                wm = compute_mesh_metrics(wv, wf, ref_v, ref_f)
                wuv = run_e2e_uv_v3(q_obj, qdir / "uv", f"qw_calib_{qid}", ckpt_path=args.uv_ckpt)
                qw_calib[qid] = {"remesh_info": q_info, "skin_metrics": wm, "uv": wuv}
                print(
                    f"[QW-Calib | {qid}] sf={q_info['scale_fact_used']} -> faces={wm['faces']} qr={wm['quad_ratio']} nm={wm['non_manifold_edges']} ch={wm['chamfer_l1']} flip={wuv['uv_flipped']}",
                    flush=True,
                )
            (args.out_dir / "e2e_qw_calib.json").write_text(json.dumps(qw_calib, indent=2), encoding="utf-8")

    (args.out_dir / "e2e_summary.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    if pose_rows:
        w = max(im.width for im in pose_rows)
        h_tot = sum(im.height for im in pose_rows)
        sheet = Image.new("RGB", (w, h_tot), (18, 20, 24))
        y = 0
        for im in pose_rows:
            sheet.paste(im, (0, y))
            y += im.height
        sheet_p = args.out_dir / "e2e_rig_sheet.png"
        sheet.save(sheet_p)
        print("Saved:", args.out_dir / "e2e_summary.json", "and", sheet_p)


if __name__ == "__main__":
    main()
