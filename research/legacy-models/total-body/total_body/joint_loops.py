"""Isolated limb cross-section extraction, joint gusset quad bands, and port-matched limb shaft lofts."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.spatial import cKDTree

from total_core.geometry import (
    HighPolySurface,
    build_joint_gusset_quad_band,
    compact_largest_component,
    orient_ccw_in_frame,
    resample_curve,
    unit_vectors,
)


def keep_only_target_boundary_loops(
    v_tri: np.ndarray,
    f_tri: np.ndarray,
    target_loops: list[np.ndarray],
    surf: HighPolySurface | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Caps any accidental extra open holes in a clipped triangle mesh so only the `len(target_loops)` target borders remain."""
    v = np.asarray(v_tri, dtype=np.float64).copy()
    f = np.asarray(f_tri, dtype=np.int32).copy()

    edge_count: dict[tuple[int, int], int] = {}
    dir_edges: dict[tuple[int, int], tuple[int, int]] = {}
    for a, b, c in f.tolist():
        for u, w in ((a, b), (b, c), (c, a)):
            key = (u, w) if u < w else (w, u)
            edge_count[key] = edge_count.get(key, 0) + 1
            dir_edges[key] = (u, w)

    # Directed open boundary edges: if triangle traverses u -> w, boundary fill triangle must traverse w -> u -> c_id.
    next_map: dict[int, list[int]] = {}
    for key, cnt in edge_count.items():
        if cnt == 1:
            u, w = dir_edges[key]
            next_map.setdefault(w, []).append(u)

    visited_edges: set[tuple[int, int]] = set()
    loops: list[list[tuple[int, int]]] = []
    for start_v, nbrs in next_map.items():
        for nxt_v in nbrs:
            if (start_v, nxt_v) in visited_edges:
                continue
            chain: list[tuple[int, int]] = []
            cur_u, cur_w = start_v, nxt_v
            while (cur_u, cur_w) not in visited_edges:
                visited_edges.add((cur_u, cur_w))
                chain.append((cur_u, cur_w))
                cands = [x for x in next_map.get(cur_w, []) if (cur_w, x) not in visited_edges]
                if not cands:
                    break
                cur_u, cur_w = cur_w, cands[0]
            if chain:
                loops.append(chain)

    if len(loops) <= len(target_loops):
        return v, f

    # Greedily match each target_loop to its closest unique boundary chain by centroid + chamfer distance.
    loop_pts = [v[np.asarray([e[0] for e in ch], dtype=np.int32)] for ch in loops]
    matched_indices: set[int] = set()
    for tlp in target_loops:
        t_arr = np.asarray(tlp, dtype=np.float64)
        tc = t_arr.mean(axis=0)
        best_i = -1
        best_score = 1.0e18
        for li, lpts in enumerate(loop_pts):
            if li in matched_indices:
                continue
            tree = cKDTree(lpts)
            d_t, _ = tree.query(t_arr)
            score = float(d_t.mean()) + 0.5 * float(np.linalg.norm(lpts.mean(axis=0) - tc))
            if score < best_score:
                best_score = score
                best_i = li
        if best_i >= 0:
            matched_indices.add(best_i)

    extra_verts: list[np.ndarray] = []
    extra_tris: list[list[int]] = []
    cursor = len(v)
    for li, ch in enumerate(loops):
        if li in matched_indices:
            continue
        c_pos = loop_pts[li].mean(axis=0)
        if surf is not None:
            c_pos = surf.project(c_pos[None, :])[0][0]
        c_id = cursor
        cursor += 1
        extra_verts.append(c_pos)
        for u, w in ch:
            extra_tris.append([u, w, c_id])

    if extra_verts:
        v = np.vstack([v, np.asarray(extra_verts, dtype=np.float64)])
        f = np.vstack([f, np.asarray(extra_tris, dtype=np.int32)])
        v, f = compact_largest_component(v, f)
    return v, f


