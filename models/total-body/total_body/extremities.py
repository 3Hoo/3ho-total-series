"""Unwebbed all-quad hands (5 isolated fingers + palm manifold) and feet (5 isolated toes + foot manifold)."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.spatial import cKDTree

from total_body.joint_loops import (
    _align_ring_phase,
    extract_oriented_cross_section_ring,
    extract_submesh_surface,
    keep_only_target_boundary_loops,
)
from total_body.landmarks import DigitSpec
from total_core.geometry import (
    HighPolySurface,
    build_all_quad_disk_cap,
    clip_mesh_by_scalar_field,
    compact_largest_component,
    orient_ccw_in_frame,
    regularize_clipped_borders,
    resample_curve,
    unit_vectors,
)
from total_core.port_quad import solve_port_locked_quads


def _build_oriented_step_up_collar(
    surf: HighPolySurface,
    ring_3d: np.ndarray,
    axis_outward: np.ndarray,
    step_dist: float,
    *,
    v_sub: np.ndarray | None = None,
    t_sub: np.ndarray | None = None,
) -> dict[str, Any]:
    """Steps an even N-port limb ring up to 2N ports along `axis_outward` using 100% quads without fold-back."""
    r0 = np.asarray(ring_3d, dtype=np.float64).copy()
    n_base = len(r0)
    axis = unit_vectors(np.asarray(axis_outward, dtype=np.float64).reshape(3))
    c0 = r0.mean(axis=0)
    ref = r0[0] - c0
    ref = ref - float(np.dot(ref, axis)) * axis
    e_u = unit_vectors(ref)
    e_v = unit_vectors(np.cross(axis, e_u))
    if not orient_ccw_in_frame(r0, c0, e_u, e_v):
        r0 = r0[::-1].copy()

    n_top = 2 * n_base
    r0_top = resample_curve(r0, n_top, closed=True)
    rad_top = r0_top - c0[None, :]
    rad_top = unit_vectors(rad_top - (rad_top @ axis)[:, None] * axis[None, :])
    t_top = None
    if v_sub is not None and t_sub is not None:
        try:
            t_cand = extract_oriented_cross_section_ring(
                v_sub, t_sub, surf, c0 + step_dist * axis, axis, e_u, n_top
            )
            if not orient_ccw_in_frame(t_cand, t_cand.mean(0), e_u, e_v):
                t_cand = t_cand[::-1].copy()
            t_top = _align_ring_phase(r0_top, t_cand)
        except ValueError:
            t_top = None
    if t_top is None:
        t_top, _ = surf.project(r0_top + step_dist * axis[None, :], hint_normals=rad_top)
        # Keep t_top cleanly separated along axis without snapping back onto r0.
        along = (t_top - r0_top) @ axis
        t_top = t_top + (step_dist - along)[:, None] * axis[None, :]
        t_top, _ = surf.project(t_top, hint_normals=rad_top)
        along2 = (t_top - r0_top) @ axis
        fix = along2 < 0.72 * step_dist
        if np.any(fix):
            t_top[fix] = t_top[fix] + (0.72 * step_dist - along2[fix])[:, None] * axis[None, :]

    n_units = n_base // 2
    c_verts = []
    quads = []
    for u in range(n_units):
        b0 = (2 * u) % n_base
        b1 = (2 * u + 1) % n_base
        b2 = (2 * u + 2) % n_base
        t0 = n_base + ((4 * u) % n_top)
        t1 = n_base + ((4 * u + 1) % n_top)
        t2 = n_base + ((4 * u + 2) % n_top)
        t3 = n_base + ((4 * u + 3) % n_top)
        t4 = n_base + ((4 * u + 4) % n_top)

        p_c0 = 0.25 * r0[b0] + 0.25 * r0[b1] + 0.25 * t_top[(4 * u) % n_top] + 0.25 * t_top[(4 * u + 2) % n_top]
        p_c1 = 0.25 * r0[b1] + 0.25 * r0[b2] + 0.25 * t_top[(4 * u + 4) % n_top] + 0.25 * t_top[(4 * u + 2) % n_top]
        rad_u = r0[b1] - c0
        rad_u = unit_vectors(rad_u - float(np.dot(rad_u, axis)) * axis)[None].repeat(2, axis=0)
        c_proj, _ = surf.project(np.vstack([p_c0, p_c1]), hint_normals=rad_u)
        # Clamp c_proj strictly between r0 and t_top along axis so step-up quads never fold over themselves.
        for ci, raw_p in enumerate((p_c0, p_c1)):
            a_raw = float((raw_p - c0) @ axis)
            a_prj = float((c_proj[ci] - c0) @ axis)
            if abs(a_prj - a_raw) > 0.22 * step_dist:
                c_proj[ci] = c_proj[ci] + (a_raw - a_prj) * axis
        c0_id = n_base + n_top + 2 * u
        c1_id = n_base + n_top + 2 * u + 1
        c_verts.extend(c_proj)

        quads.append([b0, b1, c0_id, t0])
        quads.append([t0, c0_id, t2, t1])
        quads.append([b1, c1_id, t2, c0_id])
        quads.append([t2, c1_id, t4, t3])
        quads.append([b1, b2, t4, c1_id])

    all_v = np.vstack([r0, t_top, np.asarray(c_verts, dtype=np.float64)])
    return {
        "v": all_v,
        "f": np.asarray(quads, dtype=np.int32),
        "prox_port_ids": np.arange(0, n_base, dtype=np.int32),
        "outer_port_ids": np.arange(n_base, n_base + n_top, dtype=np.int32),
        "outer_ports_3d": t_top.copy(),
    }


def _build_isolated_digit_quads(
    hp_v: np.ndarray,
    hp_tri: np.ndarray,
    hp_n: np.ndarray,
    digit: DigitSpec,
    n_ring: int = 8,
    *,
    is_hand: bool = True,
) -> dict[str, Any]:
    """Builds a 100% all-quad phalanx tube + 4-quad disk cap strictly over the digit's own isolated surface."""
    surf, v_sub, t_sub, _ = extract_submesh_surface(hp_v, hp_tri, hp_n, digit.tri_mask)
    axis = unit_vectors(digit.tip_pos - digit.base_center)
    length = float(np.linalg.norm(digit.tip_pos - digit.base_center))
    dorsal = digit.dorsal_dir - float(np.dot(digit.dorsal_dir, axis)) * axis
    e_u = unit_vectors(dorsal)
    e_v = unit_vectors(np.cross(axis, e_u))

    fracs = (0.24, 0.44, 0.64, 0.80, 0.91) if is_hand else (0.28, 0.52, 0.74, 0.88)
    rings: list[np.ndarray] = []
    for fi, frac in enumerate(fracs):
        orig = digit.base_center + float(frac * length) * axis
        try:
            rk = extract_oriented_cross_section_ring(v_sub, t_sub, surf, orig, axis, e_u, n_ring)
        except ValueError:
            ang = np.linspace(0.0, 2.0 * np.pi, n_ring, endpoint=False)
            rad_est = max(0.0045 * (1.0 - 0.35 * frac), 0.0020)
            guess = orig[None, :] + rad_est * (np.cos(ang)[:, None] * e_u[None, :] + np.sin(ang)[:, None] * e_v[None, :])
            rk, _ = surf.project(guess, hint_normals=unit_vectors(guess - orig[None, :]))
        rc_k = rk.mean(axis=0)
        rel_k = rk - rc_k[None, :]
        rel_k_p = rel_k - (rel_k @ axis)[:, None] * axis[None, :]
        r_len = np.linalg.norm(rel_k_p, axis=1)
        too_thin = r_len < 0.0008
        if np.any(too_thin):
            rk[too_thin] = rc_k[None, :] + 0.0008 * unit_vectors(rel_k_p[too_thin])
        if not orient_ccw_in_frame(rk, rk.mean(0), e_u, e_v):
            rk = rk[::-1].copy()
        if rings:
            rk = _align_ring_phase(rings[-1], rk)
        rings.append(rk)

    step_back = min(0.14 * length, 0.0040 if is_hand else 0.0020)
    knuckle = _build_oriented_step_up_collar(
        surf, rings[0], -axis, step_dist=step_back, v_sub=None, t_sub=None
    )
    k_v = knuckle["v"]
    k_f = knuckle["f"][:, [0, 3, 2, 1]].copy()  # flip winding since collar grew along -axis

    # Assemble tube quads across rings[0 .. -1].
    n_r = len(rings)
    v_tube = np.vstack(rings)
    q_tube = []
    for r_i in range(n_r - 1):
        b0, b1 = r_i * n_ring, (r_i + 1) * n_ring
        for k in range(n_ring):
            kn = (k + 1) % n_ring
            q_tube.append([b0 + k, b0 + kn, b1 + kn, b1 + k])

    # Cap fingertip / toe-tip with 100% all-quad disk cap (4 quads for 8-port ring).
    apex_off = digit.tip_pos - rings[-1].mean(axis=0)
    if float(np.dot(apex_off, axis)) < 0.0015:
        apex_off = 0.003 * axis
    cap = build_all_quad_disk_cap(rings[-1], apex_off, surf=surf)
    cap_remap = np.full(len(cap["v"]), -1, dtype=np.int32)
    last_base = (n_r - 1) * n_ring
    cap_remap[cap["port_ids"]] = np.arange(last_base, last_base + n_ring, dtype=np.int32)
    extra = []
    cursor = len(v_tube)
    for i in range(len(cap["v"])):
        if cap_remap[i] < 0:
            cap_remap[i] = cursor
            extra.append(cap["v"][i])
            cursor += 1

    v_tc = np.vstack([v_tube, np.asarray(extra, dtype=np.float64)]) if extra else v_tube
    f_tc = np.vstack([np.asarray(q_tube, dtype=np.int32), cap_remap[cap["f"]]])

    # Weld knuckle collar (k_v, k_f) onto tube rings[0] (indices 0..n_ring-1) with matching winding.
    k_tree = cKDTree(v_tc[:n_ring])
    _, k_match = k_tree.query(k_v[knuckle["prox_port_ids"]])
    k_remap = np.full(len(k_v), -1, dtype=np.int32)
    k_remap[knuckle["prox_port_ids"]] = k_match.astype(np.int32)
    k_extra = []
    k_cur = len(v_tc)
    for i in range(len(k_v)):
        if k_remap[i] < 0:
            k_remap[i] = k_cur
            k_extra.append(k_v[i])
            k_cur += 1
    v_all = np.vstack([v_tc, np.asarray(k_extra, dtype=np.float64)]) if k_extra else v_tc
    kf_m = k_remap[k_f]
    tc_edges = {(q[k], q[(k + 1) % 4]) for q in f_tc.tolist() for k in range(4)}
    same = sum(1 for q in kf_m.tolist() for k in range(4) if (q[k], q[(k + 1) % 4]) in tc_edges)
    opp = sum(1 for q in kf_m.tolist() for k in range(4) if (q[(k + 1) % 4], q[k]) in tc_edges)
    if same > opp:
        kf_m = kf_m[:, [0, 3, 2, 1]].copy()
    f_all = np.vstack([f_tc, kf_m])

    # Verify outward CCW winding on tube + cap + knuckle consistently.
    c_mid = v_all.mean(axis=0)
    fn = np.cross(v_all[f_all[:, 1]] - v_all[f_all[:, 0]], v_all[f_all[:, 2]] - v_all[f_all[:, 0]])
    fc = v_all[f_all].mean(axis=1) - c_mid[None, :]
    if float(np.mean(np.sum(fn * fc, axis=1))) < 0.0:
        f_all = f_all[:, [0, 3, 2, 1]].copy()

    base_port_ids = k_remap[knuckle["outer_port_ids"]].astype(np.int32)
    return {
        "name": digit.name,
        "v": v_all,
        "f": f_all,
        "base_port_ids": base_port_ids,
        "base_ports_3d": v_all[base_port_ids].copy(),
        "axis": axis,
    }


