"""Build real-artist Facial Feature-Loop corpus (Track 2B) from ar_corpus_v2 train/val unique topologies.

Strictly excludes held_out_eval, test split, and unseen evaluation animals (e.g. anthro_raccoon).
Creates non-quad-aligned QEM triangle proxies from real artist heads so FeatureLoopGNN learns pure
3D surface geometry cues (never quad valence leakage) paired with 22-dim build_edge_graph features.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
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
from total_head.uv.edge_gnn import build_edge_graph  # noqa: E402


def _extract_gt_guide_segments(
    full_v: np.ndarray,
    full_f: np.ndarray,
    full_parts: np.ndarray,
) -> np.ndarray:
    """Extract 3D artist facial animation guide edge segments (G, 2, 3) from Skin & Eye/Oral/Brow parts."""
    skin_mask = full_parts == 0
    if not np.any(skin_mask):
        return np.zeros((0, 2, 3), dtype=np.float32)

    skin_f = full_f[skin_mask]
    edge_faces: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    f_nrms = np.zeros((len(skin_f), 3), dtype=np.float32)

    for fi, row in enumerate(skin_f):
        vs = [int(x) for x in row if int(x) >= 0]
        k = len(vs)
        if k < 3:
            continue
        pts = full_v[vs]
        fn = np.cross(pts[1] - pts[0], pts[2] - pts[0]) if k == 3 else np.cross(pts[2] - pts[0], pts[3] - pts[1])
        norm = float(np.linalg.norm(fn))
        if norm > 1e-8:
            f_nrms[fi] = fn / norm
        for ci in range(k):
            a, b = vs[ci], vs[(ci + 1) % k]
            if a == b:
                continue
            key = (a, b) if a < b else (b, a)
            edge_faces[key].append(fi)

    if not edge_faces:
        return np.zeros((0, 2, 3), dtype=np.float32)

    edges = np.asarray(sorted(edge_faces.keys()), dtype=np.int32)
    u = full_v[edges[:, 0]]
    v = full_v[edges[:, 1]]
    mids = 0.5 * (u + v)
    diffs = v - u
    lens = np.linalg.norm(diffs, axis=1)

    eye_pts = full_v[np.unique(full_f[(full_parts == 1) | (full_parts == 2)][full_f[(full_parts == 1) | (full_parts == 2)] >= 0])]
    brow_pts = full_v[np.unique(full_f[full_parts == 3][full_f[full_parts == 3] >= 0])]
    oral_pts = full_v[np.unique(full_f[full_parts == 4][full_f[full_parts == 4] >= 0])]

    d_eye = cKDTree(eye_pts).query(mids)[0] if len(eye_pts) else np.full(len(mids), 9.9, dtype=np.float32)
    d_brow = cKDTree(brow_pts).query(mids)[0] if len(brow_pts) else np.full(len(mids), 9.9, dtype=np.float32)
    d_oral = cKDTree(oral_pts).query(mids)[0] if len(oral_pts) else np.full(len(mids), 9.9, dtype=np.float32)

    guide = np.zeros(len(edges), dtype=bool)
    # 1) Orbital eye socket & brow contours + open eye socket boundaries
    guide |= d_eye < 0.036
    guide |= d_brow < 0.030
    # 2) Oral / lip contour
    guide |= d_oral < 0.036

    # 3) Open Skin eye/mouth/ear borders + crisp structural dihedral creases (>38 deg)
    for ei, (a, b) in enumerate(edges):
        flist = edge_faces[(int(a), int(b))]
        mx, my, mz = float(mids[ei, 0]), float(mids[ei, 1]), float(mids[ei, 2])
        if len(flist) == 1:
            # Exclude bottom neck open ring (z < -0.62)
            if mz > -0.58 and my < 0.15:
                guide[ei] = True
        elif len(flist) == 2:
            cos_a = float(np.clip(np.dot(f_nrms[flist[0]], f_nrms[flist[1]]), -1.0, 1.0))
            if cos_a < math_cos_36:
                guide[ei] = True
        # 4) Vertical front symmetry centerline (nose bridge, philtrum, chin)
        if abs(mx) < 0.014 and my < 0.10 and lens[ei] > 1e-5 and (abs(float(diffs[ei, 0])) / float(lens[ei])) < 0.35:
            guide[ei] = True

    sel = edges[guide]
    return np.stack([full_v[sel[:, 0]], full_v[sel[:, 1]]], axis=1).astype(np.float32)


math_cos_36 = float(np.cos(np.deg2rad(36.0)))


def _build_proxy_mesh(
    full_v: np.ndarray,
    full_f: np.ndarray,
    full_parts: np.ndarray,
    target_tris: int = 9500,
) -> Tuple[np.ndarray, np.ndarray]:
    """Create a curvature-driven QEM triangle proxy mesh (destroying GT quad grid cues)."""
    # Include Skin + Eyes + Oral + Brow (excluding accessories if any) like Stage 1 fused scan
    keep_mask = np.isin(full_parts, [0, 1, 2, 3, 4])
    sub_f = full_f[keep_mask] if np.any(keep_mask) else full_f
    tris = triangulate_padded_faces(sub_f)
    m = o3d.geometry.TriangleMesh()
    m.vertices = o3d.utility.Vector3dVector(full_v.astype(np.float64))
    m.triangles = o3d.utility.Vector3iVector(tris.astype(np.int32))
    m.remove_duplicated_vertices()
    m.remove_degenerate_triangles()
    # Loop/midpoint subdivide up so QEM creates non-grid triangles everywhere
    while len(m.triangles) < target_tris * 2:
        m = m.subdivide_midpoint(number_of_iterations=1)
        if len(m.triangles) > 80000:
            break
    m = m.simplify_quadric_decimation(target_number_of_triangles=int(target_tris))
    m.remove_duplicated_vertices()
    m.remove_degenerate_triangles()
    pv = np.asarray(m.vertices, dtype=np.float32)
    pt = np.asarray(m.triangles, dtype=np.int32)
    if len(pv) == 0 or len(pt) == 0:
        return pv, np.zeros((0, 4), dtype=np.int32)
    pv = fit_canonical_box(pv, margin=1.05).to_canonical(pv).astype(np.float32)
    pad_f = np.full((len(pt), 4), -1, dtype=np.int32)
    pad_f[:, :3] = pt
    return pv, pad_f


def _project_guides_to_proxy_edges(
    proxy_v: np.ndarray,
    proxy_edges: np.ndarray,
    guide_segs: np.ndarray,
    dist_thresh: float = 0.022,
    cos_thresh: float = 0.62,
) -> np.ndarray:
    """Project 3D guide segments onto proxy mesh edges matching proximity + tangent direction."""
    n_e = len(proxy_edges)
    labels = np.zeros(n_e, dtype=np.uint8)
    if len(guide_segs) == 0 or n_e == 0:
        return labels

    g_mids = 0.5 * (guide_segs[:, 0] + guide_segs[:, 1])
    g_dirs = guide_segs[:, 1] - guide_segs[:, 0]
    g_lens = np.linalg.norm(g_dirs, axis=1, keepdims=True)
    valid_g = g_lens[:, 0] > 1e-6
    g_mids = g_mids[valid_g]
    g_dirs = g_dirs[valid_g] / g_lens[valid_g]
    if len(g_mids) == 0:
        return labels

    p_u = proxy_v[proxy_edges[:, 0]]
    p_v = proxy_v[proxy_edges[:, 1]]
    p_mids = 0.5 * (p_u + p_v)
    p_dirs = p_v - p_u
    p_lens = np.linalg.norm(p_dirs, axis=1, keepdims=True)
    p_dirs = p_dirs / np.maximum(p_lens, 1e-6)

    tree = cKDTree(g_mids)
    dists, nn_idx = tree.query(p_mids, k=1)
    cos_sim = np.abs(np.sum(p_dirs * g_dirs[nn_idx], axis=1))
    hit = (dists < dist_thresh) & (cos_sim >= cos_thresh)
    labels[hit] = 1
    return labels


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ar-root", type=Path, default=ROOT / "data/ar_corpus_v2")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "data/feature_loop_corpus")
    ap.add_argument("--max-vipe", type=int, default=77)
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
    records = []
    t0 = time.perf_counter()

    for idx, s in enumerate(selected):
        src_p = ROOT / s["npz"]
        d = np.load(src_p, allow_pickle=False)
        full_v, full_f, full_parts = mirror_half_to_full(d["half_verts"], d["half_faces"], d["half_parts"], seam_tol=0.004)
        guide_segs = _extract_gt_guide_segments(full_v, full_f, full_parts)
        pv, pf = _build_proxy_mesh(full_v, full_f, full_parts, target_tris=args.target_tris)
        if len(pv) == 0 or len(guide_segs) == 0:
            continue

        g = build_edge_graph(pv, pf, compute_sym=False)
        labels = _project_guides_to_proxy_edges(pv, g["edges"], guide_segs)
        pos_rate = float(labels.mean())
        if pos_rate < 0.01 or pos_rate > 0.40:
            continue

        sid = f"fl_{s['topology_id']}"
        out_npz = samples_dir / f"{sid}.npz"
        np.savez_compressed(
            out_npz,
            vertices=pv.astype(np.float32),
            faces=pf.astype(np.int32),
            edges=g["edges"].astype(np.int32),
            edge_feats=g["edge_feats"].astype(np.float32),
            adj_src=g["adj_src"].astype(np.int32),
            adj_dst=g["adj_dst"].astype(np.int32),
            edge_label=labels.astype(np.uint8),
        )
        records.append(
            {
                "id": sid,
                "topology_id": s["topology_id"],
                "family": s["family"],
                "split": s["split"],
                "num_verts": int(len(pv)),
                "num_faces": int(len(pf)),
                "num_edges": int(len(g["edges"])),
                "pos_edges": int(labels.sum()),
                "pos_rate": round(pos_rate, 4),
                "npz": f"samples/{sid}.npz",
            }
        )
        if (idx + 1) % 20 == 0:
            print(f"[build_feature_loop] {idx + 1}/{len(selected)} built ({len(records)} kept)", flush=True)

    # Ensure val split has diverse representation if needed (keep manifest splits intact)
    out_manifest = {
        "schema": 1,
        "count": len(records),
        "train_count": sum(1 for r in records if r["split"] == "train"),
        "val_count": sum(1 for r in records if r["split"] == "val"),
        "samples": records,
    }
    (args.out_dir / "manifest.json").write_text(json.dumps(out_manifest, indent=2), encoding="utf-8")
    print(f"Done in {time.perf_counter() - t0:.1f}s -> {out_manifest['count']} samples (train={out_manifest['train_count']}, val={out_manifest['val_count']})")


if __name__ == "__main__":
    main()