def extract_submesh_surface(
    hp_v: np.ndarray,
    hp_tri: np.ndarray,
    hp_n: np.ndarray,
    tri_mask: np.ndarray,
) -> tuple[HighPolySurface, np.ndarray, np.ndarray, np.ndarray]:
    sub_t = np.asarray(hp_tri, dtype=np.int32)[tri_mask]
    uniq, inv = np.unique(sub_t.ravel(), return_inverse=True)
    v_sub = np.asarray(hp_v, dtype=np.float64)[uniq]
    t_sub = inv.reshape(-1, 3).astype(np.int32)
    n_sub = np.asarray(hp_n, dtype=np.float64)[uniq]
    return HighPolySurface(v_sub, t_sub, n_sub), v_sub, t_sub, n_sub


def _slice_closed_polyline_on_mesh(
    v: np.ndarray,
    tri: np.ndarray,
    origin: np.ndarray,
    axis: np.ndarray,
) -> np.ndarray:
    """Computes the exact plane-mesh intersection closed loop closest to `origin`."""
    axis_u = unit_vectors(np.asarray(axis, dtype=np.float64).reshape(3))
    orig = np.asarray(origin, dtype=np.float64).reshape(3)
    d = (v - orig[None, :]) @ axis_u
    d = np.where(np.abs(d) < 1.0e-11, 1.0e-11, d)

    segs: list[tuple[np.ndarray, np.ndarray]] = []
    for a, b, c in tri.tolist():
        ids = (a, b, c)
        ds = (d[a], d[b], d[c])
        if (ds[0] > 0 and ds[1] > 0 and ds[2] > 0) or (ds[0] < 0 and ds[1] < 0 and ds[2] < 0):
            continue
        pts = []
        for i in range(3):
            u, w = ids[i], ids[(i + 1) % 3]
            du, dw = ds[i], ds[(i + 1) % 3]
            if (du > 0.0) != (dw > 0.0):
                t = du / (du - dw)
                pts.append((1.0 - t) * v[u] + t * v[w])
        if len(pts) == 2:
            segs.append((pts[0], pts[1]))

    if len(segs) < 3:
        raise ValueError(f"Plane slice produced too few segments ({len(segs)}) near {orig.tolist()}")

    # Quantize endpoints to chain segments into closed loops cleanly.
    raw_pts = np.asarray([p for s in segs for p in s], dtype=np.float64)
    scale_q = 1.0e5
    keys = np.rint(raw_pts * scale_q).astype(np.int64)
    key_to_id: dict[tuple[int, int, int], int] = {}
    uniq_pts: list[np.ndarray] = []
    adj: dict[int, list[int]] = {}

    def _get_id(idx: int) -> int:
        k = (int(keys[idx, 0]), int(keys[idx, 1]), int(keys[idx, 2]))
        if k not in key_to_id:
            key_to_id[k] = len(uniq_pts)
            uniq_pts.append(raw_pts[idx])
        return key_to_id[k]

    for si in range(len(segs)):
        u = _get_id(2 * si)
        w = _get_id(2 * si + 1)
        if u != w:
            adj.setdefault(u, []).append(w)
            adj.setdefault(w, []).append(u)

    visited: set[int] = set()
    loops: list[np.ndarray] = []
    for start in adj:
        if start in visited:
            continue
        cur = start
        prev = -1
        chain = [cur]
        visited.add(cur)
        while True:
            nbrs = [n for n in adj[cur] if n != prev]
            if not nbrs:
                break
            nxt = nbrs[0]
            if nxt == start:
                break
            if nxt in visited:
                break
            chain.append(nxt)
            visited.add(nxt)
            prev, cur = cur, nxt
        if len(chain) >= 4:
            loops.append(np.asarray([uniq_pts[i] for i in chain], dtype=np.float64))

    if not loops:
        raise ValueError("Failed to chain closed cross-section loop from plane slice")

    return min(loops, key=lambda lp: float(np.linalg.norm(lp.mean(axis=0) - orig)))