def _weld_port_locked_manifold_with_digits(
    pq_v: np.ndarray,
    pq_f: np.ndarray,
    prox_ring_3d: np.ndarray,
    digits_built: list[dict[str, Any]],
) -> dict[str, Any]:
    """Welds the port-locked palm/foot manifold to all 5 isolated digit meshes by exact port bijection."""
    verts_list = [pq_v.copy()]
    faces_list = [pq_f.copy()]
    cursor = len(pq_v)

    field_dir_edges: set[tuple[int, int]] = set()
    for q in pq_f.tolist():
        for k in range(4):
            field_dir_edges.add((q[k], q[(k + 1) % 4]))

    pq_tree = cKDTree(pq_v)
    _, prox_ids = pq_tree.query(prox_ring_3d)
    digit_v_ranges: dict[str, tuple[int, int]] = {}

    for d_mesh in digits_built:
        dv = d_mesh["v"]
        df = d_mesh["f"].copy()
        bp = d_mesh["base_port_ids"]
        dists, matched = pq_tree.query(dv[bp])
        if float(np.max(dists)) > 1.0e-4:
            raise ValueError(
                f"Digit {d_mesh['name']} port drift {float(np.max(dists)):.6f}m exceeds 0.1 mm weld lock"
            )
        remap = np.full(len(dv), -1, dtype=np.int32)
        remap[bp] = matched.astype(np.int32)
        start_c = cursor
        extra = []
        for i in range(len(dv)):
            if remap[i] < 0:
                remap[i] = cursor
                extra.append(dv[i])
                cursor += 1
        if extra:
            verts_list.append(np.asarray(extra, dtype=np.float64))
        df_mapped = remap[df]

        # Match winding across the welded port loop (adjacent faces must traverse shared edges oppositely).
        same = 0
        opp = 0
        for q in df_mapped.tolist():
            for k in range(4):
                a, b = q[k], q[(k + 1) % 4]
                if (a, b) in field_dir_edges:
                    same += 1
                elif (b, a) in field_dir_edges:
                    opp += 1
        if same > opp:
            df_mapped = df_mapped[:, [0, 3, 2, 1]].copy()
        faces_list.append(df_mapped)
        digit_v_ranges[d_mesh["name"]] = (start_c, cursor)

    v_out = np.vstack(verts_list)
    f_out = np.vstack(faces_list)
    return {
        "v": v_out,
        "f": f_out,
        "prox_port_ids": np.asarray(prox_ids, dtype=np.int32),
        "prox_ports_3d": v_out[prox_ids].copy(),
        "digit_v_ranges": digit_v_ranges,
        "digit_meshes": digits_built,
    }


