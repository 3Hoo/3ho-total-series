"""Zero-master procedural facial curve-strip generator + port-locked cross-field welder."""

from __future__ import annotations

import numpy as np
from total_core.geometry import (
    REFLECT_X,
    HighPolySurface,
    build_crease_bevel_strips,
    build_step_up_socket_collar,
    clean_quad_topology as _clean_quad_topology,
    clip_mesh_by_scalar_field as _clip_mesh_by_scalar_field,
    compact_largest_component as _compact_largest_component,
    extract_single_exterior_shell as _extract_single_exterior_shell,
    fit_loop_frame as _fit_loop_frame,
    orient_ccw_in_frame as _orient_ccw_in_frame,
    regularize_clipped_borders as _regularize_clipped_borders,
    resample_curve as _resample_curve,
    signed_2d_polygon_dist as _signed_2d_polygon_dist,
    symmetrize_closed_loop_x as _symmetrize_closed_loop_x,
    trace_and_smooth_mesh_seam_chain as _trace_and_smooth_mesh_seam_chain,
    unit_vectors as _unit,
)

from total_core.sockets import (
    MIN_RING_SOCKET_VERTICES,
    _require_strict_int,
    resample_canonical_socket_ring,
    validate_even_socket_ring,
)

from . import validate_skin_procedural_m7
from .port_quad_bridge import DEFAULT_CLI, solve_port_locked_quads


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
            # Slide strictly along the ring's tangent so pointed eye/mouth corners never shrink inward.
            lap_along = (lap * tang_nxt).sum(axis=1, keepdims=True) * tang_nxt
            nxt = nxt + 0.30 * lap_along
            nxt, nxt_n = surf.project(nxt, hint_normals=cur_n)
        if sym_mid_indices is not None:
            nxt = _symmetrize_closed_loop_x(nxt, sym_mid_indices[0], sym_mid_indices[1])
            nxt, nxt_n = surf.project(nxt, hint_normals=cur_n)
            nxt = _symmetrize_closed_loop_x(nxt, sym_mid_indices[0], sym_mid_indices[1])
        rings_pos.append(nxt)
        cur, cur_n = nxt, nxt_n

    cuff_pos = []
    cuff_inside_flags = []
    in_vec = _unit(inward_dir)
    r0_center = r0.mean(axis=0)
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
            # Keep the hidden oral vestibule convexly open so oral teeth/tongue stay strictly inside.
            ring_c = ring_c + (0.026 * arch_sign)[:, None] * up_perp[None, :]
        if sym_mid_indices is not None:
            ring_c = _symmetrize_closed_loop_x(ring_c, sym_mid_indices[0], sym_mid_indices[1])
        cuff_pos.append(ring_c)
        cuff_inside_flags.append(bool(hidden))

    n_out_rings = len(rings_pos)
    n_cuff_rings = len(cuff_pos)
    all_v = np.vstack(rings_pos + cuff_pos)
    out_ring_ids = np.arange(n_out_rings * p_count, dtype=np.int32).reshape(n_out_rings, p_count)
    cuff_ring_ids = (
        n_out_rings * p_count + np.arange(n_cuff_rings * p_count, dtype=np.int32)
    ).reshape(n_cuff_rings, p_count)

    quads = []
    inside_mask = []
    for r in range(n_out_rings - 1):
        inner = out_ring_ids[r]
        outer = out_ring_ids[r + 1]
        for i in range(p_count):
            j = (i + 1) % p_count
            quads.append([inner[i], outer[i], outer[j], inner[j]] if is_ccw else [inner[i], inner[j], outer[j], outer[i]])
            inside_mask.append(False)

    prev_ring = out_ring_ids[0]
    for rc in range(n_cuff_rings):
        deep = cuff_ring_ids[rc]
        hid = cuff_inside_flags[rc]
        for i in range(p_count):
            j = (i + 1) % p_count
            quads.append([deep[i], prev_ring[i], prev_ring[j], deep[j]] if is_ccw else [deep[i], deep[j], prev_ring[j], prev_ring[i]])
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


def _build_neck_collar_band(
    surf: HighPolySurface,
    neck_ring: np.ndarray,
    *,
    dz: float = 0.058,
    mirror_x: bool = True,
) -> dict:
    r0 = validate_even_socket_ring(np.asarray(neck_ring, dtype=np.float64))
    return build_step_up_socket_collar(surf, r0, dz=dz, mirror_x=mirror_x)


