"""Zero-master procedural curve-offset strip generator + iso-contour clipper + port-locked cross-field welder."""

from __future__ import annotations

import numpy as np
from scipy import sparse
from scipy.interpolate import CubicSpline
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from . import validate_skin_procedural_m7
from .port_quad_bridge import DEFAULT_CLI, solve_port_locked_quads

REFLECT_X = np.array([-1.0, 1.0, 1.0], dtype=np.float64)


def _unit(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64)
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1.0e-12)


def _resample_curve(pts: np.ndarray, count: int, *, closed: bool = False) -> np.ndarray:
    q = np.asarray(pts, dtype=np.float64)
    if closed:
        q = np.vstack([q, q[0]])
    seg = np.linalg.norm(np.diff(q, axis=0), axis=1)
    arc = np.r_[0.0, np.cumsum(np.maximum(seg, 1.0e-9))]
    t = np.linspace(0.0, arc[-1], count, endpoint=not closed)
    cs = CubicSpline(arc, q, axis=0, bc_type="periodic" if closed else "not-a-knot")
    return np.asarray(cs(t), dtype=np.float64)


class HighPolySurface:
    """BVH + normal-hemisphere-consistent surface projector over non-eyeball Stage-1 triangles."""

    def __init__(self, hp_vertices: np.ndarray, hp_triangles: np.ndarray, hp_normals: np.ndarray, dome_mask: np.ndarray | None = None):
        import open3d as o3d

        self.v = np.asarray(hp_vertices, dtype=np.float64)
        tris = np.asarray(hp_triangles, dtype=np.int32)
        if dome_mask is not None:
            dm = np.asarray(dome_mask, dtype=bool)
            tris = tris[~dm[tris].any(axis=1)]
        self.tri = tris
        self.vn = _unit(hp_normals)

        a, b, c = self.v[self.tri[:, 0]], self.v[self.tri[:, 1]], self.v[self.tri[:, 2]]
        fn_raw = np.cross(b - a, c - a)
        fn = _unit(fn_raw)
        v_mean_n = _unit(self.vn[self.tri].mean(axis=1))
        flip = (fn * v_mean_n).sum(axis=1) < 0.0
        fn[flip] *= -1.0
        self.fn = fn
        self.tri_centers = (a + b + c) / 3.0
        self.kdt = cKDTree(self.tri_centers)

        self.bvh = o3d.t.geometry.RaycastingScene()
        self.bvh.add_triangles(self.v.astype(np.float32), self.tri.astype(np.uint32))

    def project(self, pts: np.ndarray, hint_normals: np.ndarray | None = None, min_cos: float = -0.25) -> tuple[np.ndarray, np.ndarray]:
        p = np.asarray(pts, dtype=np.float64)
        hit = self.bvh.compute_closest_points(p.astype(np.float32))
        q = hit["points"].numpy().astype(np.float64)
        tid = hit["primitive_ids"].numpy().astype(np.int64)
        n = self.fn[np.clip(tid, 0, len(self.fn) - 1)].copy()
        if hint_normals is not None:
            hn = _unit(hint_normals)
            bad = (n * hn).sum(axis=1) < min_cos
            if np.any(bad):
                _, knn = self.kdt.query(p[bad], k=24)
                for idx_local, bad_i in enumerate(np.flatnonzero(bad)):
                    cand = knn[idx_local]
                    cos = (self.fn[cand] * hn[bad_i]).sum(axis=1)
                    ok = cand[cos >= min_cos]
                    if len(ok) > 0:
                        best = ok[np.argmin(np.linalg.norm(self.tri_centers[ok] - p[bad_i], axis=1))]
                        q[bad_i] = self.tri_centers[best]
                        n[bad_i] = self.fn[best]
        return q, n


