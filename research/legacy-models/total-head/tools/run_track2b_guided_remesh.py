"""Track 2B Runner: Unguided QuadriFlow Baseline vs FeatureLoopGNN + Neural-Guided QuadriFlow + E2E UV v3."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import open3d as o3d
import torch
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bench_retopo_common import (  # noqa: E402
    BENCH_DIR,
    BLENDER_EXE,
    compute_mesh_metrics,
    load_obj_vf,
    prepare_benchmark_inputs,
    render_retopo_grid,
    run_e2e_uv_v3,
    save_obj_vf,
)
from total_head.ar.stage1_bridge import triangulate_padded_faces  # noqa: E402
from total_head.contracts import fit_canonical_box  # noqa: E402
from total_head.geometry import compute_vertex_normals  # noqa: E402
from total_head.uv.edge_gnn import UVSeamEdgeGNN, build_edge_graph  # noqa: E402
from total_head.uv.unwrap_blender import _prune_interior_spurs  # noqa: E402

OUT_DIR = BENCH_DIR / "track2b"
LOOP_CKPT = OUT_DIR / "feature_loop_gnn/best.pt"


def _create_vox_manifold_proxy(hp_obj: Path, vox_obj: Path, voxel_size: float = 0.028) -> Tuple[int, float]:
    """Create a guaranteed single-component closed 2-manifold proxy mesh in Blender 5.2 for QuadriFlow."""
    tmp = Path(tempfile.mkdtemp(prefix="qf_vox_"))
    bscript = f"""
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath={str(hp_obj.resolve())!r}, up_axis="Z", forward_axis="NEGATIVE_Y")
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.separate(type="LOOSE")
bpy.ops.object.mode_set(mode="OBJECT")
parts = sorted([x for x in bpy.context.scene.objects if x.type == "MESH"], key=lambda x: len(x.data.polygons), reverse=True)
for x in parts[1:]:
    bpy.data.objects.remove(x, do_unlink=True)