def extract_oriented_cross_section_ring(
    v: np.ndarray,
    tri: np.ndarray,
    surf: HighPolySurface,
    origin: np.ndarray,
    axis_prox_to_dist: np.ndarray,
    ref_dir: np.ndarray,
    n_verts: int,
) -> np.ndarray:
    """Extracts an N-vertex closed cross-section ring ordered CCW around `axis_prox_to_dist` starting along `ref_dir`."""
    axis = unit_vectors(np.asarray(axis_prox_to_dist, dtype=np.float64).reshape(3))
    rdir = np.asarray(ref_dir, dtype=np.float64).reshape(3)
    rdir = rdir - float(np.dot(rdir, axis)) * axis
    if float(np.linalg.norm(rdir)) < 1.0e-8:
        rdir = np.array([0.0, -1.0, 0.0], dtype=np.float64)
        if abs(float(np.dot(rdir, axis))) > 0.9:
            rdir = np.array([1.0, 0.0, 0.0], dtype=np.float64)
        rdir = rdir - float(np.dot(rdir, axis)) * axis
    e_u = unit_vectors(rdir)
    e_v = unit_vectors(np.cross(axis, e_u))

    poly = _slice_closed_polyline_on_mesh(v, tri, origin, axis)
    center = poly.mean(axis=0)
    if not orient_ccw_in_frame(poly, center, e_u, e_v):
        poly = poly[::-1].copy()

    # Rotate so index 0 aligns with +e_u (minimal angular phase error).
    rel = poly - center[None, :]
    ang = np.arctan2(rel @ e_v, rel @ e_u)
    start = int(np.argmin(np.abs(ang)))
    poly = np.roll(poly, -start, axis=0)

    ring = resample_curve(poly, int(n_verts), closed=True)
    rad = ring - ring.mean(axis=0)[None, :]
    rad = rad - (rad @ axis)[:, None] * axis[None, :]
    ring, _ = surf.project(ring, hint_normals=unit_vectors(rad))
    return ring


def _align_ring_phase(ring_a: np.ndarray, ring_b: np.ndarray) -> np.ndarray:
    """Cyclically shifts `ring_b` (same length as `ring_a`) to minimize twist."""
    n = len(ring_a)
    if len(ring_b) != n:
        return ring_b
    best_shift = 0
    best_cost = 1.0e18
    for s in range(n):
        cand = np.roll(ring_b, -s, axis=0)
        cost = float(np.sum(np.linalg.norm(cand - ring_a, axis=1) ** 2))
        if cost < best_cost:
            best_cost = cost
            best_shift = s
    return np.roll(ring_b, -best_shift, axis=0)


