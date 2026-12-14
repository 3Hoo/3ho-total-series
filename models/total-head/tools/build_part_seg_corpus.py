"""Build Stage 1B PartSegGNN corpus (5-class: Skin, Eye_L, Eye_R, Brow_Lash, Oral) from ar_corpus_v2 + pure-Skin animal heads.

Strictly excludes held_out_eval (amarillo, rain, snow), test split, and unseen anthro_raccoon (ef8c34a9).
Generates both multi-component QEM proxies and fused single-shell proxies for Stage 1 generalization.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import open3d as o3d
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head.ar.stage1_bridge import triangulate_padded_faces  # noqa: E402
from total_head.ar.symmetry import mirror_half_to_full  # noqa: E402
from total_head.contracts import fit_canonical_box  # noqa: E402
from total_head.retopo.part_seg_gnn import build_face_graph  # noqa: E402


def _decimate_tris(verts: np.ndarray, tris: np.ndarray, target_tris: int) -> Tuple[np.ndarray, np.ndarray]:
    if len(tris) == 0:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 3), dtype=np.int32)
    m = o3d.geometry.TriangleMesh()
    m.vertices = o3d.utility.Vector3dVector(verts.astype(np.float64))
    m.triangles = o3d.utility.Vector3iVector(tris.astype(np.int32))
    m.remove_duplicated_vertices()
    m.remove_degenerate_triangles()
    while len(m.triangles) < target_tris * 2:
        m = m.subdivide_midpoint(number_of_iterations=1)
        if len(m.triangles) > 60000:
            break
    if len(m.triangles) > target_tris:
        m = m.simplify_quadric_decimation(target_number_of_triangles=int(target_tris))
        m.remove_duplicated_vertices()
        m.remove_degenerate_triangles()
    return np.asarray(m.vertices, dtype=np.float32), np.asarray(m.triangles, dtype=np.int32)


def _build_multipart_proxy(
    full_v: np.ndarray,
    full_f: np.ndarray,
    full_parts: np.ndarray,
    target_tris: int = 9500,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Decimate each semantic part independently so components & boundaries match multi-part Stage 1 meshes."""
    all_v: List[np.ndarray] = []
    all_t: List[np.ndarray] = []
    all_p: List[np.ndarray] = []
    v_off = 0
    total_f = max(int((full_parts < 5).sum()), 1)

    for pid in (0, 1, 2, 3, 4):
        mask = full_parts == pid
        if not np.any(mask):
            continue
        sub_f = full_f[mask]
        tris = triangulate_padded_faces(sub_f)
        frac = float(len(tris)) / float(total_f)
        t_tgt = max(120 if pid > 0 else 4500, int(round(target_tris * frac)))
        pv, pt = _decimate_tris(full_v, tris, t_tgt)
        if len(pt) == 0:
            continue
        all_v.append(pv)
        all_t.append(pt + v_off)
        all_p.append(np.full((len(pt),), pid, dtype=np.uint8))
        v_off += len(pv)

    if not all_v:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 4), dtype=np.int32), np.zeros((0,), dtype=np.uint8)
    mv = np.concatenate(all_v, axis=0).astype(np.float32)
    mt = np.concatenate(all_t, axis=0).astype(np.int32)
    mp = np.concatenate(all_p, axis=0).astype(np.uint8)
    mv = fit_canonical_box(mv, margin=1.05).to_canonical(mv).astype(np.float32)
    pad_f = np.full((len(mt), 4), -1, dtype=np.int32)
    pad_f[:, :3] = mt
    return mv, pad_f, mp


