"""Geodesic extremity partitioning and 54-bone UE5 anatomical landmark extraction on unstructured body sculpts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

from total_body.contracts import FINGER_NAMES, TOE_NAMES, UE5_HUMANOID_BONES_54
from total_core.geometry import REFLECT_X, unit_vectors


@dataclass
class DigitSpec:
    name: str
    side: str
    vert_mask: np.ndarray
    tri_mask: np.ndarray
    base_center: np.ndarray
    tip_pos: np.ndarray
    axis: np.ndarray
    dorsal_dir: np.ndarray
    mcp_pos: np.ndarray
    pip_pos: np.ndarray
    dip_pos: np.ndarray


@dataclass
class BodyLandmarks:
    bone_heads: dict[str, np.ndarray]
    bone_tails: dict[str, np.ndarray]
    region_tri_masks: dict[str, np.ndarray]
    region_vert_masks: dict[str, np.ndarray]
    fingers_l: list[DigitSpec]
    toes_l: list[DigitSpec]
    joint_frames_l: dict[str, dict[str, Any]]
    crotch_z: float
    axilla_z: float
    wrist_center_l: np.ndarray
    ankle_center_l: np.ndarray


def _build_vertex_graph(v: np.ndarray, tri: np.ndarray) -> csr_matrix:
    edges = np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    edges = np.unique(np.sort(edges, axis=1), axis=0)
    w = np.linalg.norm(v[edges[:, 0]] - v[edges[:, 1]], axis=1)
    g = csr_matrix((w, (edges[:, 0], edges[:, 1])), shape=(len(v), len(v)))
    return g + g.T


def _slice_centroid_and_radius(
    pts: np.ndarray, origin: np.ndarray, axis: np.ndarray, half_slab: float
) -> tuple[np.ndarray, float]:
    s = (pts - origin) @ axis
    sel = np.abs(s) <= half_slab
    if int(np.count_nonzero(sel)) < 8:
        sel = np.argsort(np.abs(s))[: min(40, len(pts))]
    sub = pts[sel]
    c = sub.mean(axis=0)
    rel = sub - c
    rel_perp = rel - (rel @ axis)[:, None] * axis[None, :]
    rad = float(np.median(np.linalg.norm(rel_perp, axis=1)))
    return c, max(rad, 0.004)


def _slab_connected_components(
    v: np.ndarray,
    tri: np.ndarray,
    z_val: float,
    half_h: float,
    *,
    x_abs_max: float | None = None,
) -> list[np.ndarray]:
    vm = np.abs(v[:, 2] - z_val) <= half_h
    if x_abs_max is not None:
        vm &= np.abs(v[:, 0]) <= x_abs_max
    tm = vm[tri].all(axis=1)
    sub_t = tri[tm]
    if len(sub_t) == 0:
        return []
    uniq, inv = np.unique(sub_t.ravel(), return_inverse=True)
    lt = inv.reshape(-1, 3)
    e = np.vstack([lt[:, [0, 1]], lt[:, [1, 2]], lt[:, [2, 0]]])
    g = csr_matrix((np.ones(len(e), dtype=np.int8), (e[:, 0], e[:, 1])), shape=(len(uniq), len(uniq)))
    n_cc, labels = connected_components(g + g.T, directed=False)
    comps: list[np.ndarray] = []
    for ci in range(n_cc):
        ids = uniq[labels == ci]
        if len(ids) >= 12:
            comps.append(ids)
    return comps


def _find_axilla_and_crotch_saddles(v: np.ndarray, tri: np.ndarray, H: float) -> tuple[float, float, float]:
    """Detects exact crotch & axilla heights via connected-component merging of horizontal slabs."""
    # Crotch: scan upward from 0.36*H to 0.56*H within |X| < 0.165 (excluding hanging arms).
    # Below crotch, left & right thighs form 2 separate components; at crotch they merge into 1!
    crotch_z = 0.455 * H
    saw_two_legs = False
    for z in np.linspace(0.36 * H, 0.56 * H, 65):
        comps = _slab_connected_components(v, tri, float(z), 0.012, x_abs_max=0.165)
        # Keep components with substantial span.
        if len(comps) >= 2:
            saw_two_legs = True
        elif saw_two_legs and len(comps) == 1:
            crotch_z = float(z)
            break

    # Axilla: scan upward from 0.62*H to 0.84*H across full X.
    # Below axilla, arm_r, torso, arm_l form 3 components; at axilla arms merge into torso (1 component)!
    axilla_z = 0.745 * H
    axilla_x = 0.135
    saw_three = False
    last_arm_inner_x = 0.14
    for z in np.linspace(0.62 * H, 0.84 * H, 70):
        comps = _slab_connected_components(v, tri, float(z), 0.012)
        if len(comps) >= 3:
            saw_three = True
            # Track medial X of the +X arm component right before merging.
            pos_comps = [c for c in comps if float(v[c, 0].mean()) > 0.08]
            if pos_comps:
                arm_c = max(pos_comps, key=lambda c: float(v[c, 0].mean()))
                last_arm_inner_x = float(v[arm_c, 0].min())
        elif saw_three and len(comps) == 1:
            axilla_z = float(z)
            axilla_x = max(0.08, last_arm_inner_x)
            break

    return crotch_z, axilla_z, axilla_x


def _local_geodesic_maxima(
    sub_g: csr_matrix,
    local_v: np.ndarray,
    field: np.ndarray,
    cand_mask: np.ndarray,
    *,
    phys_radius_m: float = 0.020,
    min_euclid_sep: float = 0.010,
    max_peaks: int = 5,
) -> list[int]:
    """Finds strict physical-radius geodesic local maxima of `field` (fails closed if < max_peaks)."""
    cand_ids = np.where(cand_mask & np.isfinite(field))[0]
    if len(cand_ids) == 0:
        raise RuntimeError("No finite digit tip candidates available")
    order = cand_ids[np.argsort(-field[cand_ids])]

    peaks: list[int] = []
    for rad_mult, sep_mult in ((1.0, 1.0), (0.55, 0.80)):
        rad = float(phys_radius_m * rad_mult)
        dists = dijkstra(sub_g, directed=False, indices=order, limit=rad)
        for row_i, idx in enumerate(order):
            u = int(idx)
            if u in peaks:
                continue
            ball = np.isfinite(dists[row_i])
            if field[u] + 1.0e-9 >= float(np.max(field[ball])):
                p = local_v[u]
                if all(float(np.linalg.norm(p - local_v[t])) >= min_euclid_sep * sep_mult for t in peaks):
                    peaks.append(u)
                    if len(peaks) == max_peaks:
                        return peaks

    raise RuntimeError(
        f"Insufficient physical geodesic digit maxima: found {len(peaks)} < {max_peaks} "
        f"(phys_radius_m={phys_radius_m}, min_euclid_sep={min_euclid_sep})"
    )


def _detect_five_digits(
    v: np.ndarray,
    tri: np.ndarray,
    extremity_v_mask: np.ndarray,
    proximal_anchor: np.ndarray,
    distal_axis: np.ndarray,
    names: tuple[str, ...],
    *,
    is_hand: bool,
    side: str,
) -> list[DigitSpec]:
    """Isolates 5 distinct fingers or toes using k-hop geodesic maxima from the wrist/ankle anchor."""
    sub_mask_tri = extremity_v_mask[tri].all(axis=1)
    sub_tri = tri[sub_mask_tri]
    uniq, inv = np.unique(sub_tri.ravel(), return_inverse=True)
    local_tri = inv.reshape(-1, 3)
    local_v = v[uniq]
    sub_g = _build_vertex_graph(local_v, local_tri)

    anchor_sub = int(np.argmin(np.linalg.norm(local_v - proximal_anchor[None, :], axis=1)))
    dist_anchor = dijkstra(sub_g, directed=False, indices=anchor_sub)
    finite = np.isfinite(dist_anchor)

    if is_hand:
        max_d = float(np.max(dist_anchor[finite]))
        cand_mask = finite & (dist_anchor >= 0.44 * max_d)
        tips_sub = _local_geodesic_maxima(
            sub_g, local_v, dist_anchor, cand_mask, phys_radius_m=0.024, min_euclid_sep=0.013, max_peaks=5
        )
        thumb_i = min(range(len(tips_sub)), key=lambda i: dist_anchor[tips_sub[i]] + 0.55 * local_v[tips_sub[i], 1])
        thumb_t = tips_sub[thumb_i]
        rest = [t for i, t in enumerate(tips_sub) if i != thumb_i]
        rest.sort(key=lambda t: float(local_v[t, 1]))
        tips_sub = [thumb_t] + rest
    else:
        heel_sub = int(np.argmax(np.where(finite, local_v[:, 1] - 0.5 * local_v[:, 2], -1.0e9)))
        dist_heel = dijkstra(sub_g, directed=False, indices=heel_sub)
        max_dh = float(np.max(dist_heel[np.isfinite(dist_heel)]))
        y_min = float(local_v[finite, 1].min())
        y_max = float(local_v[finite, 1].max())
        z_foot_min = float(local_v[finite, 2].min())
        cand_mask = (
            finite
            & (local_v[:, 2] <= z_foot_min + 0.024)
            & (local_v[:, 1] <= y_min + 0.35 * (y_max - y_min))
            & (dist_heel >= 0.68 * max_dh)
        )
        score_field = np.where(finite, -local_v[:, 1] + 0.35 * dist_heel, -1.0e18)
        tips_sub = _local_geodesic_maxima(
            sub_g, local_v, score_field, cand_mask, phys_radius_m=0.020, min_euclid_sep=0.0075, max_peaks=5
        )
        tips_sub.sort(key=lambda t: float(local_v[t, 0]))

    if len(tips_sub) != 5:
        raise RuntimeError(f"Expected 5 {'fingers' if is_hand else 'toes'}, detected {len(tips_sub)}")

    # Multi-source geodesic Voronoi from the 5 tips to find exact inter-digital saddle cut lengths.
    d_tips = np.stack([dijkstra(sub_g, directed=False, indices=t) for t in tips_sub], axis=0)
    digits: list[DigitSpec] = []
    for k, (dname, t_sub) in enumerate(zip(names, tips_sub, strict=True)):
        tip_pos = local_v[t_sub].copy()
        d_k = d_tips[k]
        other_min = np.min(np.delete(d_tips, k, axis=0), axis=0)
        # Exact inter-digital web saddle distance from this fingertip to its nearest neighbor digit.
        web_dist = float(np.min(np.maximum(d_k, other_min)))
        if is_hand:
            frac_cut = 0.82 if dname == "thumb" else 0.86
            max_len = float(np.clip(web_dist * frac_cut, 0.022, 0.082))
        else:
            max_len = float(np.clip(web_dist * 0.76, 0.011, 0.042))

        own_sub = (d_k <= other_min) & (d_k <= max_len)
        if int(np.count_nonzero(own_sub)) < 24:
            own_sub = (d_k <= other_min) & (d_k <= max_len * 1.20)

        v_mask = np.zeros(len(v), dtype=bool)
        v_mask[uniq[own_sub]] = True
        t_mask = v_mask[tri].all(axis=1)

        d_own_max = float(np.max(d_k[own_sub]))
        ring_band = own_sub & (d_k >= 0.82 * d_own_max)
        base_c = local_v[ring_band].mean(axis=0) if np.any(ring_band) else (tip_pos - distal_axis * max_len)
        axis = unit_vectors(tip_pos - base_c)
        dorsal = np.array([1.0, 0.0, 0.0], dtype=np.float64) if is_hand else np.array([0.0, 0.0, 1.0], dtype=np.float64)
        dorsal = dorsal - float(np.dot(dorsal, axis)) * axis
        dorsal = unit_vectors(dorsal)

        digits.append(
            DigitSpec(
                name=dname,
                side=side,
                vert_mask=v_mask,
                tri_mask=t_mask,
                base_center=base_c,
                tip_pos=tip_pos,
                axis=axis,
                dorsal_dir=dorsal,
                mcp_pos=base_c.copy(),
                pip_pos=base_c + 0.44 * (tip_pos - base_c),
                dip_pos=base_c + 0.74 * (tip_pos - base_c),
            )
        )
    return digits


def extract_body_landmarks(
    hp_v: np.ndarray,
    hp_tri: np.ndarray,
    hp_n: np.ndarray,
    neck_ring_3d: np.ndarray,
    raw_height_m: float,
) -> BodyLandmarks:
    """Partitions the body sculpt geodesically (zero A-pose hip bleed) and computes all 54 UE5 bones."""
    H = float(raw_height_m)
    v = np.asarray(hp_v, dtype=np.float64)
    tri = np.asarray(hp_tri, dtype=np.int32)
    graph = _build_vertex_graph(v, tri)

    crotch_z, axilla_z, axilla_x = _find_axilla_and_crotch_saddles(v, tri, H)
    neck_c = neck_ring_3d.mean(axis=0)

    # Identify distal limb tips on +X (L) and -X (R).
    arm_cand_l = np.where((v[:, 0] > 0.16) & (v[:, 2] > 0.30 * H) & (v[:, 2] < axilla_z))[0]
    hand_tip_l_vid = int(arm_cand_l[np.argmax(v[arm_cand_l, 0] - 0.65 * v[arm_cand_l, 2])])
    arm_cand_r = np.where((v[:, 0] < -0.16) & (v[:, 2] > 0.30 * H) & (v[:, 2] < axilla_z))[0]
    hand_tip_r_vid = int(arm_cand_r[np.argmax(-v[arm_cand_r, 0] - 0.65 * v[arm_cand_r, 2])])

    foot_cand_l = np.where((v[:, 0] > 0.01) & (v[:, 2] < 0.08 * H))[0]
    foot_tip_l_vid = int(foot_cand_l[np.argmin(v[foot_cand_l, 1])])
    foot_cand_r = np.where((v[:, 0] < -0.01) & (v[:, 2] < 0.08 * H))[0]
    foot_tip_r_vid = int(foot_cand_r[np.argmin(v[foot_cand_r, 1])])

    d_hand_l = dijkstra(graph, directed=False, indices=hand_tip_l_vid)
    d_hand_r = dijkstra(graph, directed=False, indices=hand_tip_r_vid)
    d_foot_l = dijkstra(graph, directed=False, indices=foot_tip_l_vid)
    d_foot_r = dijkstra(graph, directed=False, indices=foot_tip_r_vid)

    # Axilla geodesic distance from hand tip; give arm_l_v a generous proximal collar above axilla so
    # shoulder cross-sections never hit the sub-mesh crop boundary.
    ax_cand = np.where((v[:, 0] > axilla_x * 0.70) & (v[:, 0] < axilla_x + 0.06) & (np.abs(v[:, 2] - axilla_z) < 0.025))[0]
    ax_vid_l = int(ax_cand[np.argmin(d_hand_l[ax_cand])])
    arm_geo_axilla = float(d_hand_l[ax_vid_l])
    arm_l_v = (d_hand_l <= arm_geo_axilla + 0.065) & (v[:, 0] > 0.04) & (d_hand_l < d_foot_l)
    arm_r_v = (d_hand_r <= arm_geo_axilla + 0.065) & (v[:, 0] < -0.04) & (d_hand_r < d_foot_r)

    # Leg geodesic isolation with generous upper thigh collar above crotch_z.
    crotch_cand_l = np.where((v[:, 0] >= 0.0) & (v[:, 0] < 0.05) & (np.abs(v[:, 2] - crotch_z) < 0.025))[0]
    crotch_vid_l = int(crotch_cand_l[np.argmin(d_foot_l[crotch_cand_l])])
    leg_geo_crotch = float(d_foot_l[crotch_vid_l])
    leg_l_v = (d_foot_l <= leg_geo_crotch + 0.075) & (v[:, 0] > -0.005) & (~arm_l_v) & (v[:, 2] <= crotch_z + 0.065)
    leg_r_v = (d_foot_r <= leg_geo_crotch + 0.075) & (v[:, 0] < 0.005) & (~arm_r_v) & (v[:, 2] <= crotch_z + 0.065)

    # Strict arm/leg body ownership for torso clipping (strictly below axilla/crotch folds).
    trunk_v = ~((d_hand_l <= arm_geo_axilla * 1.02) | (d_hand_r <= arm_geo_axilla * 1.02) | (d_foot_l <= leg_geo_crotch * 1.02) | (d_foot_r <= leg_geo_crotch * 1.02))

    # Extract clean arm_l centerline (strictly inside arm_l_v).
    arm_strict_v = (d_hand_l <= arm_geo_axilla * 0.98) & (v[:, 0] > 0.05) & (d_hand_l < d_foot_l)
    arm_pts = v[arm_strict_v]
    sh_pivot_z = axilla_z + 0.030 * (H / 1.62)
    sh_pivot_y = float(np.median(v[ax_cand, 1]))
    shoulder_pivot_l = np.array([axilla_x + 0.025, sh_pivot_y, sh_pivot_z], dtype=np.float64)
    arm_axis = unit_vectors(v[hand_tip_l_vid] - shoulder_pivot_l)
    arm_len = float((v[hand_tip_l_vid] - shoulder_pivot_l) @ arm_axis)

    best_w_s = 0.76 * arm_len
    best_w_rad = 1.0e9
    for frac in np.linspace(0.68, 0.84, 25):
        s_val = float(frac * arm_len)
        _, rad = _slice_centroid_and_radius(arm_pts, shoulder_pivot_l + s_val * arm_axis, arm_axis, 0.010)
        if rad < best_w_rad:
            best_w_rad = rad
            best_w_s = s_val

    wrist_c_l, _ = _slice_centroid_and_radius(arm_pts, shoulder_pivot_l + best_w_s * arm_axis, arm_axis, 0.010)
    elbow_s = 0.48 * best_w_s
    elbow_c_l, _ = _slice_centroid_and_radius(arm_pts, shoulder_pivot_l + elbow_s * arm_axis, arm_axis, 0.012)
    # Place shoulder band center cleanly distal to the axilla fold so r_prox sits on the intact upper-arm cylinder!
    sh_ring_s = 0.14 * best_w_s
    shoulder_ring_c_l, _ = _slice_centroid_and_radius(arm_pts, shoulder_pivot_l + sh_ring_s * arm_axis, arm_axis, 0.012)
    # Bone pivot sits slightly medial/superior inside the anatomical humeral head.
    shoulder_bone_l = shoulder_ring_c_l - 0.028 * arm_axis

    upperarm_axis_l = unit_vectors(elbow_c_l - shoulder_ring_c_l)
    lowerarm_axis_l = unit_vectors(wrist_c_l - elbow_c_l)
    hand_axis_l = unit_vectors(v[hand_tip_l_vid] - wrist_c_l)

    # Extract clean leg_l centerline (strictly inside leg_l_v).
    leg_strict_v = (d_foot_l <= leg_geo_crotch * 0.98) & (v[:, 0] > 0.002) & (~arm_l_v) & (v[:, 2] < crotch_z - 0.005)
    leg_pts = v[leg_strict_v]
    ankle_axis = np.array([0.0, 0.0, -1.0], dtype=np.float64)
    best_a_z = 0.055 * H
    best_a_rad = 1.0e9
    for z_frac in np.linspace(0.038, 0.075, 22):
        zv = float(z_frac * H)
        _, rad = _slice_centroid_and_radius(leg_pts, np.array([float(leg_pts[:, 0].mean()), 0.0, zv]), ankle_axis, 0.008)
        if rad < best_a_rad:
            best_a_rad = rad
            best_a_z = zv

    # Place hip joint band center strictly below crotch_z (-0.055 m) so thigh cross-section is a clean closed loop!
    hip_ring_z = crotch_z - 0.052 * (H / 1.62)
    hip_ring_c_l, _ = _slice_centroid_and_radius(leg_pts, np.array([float(leg_pts[:, 0].mean()), 0.0, hip_ring_z]), ankle_axis, 0.014)
    ankle_c_l, _ = _slice_centroid_and_radius(leg_pts, np.array([hip_ring_c_l[0], hip_ring_c_l[1], best_a_z]), ankle_axis, 0.010)
    knee_z = best_a_z + 0.50 * (crotch_z - best_a_z)
    knee_c_l, _ = _slice_centroid_and_radius(
        leg_pts,
        np.array([0.5 * (hip_ring_c_l[0] + ankle_c_l[0]), 0.5 * (hip_ring_c_l[1] + ankle_c_l[1]), knee_z]),
        ankle_axis,
        0.014,
    )
    # Anatomical hip bone head sits near the acetabulum (slightly above crotch_z).
    hip_bone_l = np.array([hip_ring_c_l[0] * 0.92, hip_ring_c_l[1], crotch_z + 0.035 * (H / 1.62)], dtype=np.float64)

    thigh_axis_l = unit_vectors(knee_c_l - hip_ring_c_l)
    calf_axis_l = unit_vectors(ankle_c_l - knee_c_l)

    # Detect 5 distinct fingers & 5 distinct toes via k-hop geodesic local maxima.
    hand_v_l = arm_l_v & (((v - wrist_c_l) @ lowerarm_axis_l) >= -0.025)
    fingers_l = _detect_five_digits(
        v, tri, hand_v_l, wrist_c_l, hand_axis_l, FINGER_NAMES, is_hand=True, side="L"
    )

    foot_v_l = leg_l_v & (v[:, 2] <= ankle_c_l[2] + 0.025)
    foot_fwd = np.array([0.0, -1.0, 0.0], dtype=np.float64)
    toes_l = _detect_five_digits(
        v, tri, foot_v_l, ankle_c_l, foot_fwd, TOE_NAMES, is_hand=False, side="L"
    )

    # Build 54 UE5 humanoid bone heads/tails (bilateral X-symmetric).
    pelvis_z = crotch_z + 0.055 * (H / 1.62)
    pelvis_pts = v[trunk_v & (np.abs(v[:, 2] - pelvis_z) < 0.03)]
    pelvis_y = float(np.median(pelvis_pts[:, 1])) if len(pelvis_pts) else 0.0
    pelvis_h = np.array([0.0, pelvis_y, pelvis_z], dtype=np.float64)
    spine1_h = np.array([0.0, pelvis_y, pelvis_z + 0.095 * (H / 1.62)], dtype=np.float64)
    spine2_h = np.array([0.0, pelvis_y, pelvis_z + 0.215 * (H / 1.62)], dtype=np.float64)
    spine3_h = np.array([0.0, 0.5 * (neck_c[1] + pelvis_y), axilla_z + 0.025 * (H / 1.62)], dtype=np.float64)
    neck1_h = np.array([0.0, neck_c[1], neck_c[2] - 0.035], dtype=np.float64)
    neck2_h = np.array([0.0, neck_c[1], neck_c[2] + 0.015], dtype=np.float64)
    head_h = np.array([0.0, neck_c[1], neck_c[2] + 0.055], dtype=np.float64)
    head_t = np.array([0.0, neck_c[1], neck_c[2] + 0.215], dtype=np.float64)

    clav_l_h = np.array([0.028, spine3_h[1] - 0.012, spine3_h[2] + 0.022], dtype=np.float64)
    hand_t_l = fingers_l[2].mcp_pos
    foot_ball_l = np.array(
        [
            float(np.mean([t.base_center[0] for t in toes_l])),
            float(np.mean([t.base_center[1] for t in toes_l])) + 0.016,
            0.022,
        ],
        dtype=np.float64,
    )
    foot_tip_l = foot_ball_l + np.array([0.0, -0.055, -0.008], dtype=np.float64)

    heads: dict[str, np.ndarray] = {
        "root": np.array([0.0, 0.0, 0.0], dtype=np.float64),
        "pelvis": pelvis_h,
        "spine_01": spine1_h,
        "spine_02": spine2_h,
        "spine_03": spine3_h,
        "neck_01": neck1_h,
        "neck_02": neck2_h,
        "head": head_h,
        "clavicle_l": clav_l_h,
        "upperarm_l": shoulder_bone_l,
        "lowerarm_l": elbow_c_l,
        "hand_l": wrist_c_l,
        "thigh_l": hip_bone_l,
        "calf_l": knee_c_l,
        "foot_l": ankle_c_l,
        "ball_l": foot_ball_l,
    }
    tails: dict[str, np.ndarray] = {
        "root": np.array([0.0, 0.0, 0.12], dtype=np.float64),
        "pelvis": spine1_h,
        "spine_01": spine2_h,
        "spine_02": spine3_h,
        "spine_03": neck1_h,
        "neck_01": neck2_h,
        "neck_02": head_h,
        "head": head_t,
        "clavicle_l": shoulder_bone_l,
        "upperarm_l": elbow_c_l,
        "lowerarm_l": wrist_c_l,
        "hand_l": hand_t_l,
        "thigh_l": knee_c_l,
        "calf_l": ankle_c_l,
        "foot_l": foot_ball_l,
        "ball_l": foot_tip_l,
    }

    for dig in fingers_l:
        heads[f"{dig.name}_01_l"] = dig.mcp_pos
        tails[f"{dig.name}_01_l"] = dig.pip_pos
        heads[f"{dig.name}_02_l"] = dig.pip_pos
        tails[f"{dig.name}_02_l"] = dig.dip_pos
        heads[f"{dig.name}_03_l"] = dig.dip_pos
        tails[f"{dig.name}_03_l"] = dig.tip_pos

    for bname in list(heads.keys()):
        if bname.endswith("_l"):
            rname = bname[:-2] + "_r"
            heads[rname] = heads[bname] * REFLECT_X
            tails[rname] = tails[bname] * REFLECT_X

    assert set(heads.keys()) == set(UE5_HUMANOID_BONES_54)

    joint_frames_l = {
        "shoulder": {
            "center": shoulder_ring_c_l,
            "axis": upperarm_axis_l,
            "bend_inward": np.array([-0.45, 0.0, -0.89], dtype=np.float64),
            "half_span": 0.018 * (H / 1.62),
            "diamond_gusset": True,
        },
        "elbow": {
            "center": elbow_c_l,
            "axis": unit_vectors(0.5 * (upperarm_axis_l + lowerarm_axis_l)),
            "bend_inward": np.array([-0.25, -0.95, 0.15], dtype=np.float64),
            "half_span": 0.020 * (H / 1.62),
            "diamond_gusset": True,
        },
        "wrist": {
            "center": wrist_c_l,
            "axis": lowerarm_axis_l,
            "bend_inward": np.array([-0.85, -0.50, 0.0], dtype=np.float64),
            "half_span": 0.012 * (H / 1.62),
            "diamond_gusset": True,
        },
        "hip": {
            "center": hip_ring_c_l,
            "axis": thigh_axis_l,
            "bend_inward": np.array([0.0, -1.0, 0.0], dtype=np.float64),
            "half_span": 0.022 * (H / 1.62),
            "diamond_gusset": True,
        },
        "knee": {
            "center": knee_c_l,
            "axis": unit_vectors(0.5 * (thigh_axis_l + calf_axis_l)),
            "bend_inward": np.array([0.0, 1.0, 0.0], dtype=np.float64),
            "half_span": 0.025 * (H / 1.62),
            "diamond_gusset": True,
        },
        "ankle": {
            "center": ankle_c_l,
            "axis": calf_axis_l,
            "bend_inward": np.array([0.0, -1.0, 0.0], dtype=np.float64),
            "half_span": 0.016 * (H / 1.62),
            "diamond_gusset": True,
        },
    }

    region_v = {
        "trunk": trunk_v,
        "arm_l": arm_l_v,
        "arm_r": arm_r_v,
        "leg_l": leg_l_v,
        "leg_r": leg_r_v,
        "hand_l": hand_v_l,
        "foot_l": foot_v_l,
    }
    region_t = {k: m[tri].any(axis=1) for k, m in region_v.items()}

    return BodyLandmarks(
        bone_heads=heads,
        bone_tails=tails,
        region_tri_masks=region_t,
        region_vert_masks=region_v,
        fingers_l=fingers_l,
        toes_l=toes_l,
        joint_frames_l=joint_frames_l,
        crotch_z=crotch_z,
        axilla_z=axilla_z,
        wrist_center_l=wrist_c_l,
        ankle_center_l=ankle_c_l,
    )