o = parts[0]
o.select_set(True)
bpy.context.view_layer.objects.active = o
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
bpy.ops.wm.obj_export(filepath={str(vox_obj.resolve())!r}, export_selected_objects=True, up_axis="Z", forward_axis="NEGATIVE_Y", export_materials=False, export_uv=False, export_normals=False)
"""
    spy = tmp / "vox.py"
    spy.write_text(bscript, encoding="utf-8")
    t0 = time.perf_counter()
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    vv, vf = load_obj_vf(vox_obj)
    return int(len(vf)), time.perf_counter() - t0


def _build_qem_proxy(verts: np.ndarray, faces: np.ndarray, target_tris: int = 9500) -> Tuple[np.ndarray, np.ndarray]:
    """Simplify highpoly mesh to ~9.5k triangles matching FeatureLoopGNN training proxy resolution."""
    tris = triangulate_padded_faces(faces)
    m = o3d.geometry.TriangleMesh()
    m.vertices = o3d.utility.Vector3dVector(verts.astype(np.float64))
    m.triangles = o3d.utility.Vector3iVector(tris.astype(np.int32))
    m.remove_duplicated_vertices()
    m.remove_degenerate_triangles()
    if len(m.triangles) > target_tris:
        m = m.simplify_quadric_decimation(target_number_of_triangles=int(target_tris))
    pv = np.asarray(m.vertices, dtype=np.float32)
    pt = np.asarray(m.triangles, dtype=np.int32)
    pv = fit_canonical_box(pv, margin=1.05).to_canonical(pv).astype(np.float32)
    pad_f = np.full((len(pt), 4), -1, dtype=np.int32)
    pad_f[:, :3] = pt
    return pv, pad_f


def _predict_feature_loops(
    ckpt_path: Path,
    hp_obj: Path,
    overlay_obj: Path,
) -> Tuple[np.ndarray, float]:
    """Run FeatureLoopGNN on ~9.5k-tri QEM proxy of hp_obj; return (K, 2, 3) guide segments and save ribbon overlay OBJ."""
    hv, hf = load_obj_vf(hp_obj)
    pv, pf = _build_qem_proxy(hv, hf, target_tris=9500)
    g = build_edge_graph(pv, pf, compute_sym=True)
    edges = g["edges"]

    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ck = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    net = UVSeamEdgeGNN(**ck["config"]).to(dev).eval()
    net.load_state_dict(ck["model"])
    th = float(ck.get("thresh", 0.50))

    t0 = time.perf_counter()
    with torch.no_grad():
        logits = net(
            torch.from_numpy(g["edge_feats"]).to(dev),
            torch.from_numpy(g["adj_src"]).to(dev),
            torch.from_numpy(g["adj_dst"]).to(dev),
        )
        probs = torch.sigmoid(logits).cpu().numpy()
    dt = time.perf_counter() - t0

    sym_idx = g["sym_edge_idx"]
    valid_sym = sym_idx >= 0
    if float(valid_sym.mean()) > 0.80:
        p_mir = np.where(valid_sym, probs[np.maximum(sym_idx, 0)], probs)
        probs = 0.65 * probs + 0.35 * p_mir

    sel = probs >= th
    sel = _prune_interior_spurs(edges, g["is_interior_vert"], sel, max_spur_len=3)
    if int(sel.sum()) < 40:
        top = np.argsort(-probs)[: max(40, int(0.08 * len(probs)))]
        sel[top] = True

    sel_edges = edges[sel]
    segs = np.stack([pv[sel_edges[:, 0]], pv[sel_edges[:, 1]]], axis=1).astype(np.float32)

    # Export thin quad-strip overlay offset slightly along vertex normals for visual inspection
    vn = compute_vertex_normals(pv, triangulate_padded_faces(pf))
    ov_verts: List[np.ndarray] = []
    ov_faces: List[List[int]] = []
    half_w = 0.0055
    for a_idx, b_idx in sel_edges:
        pa, pb = pv[a_idx], pv[b_idx]
        na, nb = vn[a_idx], vn[b_idx]
        n_avg = na + nb
        nn = float(np.linalg.norm(n_avg))
        n_avg = (n_avg / nn) if nn > 1e-6 else np.array([0.0, -1.0, 0.0], dtype=np.float32)
        dir_e = pb - pa
        dn = float(np.linalg.norm(dir_e))
        if dn < 1e-6:
            continue
        tangent = np.cross(dir_e / dn, n_avg)
        tn = float(np.linalg.norm(tangent))
        if tn < 1e-6:
            continue
        tangent = (tangent / tn) * half_w
        lift = n_avg * 0.006
        base = len(ov_verts)
        ov_verts.extend([pa + lift - tangent, pb + lift - tangent, pb + lift + tangent, pa + lift + tangent])
        ov_faces.append([base, base + 1, base + 2, base + 3])

    if ov_verts:
        pad_ov = np.asarray(ov_faces, dtype=np.int32)
        save_obj_vf(overlay_obj, np.asarray(ov_verts, dtype=np.float32), pad_ov)
    else:
        save_obj_vf(overlay_obj, np.zeros((0, 3), dtype=np.float32), np.zeros((0, 4), dtype=np.int32))
    return segs, dt


def _run_quadriflow_blender(
    vox_obj: Path,
    hp_obj: Path,
    out_obj: Path,
    target_faces: int = 2400,
    guide_segs: np.ndarray | None = None,
) -> Dict:
    """Run QuadriFlow on vox_obj (optionally marking sharp guide edges first) + gentle Shrinkwrap onto hp_obj."""
    tmp = Path(tempfile.mkdtemp(prefix="qf_run_"))
    sharp_mids_npy = tmp / "sharp_mids.npy"
    use_sharp = bool(guide_segs is not None and len(guide_segs) > 0)
    if use_sharp and guide_segs is not None:
        vv, vf = load_obj_vf(vox_obj)
        edge_set = set()
        for row in vf:
            vs = [int(x) for x in row if int(x) >= 0]
            for i in range(len(vs)):
                a, b = vs[i], vs[(i + 1) % len(vs)]
                if a != b:
                    edge_set.add((a, b) if a < b else (b, a))
        ve = np.asarray(sorted(edge_set), dtype=np.int32)
        e_mids = 0.5 * (vv[ve[:, 0]] + vv[ve[:, 1]])
        e_dirs = vv[ve[:, 1]] - vv[ve[:, 0]]
        e_dirs = e_dirs / np.maximum(np.linalg.norm(e_dirs, axis=1, keepdims=True), 1e-6)

        g_mids = 0.5 * (guide_segs[:, 0] + guide_segs[:, 1])
        g_dirs = guide_segs[:, 1] - guide_segs[:, 0]
        g_lens = np.linalg.norm(g_dirs, axis=1, keepdims=True)
        ok_g = g_lens[:, 0] > 1e-6
        g_mids = g_mids[ok_g]
        g_dirs = g_dirs[ok_g] / g_lens[ok_g]

        tree = cKDTree(g_mids)
        dists, nn = tree.query(e_mids, k=1)
        cos_sim = np.abs(np.sum(e_dirs * g_dirs[nn], axis=1))
        hit = (dists < 0.025) & (cos_sim >= 0.58)
        np.save(sharp_mids_npy, e_mids[hit].astype(np.float32))
    stat_json = tmp / "qf_stat.json"

    bscript = f"""