def _build_fused_proxy(
    full_v: np.ndarray,
    full_f: np.ndarray,
    full_parts: np.ndarray,
    target_tris: int = 9500,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build a fused single-component proxy transferring GT part labels via KD-tree nearest face centroid."""
    keep = full_parts < 5
    sub_f = full_f[keep]
    sub_p = full_parts[keep]
    tris = triangulate_padded_faces(sub_f)
    # Track tri labels
    tri_p = sub_p.copy()
    is_quad = sub_f.shape[1] == 4 and (sub_f[:, 3] >= 0).any()
    if is_quad:
        tri_p = np.concatenate([sub_p, sub_p[sub_f[:, 3] >= 0]], axis=0)

    src_c = full_v[tris].mean(axis=1)
    m = o3d.geometry.TriangleMesh()
    m.vertices = o3d.utility.Vector3dVector(full_v.astype(np.float64))
    m.triangles = o3d.utility.Vector3iVector(tris.astype(np.int32))
    m.merge_close_vertices(0.015)
    pv, pt = _decimate_tris(np.asarray(m.vertices, dtype=np.float32), np.asarray(m.triangles, dtype=np.int32), target_tris)
    if len(pt) == 0:
        return pv, np.zeros((0, 4), dtype=np.int32), np.zeros((0,), dtype=np.uint8)

    pv = fit_canonical_box(pv, margin=1.05).to_canonical(pv).astype(np.float32)
    src_c = fit_canonical_box(full_v, margin=1.05).to_canonical(src_c).astype(np.float32)
    dst_c = pv[pt].mean(axis=1)
    _, nn = cKDTree(src_c).query(dst_c, k=1)
    mp = tri_p[nn].astype(np.uint8)
    pad_f = np.full((len(pt), 4), -1, dtype=np.int32)
    pad_f[:, :3] = pt
    return pv, pad_f, mp


def _save_sample(
    out_npz: Path,
    v: np.ndarray,
    f: np.ndarray,
    fp: np.ndarray,
) -> Dict:
    g = build_face_graph(v, f, compute_sym=True)
    np.savez_compressed(
        out_npz,
        vertices=v.astype(np.float32),
        faces=f.astype(np.int32),
        face_parts=fp.astype(np.uint8),
        face_feats=g["face_feats"].astype(np.float32),
        adj_src=g["adj_src"].astype(np.int32),
        adj_dst=g["adj_dst"].astype(np.int32),
        sym_face_idx=g["sym_face_idx"].astype(np.int32),
    )
    u, c = np.unique(fp, return_counts=True)
    return {
        "num_faces": int(len(f)),
        "part_counts": {int(k): int(val) for k, val in zip(u, c)},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ar-root", type=Path, default=ROOT / "data/ar_corpus_v2")
    ap.add_argument("--curated-dir", type=Path, default=ROOT / "data/raw/objaverse_cc/curated")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "data/part_seg_corpus")
    ap.add_argument("--max-vipe", type=int, default=77)
    ap.add_argument("--max-animal-skin", type=int, default=15)
    ap.add_argument("--target-tris", type=int, default=9500)
    args = ap.parse_args()

    manifest = json.loads((args.ar_root / "manifest.json").read_text(encoding="utf-8"))
    by_topo: Dict[str, Dict] = {}
    for s in manifest["samples"]:
        if s["split"] not in ("train", "val") or s["sym_mode"] != "half":
            continue
        tid = s["topology_id"]
        if tid not in by_topo or s["full_quads"] > by_topo[tid]["full_quads"]:
            by_topo[tid] = s

    non_vipe = [s for s in by_topo.values() if s["family"] != "vipe"]
    vipe = sorted([s for s in by_topo.values() if s["family"] == "vipe"], key=lambda x: x["id"])[: args.max_vipe]
    selected = non_vipe + vipe

    samples_dir = args.out_dir / "samples"
    samples_dir.mkdir(parents=True, exist_ok=True)
    records: List[Dict] = []
    t0 = time.perf_counter()

    for idx, s in enumerate(selected):
        d = np.load(ROOT / s["npz"], allow_pickle=False)
        full_v, full_f, full_parts = mirror_half_to_full(d["half_verts"], d["half_faces"], d["half_parts"], seam_tol=0.004)
        mv, mf, mp = _build_multipart_proxy(full_v, full_f, full_parts, target_tris=args.target_tris)
        if len(mf) == 0:
            continue
        sid = f"ps_{s['topology_id']}"
        info = _save_sample(samples_dir / f"{sid}.npz", mv, mf, mp)
        records.append(
            {
                "id": sid,
                "family": s["family"],
                "split": s["split"],
                "kind": "multipart",
                "npz": f"samples/{sid}.npz",
                **info,
            }
        )

        # Every 3rd train head also gets a fused single-shell variant
        if s["split"] == "train" and (idx % 3 == 0):
            fv, ff, fp = _build_fused_proxy(full_v, full_f, full_parts, target_tris=args.target_tris)
            if len(ff) > 0:
                fsid = f"ps_{s['topology_id']}_fused"
                finfo = _save_sample(samples_dir / f"{fsid}.npz", fv, ff, fp)
                records.append(
                    {
                        "id": fsid,
                        "family": s["family"],
                        "split": "train",
                        "kind": "fused",
                        "npz": f"samples/{fsid}.npz",
                        **finfo,
                    }
                )
        if (idx + 1) % 25 == 0:
            print(f"[build_part_seg] {idx + 1}/{len(selected)} processed ({len(records)} samples)", flush=True)

    # Pure-Skin animal/furry/mobian negative examples (excluding unseen raccoon ef8c34a9!)
    if args.curated_dir.exists():
        cands = sorted(args.curated_dir.glob("*.npz"))
        added_neg = 0
        for p in cands:
            if "ef8c34a9" in p.name:
                continue
            if added_neg >= args.max_animal_skin:
                break
            d = np.load(p, allow_pickle=False)
            if "face_parts" not in d:
                continue
            u = np.unique(d["face_parts"])
            if not (len(u) == 1 and int(u[0]) == 0):
                continue
            raw_v = d["vertices"].astype(np.float32)
            raw_f = d["faces"].astype(np.int32)
            tris = triangulate_padded_faces(raw_f)
            pv, pt = _decimate_tris(raw_v, tris, args.target_tris)
            if len(pt) == 0:
                continue
            pv = fit_canonical_box(pv, margin=1.05).to_canonical(pv).astype(np.float32)
            pad_f = np.full((len(pt), 4), -1, dtype=np.int32)
            pad_f[:, :3] = pt
            fp = np.zeros((len(pt),), dtype=np.uint8)
            sid = f"ps_animal_{p.stem.split('__')[-1][:8]}"
            split = "val" if added_neg < 2 else "train"
            info = _save_sample(samples_dir / f"{sid}.npz", pv, pad_f, fp)
            records.append(
                {
                    "id": sid,
                    "family": "objaverse_animal_skin",
                    "split": split,
                    "kind": "pure_skin",
                    "npz": f"samples/{sid}.npz",
                    **info,
                }
            )
            added_neg += 1

    # Ensure val has at least 6 multi-part + pure-skin samples
    val_cnt = sum(1 for r in records if r["split"] == "val")
    if val_cnt < 6:
        for r in reversed(records):
            if r["split"] == "train" and r["kind"] == "multipart":
                r["split"] = "val"
                val_cnt += 1
                if val_cnt >= 6:
                    break

    out_m = {
        "schema": 1,
        "count": len(records),
        "train_count": sum(1 for r in records if r["split"] == "train"),
        "val_count": sum(1 for r in records if r["split"] == "val"),
        "samples": records,
    }
    (args.out_dir / "manifest.json").write_text(json.dumps(out_m, indent=2), encoding="utf-8")
    print(f"Done in {time.perf_counter() - t0:.1f}s -> {out_m['count']} samples (train={out_m['train_count']}, val={out_m['val_count']})")


if __name__ == "__main__":
    main()
