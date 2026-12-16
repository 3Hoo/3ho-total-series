"""Full partitioned zero-master all-quad TotalBody retopology engine."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.spatial import cKDTree

from total_body.contracts import RingCountsSpec
from total_body.extremities import build_extremity_l
from total_body.joint_loops import (
    build_bilateral_joint_bands_l,
    build_limb_shaft_quads,
    extract_oriented_cross_section_ring,
    extract_submesh_surface,
    keep_only_target_boundary_loops,
)
from total_body.landmarks import BodyLandmarks, extract_body_landmarks
from total_body.sculpt_ingest import IngestedBodySculpt
from total_core.geometry import (
    REFLECT_X,
    HighPolySurface,
    audit_manifold_topology,
    build_step_up_socket_collar,
    clean_quad_topology,
    clip_mesh_by_scalar_field,
    compact_largest_component,
    regularize_clipped_borders,
    symmetrize_closed_loop_x,
    unit_vectors,
)
from total_core.port_quad import solve_port_locked_quads
from total_core.sockets import measure_socket_drift_mm


@dataclass
class BodyRetopoResult:
    v: np.ndarray
    f: np.ndarray
    neck_socket_ids: np.ndarray
    neck_socket_coords: np.ndarray
    joint_rings: dict[str, np.ndarray]
    part_labels: np.ndarray
    landmarks: BodyLandmarks
    topology_report: dict[str, Any]
    surface_metrics: dict[str, float]
    digit_separation: dict[str, Any]
    max_port_drift_m: float


def _mirror_patch_x(v: np.ndarray, f: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return (v * REFLECT_X).copy(), f[:, [0, 3, 2, 1]].copy()


def _solve_torso_pelvis_quads(
    sculpt: IngestedBodySculpt,
    landmarks: BodyLandmarks,
    neck_collar: dict[str, Any],
    shoulder_l: dict[str, Any],
    hip_l: dict[str, Any],
    *,
    mirror_x: bool = True,
    target_quads: int = 1600,
) -> tuple[np.ndarray, np.ndarray, float]:
    """Solves the 5-boundary torso-pelvis patch (neck collar + bilateral shoulders + bilateral hips)."""
    v_hp = sculpt.hp_v
    t_hp = sculpt.hp_tri

    neck_outer = neck_collar["outer_ports_3d"]
    sh_l_prox = shoulder_l["prox_ports_3d"]
    sh_r_prox = sh_l_prox * REFLECT_X
    hip_l_prox = hip_l["prox_ports_3d"]
    hip_r_prox = hip_l_prox * REFLECT_X

    # Clip strictly below the neck collar outer plane.
    cxy = neck_collar["center_xy"]
    dy_n = neck_outer[:, 1] - cxy[1]
    coef_n, *_ = np.linalg.lstsq(np.c_[np.ones(len(neck_outer)), dy_n], neck_outer[:, 2], rcond=None)
    phi_neck = (coef_n[0] + coef_n[1] * (v_hp[:, 1] - cxy[1])) - v_hp[:, 2]
    v_t, t_t = clip_mesh_by_scalar_field(v_hp, t_hp, phi_neck)

    # Clip off left & right arms at shoulder proximal planes (localized to arm X/Z region).
    sh_c_l = sh_l_prox.mean(axis=0)
    sh_ax_l = landmarks.joint_frames_l["shoulder"]["axis"]
    sh_c_r = sh_c_l * REFLECT_X
    sh_ax_r = sh_ax_l * REFLECT_X

    def _local_limb_clip(v_in: np.ndarray, t_in: np.ndarray, c_pt: np.ndarray, ax_out: np.ndarray, side_sign: float, z_min: float, z_max: float):
        rel = v_in - c_pt[None, :]
        along = rel @ unit_vectors(ax_out)
        in_zone = (v_in[:, 0] * side_sign > 0.02) & (v_in[:, 2] >= z_min) & (v_in[:, 2] <= z_max)
        # Also remove entire limb beyond the joint by geodesic/spatial side check.
        phi = np.where(in_zone | (along > 0.045), -along, 1.0)
        return clip_mesh_by_scalar_field(v_in, t_in, phi)

    # Use geodesic arm/leg vertex masks to build crisp trunk clipping fields without touching hips from hands!
    arm_l_v = landmarks.region_vert_masks["arm_l"]
    arm_r_v = landmarks.region_vert_masks["arm_r"]
    leg_l_v = landmarks.region_vert_masks["leg_l"]
    leg_r_v = landmarks.region_vert_masks["leg_r"]

    # Map vertex masks onto current clipped mesh via nearest vertex in original hp_v.
    hp_tree = cKDTree(v_hp)

    def _clip_limb_by_mask(v_in: np.ndarray, t_in: np.ndarray, v_mask_orig: np.ndarray, c_pt: np.ndarray, ax_out: np.ndarray):
        _, idx = hp_tree.query(v_in)
        is_limb = v_mask_orig[idx]
        along = (v_in - c_pt[None, :]) @ unit_vectors(ax_out)
        # Vertices on the limb side beyond the proximal ring are negative; trunk stays positive.
        near_ring = np.linalg.norm(v_in - c_pt[None, :], axis=1) < 0.14
        phi = np.where(is_limb | (near_ring & (along > 0.0)), -along, 1.0)
        # Ensure distal limb vertices far past c_pt are strictly negative even if limb curves back.
        phi = np.where(is_limb & (along > 0.02), -np.maximum(along, 0.02), phi)
        return clip_mesh_by_scalar_field(v_in, t_in, phi)

    v_t, t_t = _clip_limb_by_mask(v_t, t_t, arm_l_v, sh_c_l, sh_ax_l)
    v_t, t_t = _clip_limb_by_mask(v_t, t_t, arm_r_v, sh_c_r, sh_ax_r)

    hip_c_l = hip_l_prox.mean(axis=0)
    hip_ax_l = landmarks.joint_frames_l["hip"]["axis"]
    hip_c_r = hip_c_l * REFLECT_X
    hip_ax_r = hip_ax_l * REFLECT_X
    v_t, t_t = _clip_limb_by_mask(v_t, t_t, leg_l_v, hip_c_l, hip_ax_l)
    v_t, t_t = _clip_limb_by_mask(v_t, t_t, leg_r_v, hip_c_r, hip_ax_r)

    v_t, t_t = compact_largest_component(v_t, t_t)
    target_loops = [neck_outer, sh_l_prox, sh_r_prox, hip_l_prox, hip_r_prox]
    full_surf = HighPolySurface(v_hp, t_hp, sculpt.hp_n)
    v_t, t_t = keep_only_target_boundary_loops(v_t, t_t, target_loops, surf=full_surf)
    v_t, t_t = regularize_clipped_borders(v_t, t_t, target_loops)

    locked_loops = [{"ports": lp, "closed": True} for lp in target_loops]
    try:
        pq = solve_port_locked_quads(
            v_t,
            t_t,
            locked_loops=locked_loops,
            target_quads=target_quads,
            mirror_x=mirror_x,
            use_angle=False,
            adaptivity=0.62,
            smoothing=24,
            attempts=4,
        )
        return pq.vertices, pq.quads, float(pq.max_port_drift)
    except Exception:
        # Fallback per plan: split cleanly along a horizontal locked waist loop into upper_torso + pelvis_girdle.
        waist_z = float(landmarks.bone_heads["spine_01"][2])
        n_waist = len(neck_outer)
        trunk_surf = HighPolySurface(v_t, t_t)
        waist_ring = extract_oriented_cross_section_ring(
            v_t,
            t_t,
            trunk_surf,
            np.array([0.0, float(landmarks.bone_heads["spine_01"][1]), waist_z]),
            np.array([0.0, 0.0, 1.0]),
            np.array([0.0, -1.0, 0.0]),
            n_waist,
        )
        if mirror_x:
            waist_ring = symmetrize_closed_loop_x(waist_ring, 0, n_waist // 2)

        v_up, t_up = clip_mesh_by_scalar_field(v_t, t_t, v_t[:, 2] - waist_z)
        v_up, t_up = compact_largest_component(v_up, t_up)
        up_loops = [neck_outer, sh_l_prox, sh_r_prox, waist_ring]
        v_up, t_up = keep_only_target_boundary_loops(v_up, t_up, up_loops, surf=full_surf)
        v_up, t_up = regularize_clipped_borders(v_up, t_up, up_loops)
        pq_up = solve_port_locked_quads(
            v_up,
            t_up,
            locked_loops=[{"ports": lp, "closed": True} for lp in up_loops],
            target_quads=int(target_quads * 0.62),
            mirror_x=mirror_x,
            use_angle=False,
            adaptivity=0.60,
            smoothing=24,
            attempts=4,
        )

        v_lo, t_lo = clip_mesh_by_scalar_field(v_t, t_t, waist_z - v_t[:, 2])
        v_lo, t_lo = compact_largest_component(v_lo, t_lo)
        lo_loops = [waist_ring, hip_l_prox, hip_r_prox]
        v_lo, t_lo = keep_only_target_boundary_loops(v_lo, t_lo, lo_loops, surf=full_surf)
        v_lo, t_lo = regularize_clipped_borders(v_lo, t_lo, lo_loops)
        pq_lo = solve_port_locked_quads(
            v_lo,
            t_lo,
            locked_loops=[{"ports": lp, "closed": True} for lp in lo_loops],
            target_quads=int(target_quads * 0.38),
            mirror_x=mirror_x,
            use_angle=False,
            adaptivity=0.60,
            smoothing=24,
            attempts=4,
        )

        v_comb, f_comb = _weld_patch_list(
            [(pq_up.vertices, pq_up.quads), (pq_lo.vertices, pq_lo.quads)],
            tol=2.0e-4,
        )
        return v_comb, f_comb, max(float(pq_up.max_port_drift), float(pq_lo.max_port_drift))


def _weld_patch_list(
    patches: list[tuple[np.ndarray, np.ndarray]],
    *,
    tol: float = 2.0e-4,
) -> tuple[np.ndarray, np.ndarray]:
    """Welds an ordered list of all-quad patches along shared boundary vertices while ensuring consistent winding."""
    v_acc = patches[0][0].copy()
    f_acc = patches[0][1].copy()

    def _dir_edges(faces: np.ndarray) -> set[tuple[int, int]]:
        s: set[tuple[int, int]] = set()
        for q in faces.tolist():
            for k in range(4):
                s.add((q[k], q[(k + 1) % 4]))
        return s

    acc_edges = _dir_edges(f_acc)
    for pv, pf in patches[1:]:
        tree = cKDTree(v_acc)
        dists, idx = tree.query(pv)
        remap = np.full(len(pv), -1, dtype=np.int32)
        extra: list[np.ndarray] = []
        cursor = len(v_acc)
        for i in range(len(pv)):
            if float(dists[i]) <= tol:
                remap[i] = int(idx[i])
            else:
                remap[i] = cursor
                extra.append(pv[i])
                cursor += 1
        if extra:
            v_acc = np.vstack([v_acc, np.asarray(extra, dtype=np.float64)])
        pf_m = remap[pf]

        same = 0
        opp = 0
        for q in pf_m.tolist():
            for k in range(4):
                a, b = q[k], q[(k + 1) % 4]
                if (a, b) in acc_edges:
                    same += 1
                elif (b, a) in acc_edges:
                    opp += 1
        if same > opp:
            pf_m = pf_m[:, [0, 3, 2, 1]].copy()
        f_acc = np.vstack([f_acc, pf_m])
        acc_edges.update(_dir_edges(pf_m))

    return v_acc, f_acc


def _orient_manifold_quads_consistently(v: np.ndarray, f: np.ndarray) -> np.ndarray:
    """Propagates consistent outward CCW orientation across all faces of a connected 2-manifold quad mesh."""
    f_out = np.asarray(f, dtype=np.int32).copy()
    edge_faces: dict[tuple[int, int], list[tuple[int, int, int]]] = {}
    for fi, q in enumerate(f_out.tolist()):
        for k in range(4):
            a, b = q[k], q[(k + 1) % 4]
            key = (a, b) if a < b else (b, a)
            edge_faces.setdefault(key, []).append((fi, a, b))

    adj: list[list[tuple[int, bool]]] = [[] for _ in range(len(f_out))]
    for uses in edge_faces.values():
        if len(uses) == 2:
            (f0, a0, b0), (f1, a1, b1) = uses
            same_dir = (a0 == a1 and b0 == b1)
            adj[f0].append((f1, same_dir))
            adj[f1].append((f0, same_dir))

    visited = np.zeros(len(f_out), dtype=bool)
    flipped = np.zeros(len(f_out), dtype=bool)
    for start in range(len(f_out)):
        if visited[start]:
            continue
        visited[start] = True
        queue = [start]
        q_i = 0
        while q_i < len(queue):
            cur = queue[q_i]
            q_i += 1
            for nb, same_dir in adj[cur]:
                if not visited[nb]:
                    visited[nb] = True
                    flipped[nb] = (not flipped[cur]) if same_dir else flipped[cur]
                    queue.append(nb)

    if np.any(flipped):
        f_out[flipped] = f_out[flipped][:, [0, 3, 2, 1]]

    c_body = v.mean(axis=0)
    t0 = f_out[:, [0, 1, 2]]
    t1 = f_out[:, [0, 2, 3]]
    vol6 = float(
        np.sum(np.einsum("ij,ij->i", v[t0[:, 0]] - c_body, np.cross(v[t0[:, 1]] - c_body, v[t0[:, 2]] - c_body)))
        + np.sum(np.einsum("ij,ij->i", v[t1[:, 0]] - c_body, np.cross(v[t1[:, 1]] - c_body, v[t1[:, 2]] - c_body)))
    )
    if vol6 < 0.0:
        f_out = f_out[:, [0, 3, 2, 1]].copy()
    return f_out


def _seg_tri_intersect(p0: np.ndarray, p1: np.ndarray, t0: np.ndarray, t1: np.ndarray, t2: np.ndarray) -> bool:
    d = p1 - p0
    e1 = t1 - t0
    e2 = t2 - t0
    scale3 = max(float(np.linalg.norm(e1) * np.linalg.norm(e2) * np.linalg.norm(d)), 1.0e-30)
    h = np.cross(d, e2)
    a = float(np.dot(e1, h))
    if abs(a) < 1.0e-10 * scale3:
        return False
    f_inv = 1.0 / a
    s = p0 - t0
    u = f_inv * float(np.dot(s, h))
    if u < -1.0e-6 or u > 1.0 + 1.0e-6:
        return False
    q = np.cross(s, e1)
    v_b = f_inv * float(np.dot(d, q))
    if v_b < -1.0e-6 or u + v_b > 1.0 + 1.0e-6:
        return False
    t = f_inv * float(np.dot(e2, q))
    return -1.0e-6 <= t <= 1.0 + 1.0e-6


def _tri_tri_intersect(v: np.ndarray, ta: tuple[int, int, int], tb: tuple[int, int, int]) -> bool:
    a0, a1, a2 = v[ta[0]], v[ta[1]], v[ta[2]]
    b0, b1, b2 = v[tb[0]], v[tb[1]], v[tb[2]]
    pad = 1.5e-4
    if (
        max(a0[0], a1[0], a2[0]) + pad < min(b0[0], b1[0], b2[0])
        or min(a0[0], a1[0], a2[0]) - pad > max(b0[0], b1[0], b2[0])
        or max(a0[1], a1[1], a2[1]) + pad < min(b0[1], b1[1], b2[1])
        or min(a0[1], a1[1], a2[1]) - pad > max(b0[1], b1[1], b2[1])
        or max(a0[2], a1[2], a2[2]) + pad < min(b0[2], b1[2], b2[2])
        or min(a0[2], a1[2], a2[2]) - pad > max(b0[2], b1[2], b2[2])
    ):
        return False
    # Check float32-rounded copy as well so glTF export quantization never introduces a grazing overlap.
    for coords in (v, v.astype(np.float32).astype(np.float64)):
        ca0, ca1, ca2 = coords[ta[0]], coords[ta[1]], coords[ta[2]]
        cb0, cb1, cb2 = coords[tb[0]], coords[tb[1]], coords[tb[2]]
        for p0, p1 in ((ca0, ca1), (ca1, ca2), (ca2, ca0)):
            if _seg_tri_intersect(p0, p1, cb0, cb1, cb2):
                return True
        for p0, p1 in ((cb0, cb1), (cb1, cb2), (cb2, cb0)):
            if _seg_tri_intersect(p0, p1, ca0, ca1, ca2):
                return True
    return False


def _tri_tri_intersect_batch(v: np.ndarray, ta: np.ndarray, tb: np.ndarray) -> np.ndarray:
    """Vectorized exact Möller-Trumbore triangle-triangle intersection over float64 and float32-quantized coords."""
    if len(ta) == 0:
        return np.zeros(0, dtype=bool)
    hit = np.zeros(len(ta), dtype=bool)
    for coords in (v, v.astype(np.float32).astype(np.float64)):
        A = coords[ta]
        B = coords[tb]
        for P, Q in ((A, B), (B, A)):
            t0, t1, t2 = Q[:, 0], Q[:, 1], Q[:, 2]
            e1 = t1 - t0
            e2 = t2 - t0
            ne1 = np.linalg.norm(e1, axis=1)
            ne2 = np.linalg.norm(e2, axis=1)
            for e_i, e_j in ((0, 1), (1, 2), (2, 0)):
                p0 = P[:, e_i]
                d = P[:, e_j] - p0
                nd = np.linalg.norm(d, axis=1)
                scale3 = np.maximum(ne1 * ne2 * nd, 1.0e-30)
                h = np.cross(d, e2)
                a = np.einsum("ij,ij->i", e1, h)
                ok = np.abs(a) >= 1.0e-10 * scale3
                safe_a = np.where(ok, a, 1.0)
                f_inv = 1.0 / safe_a
                s = p0 - t0
                u = f_inv * np.einsum("ij,ij->i", s, h)
                ok &= (u >= -1.0e-6) & (u <= 1.0 + 1.0e-6)
                q = np.cross(s, e1)
                vb = f_inv * np.einsum("ij,ij->i", d, q)
                ok &= (vb >= -1.0e-6) & (u + vb <= 1.0 + 1.0e-6)
                t = f_inv * np.einsum("ij,ij->i", e2, q)
                ok &= (t >= -1.0e-6) & (t <= 1.0 + 1.0e-6)
                hit |= ok
    return hit


def _resolve_rest_self_intersections(
    v: np.ndarray,
    f: np.ndarray,
    locked_ids: np.ndarray,
    *,
    max_iters: int = 260,
    strict_nonincident: bool = True,
) -> np.ndarray:
    """Resolves rest-pose self-intersections across all 4 quad-envelope triangles (vectorized exact epsilon=0)."""
    v_cur = v.copy()
    n_v = len(v_cur)
    locked = np.zeros(n_v, dtype=bool)
    locked[locked_ids] = True

    adj1 = [{i} for i in range(n_v)]
    quad_adj1 = [{i} for i in range(n_v)]
    tris: list[tuple[int, int, int]] = []
    tri_quad: list[int] = []
    for qi, q in enumerate(f.tolist()):
        for a in q:
            for b in q:
                quad_adj1[a].add(b)
        for k in range(4):
            a, b = q[k], q[(k + 1) % 4]
            adj1[a].add(b)
            adj1[b].add(a)
        for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3]), (q[0], q[1], q[3]), (q[1], q[2], q[3])):
            tris.append(t)
            tri_quad.append(qi)

    quad_adj2 = [set(quad_adj1[i]) for i in range(n_v)]
    for i in range(n_v):
        for nb in list(quad_adj1[i]):
            quad_adj2[i].update(quad_adj1[nb])

    adj2 = [set(adj1[i]) for i in range(n_v)]
    for i in range(n_v):
        for nb in list(adj1[i]):
            adj2[i].update(adj1[nb])
    adj3 = [set(adj2[i]) for i in range(n_v)]
    for i in range(n_v):
        for nb in list(adj2[i]):
            adj3[i].update(adj1[nb])

    edges = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 3]], f[:, [3, 0]]])
    edges = np.unique(np.sort(edges, axis=1), axis=0)
    t_arr = np.asarray(tris, dtype=np.int32)
    tri_quad_arr = np.asarray(tri_quad, dtype=np.int32)

    for it in range(max_iters):
        t_pts = v_cur[t_arr]
        centers = t_pts.mean(axis=1)
        radii = np.max(np.linalg.norm(t_pts - centers[:, None, :], axis=2), axis=1)
        bb_min = t_pts.min(axis=1)
        bb_max = t_pts.max(axis=1)
        search_r = 2.0 * float(np.max(radii)) + 1.5e-4
        tree = cKDTree(centers)
        pairs_arr = tree.query_pairs(r=search_r, output_type="ndarray")
        if len(pairs_arr) == 0:
            break
        pi = pairs_arr[:, 0]
        pj = pairs_arr[:, 1]
        ov = (
            (tri_quad_arr[pi] != tri_quad_arr[pj])
            & (np.linalg.norm(centers[pi] - centers[pj], axis=1) <= radii[pi] + radii[pj] + 1.5e-4)
            & (bb_max[pi, 0] + 1.5e-4 >= bb_min[pj, 0]) & (bb_min[pi, 0] - 1.5e-4 <= bb_max[pj, 0])
            & (bb_max[pi, 1] + 1.5e-4 >= bb_min[pj, 1]) & (bb_min[pi, 1] - 1.5e-4 <= bb_max[pj, 1])
            & (bb_max[pi, 2] + 1.5e-4 >= bb_min[pj, 2]) & (bb_min[pi, 2] - 1.5e-4 <= bb_max[pj, 2])
        )
        cand = pairs_arr[ov]
        if len(cand) == 0:
            break
        ta_c = t_arr[cand[:, 0]]
        tb_c = t_arr[cand[:, 1]]
        no_share = ~np.any(ta_c[:, :, None] == tb_c[:, None, :], axis=(1, 2))
        cand = cand[no_share]
        if len(cand) == 0:
            break
        hit_mask = _tri_tri_intersect_batch(v_cur, t_arr[cand[:, 0]], t_arr[cand[:, 1]])
        hit_pairs = cand[hit_mask]
        if len(hit_pairs) == 0:
            break

        local_fold: set[int] = set()
        distant_verts: set[int] = set()
        push = np.zeros_like(v_cur)
        push_cnt = np.zeros(n_v, dtype=np.float64)
        for ti, tj in hit_pairs.tolist():
            ca, cb = tris[ti], tris[tj]
            if not strict_nonincident and any(b in quad_adj2[a] for a in ca for b in cb):
                continue
            is_local = strict_nonincident and any(b in adj3[a] for a in ca for b in cb)
            if is_local:
                local_fold.update(ca)
                local_fold.update(cb)
                if it >= 35:
                    sep = unit_vectors(centers[ti] - centers[tj])
                    for u in ca:
                        push[u] += 0.00020 * sep
                        push_cnt[u] += 1.0
                    for u in cb:
                        push[u] -= 0.00020 * sep
                        push_cnt[u] += 1.0
            else:
                distant_verts.update(ca)
                distant_verts.update(cb)
                sep = unit_vectors(centers[ti] - centers[tj])
                for u in ca:
                    push[u] += 0.00075 * sep
                    push_cnt[u] += 1.0
                for u in cb:
                    push[u] -= 0.00075 * sep
                    push_cnt[u] += 1.0

        if not local_fold and not distant_verts:
            break

        local_mask = np.zeros(n_v, dtype=bool)
        distant_mask = np.zeros(n_v, dtype=bool)
        ring1_mask = np.zeros(n_v, dtype=bool)
        for u in distant_verts:
            if not locked[u]:
                distant_mask[u] = True
            for nb in adj1[u]:
                if not locked[nb] and nb not in distant_verts and nb not in local_fold:
                    ring1_mask[nb] = True
        for u in local_fold:
            if not locked[u] and u not in distant_verts:
                local_mask[u] = True
            for nb in adj1[u]:
                if not locked[nb] and nb not in distant_verts and nb not in local_fold:
                    ring1_mask[nb] = True

        has_push = (distant_mask | local_mask) & (push_cnt > 0)
        if np.any(has_push):
            v_cur[has_push] += push[has_push] / push_cnt[has_push, None]

        acc = np.zeros_like(v_cur)
        deg = np.zeros(n_v, dtype=np.float64)
        np.add.at(acc, edges[:, 0], v_cur[edges[:, 1]])
        np.add.at(acc, edges[:, 1], v_cur[edges[:, 0]])
        np.add.at(deg, edges[:, 0], 1.0)
        np.add.at(deg, edges[:, 1], 1.0)
        avg = acc / np.maximum(deg[:, None], 1.0)
        if np.any(local_mask):
            v_cur[local_mask] = 0.45 * v_cur[local_mask] + 0.55 * avg[local_mask]
        if np.any(distant_mask):
            v_cur[distant_mask] = 0.86 * v_cur[distant_mask] + 0.14 * avg[distant_mask]
        if np.any(ring1_mask):
            v_cur[ring1_mask] = 0.82 * v_cur[ring1_mask] + 0.18 * avg[ring1_mask]

    return v_cur


def _surface_error_metrics(
    hp_v: np.ndarray,
    hp_tri: np.ndarray,
    hp_n: np.ndarray,
    lp_v: np.ndarray,
    lp_f: np.ndarray,
    bbox_diag_m: float,
) -> dict[str, float]:
    surf = HighPolySurface(hp_v, hp_tri, hp_n)
    tris = np.vstack([lp_f[:, [0, 1, 2]], lp_f[:, [0, 2, 3]]])
    a, b, c0 = lp_v[tris[:, 0]], lp_v[tris[:, 1]], lp_v[tris[:, 2]]
    area = np.linalg.norm(np.cross(b - a, c0 - a), axis=1)
    rng = np.random.default_rng(7)
    ix = rng.choice(len(tris), 24576, p=area / np.maximum(area.sum(), 1.0e-12))
    pts = np.einsum("ij,ijk->ik", rng.dirichlet(np.ones(3), len(ix)), lp_v[tris[ix]])
    proj, _ = surf.project(pts)
    dist = np.linalg.norm(proj - pts, axis=1)
    p95 = float(np.percentile(dist, 95))
    return {
        "mean_mm": float(dist.mean() * 1000.0),
        "p95_mm": float(p95 * 1000.0),
        "max_mm": float(dist.max() * 1000.0),
        "p95_over_D": float(p95 / max(bbox_diag_m, 1.0e-6)),
    }


def _audit_digit_separation(
    v_pre_unfold: np.ndarray,
    v_all: np.ndarray,
    f_all: np.ndarray,
    hand_l: dict[str, Any],
    foot_l: dict[str, Any],
) -> dict[str, Any]:
    """Audits final welded L+R digit topology for 0 inter-digit edges, positive clearance, and 0 intersections."""
    # Map each digit's free shaft vertices via exact pre-unfold coordinates (0.0 mm bijection after weld/clean),
    # then audit topology, clearance, and triangle intersections strictly on the final post-unfold (v_all, f_all).
    v_pre_tree = cKDTree(v_pre_unfold)
    mesh_edges: set[tuple[int, int]] = set()
    for q in f_all.tolist():
        for k in range(4):
            a, b = q[k], q[(k + 1) % 4]
            mesh_edges.add((a, b) if a < b else (b, a))

    def _check_group(ext: dict[str, Any], mirror_sign: float) -> dict[str, Any]:
        dmeshes = ext["digit_meshes"]
        scale_vec = np.array([mirror_sign, 1.0, 1.0], dtype=np.float64)
        digit_free_vids: list[set[int]] = []
        digit_tris: list[list[tuple[int, int, int]]] = []
        mapping_violations = 0
        for dm in dmeshes:
            vi = dm["v"] * scale_vec[None, :]
            bi = set(dm["base_port_ids"].tolist())
            free_pts = np.array([vi[k] for k in range(len(vi)) if k not in bi], dtype=np.float64)
            if len(free_pts) < 16:
                mapping_violations += 1
                digit_free_vids.append(set())
                digit_tris.append([])
                continue
            dists, mapped = v_pre_tree.query(free_pts)
            fset = {int(u) for d, u in zip(dists.tolist(), mapped.tolist()) if d < 1.0e-4}
            if float(np.max(dists)) >= 1.0e-4 or len(fset) != len(free_pts):
                mapping_violations += 1
            digit_free_vids.append(fset)
            d_tris: list[tuple[int, int, int]] = []
            for q in f_all.tolist():
                if all(u in fset for u in q):
                    d_tris.append((q[0], q[1], q[2]))
                    d_tris.append((q[0], q[2], q[3]))
            if len(d_tris) < 16:
                mapping_violations += 1
            digit_tris.append(d_tris)

        verified_digits = sum(
            1 for k in range(len(dmeshes)) if len(digit_free_vids[k]) >= 16 and len(digit_tris[k]) >= 16
        )
        min_gap_mm = 1.0e9
        inter_edges = 0
        inter_tris = 0
        gap_violations = 0
        pairs_measured = 0
        for i in range(len(dmeshes)):
            vi_ids = sorted(digit_free_vids[i])
            if len(vi_ids) < 16:
                continue
            ti_tree = cKDTree(v_all[vi_ids])
            for j in range(i + 1, len(dmeshes)):
                vj_ids = sorted(digit_free_vids[j])
                if len(vj_ids) < 16:
                    continue
                if digit_free_vids[i] & digit_free_vids[j]:
                    inter_edges += len(digit_free_vids[i] & digit_free_vids[j])
                for u in vi_ids:
                    for w in vj_ids:
                        key = (u, w) if u < w else (w, u)
                        if key in mesh_edges:
                            inter_edges += 1
                d_ij, _ = ti_tree.query(v_all[vj_ids])
                g_mm = float(np.min(d_ij) * 1000.0)
                pairs_measured += 1
                if g_mm < min_gap_mm:
                    min_gap_mm = g_mm
                if g_mm < 0.05:
                    gap_violations += 1
                for ta in digit_tris[i]:
                    for tb in digit_tris[j]:
                        if (ta[0] in tb) or (ta[1] in tb) or (ta[2] in tb):
                            continue
                        if _tri_tri_intersect(v_all, ta, tb):
                            inter_tris += 1

        if verified_digits != 5 or pairs_measured != 10 or not (0.05 <= min_gap_mm < 500.0):
            gap_violations += 1

        return {
            "digit_count": int(verified_digits),
            "pairs_measured": int(pairs_measured),
            "min_inter_digit_gap_mm": round(min_gap_mm, 3),
            "inter_digit_edges": int(inter_edges),
            "inter_digit_tri_intersections": int(inter_tris),
            "mapping_violations": int(mapping_violations),
            "webbing_violations": int(inter_edges + inter_tris + gap_violations + mapping_violations),
        }

    return {
        "hand_l": _check_group(hand_l, 1.0),
        "hand_r": _check_group(hand_l, -1.0),
        "foot_l": _check_group(foot_l, 1.0),
        "foot_r": _check_group(foot_l, -1.0),
    }


def retopologize_body_all_quad(
    sculpt: IngestedBodySculpt,
    ring_counts: RingCountsSpec,
    *,
    mirror_x: bool = True,
) -> BodyRetopoResult:
    """Runs partitioned zero-master all-quad retopology over the ingested body sculpt."""
    rc = ring_counts.to_dict()
    landmarks = extract_body_landmarks(
        sculpt.hp_v,
        sculpt.hp_tri,
        sculpt.hp_n,
        sculpt.neck_socket_ring_3d,
        sculpt.raw_height_m,
    )

    trunk_surf, _, _, _ = extract_submesh_surface(
        sculpt.hp_v, sculpt.hp_tri, sculpt.hp_n, landmarks.region_tri_masks["trunk"]
    )
    neck_collar = build_step_up_socket_collar(
        trunk_surf,
        sculpt.neck_socket_ring_3d,
        dz=0.028,
        mirror_x=mirror_x,
        direction="-Z",
    )

    joints_l = build_bilateral_joint_bands_l(
        sculpt.hp_v,
        sculpt.hp_tri,
        sculpt.hp_n,
        landmarks.region_tri_masks,
        landmarks.joint_frames_l,
        rc,
    )

    torso_v, torso_f, torso_drift = _solve_torso_pelvis_quads(
        sculpt,
        landmarks,
        neck_collar,
        joints_l["shoulder"],
        joints_l["hip"],
        mirror_x=mirror_x,
        target_quads=1600,
    )

    arm_surf, arm_v, arm_t, _ = extract_submesh_surface(
        sculpt.hp_v, sculpt.hp_tri, sculpt.hp_n, landmarks.region_tri_masks["arm_l"]
    )
    leg_surf, leg_v, leg_t, _ = extract_submesh_surface(
        sculpt.hp_v, sculpt.hp_tri, sculpt.hp_n, landmarks.region_tri_masks["leg_l"]
    )

    upperarm_l = build_limb_shaft_quads(
        arm_v, arm_t, arm_surf, joints_l["shoulder"]["dist_ports_3d"], joints_l["elbow"]["prox_ports_3d"], n_segments=7
    )
    lowerarm_l = build_limb_shaft_quads(
        arm_v, arm_t, arm_surf, joints_l["elbow"]["dist_ports_3d"], joints_l["wrist"]["prox_ports_3d"], n_segments=7
    )
    thigh_l = build_limb_shaft_quads(
        leg_v, leg_t, leg_surf, joints_l["hip"]["dist_ports_3d"], joints_l["knee"]["prox_ports_3d"], n_segments=8
    )
    calf_l = build_limb_shaft_quads(
        leg_v, leg_t, leg_surf, joints_l["knee"]["dist_ports_3d"], joints_l["ankle"]["prox_ports_3d"], n_segments=8
    )

    hand_l = build_extremity_l(
        sculpt.hp_v,
        sculpt.hp_tri,
        sculpt.hp_n,
        landmarks.region_tri_masks["hand_l"],
        joints_l["wrist"]["dist_ports_3d"],
        landmarks.joint_frames_l["wrist"]["axis"],
        landmarks.fingers_l,
        digit_ring_count=rc["finger"],
        is_hand=True,
        target_manifold_quads=240,
    )
    foot_l = build_extremity_l(
        sculpt.hp_v,
        sculpt.hp_tri,
        sculpt.hp_n,
        landmarks.region_tri_masks["foot_l"],
        joints_l["ankle"]["dist_ports_3d"],
        landmarks.joint_frames_l["ankle"]["axis"],
        landmarks.toes_l,
        digit_ring_count=rc["toe"],
        is_hand=False,
        target_manifold_quads=260,
    )

    l_chain: list[tuple[str, np.ndarray, np.ndarray]] = [
        ("shoulder_l", joints_l["shoulder"]["v"], joints_l["shoulder"]["f"]),
        ("upperarm_l", upperarm_l["v"], upperarm_l["f"]),
        ("elbow_l", joints_l["elbow"]["v"], joints_l["elbow"]["f"]),
        ("lowerarm_l", lowerarm_l["v"], lowerarm_l["f"]),
        ("wrist_l", joints_l["wrist"]["v"], joints_l["wrist"]["f"]),
        ("hand_l", hand_l["v"], hand_l["f"]),
        ("hip_l", joints_l["hip"]["v"], joints_l["hip"]["f"]),
        ("thigh_l", thigh_l["v"], thigh_l["f"]),
        ("knee_l", joints_l["knee"]["v"], joints_l["knee"]["f"]),
        ("calf_l", calf_l["v"], calf_l["f"]),
        ("ankle_l", joints_l["ankle"]["v"], joints_l["ankle"]["f"]),
        ("foot_l", foot_l["v"], foot_l["f"]),
    ]

    all_named: list[tuple[str, np.ndarray, np.ndarray]] = [
        ("torso", torso_v, torso_f),
        ("neck_collar", neck_collar["v"], neck_collar["f"]),
        *l_chain,
    ]
    for pname, pv, pf in l_chain:
        mv, mf = _mirror_patch_x(pv, pf)
        all_named.append((pname[:-2] + "_r", mv, mf))

    v_all, f_all = _weld_patch_list([(pv, pf) for _, pv, pf in all_named], tol=2.0e-4)
    f_all = _orient_manifold_quads_consistently(v_all, f_all)

    # Track per-face anatomical region label (0=torso, 1=arm_l, 2=hand_l, 3=leg_l, 4=foot_l, 5=arm_r, 6=hand_r, 7=leg_r, 8=foot_r).
    label_map = {
        "torso": 0,
        "neck_collar": 0,
        "shoulder_l": 1,
        "upperarm_l": 1,
        "elbow_l": 1,
        "lowerarm_l": 1,
        "wrist_l": 1,
        "hand_l": 2,
        "hip_l": 3,
        "thigh_l": 3,
        "knee_l": 3,
        "calf_l": 3,
        "ankle_l": 3,
        "foot_l": 4,
        "shoulder_r": 5,
        "upperarm_r": 5,
        "elbow_r": 5,
        "lowerarm_r": 5,
        "wrist_r": 5,
        "hand_r": 6,
        "hip_r": 7,
        "thigh_r": 7,
        "knee_r": 7,
        "calf_r": 7,
        "ankle_r": 7,
        "foot_r": 8,
    }
    part_labels = np.concatenate(
        [np.full(len(pf), label_map[pname], dtype=np.int32) for pname, _, pf in all_named]
    )

    # Collapse any interior valence-2 quad doublets (which cause glTF triangulation diagonal clashes).
    old_fc = v_all[f_all].mean(axis=1)
    old_labels = part_labels.copy()
    _, init_neck_ids = cKDTree(v_all).query(sculpt.neck_socket_ring_3d)
    v_all, f_all, _, _ = clean_quad_topology(
        v_all, f_all, protected_vids={int(i) for i in init_neck_ids.tolist()}
    )
    f_all = _orient_manifold_quads_consistently(v_all, f_all)
    _, f_match = cKDTree(old_fc).query(v_all[f_all].mean(axis=1))
    part_labels = old_labels[f_match].astype(np.int32)

    v_tree = cKDTree(v_all)
    _, neck_ids = v_tree.query(sculpt.neck_socket_ring_3d)
    neck_ids = neck_ids.astype(np.int32)
    neck_drift_mm = measure_socket_drift_mm(sculpt.neck_socket_ring_3d, v_all[neck_ids], scale_m_per_unit=1.0)
    v_pre_unfold = v_all.copy()
    v_all[neck_ids] = sculpt.neck_socket_ring_3d
    v_all = _resolve_rest_self_intersections(
        v_all, f_all, neck_ids, max_iters=60, strict_nonincident=False
    )
    v_all = _resolve_rest_self_intersections(
        v_all, f_all, neck_ids, max_iters=260, strict_nonincident=True
    )
    v_all[neck_ids] = sculpt.neck_socket_ring_3d
    v_tree = cKDTree(v_all)

    joint_rings: dict[str, np.ndarray] = {"neck": neck_ids}
    for jname, jb in joints_l.items():
        _, mids_l = v_tree.query(jb["mid_ports_3d"])
        _, pids_l = v_tree.query(jb["prox_ports_3d"])
        _, dids_l = v_tree.query(jb["dist_ports_3d"])
        _, mids_r = v_tree.query(jb["mid_ports_3d"] * REFLECT_X)
        _, pids_r = v_tree.query(jb["prox_ports_3d"] * REFLECT_X)
        _, dids_r = v_tree.query(jb["dist_ports_3d"] * REFLECT_X)
        joint_rings[f"{jname}_l_prox"] = pids_l.astype(np.int32)
        joint_rings[f"{jname}_l_mid"] = mids_l.astype(np.int32)
        joint_rings[f"{jname}_l_dist"] = dids_l.astype(np.int32)
        joint_rings[f"{jname}_r_prox"] = pids_r.astype(np.int32)
        joint_rings[f"{jname}_r_mid"] = mids_r.astype(np.int32)
        joint_rings[f"{jname}_r_dist"] = dids_r.astype(np.int32)

    mrep = audit_manifold_topology(v_all, f_all)
    surf_m = _surface_error_metrics(
        sculpt.hp_v, sculpt.hp_tri, sculpt.hp_n, v_all, f_all, sculpt.bbox_diag_m
    )
    digit_sep = _audit_digit_separation(v_pre_unfold, v_all, f_all, hand_l, foot_l)

    topo_dict = {
        "vertex_count": int(len(v_all)),
        "face_count": int(mrep.face_count),
        "quad_fraction": float(mrep.quad_fraction),
        "nonmanifold_edges": int(mrep.nonmanifold_edges),
        "boundary_edges": int(mrep.boundary_edges),
        "expected_neck_boundary_edges": int(rc["neck"]),
        "winding_conflicts": int(mrep.winding_conflicts),
        "degenerate_faces": int(mrep.degenerate_faces),
        "components": int(mrep.components),
        "neck_pre_pin_drift_mm": round(neck_drift_mm, 5),
        "neck_socket_drift_mm": round(
            measure_socket_drift_mm(sculpt.neck_socket_ring_3d, v_all[neck_ids], scale_m_per_unit=1.0), 6
        ),
        "ring_counts": rc,
    }
    return BodyRetopoResult(
        v=v_all,
        f=f_all,
        neck_socket_ids=neck_ids,
        neck_socket_coords=v_all[neck_ids].copy(),
        joint_rings=joint_rings,
        part_labels=part_labels,
        landmarks=landmarks,
        topology_report=topo_dict,
        surface_metrics=surf_m,
        digit_separation=digit_sep,
        max_port_drift_m=torso_drift,
    )