def build_extremity_l(
    hp_v: np.ndarray,
    hp_tri: np.ndarray,
    hp_n: np.ndarray,
    extremity_tri_mask: np.ndarray,
    prox_ring_3d: np.ndarray,
    prox_axis_outward: np.ndarray,
    digits: list[DigitSpec],
    *,
    digit_ring_count: int = 8,
    is_hand: bool = True,
    target_manifold_quads: int = 240,
) -> dict[str, Any]:
    """Builds a 100% all-quad hand or foot with 5 unwebbed isolated digits welded to a port-locked palm/foot."""
    digits_built = [
        _build_isolated_digit_quads(
            hp_v, hp_tri, hp_n, dig, n_ring=digit_ring_count, is_hand=is_hand
        )
        for dig in digits
    ]

    # Isolate the palm / midfoot triangle surface strictly between a 16->32 step-up collar and the 5 digit bases.
    ext_surf, v_ext, t_ext, _ = extract_submesh_surface(hp_v, hp_tri, hp_n, extremity_tri_mask)
    axis_p = unit_vectors(prox_axis_outward)
    collar = _build_oriented_step_up_collar(
        ext_surf, prox_ring_3d, axis_p, step_dist=0.012 if is_hand else 0.012, v_sub=v_ext, t_sub=t_ext
    )
    collar_outer = collar["outer_ports_3d"]
    c_p = collar_outer.mean(axis=0)
    phi_prox = (v_ext - c_p[None, :]) @ axis_p
    v_clip, t_clip = clip_mesh_by_scalar_field(v_ext, t_ext, phi_prox)

    hp_tree = cKDTree(hp_v)
    for d_mesh, dig in zip(digits_built, digits, strict=True):
        c_d = d_mesh["base_ports_3d"].mean(axis=0)
        ax_d = d_mesh["axis"]
        rad_d = float(np.max(np.linalg.norm(d_mesh["base_ports_3d"] - c_d[None, :], axis=1)))
        rel = v_clip - c_d[None, :]
        along = rel @ ax_d
        perp = np.linalg.norm(rel - along[:, None] * ax_d[None, :], axis=1)
        _, hp_idx = hp_tree.query(v_clip)
        is_this_digit = dig.vert_mask[hp_idx]
        in_cut = is_this_digit | ((perp < rad_d * 1.02) & (along > 0.0))
        phi_d = np.where(in_cut, -along, 1.0)
        v_clip, t_clip = clip_mesh_by_scalar_field(v_clip, t_clip, phi_d)

    v_clip, t_clip = compact_largest_component(v_clip, t_clip)
    target_loops = [collar_outer] + [dm["base_ports_3d"] for dm in digits_built]
    v_clip, t_clip = keep_only_target_boundary_loops(v_clip, t_clip, target_loops, surf=ext_surf)
    v_clip, t_clip = regularize_clipped_borders(v_clip, t_clip, target_loops)

    locked_loops = [{"ports": lp, "closed": True} for lp in target_loops]
    last_err: Exception | None = None
    pq = None
    attempts_cfg = (
        (min(target_manifold_quads, 200), 0.40, 20, 0.35),
        (130, 0.30, 26, 0.45),
        (88, 0.20, 32, 0.55),
        (64, 0.15, 36, 0.65),
    )
    for tq, adap, sm, rmin in attempts_cfg:
        try:
            pq = solve_port_locked_quads(
                v_clip,
                t_clip,
                locked_loops=locked_loops,
                target_quads=int(tq),
                mirror_x=False,
                use_angle=False,
                adaptivity=adap,
                smoothing=sm,
                attempts=4,
                remesh_min_mult=rmin,
            )
            break
        except Exception as exc:
            last_err = exc
    if pq is None:
        raise RuntimeError(f"Failed port-locked extremity manifold: {last_err}") from last_err

    # Weld using exact pq.loop_port_vids bijection so 0 seam edges are ever dropped.
    verts_list = [pq.vertices.copy()]
    faces_list = [pq.quads.copy()]
    cursor = len(pq.vertices)
    field_dir_edges = {(q[k], q[(k + 1) % 4]) for q in pq.quads.tolist() for k in range(4)}

    collar_field_vids = pq.loop_port_vids[0]
    digit_field_vids_list = pq.loop_port_vids[1:]

    def _attach_patch_by_ports(pv: np.ndarray, pf: np.ndarray, local_port_ids: np.ndarray, field_port_vids: np.ndarray) -> np.ndarray:
        nonlocal cursor
        remap = np.full(len(pv), -1, dtype=np.int32)
        for loc, fvid in zip(local_port_ids.tolist(), field_port_vids.tolist(), strict=True):
            remap[int(loc)] = int(fvid)
        extra = []
        for i in range(len(pv)):
            if remap[i] < 0:
                remap[i] = cursor
                extra.append(pv[i])
                cursor += 1
        if extra:
            verts_list.append(np.asarray(extra, dtype=np.float64))
        pf_m = remap[pf]
        same = sum(1 for q in pf_m.tolist() for k in range(4) if (q[k], q[(k + 1) % 4]) in field_dir_edges)
        opp = sum(1 for q in pf_m.tolist() for k in range(4) if (q[(k + 1) % 4], q[k]) in field_dir_edges)
        if same > opp:
            pf_m = pf_m[:, [0, 3, 2, 1]].copy()
        faces_list.append(pf_m)
        field_dir_edges.update((q[k], q[(k + 1) % 4]) for q in pf_m.tolist() for k in range(4))
        return remap

    digit_v_ranges: dict[str, tuple[int, int]] = {}
    for d_mesh, f_vids in zip(digits_built, digit_field_vids_list, strict=True):
        s0 = cursor
        _attach_patch_by_ports(d_mesh["v"], d_mesh["f"], d_mesh["base_port_ids"], f_vids)
        digit_v_ranges[d_mesh["name"]] = (s0, cursor)

    collar_remap = _attach_patch_by_ports(collar["v"], collar["f"], collar["outer_port_ids"], collar_field_vids)
    v_final = np.vstack(verts_list)
    f_final = np.vstack(faces_list)
    prox_ids_final = collar_remap[collar["prox_port_ids"]].astype(np.int32)
    return {
        "v": v_final,
        "f": f_final,
        "prox_port_ids": prox_ids_final,
        "prox_ports_3d": v_final[prox_ids_final].copy(),
        "digit_v_ranges": digit_v_ranges,
        "digit_meshes": digits_built,
    }
