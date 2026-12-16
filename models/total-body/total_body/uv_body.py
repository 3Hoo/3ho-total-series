"""9-region hidden anatomical seam graph and LSCM corner UV unwrapping for TotalBody."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from total_body.retopo_body import BodyRetopoResult
from total_core.uv_unwrap import BLENDER, unwrap_mesh_lscm_uv


def _build_region_edge_table(f: np.ndarray) -> dict[tuple[int, int], list[int]]:
    edges: dict[tuple[int, int], list[int]] = defaultdict(list)
    for fi, q in enumerate(f.tolist()):
        for k in range(4):
            a, b = q[k], q[(k + 1) % 4]
            key = (a, b) if a < b else (b, a)
            edges[key].append(fi)
    return edges


def _shortest_path_edges(
    v: np.ndarray,
    sub_edges: list[tuple[int, int]],
    edge_costs: np.ndarray,
    src: int,
    dst: int,
) -> set[tuple[int, int]]:
    if not sub_edges or src == dst:
        return set()
    rows = [e[0] for e in sub_edges] + [e[1] for e in sub_edges]
    cols = [e[1] for e in sub_edges] + [e[0] for e in sub_edges]
    data = np.concatenate([edge_costs, edge_costs])
    graph = csr_matrix((data, (rows, cols)), shape=(len(v), len(v)))
    dist, pred = dijkstra(graph, directed=False, indices=src, return_predecessors=True)
    if not np.isfinite(dist[dst]) or pred[dst] < 0:
        return set()
    out: set[tuple[int, int]] = set()
    cur = int(dst)
    while cur != src and pred[cur] >= 0:
        p = int(pred[cur])
        out.add((cur, p) if cur < p else (p, cur))
        cur = p
    return out


def build_hidden_anatomical_seams(retopo: BodyRetopoResult) -> np.ndarray:
    """Constructs explicit hidden anatomical UV seam edges partitioning the body into >= 9 developable charts."""
    v = retopo.v
    f = retopo.f
    labels = retopo.part_labels
    edges = _build_region_edge_table(f)

    cuts: set[tuple[int, int]] = set()
    for key, adj in edges.items():
        if len(adj) == 2 and int(labels[adj[0]]) != int(labels[adj[1]]):
            cuts.add(key)

    def _region_edges(reg_id: int) -> list[tuple[int, int]]:
        return [key for key, adj in edges.items() if all(int(labels[fi]) == reg_id for fi in adj)]

    def _region_verts(reg_id: int) -> np.ndarray:
        return np.unique(f[labels == reg_id].ravel())

    torso_e = _region_edges(0)
    torso_v = _region_verts(0)
    if torso_e:
        neck_ids = retopo.neck_socket_ids
        neck_back = int(neck_ids[np.argmax(v[neck_ids, 1] - 0.8 * np.abs(v[neck_ids, 0]))])
        crotch_v = int(torso_v[np.argmin(v[torso_v, 2] + 1.5 * np.abs(v[torso_v, 0]))])
        # Penalize front (-Y) and lateral (|X|) edges so seam tracks the posterior spine midline.
        e_arr = np.asarray(torso_e, dtype=np.int32)
        mid = 0.5 * (v[e_arr[:, 0]] + v[e_arr[:, 1]])
        elen = np.linalg.norm(v[e_arr[:, 0]] - v[e_arr[:, 1]], axis=1)
        cost = elen * (1.0 + 40.0 * (mid[:, 0] ** 2) + 80.0 * (mid[:, 1] < 0.0))
        cuts.update(_shortest_path_edges(v, torso_e, cost, neck_back, crotch_v))

        # Also cut subtle lateral flanks on torso so front/back torso unwrap flat with minimal stretch.
        for side_sign, sh_key, hip_key in ((1.0, "shoulder_l_prox", "hip_l_prox"), (-1.0, "shoulder_r_prox", "hip_r_prox")):
            sh_r = retopo.joint_rings[sh_key]
            hp_r = retopo.joint_rings[hip_key]
            s_bot = int(sh_r[np.argmin(v[sh_r, 2])])
            h_lat = int(hp_r[np.argmax(v[hp_r, 0] * side_sign)])
            cost_lat = elen * (1.0 + 30.0 * (mid[:, 1] ** 2) + 60.0 * (mid[:, 0] * side_sign < 0.02))
            cuts.update(_shortest_path_edges(v, torso_e, cost_lat, s_bot, h_lat))

    for reg_id, side_sign, sh_key, wr_key in (
        (1, 1.0, "shoulder_l_prox", "wrist_l_dist"),
        (5, -1.0, "shoulder_r_prox", "wrist_r_dist"),
    ):
        arm_e = _region_edges(reg_id)
        if not arm_e:
            continue
        sh_r = retopo.joint_rings[sh_key]
        wr_r = retopo.joint_rings[wr_key]
        src = int(sh_r[np.argmin(v[sh_r, 2])])
        dst = int(wr_r[np.argmin(v[wr_r, 0] * side_sign - 0.5 * v[wr_r, 1])])
        e_arr = np.asarray(arm_e, dtype=np.int32)
        mid = 0.5 * (v[e_arr[:, 0]] + v[e_arr[:, 1]])
        elen = np.linalg.norm(v[e_arr[:, 0]] - v[e_arr[:, 1]], axis=1)
        arm_c = v[_region_verts(reg_id)].mean(axis=0)
        # Prefer medial/inferior under-arm surface (smaller |X| and posterior +Y).
        cost = elen * (1.0 + 18.0 * np.maximum(0.0, (mid[:, 0] - arm_c[0]) * side_sign) + 12.0 * np.maximum(0.0, -mid[:, 1]))
        cuts.update(_shortest_path_edges(v, arm_e, cost, src, dst))

    for reg_id, side_sign, hip_key, ank_key in (
        (3, 1.0, "hip_l_prox", "ankle_l_dist"),
        (7, -1.0, "hip_r_prox", "ankle_r_dist"),
    ):
        leg_e = _region_edges(reg_id)
        if not leg_e:
            continue
        hp_r = retopo.joint_rings[hip_key]
        ak_r = retopo.joint_rings[ank_key]
        src = int(hp_r[np.argmin(v[hp_r, 0] * side_sign)])
        dst = int(ak_r[np.argmin(v[ak_r, 0] * side_sign)])
        e_arr = np.asarray(leg_e, dtype=np.int32)
        mid = 0.5 * (v[e_arr[:, 0]] + v[e_arr[:, 1]])
        elen = np.linalg.norm(v[e_arr[:, 0]] - v[e_arr[:, 1]], axis=1)
        leg_c = v[_region_verts(reg_id)].mean(axis=0)
        cost = elen * (1.0 + 25.0 * np.maximum(0.0, (mid[:, 0] - leg_c[0]) * side_sign))
        cuts.update(_shortest_path_edges(v, leg_e, cost, src, dst))

    for reg_id, side_sign in ((2, 1.0), (6, -1.0)):
        h_faces = np.where(labels == reg_id)[0]
        if len(h_faces) == 0:
            continue
        fc = v[f[h_faces]].mean(axis=1)
        x_med = float(np.median(fc[:, 0]))
        is_dorsal = {int(fi): bool((fc[i, 0] - x_med) * side_sign >= 0.0) for i, fi in enumerate(h_faces.tolist())}
        for key, adj in edges.items():
            if len(adj) == 2 and adj[0] in is_dorsal and adj[1] in is_dorsal:
                if is_dorsal[adj[0]] != is_dorsal[adj[1]]:
                    cuts.add(key)

    for reg_id in (4, 8):
        f_faces = np.where(labels == reg_id)[0]
        if len(f_faces) == 0:
            continue
        fc = v[f[f_faces]].mean(axis=1)
        z_sole = float(v[f[f_faces].ravel(), 2].min()) + 0.016
        is_sole = {int(fi): bool(fc[i, 2] <= z_sole) for i, fi in enumerate(f_faces.tolist())}
        for key, adj in edges.items():
            if len(adj) == 2 and adj[0] in is_sole and adj[1] in is_sole:
                if is_sole[adj[0]] != is_sole[adj[1]]:
                    cuts.add(key)

    cuts.intersection_update(edges)
    if not cuts:
        return np.zeros((0, 2), dtype=np.int32)
    return np.asarray(sorted(cuts), dtype=np.int32)


def unwrap_body_lscm_uv(
    retopo: BodyRetopoResult,
    *,
    tex_res: int = 2048,
    blender_bin: str | Path = BLENDER,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Unwraps the all-quad body into >= 9 zero-flip, zero-overlap UV charts along hidden seams."""
    seam_edges = build_hidden_anatomical_seams(retopo)
    uv_corners, stats = unwrap_mesh_lscm_uv(
        retopo.v,
        retopo.f,
        seam_edges=seam_edges,
        gutter=0.008,
        pad=0.006,
        blender_bin=blender_bin,
    )
    stats = dict(stats)
    stats["seam_edge_count"] = int(len(seam_edges))
    return uv_corners, stats