import bpy, bmesh, json, time
import numpy as np
from pathlib import Path

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath={str(hp_obj.resolve())!r}, up_axis="Z", forward_axis="NEGATIVE_Y")
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.separate(type="LOOSE")
bpy.ops.object.mode_set(mode="OBJECT")
hp_parts = sorted([x for x in bpy.context.scene.objects if x.type == "MESH"], key=lambda x: len(x.data.polygons), reverse=True)
for x in hp_parts[1:]:
    bpy.data.objects.remove(x, do_unlink=True)
hp_o = hp_parts[0]
hp_o.name = "HP_Target"

bpy.ops.wm.obj_import(filepath={str(vox_obj.resolve())!r}, up_axis="Z", forward_axis="NEGATIVE_Y")
o = [x for x in bpy.context.scene.objects if x.type == "MESH" and x is not hp_o][0]
o.select_set(True)
hp_o.select_set(False)
bpy.context.view_layer.objects.active = o

sharp_count = 0
use_sharp = {use_sharp!r}
if use_sharp and Path({str(sharp_mids_npy)!r}).exists():
    smids = np.load({str(sharp_mids_npy)!r})
    sharp_keys = {{(round(float(x), 3), round(float(y), 3), round(float(z), 3)) for x, y, z in smids}}
    bm = bmesh.new(); bm.from_mesh(o.data)
    for e in bm.edges:
        m = 0.5 * (e.verts[0].co + e.verts[1].co)
        key = (round(float(m.x), 3), round(float(m.y), 3), round(float(m.z), 3))
        if key in sharp_keys:
            e.smooth = False
            sharp_count += 1
        else:
            e.smooth = True
    bm.to_mesh(o.data); bm.free()

t0 = time.perf_counter()
bpy.ops.object.quadriflow_remesh(
    use_mesh_symmetry=True,
    use_preserve_sharp=bool(use_sharp and sharp_count > 0),
    use_preserve_boundary=True,
    mode="FACES",
    target_faces={int(target_faces)},
    seed=0,
)
qf_dt = time.perf_counter() - t0

# Gentle Shrinkwrap onto original highpoly skin target to snap crisp ears, nose, mouth, and brow silhouette
sw = o.modifiers.new("SW", "SHRINKWRAP")
sw.target = hp_o
sw.wrap_method = "NEAREST_SURFACEPOINT"
sw.wrap_mode = "ON_SURFACE"
bpy.ops.object.modifier_apply(modifier="SW")

bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.object.mode_set(mode="OBJECT")

