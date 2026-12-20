"""Deterministic ring-typed local topology operators for Stage 2 retopology.

Given minimal typed ring / bent-centerline inputs placed on an arbitrary highpoly
surface, generates exact 100%-quad, zero-non-manifold, zero-winding-conflict local
quad patches whose valence-3 / valence-5 poles and C/D-loops are combinatorially
determined prior to surface projection and tangential relaxation.

Supports both human/stylized anatomy (`HINGE_CD_LOOP`, `ORIFICE_CONCENTRIC`,
`DENSITY_STEP`, `SOCKET_PORT`) and oblique/protruding creature/furry snouts
(`project_oriented_ring`, `build_muzzle_tube`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

from total_retopo.semantic_strokes import (
    MeshSurface,
    _parallel_transport_frame,
    catmull_rom,
    resample_polyline,
)


def _unit(v: np.ndarray) -> np.ndarray:
    arr = np.asarray(v, dtype=float)
    n = np.linalg.norm(arr, axis=-1, keepdims=True)
    return arr / np.where(n > 1e-20, n, 1.0)


@dataclass
class RingPatch:
    """Self-contained quad patch produced by a ring-typed topology operator."""

    verts: np.ndarray
    quads: list[list[int]]
    roles: list[int]
    meta: dict[str, Any] = field(default_factory=dict)
    audit: dict[str, Any] = field(default_factory=dict)


def tangential_relax(
    surface: MeshSurface,
    verts: np.ndarray,
    quads: list[list[int]],
    locked_verts: set[int],
    iterations: int = 16,
    weight: float = 0.45,
) -> np.ndarray:
    """Fast vectorized Laplacian relaxation on unlocked vertices with batched surface snap."""
    v = np.asarray(verts, dtype=float).copy()
    n_v = len(v)
    adj: list[set[int]] = [set() for _ in range(n_v)]
    for q in quads:
        for i in range(len(q)):
            a, b = q[i], q[(i + 1) % len(q)]
            adj[a].add(b)
            adj[b].add(a)

    unlocked = np.array([i for i in range(n_v) if i not in locked_verts and adj[i]], dtype=np.int64)
    if len(unlocked) == 0:
        return v
    nbrs = [np.fromiter(adj[i], dtype=np.int64) for i in unlocked]

    for _ in range(iterations):
        avg = np.array([v[nb].mean(axis=0) for nb in nbrs], dtype=float)
        cand = v[unlocked] * (1.0 - weight) + avg * weight
        proj, _ = surface.nearest(cand)
        v[unlocked] = proj
    return v


def audit_quad_mesh(
    verts: np.ndarray,
    quads: list[list[int]],
    surface: MeshSurface | None = None,
) -> dict[str, Any]:
    """Compute exact topological, valence/pole, boundary-loop, and surface-distance metrics."""
    directed: dict[tuple[int, int], list[int]] = {}
    undir_faces: dict[tuple[int, int], int] = {}
    vert_deg: dict[int, set[int]] = {i: set() for i in range(len(verts))}

    for fi, q in enumerate(quads):
        for i in range(len(q)):
            a, b = q[i], q[(i + 1) % len(q)]
            directed.setdefault((a, b), []).append(fi)
            key = (min(a, b), max(a, b))
            undir_faces[key] = undir_faces.get(key, 0) + 1
            vert_deg[a].add(b)
            vert_deg[b].add(a)

    winding_conflicts = sum(1 for lst in directed.values() if len(lst) > 1)
    non_manifold_edges = sum(1 for cnt in undir_faces.values() if cnt > 2)
    bnd_directed = [(a, b) for (a, b) in directed if (b, a) not in directed]
    boundary_edges = len(bnd_directed)

    adj_b: dict[int, list[int]] = {}
    for a, b in bnd_directed:
        adj_b.setdefault(a, []).append(b)
    vis_b: set[tuple[int, int]] = set()
    bnd_loops: list[list[int]] = []
    for a, b in bnd_directed:
        if (a, b) in vis_b:
            continue
        lp = [a]
        cur = b
        vis_b.add((a, b))
        while cur != lp[0]:
            lp.append(cur)
            nxts = [w for w in adj_b.get(cur, []) if (cur, w) not in vis_b]
            if not nxts:
                break
            nxt = nxts[0]
            vis_b.add((cur, nxt))
            cur = nxt
        bnd_loops.append(lp)

    bnd_vert_set = {a for a, _ in bnd_directed} | {b for _, b in bnd_directed}
    val = {"v3": 0, "v4": 0, "v5": 0, "v6+": 0}
    poles_v3: list[list[float]] = []
    poles_v5: list[list[float]] = []
    for vi in range(len(verts)):
        if vi in bnd_vert_set:
            continue
        deg = len(vert_deg[vi])
        if deg == 0:
            continue
        if deg == 3:
            val["v3"] += 1
            poles_v3.append(np.round(verts[vi], 6).tolist())
        elif deg == 4:
            val["v4"] += 1
        elif deg == 5:
            val["v5"] += 1
            poles_v5.append(np.round(verts[vi], 6).tolist())
        else:
            val["v6+"] += 1

    n_f = len(quads)
    n_q = sum(1 for q in quads if len(q) == 4)
    out: dict[str, Any] = {
        "verts": len(verts),
        "faces": n_f,
        "quads": n_q,
        "quad_pct": round(100.0 * n_q / max(1, n_f), 2),
        "boundary_edges": boundary_edges,
        "boundary_loops": [len(lp) for lp in bnd_loops],
        "non_manifold_edges": non_manifold_edges,
        "winding_conflicts": winding_conflicts,
        "valence": val,
        "poles_v3": poles_v3,
        "poles_v5": poles_v5,
    }
    if surface is not None and len(verts) > 0:
        _, dists, _ = surface.prox.on_surface(verts)
        diag = float(np.linalg.norm(surface.mesh.bounds[1] - surface.mesh.bounds[0]))
        out["surface_dist_mean_pct_diag"] = round(100.0 * float(dists.mean()) / max(1e-9, diag), 4)
        out["surface_dist_p95_pct_diag"] = round(100.0 * float(np.percentile(dists, 95)) / max(1e-9, diag), 4)
    return out


def merge_ring_patches(patches: Sequence[RingPatch]) -> tuple[np.ndarray, list[list[int]], list[int]]:
    """Combine disjoint Stage A `RingPatch` islands into a single indexed quad buffer."""
    all_v: list[np.ndarray] = []
    all_q: list[list[int]] = []
    all_r: list[int] = []
    offset = 0
    for patch in patches:
        if len(patch.verts) == 0:
            continue
        all_v.append(patch.verts)
        all_q.extend([[vi + offset for vi in q] for q in patch.quads])
        all_r.extend(patch.roles)
        offset += len(patch.verts)
    if not all_v:
        return np.zeros((0, 3), dtype=float), [], []
    return np.vstack(all_v), all_q, all_r


def project_oriented_ring(
    surface: MeshSurface,
    center: Sequence[float],
    normal_dir: Sequence[float],
    up_hint: Sequence[float],
    rx: float,
    rz: float,
    n_pts: int,
    backoff: float = 0.25,
) -> np.ndarray:
    """Project an elliptical `n_pts` ring from an arbitrary 3D viewing ray onto `surface`.

    Works uniformly for front-facing human eyes/mouths (`normal_dir=(0,-1,0)`) as well
    as oblique side-facing animal eyes, tilted ear bases, and snout tips.
    """
    c = np.asarray(center, dtype=float)
    n = _unit(np.asarray(normal_dir, dtype=float))
    hint = np.asarray(up_hint, dtype=float)
    u_proj = hint - float(np.dot(hint, n)) * n
    if float(np.linalg.norm(u_proj)) < 1e-6:
        fallback = np.array([1.0, 0.0, 0.0]) if abs(float(n[0])) < 0.8 else np.array([0.0, 1.0, 0.0])
        u_proj = fallback - float(np.dot(fallback, n)) * n
    u = _unit(u_proj)
    r = _unit(np.cross(u, n))  # right-handed: r x u = n

    thetas = np.linspace(0.0, 2.0 * math.pi, n_pts, endpoint=False)
    ring_3d = c[None] + np.cos(thetas)[:, None] * (rx * r[None]) + np.sin(thetas)[:, None] * (rz * u[None])
    origins = ring_3d + n[None] * float(backoff)
    dirs = np.broadcast_to((-n)[None], origins.shape).copy()
    hits, _ = surface.ray_cast(origins, dirs)
    miss = np.isnan(hits[:, 0])
    if miss.any():
        fb, _ = surface.nearest(ring_3d[miss])
        hits[miss] = fb
    return hits


def _fill_grid_cap(
    verts_list: list[np.ndarray],
    ring_ids: list[int],
    w_cols: int,
    h_rows: int,
    role: int,
    quads: list[list[int]],
    roles: list[int],
) -> None:
    """Fill a closed boundary loop of length `2*(w_cols + h_rows)` with a `w_cols x h_rows` quad grid."""
    expected = 2 * (w_cols + h_rows)
    if len(ring_ids) != expected:
        raise ValueError(f"Ring length {len(ring_ids)} != 2*({w_cols}+{h_rows})={expected}")
    grid = np.full((h_rows + 1, w_cols + 1), -1, dtype=np.int64)
    for i in range(w_cols + 1):
        grid[h_rows, i] = ring_ids[i]
    for i in range(1, h_rows + 1):
        grid[h_rows - i, w_cols] = ring_ids[w_cols + i]
    for i in range(1, w_cols + 1):
        grid[0, w_cols - i] = ring_ids[w_cols + h_rows + i]
    for i in range(1, h_rows):
        grid[i, 0] = ring_ids[2 * w_cols + h_rows + i]

    for r_i in range(1, h_rows):
        u_t = r_i / h_rows
        for c_i in range(1, w_cols):
            v_t = c_i / w_cols
            p = (
                (1 - u_t) * (1 - v_t) * verts_list[int(grid[0, 0])]
                + (1 - u_t) * v_t * verts_list[int(grid[0, w_cols])]
                + u_t * (1 - v_t) * verts_list[int(grid[h_rows, 0])]
                + u_t * v_t * verts_list[int(grid[h_rows, w_cols])]
            )
            verts_list.append(p)
            grid[r_i, c_i] = len(verts_list) - 1

    for r_i in range(h_rows):
        for c_i in range(w_cols):
            quads.append(
                [
                    int(grid[r_i + 1, c_i]),
                    int(grid[r_i + 1, c_i + 1]),
                    int(grid[r_i, c_i + 1]),
                    int(grid[r_i, c_i]),
                ]
            )
            roles.append(role)


def build_hinge_cd_loop(
    surface: MeshSurface,
    proximal: Sequence[float],
    joint: Sequence[float],
    distal: Sequence[float],
    extensor_hint: Sequence[float],
    n_circ: int = 24,
    c_insets: int = 2,
    extensor_half_cols: int = 2,
    flexor_half_cols: int = 2,
    collapse_flexor: bool = True,
    mirror_x: bool = False,
) -> tuple[np.ndarray, list[list[int]], list[int], dict[str, Any]]:
    """Build a deterministic C-loop + lateral 3->1 D-hinge collapse quad band around a joint."""
    if n_circ % 2 != 0 or n_circ < 12:
        raise ValueError(f"n_circ must be even >= 12, got {n_circ}")
    if extensor_half_cols * 2 + flexor_half_cols * 2 + 4 > n_circ:
        raise ValueError("Not enough circumferential columns to separate extensor C-loop and flexor collapse")

    prox = np.asarray(proximal, dtype=float)
    jnt = np.asarray(joint, dtype=float)
    dist = np.asarray(distal, dtype=float)
    hint = np.asarray(extensor_hint, dtype=float)

    c_pts, t_arr, u_arr, v_arr = _parallel_transport_frame(prox, jnt, dist, hint, n_samples=33)
    station_s = np.array([0.0, 0.25, 0.50, 0.75, 1.0])
    refined = []
    for s in station_s:
        idx = min(len(c_pts) - 1, max(0, int(round(s * (len(c_pts) - 1)))))
        try:
            _, _, real_c = surface.local_ring_slice(c_pts[idx], t_arr[idx], u_arr[idx], 0.005)
            refined.append(real_c)
        except RuntimeError:
            refined.append(c_pts[idx])
    c_refined = resample_polyline(catmull_rom(np.asarray(refined), closed=False, per_seg=8), 32)
    s_grid = np.linspace(0.0, 1.0, len(c_refined))

    def cast_at(theta: float, s: float) -> np.ndarray:
        sc = float(np.clip(s, 0.0, 1.0))
        c = np.array([np.interp(sc, s_grid, c_refined[:, k]) for k in range(3)])
        u = _unit(np.array([np.interp(sc, s_grid, u_arr[:, k]) for k in range(3)]))
        v = _unit(np.array([np.interp(sc, s_grid, v_arr[:, k]) for k in range(3)]))
        rdir = math.cos(theta) * u + math.sin(theta) * v
        hits, _ = surface.ray_cast(c[None], rdir[None])
        if not np.isnan(hits[0, 0]):
            return hits[0]
        return c + rdir * 0.04

    n_rings = 6
    s_base = np.linspace(0.0, 1.0, n_rings)
    thetas = np.linspace(0.0, 2.0 * math.pi, n_circ, endpoint=False)

    verts_list: list[np.ndarray] = []
    grid_id = np.full((n_rings, n_circ), -1, dtype=np.int64)
    for r in range(n_rings):
        sb = float(s_base[r])
        for j in range(n_circ):
            th = float(thetas[j])
            if 0 < r < n_rings - 1:
                bend_scale = 1.0 + 0.16 * math.cos(th)
                s_adj = float(np.clip(0.5 + (sb - 0.5) * bend_scale, 0.05, 0.95))
            else:
                s_adj = sb
            verts_list.append(cast_at(th, s_adj))
            grid_id[r, j] = len(verts_list) - 1

    def new_vert(pos: np.ndarray) -> int:
        verts_list.append(np.asarray(pos, dtype=float))
        return len(verts_list) - 1

    ext_v_offset = -extensor_half_cols
    ext_cols = [(ext_v_offset + k) % n_circ for k in range(2 * extensor_half_cols)]
    j_mid = n_circ // 2
    j_L = (j_mid - flexor_half_cols - 1) % n_circ
    j_R = (j_mid + flexor_half_cols) % n_circ
    flex_inner_cols = {(j_mid - flexor_half_cols + k) % n_circ for k in range(2 * flexor_half_cols)}
    ext_col_set = set(ext_cols)

    quads: list[list[int]] = []
    roles: list[int] = []

    def add_q(q: list[int], role: int) -> None:
        quads.append(q)
        roles.append(role)

    for r in (0, 4):
        for j in range(n_circ):
            jn = (j + 1) % n_circ
            add_q([int(grid_id[r, j]), int(grid_id[r, jn]), int(grid_id[r + 1, jn]), int(grid_id[r + 1, j])], 1)

    for j in range(n_circ):
        if j in ext_col_set:
            continue
        if collapse_flexor and (j == j_L or j == j_R or j in flex_inner_cols):
            continue
        jn = (j + 1) % n_circ
        for r in (1, 2, 3):
            add_q([int(grid_id[r, j]), int(grid_id[r, jn]), int(grid_id[r + 1, jn]), int(grid_id[r + 1, j])], 1)

    if collapse_flexor:
        for j in flex_inner_cols:
            jn = (j + 1) % n_circ
            add_q([int(grid_id[1, j]), int(grid_id[1, jn]), int(grid_id[4, jn]), int(grid_id[4, j])], 4)

        j_Ln = (j_L + 1) % n_circ
        L1, L2, L3, L4 = int(grid_id[1, j_L]), int(grid_id[2, j_L]), int(grid_id[3, j_L]), int(grid_id[4, j_L])
        R1, R4 = int(grid_id[1, j_Ln]), int(grid_id[4, j_Ln])
        p2_L = new_vert(0.45 * verts_list[L2] + 0.35 * verts_list[R1] + 0.20 * verts_list[R4])
        p3_L = new_vert(0.45 * verts_list[L3] + 0.35 * verts_list[R4] + 0.20 * verts_list[R1])
        add_q([L1, R1, p2_L, L2], 4)
        add_q([L2, p2_L, p3_L, L3], 4)
        add_q([L3, p3_L, R4, L4], 4)
        add_q([p2_L, R1, R4, p3_L], 4)

        j_Rn = (j_R + 1) % n_circ
        A1, A4 = int(grid_id[1, j_R]), int(grid_id[4, j_R])
        B1, B2, B3, B4 = int(grid_id[1, j_Rn]), int(grid_id[2, j_Rn]), int(grid_id[3, j_Rn]), int(grid_id[4, j_Rn])
        p2_R = new_vert(0.45 * verts_list[B2] + 0.35 * verts_list[A1] + 0.20 * verts_list[A4])
        p3_R = new_vert(0.45 * verts_list[B3] + 0.35 * verts_list[A4] + 0.20 * verts_list[A1])
        add_q([A1, B1, B2, p2_R], 4)
        add_q([p2_R, B2, B3, p3_R], 4)
        add_q([p3_R, B3, B4, A4], 4)
        add_q([A1, p2_R, p3_R, A4], 4)

    W = 2 * extensor_half_cols
    H = 3
    vcols = [(ext_v_offset + k) % n_circ for k in range(W + 1)]
    ring_B: list[int] = (
        [int(grid_id[1, c]) for c in vcols]
        + [int(grid_id[r, vcols[-1]]) for r in range(2, 5)]
        + [int(grid_id[4, c]) for c in reversed(vcols[:-1])]
        + [int(grid_id[r, vcols[0]]) for r in range(3, 1, -1)]
    )
    L_rim = len(ring_B)
    center_pos = np.mean([verts_list[vi] for vi in ring_B], axis=0)

    curr_ring = ring_B
    shrink_fracs = [0.24 if c_insets == 1 else (0.18 if k == 0 else 0.24) for k in range(max(1, c_insets))]
    for step_idx in range(c_insets):
        frac = shrink_fracs[step_idx]
        nxt_ring = [new_vert(verts_list[vi] * (1.0 - frac) + center_pos * frac) for vi in curr_ring]
        for k in range(L_rim):
            kn = (k + 1) % L_rim
            add_q([curr_ring[k], curr_ring[kn], nxt_ring[kn], nxt_ring[k]], 3)
        curr_ring = nxt_ring

    core_grid = np.full((H + 1, W + 1), -1, dtype=np.int64)
    for c_i in range(W + 1):
        core_grid[0, c_i] = curr_ring[c_i]
    for r_i in range(1, H + 1):
        core_grid[r_i, W] = curr_ring[W + r_i]
    for c_i in range(1, W + 1):
        core_grid[H, W - c_i] = curr_ring[W + H + c_i]
    for r_i in range(1, H):
        core_grid[H - r_i, 0] = curr_ring[2 * W + H + r_i]

    for r_i in range(1, H):
        u_t = r_i / H
        for c_i in range(1, W):
            v_t = c_i / W
            p = (
                (1 - u_t) * (1 - v_t) * verts_list[int(core_grid[0, 0])]
                + (1 - u_t) * v_t * verts_list[int(core_grid[0, W])]
                + u_t * (1 - v_t) * verts_list[int(core_grid[H, 0])]
                + u_t * v_t * verts_list[int(core_grid[H, W])]
            )
            core_grid[r_i, c_i] = new_vert(p)

    for r_i in range(H):
        for c_i in range(W):
            add_q(
                [
                    int(core_grid[r_i, c_i]),
                    int(core_grid[r_i, c_i + 1]),
                    int(core_grid[r_i + 1, c_i + 1]),
                    int(core_grid[r_i + 1, c_i]),
                ],
                2,
            )

    verts_arr = np.asarray(verts_list, dtype=float)
    locked = set(int(x) for x in grid_id[0, :]) | set(int(x) for x in grid_id[5, :])
    verts_arr, _ = surface.nearest(verts_arr)
    verts_arr = tangential_relax(surface, verts_arr, quads, locked_verts=locked, iterations=20, weight=0.45)

    if mirror_x:
        vr = verts_arr.copy()
        vr[:, 0] *= -1.0
        vr, _ = surface.nearest(vr)
        off = len(verts_arr)
        fr = [[idx + off for idx in reversed(q)] for q in quads]
        verts_arr = np.vstack([verts_arr, vr])
        quads = quads + fr
        roles = roles + roles

    info: dict[str, Any] = {
        "operator": "hinge_cd_loop",
        "n_circ": n_circ,
        "c_insets": c_insets,
        "collapse_flexor": collapse_flexor,
        "mirror_x": mirror_x,
    }
    return verts_arr, quads, roles, info


def build_orifice_concentric(
    surface: MeshSurface,
    ring_pts: np.ndarray,
    n_rings: int = 3,
    step_h: float = 0.014,
    fill_cap: bool = True,
    open_hole: bool = False,
    mirror_x: bool = False,
) -> tuple[np.ndarray, list[list[int]], list[int], dict[str, Any]]:
    """Expand a closed surface ring outward by `n_rings` pure concentric quad rings.

    Set `open_hole=True` (or `fill_cap=False`) to leave the innermost `ring_pts` open
    for 3D mouth/socket rims; `fill_cap=True` fills the core with an all-quad grid.
    """
    pts0 = np.asarray(ring_pts, dtype=float).reshape(-1, 3)
    m = len(pts0)
    if m < 8 or m % 2 != 0:
        raise ValueError(f"ring_pts must have even count >= 8, got {m}")
    do_cap = bool(fill_cap and not open_hole)
    if do_cap and m % 4 != 0:
        raise ValueError(f"fill_cap requires M divisible by 4, got {m}")

    pts0, n0 = surface.nearest(pts0)
    avg_n = _unit(n0.mean(axis=0))
    c0 = pts0.mean(axis=0)
    area_vec = np.cross(pts0 - c0, np.roll(pts0, -1, axis=0) - c0).sum(axis=0)
    if float(np.dot(area_vec, avg_n)) < 0:
        pts0 = pts0[::-1].copy()
        n0 = n0[::-1].copy()

    rings: list[np.ndarray] = [pts0]
    curr_pts, curr_norms = pts0, n0
    for _ in range(n_rings):
        tang = _unit(np.roll(curr_pts, -1, axis=0) - np.roll(curr_pts, 1, axis=0))
        out_dir = _unit(np.cross(tang, curr_norms))
        cand = curr_pts + out_dir * step_h
        cand_sm = 0.72 * cand + 0.14 * np.roll(cand, 1, axis=0) + 0.14 * np.roll(cand, -1, axis=0)
        nxt_pts, nxt_norms = surface.nearest(cand_sm)
        rings.append(nxt_pts)
        curr_pts, curr_norms = nxt_pts, nxt_norms

    verts_list: list[np.ndarray] = []
    ring_ids: list[list[int]] = []
    for r_pts in rings:
        ids = []
        for p in r_pts:
            verts_list.append(p.copy())
            ids.append(len(verts_list) - 1)
        ring_ids.append(ids)

    quads: list[list[int]] = []
    roles: list[int] = []
    for r in range(n_rings):
        inner = ring_ids[r]
        outer = ring_ids[r + 1]
        for j in range(m):
            jn = (j + 1) % m
            quads.append([inner[j], outer[j], outer[jn], inner[jn]])
            roles.append(3)

    if do_cap:
        k = m // 4
        _fill_grid_cap(verts_list, ring_ids[0], k, k, 2, quads, roles)

    verts_arr = np.asarray(verts_list, dtype=float)
    locked = set(ring_ids[-1])
    if open_hole:
        locked |= set(ring_ids[0])
    verts_arr, _ = surface.nearest(verts_arr)
    verts_arr = tangential_relax(surface, verts_arr, quads, locked_verts=locked, iterations=18, weight=0.42)

    if mirror_x:
        vr = verts_arr.copy()
        vr[:, 0] *= -1.0
        vr, _ = surface.nearest(vr)
        off = len(verts_arr)
        fr = [[idx + off for idx in reversed(q)] for q in quads]
        verts_arr = np.vstack([verts_arr, vr])
        quads = quads + fr
        roles = roles + roles

    return (
        verts_arr,
        quads,
        roles,
        {"operator": "orifice_concentric", "M": m, "n_rings": n_rings, "fill_cap": do_cap, "open_hole": open_hole},
    )


def build_density_step(
    surface: MeshSurface,
    ring_high_pts: np.ndarray,
    ring_low_pts: np.ndarray,
    avoid_dir: Sequence[float] = (0.0, -1.0, 0.0),
) -> tuple[np.ndarray, list[list[int]], list[int], dict[str, Any]]:
    """Connect two open rings (`M_hi > M_lo`, even delta) hiding 3->1 diamonds away from `avoid_dir`."""
    hi_pts = np.asarray(ring_high_pts, dtype=float).reshape(-1, 3)
    lo_pts = np.asarray(ring_low_pts, dtype=float).reshape(-1, 3)
    m_hi, m_lo = len(hi_pts), len(lo_pts)
    if (m_hi - m_lo) % 2 != 0 or m_hi <= m_lo:
        raise ValueError(f"Need M_hi > M_lo with even difference, got {m_hi} vs {m_lo}")
    k_blocks = (m_hi - m_lo) // 2
    if k_blocks > m_lo:
        raise ValueError(f"Single-step reduction requires (M_hi - M_lo)/2 <= M_lo ({m_hi} vs {m_lo})")

    c_hi, c_lo = hi_pts.mean(axis=0), lo_pts.mean(axis=0)
    axis = _unit(c_lo - c_hi)

    def ring_winding(pts: np.ndarray) -> float:
        c = pts.mean(axis=0)
        return float(np.cross(pts - c, np.roll(pts, -1, axis=0) - c).sum(axis=0) @ axis)

    if ring_winding(hi_pts) < 0:
        hi_pts = hi_pts[::-1].copy()
    if ring_winding(lo_pts) < 0:
        lo_pts = lo_pts[::-1].copy()

    best_shift = 0
    best_cost = math.inf
    for sh in range(m_lo):
        cand = np.roll(lo_pts, -sh, axis=0)
        idx_h = [int(round(i * m_hi / m_lo)) % m_hi for i in range(m_lo)]
        cost = float(np.linalg.norm(hi_pts[idx_h] - cand, axis=1).sum())
        if cost < best_cost:
            best_cost = cost
            best_shift = sh
    lo_pts = np.roll(lo_pts, -best_shift, axis=0)

    hi_pts, _ = surface.nearest(hi_pts)
    lo_pts, _ = surface.nearest(lo_pts)

    av = _unit(np.asarray(avoid_dir, dtype=float))
    slot_mids = 0.5 * (lo_pts + np.roll(lo_pts, -1, axis=0)) - c_lo
    slot_dots = _unit(slot_mids) @ av
    ranked = np.argsort(slot_dots).tolist()
    reduce_slots: set[int] = set()
    for s in ranked:
        if ((s - 1) % m_lo) not in reduce_slots and ((s + 1) % m_lo) not in reduce_slots:
            reduce_slots.add(s)
            if len(reduce_slots) == k_blocks:
                break
    for s in ranked:
        if len(reduce_slots) == k_blocks:
            break
        reduce_slots.add(s)

    step_dir = _unit(c_lo - c_hi)
    avg_len = float(np.linalg.norm(np.roll(lo_pts, -1, axis=0) - lo_pts, axis=1).mean())
    hi_up, _ = surface.nearest(hi_pts - step_dir * avg_len * 0.85)
    lo_dn, _ = surface.nearest(lo_pts + step_dir * avg_len * 0.85)

    verts_list: list[np.ndarray] = list(hi_up) + list(hi_pts) + list(lo_pts) + list(lo_dn)
    off_hi = m_hi
    off_lo = 2 * m_hi
    off_lo_dn = 2 * m_hi + m_lo

    quads: list[list[int]] = []
    roles: list[int] = []

    for i in range(m_hi):
        inext = (i + 1) % m_hi
        quads.append([i, inext, off_hi + inext, off_hi + i])
        roles.append(1)

    for i in range(m_lo):
        inext = (i + 1) % m_lo
        quads.append([off_lo + i, off_lo + inext, off_lo_dn + inext, off_lo_dn + i])
        roles.append(1)

    hi_cursor = 0
    for s in range(m_lo):
        b0 = off_lo + s
        b3 = off_lo + (s + 1) % m_lo
        if s in reduce_slots:
            t0 = off_hi + (hi_cursor % m_hi)
            t1 = off_hi + ((hi_cursor + 1) % m_hi)
            t2 = off_hi + ((hi_cursor + 2) % m_hi)
            t3 = off_hi + ((hi_cursor + 3) % m_hi)
            hi_cursor += 3
            p1 = 0.55 * verts_list[t1] + 0.45 * (0.67 * verts_list[b0] + 0.33 * verts_list[b3])
            p2 = 0.55 * verts_list[t2] + 0.45 * (0.33 * verts_list[b0] + 0.67 * verts_list[b3])
            ip1 = len(verts_list)
            verts_list.append(p1)
            ip2 = len(verts_list)
            verts_list.append(p2)
            quads.append([t0, t1, ip1, b0])
            quads.append([t1, t2, ip2, ip1])
            quads.append([t2, t3, b3, ip2])
            quads.append([b0, ip1, ip2, b3])
            roles.extend([4, 4, 4, 4])
        else:
            t0 = off_hi + (hi_cursor % m_hi)
            t1 = off_hi + ((hi_cursor + 1) % m_hi)
            hi_cursor += 1
            quads.append([t0, t1, b3, b0])
            roles.append(1)

    assert hi_cursor == m_hi, f"Cursor mismatch: {hi_cursor} != {m_hi}"
    verts_arr = np.asarray(verts_list, dtype=float)
    locked = set(range(0, m_hi)) | set(range(off_lo_dn, off_lo_dn + m_lo))
    verts_arr, _ = surface.nearest(verts_arr)
    verts_arr = tangential_relax(surface, verts_arr, quads, locked_verts=locked, iterations=14, weight=0.40)

    return verts_arr, quads, roles, {
        "operator": "density_step",
        "m_hi": m_hi,
        "m_lo": m_lo,
        "diamonds": k_blocks,
        "avoid_dir": list(avoid_dir),
    }


def build_socket_port(
    surface: MeshSurface,
    ring_pts: np.ndarray,
    n_rings: int = 2,
    step_h: float = 0.015,
    inward_axis: Sequence[float] = (0.0, 0.0, 1.0),
) -> tuple[np.ndarray, list[list[int]], list[int], dict[str, Any]]:
    """Keep `ring_pts` (`N` fixed socket verts) exact and grow `n_rings` parallel buffer rings."""
    pts0 = np.asarray(ring_pts, dtype=float).reshape(-1, 3)
    n = len(pts0)
    ax = _unit(np.asarray(inward_axis, dtype=float))
    c0 = pts0.mean(axis=0)
    if float(np.cross(pts0 - c0, np.roll(pts0, -1, axis=0) - c0).sum(axis=0) @ ax) < 0:
        pts0 = pts0[::-1].copy()

    rings = [pts0]
    curr = pts0
    for _ in range(n_rings):
        cand = curr + ax * step_h
        cand_sm = 0.75 * cand + 0.125 * np.roll(cand, 1, axis=0) + 0.125 * np.roll(cand, -1, axis=0)
        nxt, _ = surface.nearest(cand_sm)
        rings.append(nxt)
        curr = nxt

    verts_arr = np.vstack(rings)
    quads: list[list[int]] = []
    roles: list[int] = []
    for r in range(n_rings):
        o0 = r * n
        o1 = (r + 1) * n
        for j in range(n):
            jn = (j + 1) % n
            # pts0 runs CCW around +ax; r increases along +ax -> (+t) x (+ax) points outward
            quads.append([o0 + j, o0 + jn, o1 + jn, o1 + j])
            roles.append(1)
    return verts_arr, quads, roles, {"operator": "socket_port", "N": n, "n_rings": n_rings}


def build_muzzle_tube(
    surface: MeshSurface,
    skull_base: Sequence[float],
    mid_muzzle: Sequence[float],
    snout_tip: Sequence[float],
    up_hint: Sequence[float] = (0.0, 0.0, 1.0),
    n_circ: int = 20,
    n_rings: int = 5,
    cap_tip: bool = True,
    jaw_hinge: bool = False,
    tip_stop_s: float = 0.88,
) -> tuple[np.ndarray, list[list[int]], list[int], dict[str, Any]]:
    """Build a tapered parallel-transport quad tube along a protruding animal/furry snout.

    Uses cross-section refinement (`local_ring_slice`) + outward raycast from `skull_base`
    (`r=0`) toward `snout_tip` (`r=n_rings-1`). When `cap_tip=True`, seals the tip onto
    `snout_tip` with a 4-corner quad grid (`0` high-valence poles). When `jaw_hinge=True`
    (requires `n_rings >= 6` and `n_circ >= 12`), adds lateral `3->1` D-hinge collapse
    diamonds along the underside jaw hinge (`theta=pi`) so the chin bends cleanly without crease bloat.
    """
    if n_circ % 2 != 0 or n_circ < 8:
        raise ValueError(f"n_circ must be even >= 8, got {n_circ}")
    if n_rings < 3:
        raise ValueError(f"n_rings must be >= 3, got {n_rings}")
    if jaw_hinge and (n_rings < 6 or n_circ < 12):
        raise ValueError("jaw_hinge requires n_rings >= 6 and n_circ >= 12")

    p0 = np.asarray(skull_base, dtype=float)
    p1 = np.asarray(mid_muzzle, dtype=float)
    p2 = np.asarray(snout_tip, dtype=float)

    c_pts, t_arr, u_arr, v_arr = _parallel_transport_frame(p0, p1, p2, np.asarray(up_hint, dtype=float), n_samples=33)
    diag = float(np.linalg.norm(surface.mesh.bounds[1] - surface.mesh.bounds[0]))
    refined = []
    for s in (0.0, 0.25, 0.50, 0.72, 0.88):
        idx = min(len(c_pts) - 1, max(0, int(round(s * (len(c_pts) - 1)))))
        try:
            _, _, real_c = surface.local_ring_slice(c_pts[idx], t_arr[idx], u_arr[idx], max(1e-4, diag * 0.002))
            refined.append(real_c)
        except RuntimeError:
            refined.append(c_pts[idx])
    c_refined = resample_polyline(catmull_rom(np.asarray(refined), closed=False, per_seg=8), 32)
    s_grid = np.linspace(0.0, 0.88, len(c_refined))

    def cast_at(theta: float, s: float) -> np.ndarray:
        sc = float(np.clip(s, 0.0, 0.88))
        sc_u = float(np.clip(s, 0.0, 1.0))
        c = np.array([np.interp(sc, s_grid, c_refined[:, k]) for k in range(3)])
        u_grid = np.linspace(0.0, 1.0, len(u_arr))
        u = _unit(np.array([np.interp(sc_u, u_grid, u_arr[:, k]) for k in range(3)]))
        v = _unit(np.array([np.interp(sc_u, u_grid, v_arr[:, k]) for k in range(3)]))
        rdir = math.cos(theta) * u + math.sin(theta) * v
        hits, _ = surface.ray_cast(c[None], rdir[None])
        if not np.isnan(hits[0, 0]):
            return hits[0]
        fb, _ = surface.nearest(c + rdir * (diag * 0.04))
        return fb[0]

    s_vals = np.linspace(0.0, float(np.clip(tip_stop_s, 0.55, 0.94)), n_rings)
    thetas = np.linspace(0.0, 2.0 * math.pi, n_circ, endpoint=False)

    verts_list: list[np.ndarray] = []
    grid_id = np.full((n_rings, n_circ), -1, dtype=np.int64)
    for r in range(n_rings):
        for j in range(n_circ):
            verts_list.append(cast_at(float(thetas[j]), float(s_vals[r])))
            grid_id[r, j] = len(verts_list) - 1

    quads: list[list[int]] = []
    roles: list[int] = []

    if not jaw_hinge:
        for r in range(n_rings - 1):
            for j in range(n_circ):
                jn = (j + 1) % n_circ
                quads.append([int(grid_id[r, j]), int(grid_id[r, jn]), int(grid_id[r + 1, jn]), int(grid_id[r + 1, j])])
                roles.append(1)
    else:
        # Collapse 3 middle rows (r=1..4) along underside jaw hinge (theta=pi -> j_mid)
        r_d0, r_d3 = 1, 4
        for r in range(n_rings - 1):
            if r_d0 <= r < r_d3:
                continue
            for j in range(n_circ):
                jn = (j + 1) % n_circ
                quads.append([int(grid_id[r, j]), int(grid_id[r, jn]), int(grid_id[r + 1, jn]), int(grid_id[r + 1, j])])
                roles.append(1)

        j_mid = n_circ // 2
        half_flex = max(1, min(2, n_circ // 8))
        j_L = (j_mid - half_flex - 1) % n_circ
        j_R = (j_mid + half_flex) % n_circ
        flex_inner = {(j_mid - half_flex + k) % n_circ for k in range(2 * half_flex)}
        for j in range(n_circ):
            jn = (j + 1) % n_circ
            if j in flex_inner:
                quads.append([int(grid_id[r_d0, j]), int(grid_id[r_d0, jn]), int(grid_id[r_d3, jn]), int(grid_id[r_d3, j])])
                roles.append(4)
            elif j == j_L:
                L = [int(grid_id[rr, j_L]) for rr in range(r_d0, r_d3 + 1)]
                R1, R4 = int(grid_id[r_d0, jn]), int(grid_id[r_d3, jn])
                p2 = 0.45 * verts_list[L[1]] + 0.35 * verts_list[R1] + 0.20 * verts_list[R4]
                p3 = 0.45 * verts_list[L[2]] + 0.35 * verts_list[R4] + 0.20 * verts_list[R1]
                ip2 = len(verts_list); verts_list.append(p2)
                ip3 = len(verts_list); verts_list.append(p3)
                quads.extend([[L[0], R1, ip2, L[1]], [L[1], ip2, ip3, L[2]], [L[2], ip3, R4, L[3]], [ip2, R1, R4, ip3]])
                roles.extend([4, 4, 4, 4])
            elif j == j_R:
                A1, A4 = int(grid_id[r_d0, j_R]), int(grid_id[r_d3, j_R])
                B = [int(grid_id[rr, jn]) for rr in range(r_d0, r_d3 + 1)]
                p2 = 0.45 * verts_list[B[1]] + 0.35 * verts_list[A1] + 0.20 * verts_list[A4]
                p3 = 0.45 * verts_list[B[2]] + 0.35 * verts_list[A4] + 0.20 * verts_list[A1]
                ip2 = len(verts_list); verts_list.append(p2)
                ip3 = len(verts_list); verts_list.append(p3)
                quads.extend([[A1, B[0], B[1], ip2], [ip2, B[1], B[2], ip3], [ip3, B[2], B[3], A4], [A1, ip2, ip3, A4]])
                roles.extend([4, 4, 4, 4])
            else:
                for rr in range(r_d0, r_d3):
                    quads.append([int(grid_id[rr, j]), int(grid_id[rr, jn]), int(grid_id[rr + 1, jn]), int(grid_id[rr + 1, j])])
                    roles.append(1)

    locked = set(int(x) for x in grid_id[0, :])
    if cap_tip:
        half_p = n_circ // 2
        w_cols = (half_p + 1) // 2
        h_rows = half_p - w_cols
        # Shift starting index by w_cols//2 so corners sit nicely at upper-left/right and lower-left/right
        shift = w_cols // 2
        tip_ring = [int(grid_id[-1, (j + shift) % n_circ]) for j in range(n_circ)]
        before_cap = len(verts_list)
        _fill_grid_cap(verts_list, tip_ring, w_cols, h_rows, 2, quads, roles)
        # Forward-bias interior snout cap vertices toward snout_tip before snapping onto surface
        tip_surf, _ = surface.nearest(p2[None])
        for vi in range(before_cap, len(verts_list)):
            verts_list[vi] = 0.45 * verts_list[vi] + 0.55 * tip_surf[0]
    else:
        locked |= set(int(x) for x in grid_id[-1, :])

    verts_arr = np.asarray(verts_list, dtype=float)
    verts_arr, _ = surface.nearest(verts_arr)
    verts_arr = tangential_relax(surface, verts_arr, quads, locked_verts=locked, iterations=20, weight=0.45)

    return (
        verts_arr,
        quads,
        roles,
        {"operator": "muzzle_tube", "n_circ": n_circ, "n_rings": n_rings, "cap_tip": cap_tip, "jaw_hinge": jaw_hinge},
    )
