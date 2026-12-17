"""1-edge-wide facial feature-loop skeletonizer and QuadWild .sharp exporter."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import numpy as np


def thin_feature_loops(
    verts: np.ndarray,
    edges: np.ndarray,
    probs: np.ndarray,
    sym_edge_idx: Optional[np.ndarray] = None,
    is_interior_vert: Optional[np.ndarray] = None,
    quantile: float = 0.89,
    min_prob: float = 0.50,
    max_edges: int = 460,
    min_comp_edges: int = 3,
) -> Tuple[np.ndarray, np.ndarray]:
    """Skeletonize wide edge-probability bands into crisp 1-edge-wide curves without 3-cycles.

    Returns:
        sel: (E,) bool mask of thinned sharp feature edges
        blended_probs: (E,) float32 symmetry-blended probabilities
    """
    n_e = len(edges)
    n_v = len(verts)
    if n_e == 0 or n_v == 0:
        return np.zeros((n_e,), dtype=bool), np.zeros((n_e,), dtype=np.float32)

    p = np.asarray(probs, dtype=np.float32).copy()
    if sym_edge_idx is not None and len(sym_edge_idx) == n_e:
        valid_sym = sym_edge_idx >= 0
        if float(valid_sym.mean()) > 0.78:
            p_mir = np.where(valid_sym, p[np.maximum(sym_edge_idx, 0)], p)
            p = 0.65 * p + 0.35 * p_mir

    th = max(float(min_prob), float(np.quantile(p, quantile)))
    cand_idx = np.flatnonzero(p >= th)
    if len(cand_idx) < 40:
        th = max(0.35, float(np.quantile(p, max(0.75, quantile - 0.12))))
        cand_idx = np.flatnonzero(p >= th)

    # Sort candidates by descending probability
    order = cand_idx[np.argsort(-p[cand_idx])]
    sel = np.zeros((n_e,), dtype=bool)
    adj_v: List[Set[int]] = [set() for _ in range(n_v)]

    # Pass 1: Strict 1-edge-wide non-triangle ridge extraction (degree <= 2)
    for ei in order.tolist():
        if int(sel.sum()) >= max_edges:
            break
        u, v = int(edges[ei, 0]), int(edges[ei, 1])
        if u == v:
            continue
        if len(adj_v[u]) >= 2 or len(adj_v[v]) >= 2:
            continue
        # Reject 3-cycles / triangle faces of sharp edges (collapses multi-edge bands into 1 ridge)
        if adj_v[u] & adj_v[v]:
            continue
        sel[ei] = True
        adj_v[u].add(v)
        adj_v[v].add(u)

    # Pass 2: Bridge 1-hop open endpoints (deg == 1) with highest-prob neighbor edge without creating 3-cycles
    v_all_edges: List[List[Tuple[int, int]]] = [[] for _ in range(n_v)]
    for ei, (a, b) in enumerate(edges):
        ia, ib = int(a), int(b)
        v_all_edges[ia].append((ib, ei))
        v_all_edges[ib].append((ia, ei))

    bridge_thresh = max(0.30, th * 0.62)
    for _ in range(2):
        added = False
        endpoints = [vi for vi in range(n_v) if len(adj_v[vi]) == 1]
        for u in endpoints:
            if len(adj_v[u]) != 1 or int(sel.sum()) >= max_edges:
                continue
            best_ei = -1
            best_p = bridge_thresh
            best_nb = -1
            for nb, ei in v_all_edges[u]:
                if sel[ei] or float(p[ei]) < best_p:
                    continue
                if len(adj_v[nb]) > 2:
                    continue
                if adj_v[u] & adj_v[nb]:
                    continue
                best_p = float(p[ei])
                best_ei = ei
                best_nb = nb
            if best_ei >= 0:
                sel[best_ei] = True
                adj_v[u].add(best_nb)
                adj_v[best_nb].add(u)
                added = True
        if not added:
            break

    # Pass 3: Drop tiny disconnected edge fragments (< min_comp_edges) unless touching boundary
    if min_comp_edges > 1:
        e_adj: Dict[int, List[int]] = {}
        for ei in np.flatnonzero(sel).tolist():
            a, b = int(edges[ei, 0]), int(edges[ei, 1])
            for vtx in (a, b):
                for _, nei in v_all_edges[vtx]:
                    if nei != ei and sel[nei]:
                        e_adj.setdefault(ei, []).append(nei)
        vis = set()
        for ei in np.flatnonzero(sel).tolist():
            if ei in vis:
                continue
            comp = []
            q = deque([ei])
            vis.add(ei)
            touches_bnd = False
            while q:
                cur = q.popleft()
                comp.append(cur)
                if is_interior_vert is not None:
                    a, b = int(edges[cur, 0]), int(edges[cur, 1])
                    if not bool(is_interior_vert[a]) or not bool(is_interior_vert[b]):
                        touches_bnd = True
                for nb in e_adj.get(cur, ()):
                    if nb not in vis:
                        vis.add(nb)
                        q.append(nb)
            if len(comp) < min_comp_edges and not touches_bnd:
                sel[comp] = False

    return sel, p.astype(np.float32)


def export_quadwild_sharp(
    faces_tri: np.ndarray,
    edges: np.ndarray,
    sel_mask: np.ndarray,
    out_sharp_path: Path,
) -> int:
    """Export selected undirected edges into verified QuadWild .sharp format (1,face_idx,local_edge_idx)."""
    tris = np.asarray(faces_tri, dtype=np.int32)
    edge_to_halfs: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
    for fi, (v0, v1, v2) in enumerate(tris):
        for local_ei, (a, b) in enumerate(((int(v0), int(v1)), (int(v1), int(v2)), (int(v2), int(v0)))):
            key = (a, b) if a < b else (b, a)
            edge_to_halfs.setdefault(key, []).append((fi, local_ei))

    records: List[str] = []
    for a, b in edges[np.asarray(sel_mask, dtype=bool)]:
        ia, ib = int(a), int(b)
        key = (ia, ib) if ia < ib else (ib, ia)
        for fi, local_ei in edge_to_halfs.get(key, ()):
            records.append(f"1,{fi},{local_ei}\n")

    out_sharp_path.parent.mkdir(parents=True, exist_ok=True)
    with out_sharp_path.open("w", encoding="utf-8") as fp:
        fp.write(f"{len(records)}\n")
        fp.writelines(records)
    return len(records)
