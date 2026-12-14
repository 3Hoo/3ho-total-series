"""Align DeepMesh partial output, merge Track 2A summary, and render Track 2A & Track 2A-vs-2B comparison sheets."""

from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bench_retopo_common import (  # noqa: E402
    BENCH_DIR,
    compute_mesh_metrics,
    load_obj_vf,
    prepare_benchmark_inputs,
    render_retopo_grid,
    save_obj_vf,
)
from total_head.ar.stage1_bridge import sample_canonical_point_cloud, triangulate_padded_faces  # noqa: E402


def _best_align_to_ref(v: np.ndarray, f: np.ndarray, ref_v: np.ndarray, ref_f: np.ndarray) -> np.ndarray:
    """Find best signed axis permutation aligning partial output to reference highpoly (for diagnostic comparison)."""
    p_tris = triangulate_padded_faces(f)
    r_tris = triangulate_padded_faces(ref_f)
    pp = sample_canonical_point_cloud(v, p_tris, n_pts=2048, seed=0)[:, :3]
    rp = torch.from_numpy(sample_canonical_point_cloud(ref_v, r_tris, n_pts=2048, seed=1)[:, :3])

    best = (999.0, (0, 1, 2), (1, 1, 1))
    for perm in itertools.permutations([0, 1, 2]):
        for signs in itertools.product([1, -1], repeat=3):
            tp = torch.from_numpy((pp[:, perm] * np.asarray(signs, dtype=np.float32)).copy())
            dm = torch.cdist(tp, rp)
            ch = float(dm.min(1).values.mean().item() + dm.min(0).values.mean().item())
            if ch < best[0]:
                best = (ch, perm, signs)
    _, perm, signs = best
    return (v[:, perm] * np.asarray(signs, dtype=np.float32)).astype(np.float32)


def main() -> None:
    inputs = prepare_benchmark_inputs(force=False)
    t2a_dir = BENCH_DIR / "track2a"
    t2b_dir = BENCH_DIR / "track2b"

    bpt_sum = json.loads((t2a_dir / "bpt/bpt_summary.json").read_text(encoding="utf-8"))
    dm_sum = json.loads((t2a_dir / "deepmesh/deepmesh_summary.json").read_text(encoding="utf-8"))
    tb_sum = json.loads((t2b_dir / "track2b_summary.json").read_text(encoding="utf-8"))

    # Align DeepMesh partial amarillo output cleanly to TotalHead upright frame
    dm_am = dm_sum["amarillo"]
    dm_qv, dm_qf = load_obj_vf(Path(dm_am["quad_obj"]))
    ref_v, ref_f = load_obj_vf(Path(inputs["amarillo"]["obj"]))
    aligned_v = _best_align_to_ref(dm_qv, dm_qf, ref_v, ref_f)
    aligned_obj = t2a_dir / "deepmesh/amarillo_quad_aligned.obj"
    save_obj_vf(aligned_obj, aligned_v, dm_qf)
    aligned_m = compute_mesh_metrics(aligned_v, dm_qf, ref_v, ref_f)
    dm_am["quad_aligned_obj"] = str(aligned_obj)
    dm_am["quad_aligned"] = aligned_m
    (t2a_dir / "deepmesh/deepmesh_summary.json").write_text(json.dumps(dm_sum, indent=2), encoding="utf-8")

    merged_2a = {"bpt": bpt_sum, "deepmesh": dm_sum}
    (t2a_dir / "track2a_summary.json").write_text(json.dumps(merged_2a, indent=2), encoding="utf-8")

    # 1) Track 2A Zero-Shot Sheet
    rows_2a: List[Dict] = []
    for cid in ["amarillo", "rain", "raccoon"]:
        b = bpt_sum[cid]
        bm = b["quad"]
        buv = b["uv"]
        cells = [
            {"type": "mesh", "path": inputs[cid]["obj"], "yaw": 22, "wire": False, "smooth": True, "label": f"{cid} | Input HP"},
            {"type": "mesh", "path": b["raw_obj"], "yaw": 22, "wire": True, "label": f"BPT Raw f={b['raw']['faces']} eos={b['eos']}"},
            {"type": "mesh", "path": b["quad_obj"], "yaw": 22, "wire": True, "label": f"BPT Quad qr={bm['quad_ratio']} nm={bm['non_manifold_edges']}"},
        ]
        if cid in dm_sum and "quad_aligned_obj" in dm_sum[cid]:
            dm_c = dm_sum[cid]
            dqm = dm_c["quad_aligned"]
            cells.append({"type": "mesh", "path": dm_c["quad_aligned_obj"], "yaw": 22, "wire": True, "label": f"DM 16k qr={dqm['quad_ratio']} (38%H)"})
        elif buv.get("checker_png"):
            cells.append({"type": "mesh", "path": b["quad_obj"], "yaw": 72, "wire": True, "label": f"BPT Side ch={bm['chamfer_l1']}"})
        if buv.get("checker_png"):
            cells.append({"type": "image", "path": buv["checker_png"], "label": f"BPT UV isl={buv['uv_islands']} fl={buv['uv_flipped']}"})
        rows_2a.append({"cells": cells})
    render_retopo_grid(rows_2a, t2a_dir / "track2a_zeroshot_sheet.png")

    # 2) Combined Track 2A vs Track 2B Comparison Sheet (6 columns)
    rows_cmp: List[Dict] = []
    for cid in ["amarillo", "rain", "raccoon"]:
        b = bpt_sum[cid]
        bm = b["quad"]
        t2b = tb_sum[cid]
        um = t2b["unguided"]
        gm = t2b["guided"]
        guv = t2b["guided_uv"]
        cells = [
            {"type": "mesh", "path": inputs[cid]["obj"], "yaw": 22, "wire": False, "smooth": True, "label": f"{cid} | Input HP"},
            {"type": "mesh", "path": b["quad_obj"], "yaw": 22, "wire": True, "label": f"2A BPT qr={bm['quad_ratio']} nm={bm['non_manifold_edges']}"},
            {"type": "mesh", "path": inputs[cid]["obj"], "sharp_obj": t2b["overlay_obj"], "yaw": 20, "wire": False, "smooth": True, "label": f"2B LoopGNN ({gm['guide_segs']})"},
            {"type": "mesh", "path": t2b["unguided_obj"], "yaw": 22, "wire": True, "label": f"2B Unguided qr={um['quad_ratio']} nm={um['non_manifold_edges']}"},
            {"type": "mesh", "path": t2b["guided_obj"], "yaw": 22, "wire": True, "label": f"2B Guided qr={gm['quad_ratio']} nm={gm['non_manifold_edges']}"},
            {"type": "image", "path": guv["checker_png"], "label": f"2B UV v3 isl={guv['uv_islands']} fl={guv['uv_flipped']}"},
        ]
        rows_cmp.append({"cells": cells})
    render_retopo_grid(rows_cmp, BENCH_DIR / "track2a_vs_2b_compare.png")
    print("Aligned DeepMesh amarillo:", aligned_m)
    print("Saved track2a_zeroshot_sheet.png and track2a_vs_2b_compare.png")


if __name__ == "__main__":
    main()