def _symmetrize_closed_loop_x(pts: np.ndarray, idx_top_mid: int, idx_bot_mid: int) -> np.ndarray:
    """Enforces exact X-mirror symmetry on a closed loop crossing X=0 at `idx_top_mid` and `idx_bot_mid`."""
    out = pts.copy()
    n = len(out)
    out[idx_top_mid, 0] = 0.0
    out[idx_bot_mid, 0] = 0.0
    for step in range(1, n // 2):
        i_pos = (idx_top_mid + step) % n
        i_neg = (idx_top_mid - step) % n
        if i_pos == idx_bot_mid or i_neg == idx_bot_mid:
            continue
        p_pos = out[i_pos]
        p_neg_ref = out[i_neg] * REFLECT_X
        avg = 0.5 * (p_pos + p_neg_ref)
        if p_pos[0] >= out[i_neg, 0]:
            avg[0] = abs(avg[0])
            out[i_pos] = avg
            out[i_neg] = avg * REFLECT_X
        else:
            avg[0] = -abs(avg[0])
            out[i_pos] = avg
            out[i_neg] = avg * REFLECT_X
    return out


def _fit_loop_frame(loop_pts: np.ndarray, hint_outward_normal: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Returns `(center, e_u, e_v, n_plane)` with `(e_u x e_v) = n_plane` aligned to `hint_outward_normal`."""
    c = loop_pts.mean(axis=0)
    area_vec = np.zeros(3, dtype=np.float64)
    for i in range(len(loop_pts)):
        a = loop_pts[i] - c
        b = loop_pts[(i + 1) % len(loop_pts)] - c
        area_vec += np.cross(a, b)
    n_plane = _unit(area_vec) if np.linalg.norm(area_vec) > 1e-8 else _unit(hint_outward_normal)
    if np.dot(n_plane, hint_outward_normal) < 0.0:
        n_plane = -n_plane
    ref = np.array([1.0, 0.0, 0.0]) if abs(n_plane[0]) < 0.85 else np.array([0.0, 0.0, 1.0])
    e_u = _unit(ref - np.dot(ref, n_plane) * n_plane)
    e_v = _unit(np.cross(n_plane, e_u))
    return c, e_u, e_v, n_plane


def _orient_ccw_in_frame(loop_pts: np.ndarray, center: np.ndarray, e_u: np.ndarray, e_v: np.ndarray) -> bool:
    """True if `loop_pts` winds counter-clockwise in `(e_u, e_v)` (outward normal = `e_u x e_v`)."""
    u = (loop_pts - center) @ e_u
    v = (loop_pts - center) @ e_v
    signed_area2 = float(np.sum(u * np.roll(v, -1) - np.roll(u, -1) * v))
    return signed_area2 >= 0.0


def _build_orifice_band(
    surf: HighPolySurface,
    upper_3d: np.ndarray,
    lower_3d: np.ndarray,
    *,
    n_upper: int,
    n_lower: int,
    ring_offsets: tuple[float, ...],
    cuff_specs: tuple[tuple[float, float, bool], ...],
    inward_dir: np.ndarray,
    sym_mid_indices: tuple[int, int] | None = None,
) -> dict:
    """Builds a procedural concentric quad band + inward cuff directly from upper/lower margin curves.

    `upper_3d` and `lower_3d` share start and end corner positions (`[corner_a -> ... -> corner_b]`).
    Assembles closed loop `R0`: `upper[0..U-1]` followed by `lower[L-2..1]` (`P = U + L - 2` ports).
    """
    u_pts = _resample_curve(upper_3d, n_upper, closed=False)
    l_pts = _resample_curve(lower_3d, n_lower, closed=False)
    c0 = 0.5 * (u_pts[0] + l_pts[0])
    c1 = 0.5 * (u_pts[-1] + l_pts[-1])
    u_pts[0] = l_pts[0] = c0
    u_pts[-1] = l_pts[-1] = c1

    r0 = np.vstack([u_pts, l_pts[-2:0:-1]])
    p_count = len(r0)
    r0, n0 = surf.project(r0, hint_normals=-inward_dir[None].repeat(p_count, axis=0))
    if sym_mid_indices is not None:
        r0 = _symmetrize_closed_loop_x(r0, sym_mid_indices[0], sym_mid_indices[1])
        r0, n0 = surf.project(r0, hint_normals=n0)
        r0 = _symmetrize_closed_loop_x(r0, sym_mid_indices[0], sym_mid_indices[1])

    center, e_u, e_v, n_plane = _fit_loop_frame(r0, -_unit(inward_dir))
    is_ccw = _orient_ccw_in_frame(r0, center, e_u, e_v)

    # Outward concentric rings on `surf`:
    rings_pos = [r0]
    cur = r0.copy()
    cur_n = n0.copy()
    for step_dist in ring_offsets:
        fwd_seg = _unit(np.roll(cur, -1, axis=0) - cur)
        bwd_seg = _unit(cur - np.roll(cur, 1, axis=0))
        tang_raw = fwd_seg + bwd_seg
        tang_norm = np.linalg.norm(tang_raw, axis=1, keepdims=True)
        tang = np.where(tang_norm > 0.25, tang_raw / np.maximum(tang_norm, 1.0e-12), 0.0)
        out_raw = np.cross(tang, cur_n) if is_ccw else np.cross(cur_n, tang)
        out_len = np.linalg.norm(out_raw, axis=1, keepdims=True)
        radial = _unit((cur - center) - ((cur - center) @ n_plane)[:, None] * n_plane)
        out_dir = np.where(out_len > 0.25, out_raw / np.maximum(out_len, 1.0e-12), radial)
        grow = _unit(0.55 * out_dir + 0.45 * radial)
        for _ in range(3):
            grow = _unit(0.5 * grow + 0.25 * (np.roll(grow, 1, axis=0) + np.roll(grow, -1, axis=0)))
        nxt = cur + step_dist * grow
        nxt, nxt_n = surf.project(nxt, hint_normals=cur_n)
        for _ in range(3):
            tang_nxt = _unit(np.roll(nxt, -1, axis=0) - np.roll(nxt, 1, axis=0))
            lap = 0.5 * (np.roll(nxt, 1, axis=0) + np.roll(nxt, -1, axis=0)) - nxt
            # Slide strictly along the ring's own tangent so pointed eye/mouth corners never shrink inward:
            lap_along = (lap * tang_nxt).sum(axis=1, keepdims=True) * tang_nxt
            nxt = nxt + 0.30 * lap_along
            nxt, nxt_n = surf.project(nxt, hint_normals=cur_n)
        if sym_mid_indices is not None:
            nxt = _symmetrize_closed_loop_x(nxt, sym_mid_indices[0], sym_mid_indices[1])
            nxt, nxt_n = surf.project(nxt, hint_normals=cur_n)
            nxt = _symmetrize_closed_loop_x(nxt, sym_mid_indices[0], sym_mid_indices[1])
        rings_pos.append(nxt)
        cur, cur_n = nxt, nxt_n

    # Inward cuff rings (`depth_along_inward`, `radial_scale`, `is_inside_hidden`):
    cuff_pos = []
    cuff_inside_flags = []
    in_vec = _unit(inward_dir)
    r0_center = r0.mean(axis=0)
    # Smooth arch profile (+1 on upper arc interior, -1 on lower arc interior, 0 at shared corners `0` and `n_upper - 1`):
    arch_sign = np.zeros(p_count, dtype=np.float64)
    arch_sign[:n_upper] = np.sin(np.linspace(0.0, np.pi, n_upper))
    n_low_int = p_count - n_upper
    if n_low_int > 0:
        arch_sign[n_upper:] = -np.sin(np.linspace(np.pi, 0.0, n_low_int + 2)[1:-1])
    up_perp = _unit(np.array([0.0, 0.0, 1.0]) - in_vec[2] * in_vec)

    for depth, rad_scale, hidden in cuff_specs:
        rel = r0 - r0_center
        rel_plane = rel - (rel @ in_vec)[:, None] * in_vec
        ring_c = r0_center + rel_plane * rad_scale + (rel @ in_vec)[:, None] * in_vec + depth * in_vec
        if hidden and len(cuff_specs) >= 4:
            # Keep the hidden oral vestibule convexly open so interpolated Oral teeth/tongue/wall stay strictly inside:
            ring_c = ring_c + (0.026 * arch_sign)[:, None] * up_perp[None, :]
        if sym_mid_indices is not None:
            ring_c = _symmetrize_closed_loop_x(ring_c, sym_mid_indices[0], sym_mid_indices[1])
        cuff_pos.append(ring_c)
        cuff_inside_flags.append(bool(hidden))

    # Pack local vertices: `[rings_pos[0..R-1], cuff_pos[0..Rc-1]]`
    n_out_rings = len(rings_pos)
    n_cuff_rings = len(cuff_pos)
    all_v = np.vstack(rings_pos + cuff_pos)
    out_ring_ids = np.arange(n_out_rings * p_count, dtype=np.int32).reshape(n_out_rings, p_count)
    cuff_ring_ids = (
        n_out_rings * p_count + np.arange(n_cuff_rings * p_count, dtype=np.int32)
    ).reshape(n_cuff_rings, p_count)

    quads = []
    inside_mask = []
    # Outward quads: when `r0` is CCW around `n_plane`, `[inner_i, outer_i, outer_{i+1}, inner_{i+1}]` has normal `-n_plane`?
    # Check: `(outer_i - inner_i) x (inner_{i+1} - inner_i)` = `radial_out x tangent_ccw` = `-n_plane`!
    # So `[inner_i, inner_{i+1}, outer_{i+1}, outer_i]` has `(tangent_ccw) x (radial_out) = -n_plane`? Wait:
    # In 2D `(u, v)`: `inner = (R, 0)`, `inner_next = (R, d)`, `outer = (R+h, 0)`.
    # `(outer - inner) = (h, 0)`, `(inner_next - inner) = (0, d)` -> `(h, 0) x (0, d) = +h*d * n_plane`!
    # So `[inner_i, outer_i, outer_{i+1}, inner_{i+1}]` HAS OUTWARD NORMAL `+n_plane` when CCW!
    for r in range(n_out_rings - 1):
        inner = out_ring_ids[r]
        outer = out_ring_ids[r + 1]
        for i in range(p_count):
            j = (i + 1) % p_count
            if is_ccw:
                q = [inner[i], outer[i], outer[j], inner[j]]
            else:
                q = [inner[i], inner[j], outer[j], outer[i]]
            quads.append(q)
            inside_mask.append(False)

    # Inward cuff quads (`prev` -> `deeper`): going inward from `r0`, outward normal faces into the orifice lumen.
    prev_ring = out_ring_ids[0]
    for rc in range(n_cuff_rings):
        deep = cuff_ring_ids[rc]
        hid = cuff_inside_flags[rc]
        for i in range(p_count):
            j = (i + 1) % p_count
            if is_ccw:
                q = [deep[i], prev_ring[i], prev_ring[j], deep[j]]
            else:
                q = [deep[i], deep[j], prev_ring[j], prev_ring[i]]
            quads.append(q)
            inside_mask.append(hid)
        prev_ring = deep

    upper_ids = out_ring_ids[0, :n_upper]
    lower_ids = np.r_[out_ring_ids[0, 0], out_ring_ids[0, -1 : n_upper - 1 : -1], out_ring_ids[0, n_upper - 1]]

    return {
        "v": all_v,
        "f": np.asarray(quads, dtype=np.int32),
        "inside": np.asarray(inside_mask, dtype=bool),
        "rings": out_ring_ids,
        "cuff_rings": cuff_ring_ids,
        "upper_ids": upper_ids.astype(np.int32),
        "lower_ids": lower_ids.astype(np.int32),
        "outer_ports_3d": rings_pos[-1].copy(),
        "outer_port_ids": out_ring_ids[-1].copy(),
        "frame": (center, e_u, e_v, n_plane),
    }


def _reflect_orifice_band_x(band: dict) -> dict:
    """Reflects an `+X` orifice band cleanly across `X = 0` with flipped quad winding."""
    v_ref = band["v"] * REFLECT_X
    f_ref = band["f"][:, [0, 3, 2, 1]].copy()
    c, eu, ev, np_n = band["frame"]
    return {
        "v": v_ref,
        "f": f_ref,
        "inside": band["inside"].copy(),
        "rings": band["rings"].copy(),
        "cuff_rings": band["cuff_rings"].copy(),
        "upper_ids": band["upper_ids"].copy(),
        "lower_ids": band["lower_ids"].copy(),
        "outer_ports_3d": band["outer_ports_3d"] * REFLECT_X,
        "outer_port_ids": band["outer_port_ids"].copy(),
        "frame": (c * REFLECT_X, eu * REFLECT_X, ev * REFLECT_X, np_n * REFLECT_X),
    }


def _build_neck_collar_band(surf: HighPolySurface, neck_ring_16: np.ndarray, *, dz: float = 0.058, mirror_x: bool = True) -> dict:
    """Builds a symmetric 16 -> 32 all-quad step-up collar (40 quads) from the 16-vertex TotalBody neck socket."""
    r0 = np.asarray(neck_ring_16, dtype=np.float64).copy()
    if r0.shape != (16, 3):
        raise ValueError(f"Expected (16, 3) neck_socket_ring_3d, got {r0.shape}")
    if mirror_x:
        r0 = _symmetrize_closed_loop_x(r0, 0, 8)

    # Top 32-port ring `t[0..31]` (`t[2*i]` aligned above `r0[i]`, interpolated smoothly around the neck):
    r0_32 = _resample_curve(r0, 32, closed=True)
    # Phase-align `r0_32[0]` with `r0[0]` (front-center X=0, Y<0):
    center_xy = r0[:, :2].mean(axis=0)
    rad32 = _unit(np.c_[r0_32[:, 0] - center_xy[0], r0_32[:, 1] - center_xy[1], np.zeros(32)])
    t_top, _ = surf.project(r0_32 + np.array([0.0, 0.0, dz]), hint_normals=rad32)
    t_top[:, 2] = np.maximum(t_top[:, 2], r0_32[:, 2] + 0.68 * dz)
    if mirror_x:
        t_top = _symmetrize_closed_loop_x(t_top, 0, 16)

    # 8 repeating 2-to-4 all-quad Y-transition units (`5` quads + `2` interior vertices `c0, c1` per unit):
    # Vertex layout: `0..15` = bottom `r0` (16), `16..47` = top `t_top` (32), `48..63` = interior `c` (16).
    c_verts = []
    quads = []
    for u in range(8):
        b0 = (2 * u) % 16
        b1 = (2 * u + 1) % 16
        b2 = (2 * u + 2) % 16
        t0 = 16 + ((4 * u) % 32)
        t1 = 16 + ((4 * u + 1) % 32)
        t2 = 16 + ((4 * u + 2) % 32)
        t3 = 16 + ((4 * u + 3) % 32)
        t4 = 16 + ((4 * u + 4) % 32)

        p_c0 = 0.35 * r0[b1] + 0.25 * r0[b0] + 0.20 * t_top[(4 * u) % 32] + 0.20 * t_top[(4 * u + 2) % 32]
        p_c1 = 0.35 * r0[b1] + 0.25 * r0[b2] + 0.20 * t_top[(4 * u + 4) % 32] + 0.20 * t_top[(4 * u + 2) % 32]
        rad_u = _unit(np.array([r0[b1, 0] - center_xy[0], r0[b1, 1] - center_xy[1], 0.0]))[None].repeat(2, axis=0)
        c_proj, _ = surf.project(np.vstack([p_c0, p_c1]), hint_normals=rad_u)
        c0_id = 48 + 2 * u
        c1_id = 48 + 2 * u + 1
        c_verts.extend(c_proj)

        # Outward CCW winding (`tangent_ccw x (+Z) = +radial_outward`):
        quads.append([b0, b1, c0_id, t0])
        quads.append([t0, c0_id, t2, t1])
        quads.append([b1, c1_id, t2, c0_id])
        quads.append([t2, c1_id, t4, t3])
        quads.append([b1, b2, t4, c1_id])

    c_arr = np.asarray(c_verts, dtype=np.float64)
    if mirror_x:
        # Enforce exact X-mirror symmetry between unit `u` (`0..3`) and unit `7 - u` (`7..4`):
        for u in range(4):
            um = 7 - u
            avg0 = 0.5 * (c_arr[2 * u] + c_arr[2 * um + 1] * REFLECT_X)
            avg1 = 0.5 * (c_arr[2 * u + 1] + c_arr[2 * um] * REFLECT_X)
            c_arr[2 * u] = avg0
            c_arr[2 * um + 1] = avg0 * REFLECT_X
            c_arr[2 * u + 1] = avg1
            c_arr[2 * um] = avg1 * REFLECT_X

    all_v = np.vstack([r0, t_top, c_arr])
    return {
        "v": all_v,
        "f": np.asarray(quads, dtype=np.int32),
        "inside": np.zeros(len(quads), dtype=bool),
        "socket_ids": np.arange(16, dtype=np.int32),
        "outer_ports_3d": t_top.copy(),
        "outer_port_ids": np.arange(16, 48, dtype=np.int32),
        "center_xy": center_xy,
    }


def _signed_2d_polygon_dist(pts_2d: np.ndarray, poly_2d: np.ndarray) -> np.ndarray:
    """Vectorized 2D signed distance to closed polygon `poly_2d` (< 0 inside, > 0 outside)."""
    n_e = len(poly_2d)
    a = poly_2d
    b = np.roll(poly_2d, -1, axis=0)
    e = b - a  # [M, 2]
    e_len2 = np.maximum((e * e).sum(axis=1), 1.0e-12)

    # Segment distance & winding number in chunks to stay memory-light on 270k points.
    out = np.empty(len(pts_2d), dtype=np.float64)
    chunk = 16384
    for start in range(0, len(pts_2d), chunk):
        p = pts_2d[start : start + chunk]  # [B, 2]
        w = p[:, None, :] - a[None, :, :]  # [B, M, 2]
        t = np.clip((w * e[None, :, :]).sum(axis=2) / e_len2[None, :], 0.0, 1.0)
        diff = w - t[:, :, None] * e[None, :, :]
        min_d2 = np.min((diff * diff).sum(axis=2), axis=1)

        # Even-odd / winding ray crossing along +U:
        ay = a[None, :, 1]
        by = b[None, :, 1]
        py = p[:, None, 1]
        cond1 = ay <= py
        cond2 = by > py
        cross = e[None, :, 0] * w[:, :, 1] - e[None, :, 1] * w[:, :, 0]
        up = cond1 & cond2 & (cross > 0.0)
        down = (~cond1) & (~cond2) & (cross < 0.0)
        wn = up.sum(axis=1, dtype=np.int32) - down.sum(axis=1, dtype=np.int32)
        sign = np.where(wn != 0, -1.0, 1.0)
        out[start : start + chunk] = sign * np.sqrt(np.maximum(min_d2, 0.0))
    return out


def _clip_mesh_by_scalar_field(v: np.ndarray, tri: np.ndarray, phi: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Keeps the `phi >= 0` region of `(v, tri)` with exact linear zero-crossing edge splits."""
    p0, p1, p2 = phi[tri[:, 0]], phi[tri[:, 1]], phi[tri[:, 2]]
    in0, in1, in2 = p0 >= 0.0, p1 >= 0.0, p2 >= 0.0
    cnt = in0.astype(np.int32) + in1.astype(np.int32) + in2.astype(np.int32)

    kept_full = tri[cnt == 3]
    cut_mask = (cnt == 1) | (cnt == 2)
    if not np.any(cut_mask):
        return v, kept_full

    new_verts: list[np.ndarray] = []
    edge_cut_cache: dict[tuple[int, int], int] = {}
    base_n = len(v)

    def cut_vertex(ia: int, ib: int) -> int:
        key = (ia, ib) if ia < ib else (ib, ia)
        vid = edge_cut_cache.get(key)
        if vid is not None:
            return vid
        fa, fb = float(phi[ia]), float(phi[ib])
        denom = fa - fb
        t = np.clip(fa / denom, 0.0, 1.0) if abs(denom) > 1.0e-12 else 0.5
        pt = (1.0 - t) * v[ia] + t * v[ib]
        vid = base_n + len(new_verts)
        new_verts.append(pt)
        edge_cut_cache[key] = vid
        return vid

    extra_tris: list[list[int]] = []
    for t_abc in tri[cut_mask]:
        ids = [int(t_abc[0]), int(t_abc[1]), int(t_abc[2])]
        ins = [phi[ids[0]] >= 0.0, phi[ids[1]] >= 0.0, phi[ids[2]] >= 0.0]
        if sum(ins) == 1:
            k = ins.index(True)
            a, b, c = ids[k], ids[(k + 1) % 3], ids[(k + 2) % 3]
            ab = cut_vertex(a, b)
            ac = cut_vertex(a, c)
            extra_tris.append([a, ab, ac])
        else:
            k = ins.index(False)
            c, a, b = ids[k], ids[(k + 1) % 3], ids[(k + 2) % 3]
            ca = cut_vertex(c, a)
            cb = cut_vertex(c, b)
            extra_tris.append([a, b, cb])
            extra_tris.append([a, cb, ca])

    v_out = np.vstack([v, np.asarray(new_verts, dtype=np.float64)]) if new_verts else v
    t_out = np.vstack([kept_full, np.asarray(extra_tris, dtype=np.int32)]) if extra_tris else kept_full
    return v_out, t_out


def _compact_largest_component(v: np.ndarray, tri: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    e01 = tri[:, [0, 1]]
    e12 = tri[:, [1, 2]]
    e20 = tri[:, [2, 0]]
    edges = np.vstack([e01, e12, e20])
    adj = sparse.coo_matrix(
        (np.ones(len(edges), dtype=np.uint8), (edges[:, 0], edges[:, 1])),
        shape=(len(v), len(v)),
    )
    n_comp, labels = connected_components(adj + adj.T, directed=False)
    if n_comp > 1:
        tri_comp = labels[tri[:, 0]]
        counts = np.bincount(tri_comp)
        best = int(np.argmax(counts))
        tri = tri[tri_comp == best]
    used = np.unique(tri)
    remap = np.full(len(v), -1, dtype=np.int32)
    remap[used] = np.arange(len(used), dtype=np.int32)
    return v[used], remap[tri]


def _extract_single_exterior_shell(v: np.ndarray, tri: np.ndarray, vn: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Extracts the single solid outer skin manifold via MeshLib generalized WindingRule (2.4s, 0 inner double walls)."""
    import meshlib.mrmeshnumpy as mn
    import meshlib.mrmeshpy as mm

    _ = vn
    m = mn.meshFromFacesVerts(tri.astype(np.int32), v.astype(np.float32))
    metric = mm.getUniversalMetric(m)
    for e in list(m.topology.findHoleRepresentiveEdges()):
        fp = mm.FillHoleParams()
        fp.metric = metric
        mm.fillHole(m, e, fp)

    op = mm.OffsetParameters()
    op.voxelSize = 0.0065
    op.signDetectionMode = mm.SignDetectionMode.WindingRule
    mc = mm.offsetMesh(m, 0.0, op)

    cur_faces = mc.topology.numValidFaces()
    if cur_faces > 120000:
        dec = mm.DecimateSettings()
        dec.maxDeletedFaces = int(cur_faces - 120000)
        dec.maxError = 0.0006
        dec.packMesh = True
        mm.decimateMesh(mc, dec)
    else:
        mc.packOptimally()

    v_clean = mn.getNumpyVerts(mc).astype(np.float64)
    f_clean = mn.getNumpyFaces(mc.topology).astype(np.int32)
    return _compact_largest_component(v_clean, f_clean)


def _regularize_clipped_borders(
    v: np.ndarray,
    tri: np.ndarray,
    target_loops_3d: list[np.ndarray],
) -> tuple[np.ndarray, np.ndarray]:
    """Smooths each open boundary cycle monotonically onto its matching C2 port spline without topology-breaking raw collapses."""
    v = v.copy()
    tri = tri.copy()
    v, tri = _compact_largest_component(v, tri)

    uses: dict[tuple[int, int], int] = {}
    for t in tri:
        for k in range(3):
            a, b = int(t[k]), int(t[(k + 1) % 3])
            key = (a, b) if a < b else (b, a)
            uses[key] = uses.get(key, 0) + 1
    from collections import defaultdict

    adj: dict[int, list[int]] = defaultdict(list)
    for (a, b), cnt in uses.items():
        if cnt == 1:
            adj[a].append(b)
            adj[b].append(a)

    splines_cs = []
    spline_frames = []
    spline_centers = np.asarray([lp.mean(axis=0) for lp in target_loops_3d])
    for lp in target_loops_3d:
        q = np.vstack([lp, lp[0]])
        seg = np.linalg.norm(np.diff(q, axis=0), axis=1)
        arc = np.r_[0.0, np.cumsum(np.maximum(seg, 1.0e-9))]
        arc /= arc[-1]
        splines_cs.append(CubicSpline(arc, q, axis=0, bc_type="periodic"))
        c_lp, eu, ev, _ = _fit_loop_frame(lp, np.array([0.0, -1.0, 0.0]))
        spline_frames.append((c_lp, eu, ev))

    disp = np.zeros_like(v)
    is_border_v = np.zeros(len(v), dtype=bool)

    visited: set[int] = set()
    for v0 in list(adj.keys()):
        if v0 in visited:
            continue
        cur = v0
        prev = -1
        cycle = [cur]
        visited.add(cur)
        while True:
            nxt = [w for w in adj[cur] if w != prev and w not in visited]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            visited.add(cur)
            cycle.append(cur)
        if len(cycle) < 6:
            continue
        cyc_arr = np.asarray(cycle, dtype=np.int32)
        raw_pts = v[cyc_arr]
        c_pos = raw_pts.mean(axis=0)
        best_li = int(np.argmin(np.linalg.norm(spline_centers - c_pos, axis=1)))
        cs = splines_cs[best_li]

        # Strictly monotonic cumulative arc-length parameterization aligned to the closest start phase `t0` on `cs`:
        t_grid = np.linspace(0.0, 1.0, 512, endpoint=False)
        sp_grid = cs(t_grid)
        t0 = float(t_grid[int(np.argmin(np.linalg.norm(sp_grid - raw_pts[0], axis=1)))])
        t1_probe = float(t_grid[int(np.argmin(np.linalg.norm(sp_grid - raw_pts[min(3, len(raw_pts) - 1)], axis=1)))])
        dt_probe = (t1_probe - t0 + 0.5) % 1.0 - 0.5
        sign_dir = 1.0 if dt_probe >= 0.0 else -1.0

        cyc_closed = np.vstack([raw_pts, raw_pts[0]])
        d_seg = np.linalg.norm(np.diff(cyc_closed, axis=0), axis=1)
        u_param = np.r_[0.0, np.cumsum(np.maximum(d_seg, 1.0e-6))][:-1]
        u_param /= max(float(u_param[-1] + d_seg[-1]), 1.0e-6)
        t_eval = (t0 + sign_dir * u_param) % 1.0
        smooth_pts = np.asarray(cs(t_eval), dtype=np.float64)

        disp[cyc_arr] = smooth_pts - raw_pts
        is_border_v[cyc_arr] = True

    # Harmonically diffuse border displacement 4 rings inward so rim triangles never fold over:
    e_all = np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    v_adj = sparse.csr_matrix(
        (np.ones(len(e_all), dtype=np.float64), (e_all[:, 0], e_all[:, 1])),
        shape=(len(v), len(v)),
    )
    v_adj = ((v_adj + v_adj.T) > 0).astype(np.float64)
    deg_v = np.maximum(np.asarray(v_adj.sum(axis=1)).ravel(), 1.0)
    cur_disp = disp.copy()
    for _ in range(5):
        avg_nb = (v_adj @ cur_disp) / deg_v[:, None]
        cur_disp = np.where(is_border_v[:, None], disp, 0.65 * avg_nb)
    v = v + cur_disp

    return v, tri


def _iso_clip_highpoly(
    hp_v: np.ndarray,
    hp_tri: np.ndarray,
    hp_vn: np.ndarray,
    orifice_bands: list[dict],
    neck_band: dict,
) -> tuple[np.ndarray, np.ndarray]:
    """Extracts the single outer skin shell and clips smooth `phi = 0` orifice and neck borders."""
    ports_neck = neck_band["outer_ports_3d"]
    v, tri = _extract_single_exterior_shell(
        np.asarray(hp_v, dtype=np.float64),
        np.asarray(hp_tri, dtype=np.int32),
        np.asarray(hp_vn, dtype=np.float64),
    )

    # 1. Pure linear tilted plane `phi_neck = z - (c0 + c1 * dy) >= 0` strictly above the bottom cap
    # (never a parabola, which can dip back into the bottom cap and spawn tiny peninsula components):
    cxy = neck_band["center_xy"]
    dy_p = ports_neck[:, 1] - cxy[1]
    design_p = np.c_[np.ones(len(ports_neck)), dy_p]
    coef_neck, *_ = np.linalg.lstsq(design_p, ports_neck[:, 2], rcond=None)
    dy_v = v[:, 1] - cxy[1]
    z_cut_v = coef_neck[0] + coef_neck[1] * dy_v
    phi_neck = v[:, 2] - z_cut_v
    v, tri = _clip_mesh_by_scalar_field(v, tri, phi_neck)

    # 2. Each orifice outer port loop `Q`:
    for band in orifice_bands:
        q3 = band["outer_ports_3d"]
        center, e_u, e_v, n_plane = band["frame"]
        q_dense = _resample_curve(q3, 120, closed=True)
        poly_2d = np.c_[(q_dense - center) @ e_u, (q_dense - center) @ e_v]
        rad_max = float(np.max(np.linalg.norm(poly_2d, axis=1)))

        rel = v - center
        depth = rel @ n_plane
        pts_2d = np.c_[rel @ e_u, rel @ e_v]
        r2d = np.linalg.norm(pts_2d, axis=1)

        phi = np.full(len(v), rad_max, dtype=np.float64)
        cand = (r2d < rad_max * 1.45) & (depth > -0.15) & (depth < 0.17)
        if np.any(cand):
            d2 = _signed_2d_polygon_dist(pts_2d[cand], poly_2d)
            # Outside `|depth| <= 0.13`, smoothly ramp `phi` back to positive so the back of the skull is untouched:
            in_slab = np.abs(depth[cand] - 0.01) <= 0.13
            phi[cand] = np.where(in_slab, d2, np.maximum(d2, (np.abs(depth[cand] - 0.01) - 0.13) * 4.0))
        v, tri = _clip_mesh_by_scalar_field(v, tri, phi)

    v, tri = _compact_largest_component(v, tri)
    target_loops = [b["outer_ports_3d"] for b in orifice_bands] + [ports_neck]
    return _regularize_clipped_borders(v, tri, target_loops)


def _trace_and_smooth_mesh_seam_chain(v: np.ndarray, tri: np.ndarray, curve_3d: np.ndarray) -> tuple[np.ndarray, list[list[int]]]:
    """Traces a simple vertex-disjoint triangle-edge chain along `curve_3d` and aligns chain vertices smoothly
    to the C2 curve (`turning angle << 45 deg`) so `quadloom` treats it as one smooth feature curve with 0 zig-zag corners."""
    from scipy.sparse.csgraph import dijkstra

    pts = np.asarray(curve_3d, dtype=np.float64)
    if len(pts) < 3:
        return v, []
    v_out = v.copy()
    lo = pts.min(axis=0) - 0.08
    hi = pts.max(axis=0) + 0.08
    in_box = ((v_out >= lo) & (v_out <= hi)).all(axis=1)
    tri_mask = in_box[tri[:, 0]] & in_box[tri[:, 1]] & in_box[tri[:, 2]]
    sub_tri = tri[tri_mask]
    if len(sub_tri) == 0:
        return v_out, []
    sub_vids = np.unique(sub_tri)
    g2l = np.full(len(v_out), -1, dtype=np.int32)
    g2l[sub_vids] = np.arange(len(sub_vids), dtype=np.int32)
    ltri = g2l[sub_tri]
    lv = v_out[sub_vids]

    uses: dict[tuple[int, int], int] = {}
    for t in ltri:
        for k in range(3):
            a, b = int(t[k]), int(t[(k + 1) % 3])
            key = (a, b) if a < b else (b, a)
            uses[key] = uses.get(key, 0) + 1
    border_lv: set[int] = set()
    for (a, b), cnt in uses.items():
        if cnt != 2:
            border_lv.add(a)
            border_lv.add(b)
    int_edges = np.asarray(
        [e for e, cnt in uses.items() if cnt == 2 and e[0] not in border_lv and e[1] not in border_lv],
        dtype=np.int32,
    )
    if len(int_edges) == 0:
        return v_out, []

    sp_dense = _resample_curve(pts, 128, closed=False)
    sp_tree = cKDTree(sp_dense)
    mid = 0.5 * (lv[int_edges[:, 0]] + lv[int_edges[:, 1]])
    d_curve, _ = sp_tree.query(mid, k=1)
    elen = np.linalg.norm(lv[int_edges[:, 0]] - lv[int_edges[:, 1]], axis=1)
    weights = elen * (1.0 + 220.0 * (d_curve / 0.022) ** 2)
    graph = sparse.csr_matrix((weights, (int_edges[:, 0], int_edges[:, 1])), shape=(len(lv), len(lv)))
    graph = graph + graph.T

    # Single start -> end geodesic path penalized strongly toward `sp_dense` guarantees a simple non-branching chain:
    lv_tree = cKDTree(lv)
    _, src_arr = lv_tree.query(sp_dense[0], k=1)
    _, dst_arr = lv_tree.query(sp_dense[-1], k=1)
    src, dst = int(src_arr), int(dst_arr)
    if src == dst:
        return v_out, []
    _, pred = dijkstra(graph, directed=False, indices=src, return_predecessors=True)
    if pred[dst] < 0:
        return v_out, []

    chain_local: list[int] = [dst]
    cur = dst
    while cur != src and cur >= 0:
        prv = int(pred[cur])
        if prv < 0 or prv in chain_local:
            break
        chain_local.append(prv)
        cur = prv
    chain_local.reverse()
    if len(chain_local) < 4:
        return v_out, []

    # Tangentially align chain vertices monotonically along `sp_dense` and diffuse 2 rings so triangles stay well-shaped:
    chain_arr = np.asarray(chain_local, dtype=np.int32)
    raw_chain = lv[chain_arr]
    seg_d = np.linalg.norm(np.diff(raw_chain, axis=0), axis=1)
    u_chain = np.r_[0.0, np.cumsum(np.maximum(seg_d, 1.0e-6))]
    u_chain /= max(float(u_chain[-1]), 1.0e-6)
    seg_sp = np.linalg.norm(np.diff(sp_dense, axis=0), axis=1)
    u_sp = np.r_[0.0, np.cumsum(np.maximum(seg_sp, 1.0e-6))]
    u_sp /= max(float(u_sp[-1]), 1.0e-6)
    cs_sp = CubicSpline(u_sp, sp_dense, axis=0, bc_type="not-a-knot")
    smooth_chain = np.asarray(cs_sp(u_chain), dtype=np.float64)

    disp = np.zeros_like(lv)
    is_chain = np.zeros(len(lv), dtype=bool)
    disp[chain_arr] = smooth_chain - raw_chain
    is_chain[chain_arr] = True
    adj_l = sparse.csr_matrix(
        (np.ones(len(int_edges), dtype=np.float64), (int_edges[:, 0], int_edges[:, 1])),
        shape=(len(lv), len(lv)),
    )
    adj_l = ((adj_l + adj_l.T) > 0).astype(np.float64)
    deg_l = np.maximum(np.asarray(adj_l.sum(axis=1)).ravel(), 1.0)
    cur_d = disp.copy()
    for _ in range(3):
        nb_d = (adj_l @ cur_d) / deg_l[:, None]
        cur_d = np.where(is_chain[:, None], disp, 0.55 * nb_d)
    v_out[sub_vids] = lv + cur_d

    chain_global = [int(sub_vids[i]) for i in chain_local]
    seam_pairs = [
        [min(chain_global[i], chain_global[i + 1]), max(chain_global[i], chain_global[i + 1])]
        for i in range(len(chain_global) - 1)
    ]
    return v_out, seam_pairs


def _clean_quad_topology(v: np.ndarray, f: np.ndarray, inside: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Collapses interior valence-2 quad doublets (which cause triangulation diagonal clashes) and compacts unused vertices.

    Returns `(v_clean, f_clean, inside_clean, old_to_new_vid)`.
    """
    v_cur = v.copy()
    f_cur = f.copy()
    ins_cur = inside.copy()

    while True:
        # Build vertex -> incident face indices and boundary vertex mask:
        v_faces: list[list[int]] = [[] for _ in range(len(v_cur))]
        edge_uses: dict[tuple[int, int], int] = {}
        for fi, q in enumerate(f_cur):
            for k in range(4):
                a, b = int(q[k]), int(q[(k + 1) % 4])
                v_faces[a].append(fi)
                key = (a, b) if a < b else (b, a)
                edge_uses[key] = edge_uses.get(key, 0) + 1
        border_v: set[int] = set()
        for (a, b), cnt in edge_uses.items():
            if cnt != 2:
                border_v.add(a)
                border_v.add(b)

        merged_any = False
        kill_face = np.zeros(len(f_cur), dtype=bool)
        for vid, fis in enumerate(v_faces):
            if len(fis) != 2 or vid in border_v:
                continue
            f1, f2 = fis[0], fis[1]
            if kill_face[f1] or kill_face[f2] or ins_cur[f1] != ins_cur[f2]:
                continue
            q1 = np.roll(f_cur[f1], -int(np.where(f_cur[f1] == vid)[0][0]))
            q2 = np.roll(f_cur[f2], -int(np.where(f_cur[f2] == vid)[0][0]))
            # `q1 = [vid, a, u, b]`, `q2 = [vid, b, w, a]`:
            if q1[1] == q2[3] and q1[3] == q2[1] and q1[2] != q2[2]:
                merged_q = np.array([q1[1], q1[2], q1[3], q2[2]], dtype=np.int32)
                if len(set(int(x) for x in merged_q)) == 4:
                    f_cur[f1] = merged_q
                    kill_face[f2] = True
                    merged_any = True
        if not merged_any:
            break
        f_cur = f_cur[~kill_face]
        ins_cur = ins_cur[~kill_face]

    used = np.unique(f_cur)
    old_to_new = np.full(len(v_cur), -1, dtype=np.int32)
    old_to_new[used] = np.arange(len(used), dtype=np.int32)
    return v_cur[used], old_to_new[f_cur], ins_cur, old_to_new


def _trace_ear_helix_seams(v: np.ndarray, tri: np.ndarray, ear_pts: np.ndarray) -> tuple[np.ndarray, list[list[int]]]:
    """Traces the outer ear helix partition seam, splitting at the lateral/upper pinna apex so pointed elf-ear tips are pinned."""
    pts = np.asarray(ear_pts, dtype=np.float64)
    if len(pts) < 5:
        return _trace_and_smooth_mesh_seam_chain(v, tri, pts)
    apex = int(np.argmax(np.abs(pts[:, 0]) + 0.65 * pts[:, 2]))
    if 2 <= apex <= len(pts) - 3:
        v1, s1 = _trace_and_smooth_mesh_seam_chain(v, tri, pts[: apex + 1])
        v2, s2 = _trace_and_smooth_mesh_seam_chain(v1, tri, pts[apex:])
        return v2, s1 + s2
    return _trace_and_smooth_mesh_seam_chain(v, tri, pts)


def build_crease_bevel_strips(
    surf: HighPolySurface,
    crease_polyline_3d: np.ndarray,
    *,
    half_width: float = 0.015,
    closed: bool = False,
) -> dict:
    """Procedurally builds a 2-row all-quad bevel/chamfer support strip along any 3D crease curve."""
    ridge = np.asarray(crease_polyline_3d, dtype=np.float64)
    if len(ridge) < 2:
        raise ValueError("Crease polyline requires at least 2 points")
    ridge, n_ridge = surf.project(ridge)
    if closed:
        tang = _unit(np.roll(ridge, -1, axis=0) - np.roll(ridge, 1, axis=0))
    else:
        tang = np.zeros_like(ridge)
        tang[1:-1] = ridge[2:] - ridge[:-2]
        tang[0] = ridge[1] - ridge[0]
        tang[-1] = ridge[-1] - ridge[-2]
        tang = _unit(tang)
    side_dir = _unit(np.cross(n_ridge, tang))
    left_pts, _ = surf.project(ridge + half_width * side_dir, hint_normals=n_ridge)
    right_pts, _ = surf.project(ridge - half_width * side_dir, hint_normals=n_ridge)

    m = len(ridge)
    all_v = np.vstack([left_pts, ridge, right_pts])
    seg_count = m if closed else m - 1
    quads = []
    for i in range(seg_count):
        j = (i + 1) % m
        # Left row (`left -> ridge`) and Right row (`ridge -> right`), consistent `+n_ridge` winding:
        quads.append([i, j, m + j, m + i])
        quads.append([m + i, m + j, 2 * m + j, 2 * m + i])
    return {
        "v": all_v,
        "f": np.asarray(quads, dtype=np.int32),
        "left_port_ids": np.arange(0, m, dtype=np.int32),
        "ridge_ids": np.arange(m, 2 * m, dtype=np.int32),
        "right_port_ids": np.arange(2 * m, 3 * m, dtype=np.int32),
        "left_ports_3d": left_pts,
        "right_ports_3d": right_pts,
        "closed": closed,
    }


def _extract_default_organ_specs(d: dict) -> tuple[list[dict], list[dict]]:
    """Extracts N-eye and M-mouth specs from an M6/M7 Stage-1 packet (plus optional `extra_eyes` list)."""
    eyes_spec: list[dict] = []
    n_std = len(d["eyelid_upper_3d"])
    for idx in range(n_std):
        side = "L" if idx == 0 else "R"
        eb_c = np.asarray(d["eyeball_center_3d"][idx], dtype=np.float64)
        eb_r = float(d["eyeball_radius"][idx])
        fwd = _unit(np.asarray(d["iris_forward_dir_3d"][idx], dtype=np.float64))
        iris_c = (
            np.asarray(d["iris_center_3d"][idx], dtype=np.float64)
            if "iris_center_3d" in d
            else eb_c + eb_r * fwd
        )
        tex_all = d.get("eye_texture_rgba", d.get("eye_iris_rgba"))
        eye_tex = tex_all[idx] if (tex_all is not None and np.asarray(tex_all).ndim == 4) else tex_all
        eyes_spec.append(
            {
                "name": f"eye_{side.lower()}",
                "side": side,
                "upper_3d": np.asarray(d["eyelid_upper_3d"][idx], dtype=np.float64),
                "lower_3d": np.asarray(d["eyelid_lower_3d"][idx], dtype=np.float64),
                "eyeball_center_3d": eb_c,
                "eyeball_radius": eb_r,
                "iris_center_3d": iris_c,
                "iris_forward_dir_3d": fwd,
                "iris_radius": float(d["iris_radius"][idx]),
                "pupil_radius": float(d["pupil_radius"][idx]),
                "eye_rgba": eye_tex,
                "lash_upper_ctrl_3d": np.asarray(
                    d.get("lash_upper_bezier_3d", d.get("lash_upper_ctrl_3d"))[idx], dtype=np.float64
                ),
                "lash_upper_width": np.asarray(d["lash_upper_width"][idx], dtype=np.float64),
                "lash_lower_ctrl_3d": np.asarray(
                    d.get("lash_lower_bezier_3d", d.get("lash_lower_ctrl_3d"))[idx], dtype=np.float64
                ),
                "lash_lower_width": np.asarray(d["lash_lower_width"][idx], dtype=np.float64),
                "brow_ctrl_3d": np.asarray(
                    d.get("brow_bezier_3d", d.get("brow_ctrl_3d"))[idx], dtype=np.float64
                ),
                "brow_width": np.asarray(
                    d.get("brow_halfwidth", d.get("brow_width"))[idx], dtype=np.float64
                ),
            }
        )
    for extra in d.get("extra_eyes", ()):
        eyes_spec.append(dict(extra))

    mouths_spec: list[dict] = []
    m_up = d.get("mouth_upper_3d", d.get("lip_upper_3d"))
    m_lo = d.get("mouth_lower_3d", d.get("lip_lower_3d"))
    if m_up is not None and m_lo is not None and len(m_up) >= 3:
        mouths_spec.append(
            {
                "name": "mouth_0",
                "upper_3d": np.asarray(m_up, dtype=np.float64),
                "lower_3d": np.asarray(m_lo, dtype=np.float64),
            }
        )
    return eyes_spec, mouths_spec


def build_procedural_skin_m7(
    d: dict,
    *,
    target_field_quads: int = 1950,
    mirror_x: bool = True,
    ear_detail_scale: float = 0.46,
    cli_path=DEFAULT_CLI,
) -> dict:
    """Builds a 100% all-quad manifold `SkinProceduralM7` mesh with ZERO pre-made master topology."""
    surf = HighPolySurface(
        d["hp_vertices"],
        d["hp_triangles"],
        d["hp_normals"],
        d.get("hp_is_eyeball_dome"),
    )
    eyes_spec, mouths_spec = _extract_default_organ_specs(d)

    # 1. Procedural eye concentric bands (`20` ports per eye = 11 upper + 11 lower - 2 corners):
    eye_bands: list[dict] = []
    eye_meta: list[dict] = []
    l_band_for_mirror: dict | None = None
    for spec in eyes_spec:
        side = spec.get("side", "C")
        if mirror_x and side == "R" and l_band_for_mirror is not None:
            band = _reflect_orifice_band_x(l_band_for_mirror)
            # In mirrored `-X` band, upper/lower lids run medial(`-X`) -> lateral(`-X`), flip order if needed to keep left-to-right or medial-to-lateral consistent:
        else:
            u3 = np.asarray(spec["upper_3d"], dtype=np.float64)
            l3 = np.asarray(spec["lower_3d"], dtype=np.float64)
            eye_w = max(float(np.linalg.norm(u3[-1] - u3[0])), 0.12)
            eb_c = np.asarray(spec["eyeball_center_3d"], dtype=np.float64)
            inward = _unit(eb_c - 0.5 * (u3.mean(0) + l3.mean(0)))
            if inward[1] < 0.3:
                inward = _unit(np.array([0.0, 1.0, 0.0]))
            sym_mid = (5, 15) if (mirror_x and side == "C") else None
            band = _build_orifice_band(
                surf,
                u3,
                l3,
                n_upper=11,
                n_lower=11,
                ring_offsets=(0.060 * eye_w, 0.082 * eye_w, 0.105 * eye_w),
                cuff_specs=((0.011, 0.985, False), (0.028, 0.93, True)),
                inward_dir=inward,
                sym_mid_indices=sym_mid,
            )
            if side == "L":
                l_band_for_mirror = band
        eye_bands.append(band)
        eye_meta.append(spec)

    # 2. Procedural mouth concentric bands (`24` ports = 13 upper + 13 lower - 2 corners):
    mouth_bands: list[dict] = []
    for m_spec in mouths_spec:
        u3 = np.asarray(m_spec["upper_3d"], dtype=np.float64)
        l3 = np.asarray(m_spec["lower_3d"], dtype=np.float64)
        # Ensure `-X` corner -> `+X` corner ordering so index `6` and `18` sit on `X = 0`:
        if u3[0, 0] > u3[-1, 0]:
            u3 = u3[::-1]
        if l3[0, 0] > l3[-1, 0]:
            l3 = l3[::-1]
        mouth_w = max(float(np.linalg.norm(u3[-1] - u3[0])), 0.14)
        band = _build_orifice_band(
            surf,
            u3,
            l3,
            n_upper=13,
            n_lower=13,
            ring_offsets=(0.036 * mouth_w, 0.048 * mouth_w, 0.062 * mouth_w),
            cuff_specs=(
                (0.016, 0.99, False),
                (0.048, 1.04, True),
                (0.098, 1.06, True),
                (0.160, 1.02, True),
                (0.225, 0.92, True),
            ),
            inward_dir=np.array([0.0, 1.0, 0.04], dtype=np.float64),
            sym_mid_indices=(6, 18) if mirror_x else None,
        )
        mouth_bands.append(band)

    # 3. Procedural 16-vertex TotalBody neck collar band:
    neck_band = _build_neck_collar_band(
        surf,
        d["neck_socket_ring_3d"],
        dz=0.068,
        mirror_x=mirror_x,
    )

    # 4. Smooth `phi = 0` iso-contour high-poly clipping on the complete watertight Stage-1 mesh
    # (never on the jagged pre-masked dome mesh, which would leave sawtooth triangle corners):
    all_orifice_bands = eye_bands + mouth_bands
    free_hp_v, free_hp_tri = _iso_clip_highpoly(
        np.asarray(d["hp_vertices"], dtype=np.float64),
        np.asarray(d["hp_triangles"], dtype=np.int32),
        np.asarray(d["hp_normals"], dtype=np.float64),
        all_orifice_bands,
        neck_band,
    )

    # 5. Ear pinna outer-helix partition curve (`seam_edges`) + adaptive sizing sphere:
    sizing_spheres = []
    hp_seam_edges: list[list[int]] = []
    ear_src = d.get("ear_helix_3d", d.get("ear_attach_loop_3d", d.get("ear_curve_3d")))
    if ear_src is not None and len(ear_src) >= 1:
        ear_l = np.asarray(ear_src[0], dtype=np.float64)
        ear_c = ear_l.mean(axis=0)
        ear_r = float(np.max(np.linalg.norm(ear_l - ear_c, axis=1))) * 1.45
        sizing_spheres.append({"center": ear_c.tolist(), "radius": max(ear_r, 0.20), "scale": ear_detail_scale})
        free_hp_v, seam_l = _trace_ear_helix_seams(free_hp_v, free_hp_tri, ear_l)
        hp_seam_edges.extend(seam_l)
        if not mirror_x and len(ear_src) >= 2:
            ear_r_pts = np.asarray(ear_src[1], dtype=np.float64)
            ear_rc = ear_r_pts.mean(axis=0)
            sizing_spheres.append({"center": ear_rc.tolist(), "radius": max(ear_r, 0.20), "scale": ear_detail_scale})
            free_hp_v, seam_r = _trace_ear_helix_seams(free_hp_v, free_hp_tri, ear_r_pts)
            hp_seam_edges.extend(seam_r)

    # 6. Solve free interior quads with exact locked ports via Safe-Rust `port-quadloom`:
    all_bands = eye_bands + mouth_bands + [neck_band]
    locked_loops = [{"ports": b["outer_ports_3d"], "closed": True} for b in all_bands]
    pq = solve_port_locked_quads(
        free_hp_v,
        free_hp_tri,
        locked_loops=locked_loops,
        seam_edges=hp_seam_edges,
        sizing_spheres=sizing_spheres,
        target_quads=target_field_quads,
        mirror_x=mirror_x,
        use_angle=False,
        adaptivity=0.68,
        smoothing=24,
        attempts=4,
        cli_path=cli_path,
    )

    # 7. Bit-exact 1:1 topological welding of procedural strips onto `pq` field quads:
    verts_list = [pq.vertices]
    faces_list = [pq.quads.copy()]
    inside_list = [np.zeros(len(pq.quads), dtype=bool)]
    v_cursor = len(pq.vertices)

    band_remaps: list[np.ndarray] = []
    for band, field_port_vids in zip(all_bands, pq.loop_port_vids, strict=True):
        bv = band["v"]
        bf = band["f"]
        outer_local = set(int(i) for i in band["outer_port_ids"])
        port_to_field = {int(loc): int(fvid) for loc, fvid in zip(band["outer_port_ids"], field_port_vids, strict=True)}

        remap = np.empty(len(bv), dtype=np.int32)
        kept_new = []
        for li in range(len(bv)):
            if li in outer_local:
                remap[li] = port_to_field[li]
            else:
                remap[li] = v_cursor
                v_cursor += 1
                kept_new.append(bv[li])
        if kept_new:
            verts_list.append(np.asarray(kept_new, dtype=np.float64))

        mapped_f = remap[bf]
        # Verify consistent manifold edge orientation across the welded port ring:
        # In a manifold mesh, each shared undirected edge `{a, b}` is traversed `a -> b` by one face and `b -> a` by the other.
        field_dir_edges = set()
        for q in pq.quads:
            for k in range(4):
                field_dir_edges.add((int(q[k]), int(q[(k + 1) % 4])))
        clash = sum(
            1
            for q in mapped_f
            for k in range(4)
            if (int(q[k]), int(q[(k + 1) % 4])) in field_dir_edges
        )
        if clash > 0:
            mapped_f = mapped_f[:, [0, 3, 2, 1]]

        faces_list.append(mapped_f)
        inside_list.append(band["inside"])
        band_remaps.append(remap)

    v_all = np.vstack(verts_list)
    f_all = np.vstack(faces_list)
    inside_all = np.concatenate(inside_list)
    v_all, f_all, inside_all, v_compact = _clean_quad_topology(v_all, f_all, inside_all)
    band_remaps = [v_compact[rm] for rm in band_remaps]

    # Populate `SkinProceduralM7` semantic metadata:
    eyes_out = []
    cuff_vids: list[np.ndarray] = []
    n_eyes = len(eye_bands)
    n_mouths = len(mouth_bands)

    for idx in range(n_eyes):
        band = eye_bands[idx]
        spec = eye_meta[idx]
        rm = band_remaps[idx]
        cuff_r = rm[band["cuff_rings"]]
        cuff_vids.append(cuff_r.ravel())
        eyes_out.append(
            {
                "name": spec["name"],
                "side": spec["side"],
                "upper_lid": rm[band["upper_ids"]],
                "lower_lid": rm[band["lower_ids"]],
                "rings": rm[band["rings"]],
                "cuff_rings": cuff_r,
                "eyeball_center_3d": np.asarray(spec["eyeball_center_3d"], dtype=np.float64),
                "eyeball_radius": float(spec["eyeball_radius"]),
                "iris_center_3d": np.asarray(spec["iris_center_3d"], dtype=np.float64),
                "iris_forward_dir_3d": np.asarray(spec["iris_forward_dir_3d"], dtype=np.float64),
                "iris_radius": float(spec["iris_radius"]),
                "pupil_radius": float(spec["pupil_radius"]),
                "eye_rgba": spec.get("eye_rgba"),
                "lash_upper_ctrl_3d": spec.get("lash_upper_ctrl_3d"),
                "lash_upper_width": spec.get("lash_upper_width"),
                "lash_lower_ctrl_3d": spec.get("lash_lower_ctrl_3d"),
                "lash_lower_width": spec.get("lash_lower_width"),
                "brow_ctrl_3d": spec.get("brow_ctrl_3d"),
                "brow_width": spec.get("brow_width"),
            }
        )

    mouths_out = []
    for idx in range(n_mouths):
        band = mouth_bands[idx]
        rm = band_remaps[n_eyes + idx]
        cuff_r = rm[band["cuff_rings"]]
        cuff_vids.append(cuff_r[1:].ravel() if len(cuff_r) > 1 else cuff_r.ravel())
        mouths_out.append(
            {
                "name": mouths_spec[idx]["name"],
                "upper_lip": rm[band["upper_ids"]],
                "lower_lip": rm[band["lower_ids"]],
                "rings": rm[band["rings"]],
                "cuff_rings": cuff_r,
            }
        )

    neck_rm = band_remaps[-1]
    neck_socket_ids = neck_rm[neck_band["socket_ids"]]

    # Recommended UV seam hint edges: posterior sagittal midline (`|x| < 1e-4, y > 0`) + inside/outside cuff boundary edges:
    seam_hints: list[list[int]] = []
    edge_in_out: dict[tuple[int, int], list[bool]] = {}
    for fi, q in enumerate(f_all):
        ins_flag = bool(inside_all[fi])
        for k in range(4):
            a, b = int(q[k]), int(q[(k + 1) % 4])
            key = (a, b) if a < b else (b, a)
            edge_in_out.setdefault(key, []).append(ins_flag)
            if abs(v_all[a, 0]) < 2.0e-4 and abs(v_all[b, 0]) < 2.0e-4 and (v_all[a, 1] + v_all[b, 1]) > 0.05:
                seam_hints.append([key[0], key[1]])
    for (a, b), flags in edge_in_out.items():
        if len(flags) == 2 and (flags[0] != flags[1]):
            seam_hints.append([a, b])

    g = {
        "v": v_all,
        "f": f_all,
        "inside": inside_all,
        "cuff": np.unique(np.concatenate(cuff_vids)).astype(np.int32) if cuff_vids else np.zeros(0, dtype=np.int32),
        "neck": neck_socket_ids.astype(np.int32),
        "eyes": eyes_out,
        "mouths": mouths_out,
        "seam_hint_edges": np.unique(np.asarray(seam_hints, dtype=np.int32), axis=0)
        if seam_hints
        else np.zeros((0, 2), dtype=np.int32),
        "solver_report": {
            "max_port_drift": pq.max_port_drift,
            "field_quads": int(len(pq.quads)),
            "total_skin_quads": int(len(f_all)),
            "port_quadloom": pq.report,
        },
    }
    if mouths_out:
        g["upper_lip"] = mouths_out[0]["upper_lip"]
        g["lower_lip"] = mouths_out[0]["lower_lip"]

    validate_skin_procedural_m7(g)
    return g