def _step_down_ring_band(
    ring_hi: np.ndarray,
    ring_lo: np.ndarray,
    surf: HighPolySurface,
    axis: np.ndarray,
) -> dict[str, Any]:
    """Connects an even `N_hi` ring to an even `N_lo` ring (`N_hi > N_lo`) using 100% quads (3->1 reduction units)."""
    n_hi = len(ring_hi)
    n_lo = len(ring_lo)
    assert n_hi > n_lo and (n_hi - n_lo) % 2 == 0 and n_lo >= 8
    k_red = (n_hi - n_lo) // 2
    if k_red > n_lo:
        # Step down in two stages if reducing by more than 2x.
        mid_n = n_hi - 2 * (n_lo // 2)
        mid_ring = resample_curve(0.5 * (ring_hi + resample_curve(ring_lo, n_hi, closed=True)), mid_n, closed=True)
        rad = mid_ring - mid_ring.mean(0)[None, :]
        rad = rad - (rad @ axis)[:, None] * axis[None, :]
        mid_ring, _ = surf.project(mid_ring, hint_normals=unit_vectors(rad))
        b1 = _step_down_ring_band(ring_hi, mid_ring, surf, axis)
        b2 = _step_down_ring_band(mid_ring, ring_lo, surf, axis)
        return _concat_port_bands(b1, b2)

    # Choose `k_red` evenly spaced columns on `ring_lo` to host each 3->1 reduction unit.
    red_lo_cols = set(int(round(i * n_lo / k_red)) % n_lo for i in range(k_red))
    while len(red_lo_cols) < k_red:
        for c in range(n_lo):
            if c not in red_lo_cols:
                red_lo_cols.add(c)
                if len(red_lo_cols) == k_red:
                    break

    verts: list[np.ndarray] = [ring_hi.copy(), ring_lo.copy()]
    mid_pts: list[np.ndarray] = []
    quads: list[list[int]] = []

    i_hi = 0
    for j_lo in range(n_lo):
        b0 = n_hi + j_lo
        b1 = n_hi + ((j_lo + 1) % n_lo)
        if j_lo in red_lo_cols:
            a0 = i_hi % n_hi
            a1 = (i_hi + 1) % n_hi
            a2 = (i_hi + 2) % n_hi
            a3 = (i_hi + 3) % n_hi
            m_pos = 0.25 * (ring_hi[a1] + ring_hi[a2] + ring_lo[j_lo] + ring_lo[(j_lo + 1) % n_lo])
            m_rad = m_pos - 0.5 * (ring_hi.mean(0) + ring_lo.mean(0))
            m_rad = m_rad - float(np.dot(m_rad, axis)) * axis
            m_proj, _ = surf.project(m_pos[None, :], hint_normals=unit_vectors(m_rad)[None, :])
            m_id = n_hi + n_lo + len(mid_pts)
            mid_pts.append(m_proj[0])
            quads.append([a0, a1, m_id, b0])
            quads.append([a1, a2, a3, m_id])
            quads.append([m_id, a3, b1, b0])
            i_hi += 3
        else:
            a0 = i_hi % n_hi
            a1 = (i_hi + 1) % n_hi
            quads.append([a0, a1, b1, b0])
            i_hi += 1

    assert i_hi == n_hi
    if mid_pts:
        verts.append(np.asarray(mid_pts, dtype=np.float64))
    return {
        "v": np.vstack(verts),
        "f": np.asarray(quads, dtype=np.int32),
        "prox_port_ids": np.arange(0, n_hi, dtype=np.int32),
        "dist_port_ids": np.arange(n_hi, n_hi + n_lo, dtype=np.int32),
        "prox_ports_3d": ring_hi.copy(),
        "dist_ports_3d": ring_lo.copy(),
    }


def _concat_port_bands(b1: dict[str, Any], b2: dict[str, Any]) -> dict[str, Any]:
    """Welds `b1['dist_port_ids']` 1:1 onto `b2['prox_port_ids']`."""
    v1, f1 = b1["v"], b1["f"]
    v2, f2 = b2["v"], b2["f"]
    d1 = b1["dist_port_ids"]
    p2 = b2["prox_port_ids"]
    assert len(d1) == len(p2)
    remap = np.full(len(v2), -1, dtype=np.int32)
    # Match by nearest coordinate so port order differences never create twisted quads.
    tree = cKDTree(v1[d1])
    _, idx = tree.query(v2[p2])
    remap[p2] = d1[idx]
    cursor = len(v1)
    extra_v = []
    for i in range(len(v2)):
        if remap[i] < 0:
            remap[i] = cursor
            extra_v.append(v2[i])
            cursor += 1
    v_out = np.vstack([v1, np.asarray(extra_v, dtype=np.float64)]) if extra_v else v1.copy()
    f_out = np.vstack([f1, remap[f2]])
    return {
        "v": v_out,
        "f": f_out,
        "prox_port_ids": b1["prox_port_ids"].copy(),
        "dist_port_ids": remap[b2["dist_port_ids"]].astype(np.int32),
        "prox_ports_3d": v_out[b1["prox_port_ids"]].copy(),
        "dist_ports_3d": v_out[remap[b2["dist_port_ids"]]].copy(),
    }


def build_limb_shaft_quads(
    v_sub: np.ndarray,
    tri_sub: np.ndarray,
    surf: HighPolySurface,
    prox_ring_3d: np.ndarray,
    dist_ring_3d: np.ndarray,
    *,
    n_segments: int = 7,
) -> dict[str, Any]:
    """Builds a 100% all-quad surface-projected limb shaft welding `prox_ring_3d` to `dist_ring_3d`."""
    p_ring = np.asarray(prox_ring_3d, dtype=np.float64)
    d_ring = np.asarray(dist_ring_3d, dtype=np.float64)
    n_p, n_d = len(p_ring), len(d_ring)
    c_p, c_d = p_ring.mean(axis=0), d_ring.mean(axis=0)
    axis = unit_vectors(c_d - c_p)

    # Ensure both rings have consistent CCW winding around `axis` and aligned phase.
    ref = p_ring[0] - c_p
    ref = ref - float(np.dot(ref, axis)) * axis
    e_u = unit_vectors(ref)
    e_v = unit_vectors(np.cross(axis, e_u))
    flip_prox = not orient_ccw_in_frame(p_ring, c_p, e_u, e_v)
    if flip_prox:
        p_ring = p_ring[::-1].copy()
    if not orient_ccw_in_frame(d_ring, c_d, e_u, e_v):
        d_ring = d_ring[::-1].copy()

    # Align d_ring start to e_u so it matches p_ring[0].
    rel_d = d_ring - c_d[None, :]
    ang_d = np.arctan2(rel_d @ e_v, rel_d @ e_u)
    d_ring = np.roll(d_ring, -int(np.argmin(np.abs(ang_d))), axis=0)
    if n_p == n_d:
        d_ring = _align_ring_phase(p_ring, d_ring)

    # Sample intermediate cross-section rings along the isolated limb submesh.
    n_mid = max(2, int(n_segments) - 1)
    n_step = max(n_p, n_d)
    p_ref = p_ring if n_p == n_step else resample_curve(p_ring, n_step, closed=True)
    d_ref = d_ring if n_d == n_step else resample_curve(d_ring, n_step, closed=True)
    d_ref = _align_ring_phase(p_ref, d_ref)

    rings: list[np.ndarray] = []
    for s_idx in range(1, n_mid + 1):
        t = s_idx / float(n_mid + 1)
        orig = (1.0 - t) * c_p + t * c_d
        try:
            r_k = extract_oriented_cross_section_ring(v_sub, tri_sub, surf, orig, axis, e_u, n_step)
            r_k = _align_ring_phase(rings[-1] if rings else p_ref, r_k)
        except ValueError:
            guess = (1.0 - t) * p_ref + t * d_ref
            rad = guess - orig[None, :]
            rad = rad - (rad @ axis)[:, None] * axis[None, :]
            r_k, _ = surf.project(guess, hint_normals=unit_vectors(rad))
        rings.append(r_k)

    # Build bands connecting p_ring -> rings[0] -> ... -> rings[-1] -> d_ring.
    if n_p == n_d:
        all_rings = [p_ring, *rings, d_ring]
        verts = np.vstack(all_rings)
        quads = []
        for r_i in range(len(all_rings) - 1):
            base0 = r_i * n_p
            base1 = (r_i + 1) * n_p
            for k in range(n_p):
                kn = (k + 1) % n_p
                quads.append([base0 + k, base0 + kn, base1 + kn, base1 + k])
        f_arr = np.asarray(quads, dtype=np.int32)
        out = {
            "v": verts,
            "f": f_arr,
            "prox_port_ids": np.arange(0, n_p, dtype=np.int32),
            "dist_port_ids": np.arange((len(all_rings) - 1) * n_p, len(all_rings) * n_p, dtype=np.int32),
            "prox_ports_3d": p_ring.copy(),
            "dist_ports_3d": d_ring.copy(),
        }
    elif n_p > n_d:
        # Loft at n_p down to rings[-1], then step down rings[-1] (n_p) -> d_ring (n_d).
        upper_rings = [p_ring, *rings]
        v_up = np.vstack(upper_rings)
        q_up = []
        for r_i in range(len(upper_rings) - 1):
            b0, b1 = r_i * n_p, (r_i + 1) * n_p
            for k in range(n_p):
                kn = (k + 1) % n_p
                q_up.append([b0 + k, b0 + kn, b1 + kn, b1 + k])
        band_up = {
            "v": v_up,
            "f": np.asarray(q_up, dtype=np.int32),
            "prox_port_ids": np.arange(0, n_p, dtype=np.int32),
            "dist_port_ids": np.arange((len(upper_rings) - 1) * n_p, len(upper_rings) * n_p, dtype=np.int32),
            "prox_ports_3d": p_ring.copy(),
            "dist_ports_3d": upper_rings[-1].copy(),
        }
        band_step = _step_down_ring_band(upper_rings[-1], d_ring, surf, axis)
        out = _concat_port_bands(band_up, band_step)
    else:
        # n_p < n_d: step up p_ring -> rings[0] by flipping _step_down_ring_band.
        band_step_rev = _step_down_ring_band(rings[0], p_ring, surf, -axis)
        band_step = {
            "v": band_step_rev["v"],
            "f": band_step_rev["f"][:, [0, 3, 2, 1]].copy(),
            "prox_port_ids": band_step_rev["dist_port_ids"],
            "dist_port_ids": band_step_rev["prox_port_ids"],
            "prox_ports_3d": band_step_rev["dist_ports_3d"],
            "dist_ports_3d": band_step_rev["prox_ports_3d"],
        }
        lower_rings = [*rings, d_ring]
        v_lo = np.vstack(lower_rings)
        q_lo = []
        for r_i in range(len(lower_rings) - 1):
            b0, b1 = r_i * n_d, (r_i + 1) * n_d
            for k in range(n_d):
                kn = (k + 1) % n_d
                q_lo.append([b0 + k, b0 + kn, b1 + kn, b1 + k])
        band_lo = {
            "v": v_lo,
            "f": np.asarray(q_lo, dtype=np.int32),
            "prox_port_ids": np.arange(0, n_d, dtype=np.int32),
            "dist_port_ids": np.arange((len(lower_rings) - 1) * n_d, len(lower_rings) * n_d, dtype=np.int32),
            "prox_ports_3d": rings[0].copy(),
            "dist_ports_3d": d_ring.copy(),
        }
        out = _concat_port_bands(band_step, band_lo)

    return out


def build_bilateral_joint_bands_l(
    hp_v: np.ndarray,
    hp_tri: np.ndarray,
    hp_n: np.ndarray,
    region_tri_masks: dict[str, np.ndarray],
    joint_frames_l: dict[str, dict[str, Any]],
    ring_counts: dict[str, int],
) -> dict[str, dict[str, Any]]:
    """Builds all 6 left-side joint gusset bands strictly over their isolated limb sub-meshes."""
    arm_surf, arm_v, arm_t, _ = extract_submesh_surface(hp_v, hp_tri, hp_n, region_tri_masks["arm_l"])
    leg_surf, leg_v, leg_t, _ = extract_submesh_surface(hp_v, hp_tri, hp_n, region_tri_masks["leg_l"])

    bands: dict[str, dict[str, Any]] = {}
    for jname in ("shoulder", "elbow", "wrist", "hip", "knee", "ankle"):
        is_arm = jname in ("shoulder", "elbow", "wrist")
        surf = arm_surf if is_arm else leg_surf
        v_sub = arm_v if is_arm else leg_v
        t_sub = arm_t if is_arm else leg_t
        jf = joint_frames_l[jname]
        n_ring = int(ring_counts[jname])
        mid_ring = extract_oriented_cross_section_ring(
            v_sub,
            t_sub,
            surf,
            jf["center"],
            jf["axis"],
            jf["bend_inward"],
            n_ring,
        )
        band = build_joint_gusset_quad_band(
            surf,
            mid_ring,
            axis_prox_to_dist=jf["axis"],
            bend_inward_dir=jf["bend_inward"],
            half_span=float(jf["half_span"]),
            flexion_taper=0.28 if jname in ("wrist", "ankle") else 0.45,
            enable_diamond_gusset=bool(jf["diamond_gusset"]),
        )
        bands[jname] = band
    return bands