def _iso_clip_highpoly(
    hp_v: np.ndarray,
    hp_tri: np.ndarray,
    hp_vn: np.ndarray,
    orifice_bands: list[dict],
    neck_band: dict,
) -> tuple[np.ndarray, np.ndarray]:
    ports_neck = neck_band["outer_ports_3d"]
    v, tri = _extract_single_exterior_shell(
        np.asarray(hp_v, dtype=np.float64),
        np.asarray(hp_tri, dtype=np.int32),
        np.asarray(hp_vn, dtype=np.float64),
    )

    # Pure linear tilted plane stays strictly above the bottom cap without spawning detached peninsulas.
    cxy = neck_band["center_xy"]
    dy_p = ports_neck[:, 1] - cxy[1]
    coef_neck, *_ = np.linalg.lstsq(np.c_[np.ones(len(ports_neck)), dy_p], ports_neck[:, 2], rcond=None)
    phi_neck = v[:, 2] - (coef_neck[0] + coef_neck[1] * (v[:, 1] - cxy[1]))
    v, tri = _clip_mesh_by_scalar_field(v, tri, phi_neck)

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
            in_slab = np.abs(depth[cand] - 0.01) <= 0.13
            phi[cand] = np.where(in_slab, d2, np.maximum(d2, (np.abs(depth[cand] - 0.01) - 0.13) * 4.0))
        v, tri = _clip_mesh_by_scalar_field(v, tri, phi)

    v, tri = _compact_largest_component(v, tri)
    target_loops = [b["outer_ports_3d"] for b in orifice_bands] + [ports_neck]
    return _regularize_clipped_borders(v, tri, target_loops)


def _trace_ear_helix_seams(
    v: np.ndarray,
    tri: np.ndarray,
    ear_pts: np.ndarray,
) -> tuple[np.ndarray, list[list[int]]]:
    """Splits the outer ear helix seam at the lateral/upper pinna apex so pointed elf-ear tips remain pinned."""
    pts = np.asarray(ear_pts, dtype=np.float64)
    if len(pts) < 5:
        return _trace_and_smooth_mesh_seam_chain(v, tri, pts)
    apex = int(np.argmax(np.abs(pts[:, 0]) + 0.65 * pts[:, 2]))
    if 2 <= apex <= len(pts) - 3:
        v1, s1 = _trace_and_smooth_mesh_seam_chain(v, tri, pts[: apex + 1])
        v2, s2 = _trace_and_smooth_mesh_seam_chain(v1, tri, pts[apex:])
        return v2, s1 + s2
    return _trace_and_smooth_mesh_seam_chain(v, tri, pts)


def _extract_default_organ_specs(d: dict) -> tuple[list[dict], list[dict]]:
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
    neck_socket_vertices: int | None = None,
    cli_path=DEFAULT_CLI,
) -> dict:
    """Builds a 100% all-quad manifold SkinProceduralM7 mesh with zero pre-authored topology reuse."""
    surf = HighPolySurface(
        d["hp_vertices"],
        d["hp_triangles"],
        d["hp_normals"],
        d.get("hp_is_eyeball_dome"),
    )
    eyes_spec, mouths_spec = _extract_default_organ_specs(d)

    eye_bands: list[dict] = []
    eye_meta: list[dict] = []
    l_band_for_mirror: dict | None = None
    for spec in eyes_spec:
        side = spec.get("side", "C")
        if mirror_x and side == "R" and l_band_for_mirror is not None:
            band = _reflect_orifice_band_x(l_band_for_mirror)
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

    mouth_bands: list[dict] = []
    for m_spec in mouths_spec:
        u3 = np.asarray(m_spec["upper_3d"], dtype=np.float64)
        l3 = np.asarray(m_spec["lower_3d"], dtype=np.float64)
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

    n_neck: int | None = None
    if neck_socket_vertices is not None:
        n_neck = _require_strict_int(neck_socket_vertices, "neck_socket_vertices")
        if n_neck < MIN_RING_SOCKET_VERTICES or (n_neck % 2) != 0:
            raise ValueError(
                f"neck_socket_vertices must be an even integer >= {MIN_RING_SOCKET_VERTICES}, got {neck_socket_vertices!r}"
            )
    neck_ring_3d = validate_even_socket_ring(np.asarray(d["neck_socket_ring_3d"], dtype=np.float64))
    if n_neck is not None and n_neck != len(neck_ring_3d):
        neck_ring_3d = resample_canonical_socket_ring(
            neck_ring_3d, n_neck, mirror_x=mirror_x
        )
    neck_band = _build_neck_collar_band(
        surf,
        neck_ring_3d,
        dz=0.068,
        mirror_x=mirror_x,
    )

    all_orifice_bands = eye_bands + mouth_bands
    free_hp_v, free_hp_tri = _iso_clip_highpoly(
        np.asarray(d["hp_vertices"], dtype=np.float64),
        np.asarray(d["hp_triangles"], dtype=np.int32),
        np.asarray(d["hp_normals"], dtype=np.float64),
        all_orifice_bands,
        neck_band,
    )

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

    verts_list = [pq.vertices]
    faces_list = [pq.quads.copy()]
    inside_list = [np.zeros(len(pq.quads), dtype=bool)]
    v_cursor = len(pq.vertices)

    field_dir_edges = set()
    for q in pq.quads:
        for k in range(4):
            field_dir_edges.add((int(q[k]), int(q[(k + 1) % 4])))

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
        "neck_target_3d": neck_ring_3d.copy(),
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