bpy.ops.wm.obj_export(filepath={str(out_obj.resolve())!r}, export_selected_objects=True, up_axis="Z", forward_axis="NEGATIVE_Y", export_materials=False, export_uv=False, export_normals=False)
Path({str(stat_json)!r}).write_text(json.dumps({{"sharp_marked": sharp_count, "qf_time_s": round(qf_dt, 3)}}), encoding="utf-8")
"""
    spy = tmp / "qf.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    return json.loads(stat_json.read_text(encoding="utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", type=Path, default=LOOP_CKPT)
    ap.add_argument("--target-faces", type=int, default=2400)
    ap.add_argument("--voxel-size", type=float, default=0.028)
    ap.add_argument("--cases", type=str, default="amarillo,rain,raccoon")
    ap.add_argument("--skip-uv", action="store_true")
    args = ap.parse_args()

    inputs = prepare_benchmark_inputs(force=False)
    selected = [c.strip() for c in args.cases.split(",") if c.strip()]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    results: Dict[str, Dict] = {}
    grid_rows: List[Dict] = []

    for cid in selected:
        hp_obj = Path(inputs[cid]["obj"])
        ref_v, ref_f = load_obj_vf(hp_obj)
        case_dir = OUT_DIR / cid
        case_dir.mkdir(parents=True, exist_ok=True)

        vox_obj = case_dir / f"{cid}_vox.obj"
        vox_faces, vox_dt = _create_vox_manifold_proxy(hp_obj, vox_obj, voxel_size=args.voxel_size)

        # 3A: Unguided QuadriFlow Baseline
        ung_obj = case_dir / f"{cid}_unguided_qf.obj"
        ung_stat = _run_quadriflow_blender(vox_obj, hp_obj, ung_obj, target_faces=args.target_faces, guide_segs=None)
        uv_ung, uf_ung = load_obj_vf(ung_obj)
        ung_m = compute_mesh_metrics(uv_ung, uf_ung, ref_v, ref_f)
        ung_m["runtime_s"] = round(vox_dt + ung_stat["qf_time_s"], 2)
        ung_uv = {} if args.skip_uv else run_e2e_uv_v3(ung_obj, case_dir / "uv_unguided", f"ung_{cid}")

        # 3B: Neural Feature-Loop GNN + Guided QuadriFlow
        overlay_obj = case_dir / f"{cid}_loop_overlay.obj"
        guide_segs, gnn_dt = _predict_feature_loops(args.ckpt, hp_obj, overlay_obj)
        g_obj = case_dir / f"{cid}_guided_qf.obj"
        g_stat = _run_quadriflow_blender(vox_obj, hp_obj, g_obj, target_faces=args.target_faces, guide_segs=guide_segs)
        gv, gf = load_obj_vf(g_obj)
        g_m = compute_mesh_metrics(gv, gf, ref_v, ref_f)
        g_m["runtime_s"] = round(vox_dt + gnn_dt + g_stat["qf_time_s"], 2)
        g_m["sharp_marked"] = int(g_stat["sharp_marked"])
        g_m["guide_segs"] = int(len(guide_segs))
        g_uv = {} if args.skip_uv else run_e2e_uv_v3(g_obj, case_dir / "uv_guided", f"guided_{cid}")

        results[cid] = {
            "case_id": cid,
            "vox_faces": vox_faces,
            "unguided": ung_m,
            "unguided_uv": ung_uv,
            "guided": g_m,
            "guided_uv": g_uv,
            "unguided_obj": str(ung_obj),
            "guided_obj": str(g_obj),
            "overlay_obj": str(overlay_obj),
        }
        print(
            f"[Track2B | {cid}] unguided: f={ung_m['faces']} qr={ung_m['quad_ratio']} nm={ung_m['non_manifold_edges']} ch={ung_m['chamfer_l1']} t={ung_m['runtime_s']}s | "
            f"guided(sharp={g_stat['sharp_marked']}): f={g_m['faces']} qr={g_m['quad_ratio']} nm={g_m['non_manifold_edges']} ch={g_m['chamfer_l1']} uv_isl={g_uv.get('uv_islands', '-')}",
            flush=True,
        )

        cells = [
            {"type": "mesh", "path": str(hp_obj), "yaw": 22, "wire": False, "smooth": True, "label": f"{cid} | Input HP"},
            {"type": "mesh", "path": str(hp_obj), "sharp_obj": str(overlay_obj), "yaw": 18, "wire": False, "smooth": True, "label": f"Pred Loops ({len(guide_segs)})"},
            {"type": "mesh", "path": str(ung_obj), "yaw": 22, "wire": True, "label": f"Unguided QF f={ung_m['faces']} nm={ung_m['non_manifold_edges']}"},
            {"type": "mesh", "path": str(g_obj), "yaw": 22, "wire": True, "label": f"Guided QF f={g_m['faces']} nm={g_m['non_manifold_edges']}"},
        ]
        if g_uv.get("checker_png"):
            cells.append({"type": "image", "path": g_uv["checker_png"], "label": f"UV v3 isl={g_uv['uv_islands']} flip={g_uv['uv_flipped']}"})
        grid_rows.append({"cells": cells})

    (OUT_DIR / "track2b_summary.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    sheet_p = OUT_DIR / "track2b_guided_remesh_sheet.png"
    render_retopo_grid(grid_rows, sheet_p)
    print("Saved:", OUT_DIR / "track2b_summary.json", "and", sheet_p)


if __name__ == "__main__":
    main()
