"""Automatic anatomical facial landmark detector for canonical multi-part/single-shell heads."""

from __future__ import annotations

from typing import Dict, List

import numpy as np
from scipy.spatial import cKDTree

from total_head.contracts import PART_LABELS


def _nearest_skin_point(tree: cKDTree, skin_front: np.ndarray, query: np.ndarray) -> np.ndarray:
    if len(skin_front) == 0:
        return query.astype(np.float32)
    _, idx = tree.query(np.asarray(query, dtype=np.float32), k=1)
    return skin_front[int(idx)].astype(np.float32)


def detect_facial_landmarks(
    verts: np.ndarray,
    faces: np.ndarray,
    face_parts: np.ndarray,
) -> Dict:
    """Detect canonical facial landmarks (+Z up, -Y front, +X left) from multi-part head geometry."""
    v = np.asarray(verts, dtype=np.float32)
    f = np.asarray(faces, dtype=np.int32)
    fp = np.asarray(face_parts, dtype=np.uint8)

    skin_mask = fp == 0
    if not np.any(skin_mask):
        skin_verts = v
    else:
        skin_idx = np.unique(f[skin_mask][f[skin_mask] >= 0])
        skin_verts = v[skin_idx] if len(skin_idx) > 0 else v

    mn = skin_verts.min(axis=0)
    mx = skin_verts.max(axis=0)
    span = np.maximum(mx - mn, 1e-4)
    x_span, y_span, z_span = float(span[0]), float(span[1]), float(span[2])
    is_snouted = bool((y_span / z_span) > 1.15)

    present_parts = [PART_LABELS[pid] for pid in range(5) if np.any(fp == pid)]

    # Neck base & head top
    z_low_thr = float(mn[2] + 0.06 * z_span)
    low_pts = skin_verts[skin_verts[:, 2] <= z_low_thr]
    neck_base = low_pts.mean(axis=0) if len(low_pts) else np.array([0.0, 0.0, mn[2]], dtype=np.float32)
    neck_base = np.array([0.0, float(neck_base[1]), float(neck_base[2])], dtype=np.float32)

    z_top_thr = float(mx[2] - 0.05 * z_span)
    top_pts = skin_verts[skin_verts[:, 2] >= z_top_thr]
    head_top_y = float(top_pts[:, 1].mean()) if len(top_pts) else 0.0
    head_top = np.array([0.0, head_top_y, float(mx[2])], dtype=np.float32)

    # Front skin subset & KD-tree
    front_mask = skin_verts[:, 1] < float(mn[1] + 0.58 * y_span)
    skin_front = skin_verts[front_mask] if np.any(front_mask) else skin_verts
    front_tree = cKDTree(skin_front)

    # Nose/snout tip along front midline
    mid_front = skin_front[np.abs(skin_front[:, 0]) < 0.09 * x_span]
    if len(mid_front) < 4:
        mid_front = skin_front
    nose_band = mid_front[
        (mid_front[:, 2] >= float(mn[2] + 0.30 * z_span))
        & (mid_front[:, 2] <= float(mn[2] + 0.72 * z_span))
    ]
    if len(nose_band) == 0:
        nose_band = mid_front
    nose_tip = nose_band[int(np.argmin(nose_band[:, 1]))].astype(np.float32)
    nose_tip[0] = 0.0

    # Chin tip via downward Z-bin scan stopping at neck retreat
    z_start = float(nose_tip[2] - 0.04 * z_span)
    z_end = float(mn[2] + 0.04 * z_span)
    chin_tip = None
    if z_start > z_end + 1e-4:
        edges = np.linspace(z_start, z_end, 15)
        prev_y = float(nose_tip[1])
        best_pt = None
        for za, zb in zip(edges[:-1], edges[1:]):
            sl = mid_front[(mid_front[:, 2] <= za) & (mid_front[:, 2] > zb)]
            if len(sl) == 0:
                continue
            pt = sl[int(np.argmin(sl[:, 1]))]
            if best_pt is not None and (float(pt[1]) - prev_y) > 0.22 * y_span:
                chin_tip = best_pt
                break
            best_pt = pt
            prev_y = float(pt[1])
        if chin_tip is None:
            chin_tip = best_pt
    if chin_tip is None:
        fwd = skin_front[skin_front[:, 1] < float(nose_tip[1]) + 0.32 * y_span]
        chin_tip = fwd[int(np.argmin(fwd[:, 2]))] if len(fwd) else np.array([0.0, float(nose_tip[1]) * 0.7, float(mn[2] + 0.15 * z_span)], dtype=np.float32)
    chin_tip = np.array([0.0, float(chin_tip[1]), float(chin_tip[2])], dtype=np.float32)

    # Eyes (from Eye_L/Eye_R parts, Brow_Lash guidance, or snouted geometry)
    def _part_verts(pid: int) -> np.ndarray:
        m = fp == pid
        if not np.any(m):
            return np.zeros((0, 3), dtype=np.float32)
        vi = np.unique(f[m][f[m] >= 0])
        return v[vi] if len(vi) > 0 else np.zeros((0, 3), dtype=np.float32)

    ev_l = _part_verts(1)
    ev_r = _part_verts(2)
    bv_all = _part_verts(3)
    ov_all = _part_verts(4)

    if len(ev_l) > 0 and len(ev_r) > 0:
        l_mn, l_mx = ev_l.min(axis=0), ev_l.max(axis=0)
        r_mn, r_mx = ev_r.min(axis=0), ev_r.max(axis=0)
        c_l = 0.5 * (l_mn + l_mx)
        c_r = 0.5 * (r_mn + r_mx)
        ex = 0.5 * (abs(float(c_l[0])) + abs(float(c_r[0])))
        ey = 0.5 * (float(c_l[1]) + float(c_r[1]))
        ez = 0.5 * (float(c_l[2]) + float(c_r[2]))
        eye_l = np.array([ex, ey, ez], dtype=np.float32)
        eye_r = np.array([-ex, ey, ez], dtype=np.float32)
        rad_l = 0.5 * float((l_mx - l_mn).mean())
        rad_r = 0.5 * float((r_mx - r_mn).mean())
        eye_radius = float(np.clip(0.5 * (rad_l + rad_r), 0.06 * x_span, 0.25 * x_span))
    elif len(bv_all) > 0:
        b_ctr = bv_all.mean(axis=0)
        ex = float(np.clip(np.mean(np.abs(bv_all[:, 0])), 0.16 * x_span, 0.34 * x_span))
        ez = max(float(b_ctr[2]) - 0.14 * z_span, float(nose_tip[2]) + 0.12 * z_span)
        ey_surf = _nearest_skin_point(front_tree, skin_front, np.array([ex, float(b_ctr[1]), ez], dtype=np.float32))
        eye_radius = float(0.13 * x_span)
        ey = float(ey_surf[1]) + 0.72 * eye_radius
        eye_l = np.array([ex, ey, float(ez)], dtype=np.float32)
        eye_r = np.array([-ex, ey, float(ez)], dtype=np.float32)
    else:
        ex = 0.24 * x_span
        ez = float(nose_tip[2]) + 0.19 * z_span
        ey_q = float(nose_tip[1]) + 0.55 * (0.0 - float(nose_tip[1]))
        surf = _nearest_skin_point(front_tree, skin_front, np.array([ex, ey_q, ez], dtype=np.float32))
        eye_radius = float(0.11 * x_span)
        eye_l = np.array([abs(float(surf[0])), float(surf[1]) + 0.08, float(surf[2])], dtype=np.float32)
        eye_r = np.array([-eye_l[0], eye_l[1], eye_l[2]], dtype=np.float32)

    # Mouth center and symmetric corners
    if len(ov_all) > 0:
        qy = np.quantile(ov_all[:, 1], 0.25)
        front_oral = ov_all[ov_all[:, 1] <= qy]
        mc_raw = front_oral.mean(axis=0) if len(front_oral) else ov_all.mean(axis=0)
        mouth_center = np.array([0.0, float(mc_raw[1]), float(mc_raw[2])], dtype=np.float32)
    else:
        t_m = 0.48 if not is_snouted else 0.54
        z_m = float(nose_tip[2]) + t_m * (float(chin_tip[2]) - float(nose_tip[2]))
        mouth_center = _nearest_skin_point(front_tree, skin_front, np.array([0.0, float(nose_tip[1]), z_m], dtype=np.float32))
        mouth_center[0] = 0.0

    corner_q = np.array([0.20 * x_span, float(mouth_center[1]) + 0.06, float(mouth_center[2])], dtype=np.float32)
    cl_raw = _nearest_skin_point(front_tree, skin_front, corner_q)
    cr_raw = _nearest_skin_point(front_tree, skin_front, np.array([-corner_q[0], corner_q[1], corner_q[2]], dtype=np.float32))
    cx_m = max(0.14 * x_span, 0.5 * (abs(float(cl_raw[0])) + abs(float(cr_raw[0]))))
    cy_m = 0.5 * (float(cl_raw[1]) + float(cr_raw[1]))
    cz_m = 0.5 * (float(cl_raw[2]) + float(cr_raw[2]))
    mouth_l = np.array([cx_m, cy_m, cz_m], dtype=np.float32)
    mouth_r = np.array([-cx_m, cy_m, cz_m], dtype=np.float32)

    # Head & Jaw pivots
    hp_y = float(neck_base[1]) + 0.45 * (0.0 - float(neck_base[1]))
    hp_z = max(float(neck_base[2]) + 0.18 * z_span, float(chin_tip[2]) - 0.05 * z_span)
    hp_z = min(hp_z, float(mouth_center[2]) - 0.05 * z_span)
    head_pivot = np.array([0.0, hp_y, hp_z], dtype=np.float32)

    jp_y = float(mouth_center[1]) + 0.72 * (float(head_pivot[1]) - float(mouth_center[1]))
    jp_z = float(mouth_center[2]) + 0.32 * (float(eye_l[2]) - float(mouth_center[2]))
    jaw_pivot = np.array([0.0, jp_y, jp_z], dtype=np.float32)

    # Eyelids snapped to front skin around eye centers
    up_l_raw = _nearest_skin_point(front_tree, skin_front, eye_l + np.array([0.0, -eye_radius, 0.72 * eye_radius], dtype=np.float32))
    up_r_raw = _nearest_skin_point(front_tree, skin_front, eye_r + np.array([0.0, -eye_radius, 0.72 * eye_radius], dtype=np.float32))
    dn_l_raw = _nearest_skin_point(front_tree, skin_front, eye_l + np.array([0.0, -eye_radius, -0.72 * eye_radius], dtype=np.float32))
    dn_r_raw = _nearest_skin_point(front_tree, skin_front, eye_r + np.array([0.0, -eye_radius, -0.72 * eye_radius], dtype=np.float32))

    def _sym_pair(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        sx = 0.5 * (abs(float(a[0])) + abs(float(b[0])))
        sy = 0.5 * (float(a[1]) + float(b[1]))
        sz = 0.5 * (float(a[2]) + float(b[2]))
        return np.array([sx, sy, sz], dtype=np.float32), np.array([-sx, sy, sz], dtype=np.float32)

    eyelid_up_l, eyelid_up_r = _sym_pair(up_l_raw, up_r_raw)
    eyelid_dn_l, eyelid_dn_r = _sym_pair(dn_l_raw, dn_r_raw)

    # Brow landmarks (3 points per side: in, mid, out)
    def _brow_trio(pts: np.ndarray) -> List[np.ndarray]:
        order = np.argsort(np.abs(pts[:, 0]))
        s_pts = pts[order]
        qs = [0.15, 0.50, 0.85]
        res: List[np.ndarray] = []
        for q in qs:
            idx_q = int(np.clip(round(q * (len(s_pts) - 1)), 0, len(s_pts) - 1))
            res.append(s_pts[idx_q].astype(np.float32))
        return res

    bv_l = bv_all[bv_all[:, 0] >= 0.0] if len(bv_all) else np.zeros((0, 3), dtype=np.float32)
    bv_r = bv_all[bv_all[:, 0] < 0.0] if len(bv_all) else np.zeros((0, 3), dtype=np.float32)
    if len(bv_l) >= 6 and len(bv_r) >= 6:
        tl = _brow_trio(bv_l)
        tr = _brow_trio(bv_r)
        brow_in_l, brow_in_r = _sym_pair(tl[0], tr[0])
        brow_mid_l, brow_mid_r = _sym_pair(tl[1], tr[1])
        brow_out_l, brow_out_r = _sym_pair(tl[2], tr[2])
    elif len(bv_l) >= 6 or len(bv_r) >= 6:
        src = bv_l if len(bv_l) >= 6 else bv_r
        t_src = _brow_trio(src)
        brow_in_l = np.array([abs(float(t_src[0][0])), float(t_src[0][1]), float(t_src[0][2])], dtype=np.float32)
        brow_mid_l = np.array([abs(float(t_src[1][0])), float(t_src[1][1]), float(t_src[1][2])], dtype=np.float32)
        brow_out_l = np.array([abs(float(t_src[2][0])), float(t_src[2][1]), float(t_src[2][2])], dtype=np.float32)
        brow_in_r = brow_in_l * np.array([-1.0, 1.0, 1.0], dtype=np.float32)
        brow_mid_r = brow_mid_l * np.array([-1.0, 1.0, 1.0], dtype=np.float32)
        brow_out_r = brow_out_l * np.array([-1.0, 1.0, 1.0], dtype=np.float32)
    else:
        brow_in_l = _nearest_skin_point(front_tree, skin_front, eye_l + np.array([-0.5 * eye_radius, -eye_radius, 1.25 * eye_radius], dtype=np.float32))
        brow_mid_l = _nearest_skin_point(front_tree, skin_front, eye_l + np.array([0.0, -eye_radius, 1.32 * eye_radius], dtype=np.float32))
        brow_out_l = _nearest_skin_point(front_tree, skin_front, eye_l + np.array([0.65 * eye_radius, -eye_radius, 1.20 * eye_radius], dtype=np.float32))
        brow_in_r = brow_in_l * np.array([-1.0, 1.0, 1.0], dtype=np.float32)
        brow_mid_r = brow_mid_l * np.array([-1.0, 1.0, 1.0], dtype=np.float32)
        brow_out_r = brow_out_l * np.array([-1.0, 1.0, 1.0], dtype=np.float32)

    # Top protruding ears check (for snouted animal heads such as raccoon)
    has_top_ears = False
    ear_base_l = np.array([0.30 * x_span, 0.25 * y_span, float(eye_l[2]) + 0.18 * z_span], dtype=np.float32)
    ear_tip_l = ear_base_l + np.array([0.10, 0.05, 0.30], dtype=np.float32)
    if is_snouted:
        mid_top_pts = skin_verts[np.abs(skin_verts[:, 0]) < 0.12 * x_span]
        mid_top_z = float(mid_top_pts[:, 2].max()) if len(mid_top_pts) else float(mx[2])
        side_top_pts = skin_verts[(np.abs(skin_verts[:, 0]) > 0.18 * x_span) & (skin_verts[:, 2] > float(eye_l[2]) + 0.15 * z_span)]
        if len(side_top_pts) > 20 and float(side_top_pts[:, 2].max()) > mid_top_z + 0.08 * z_span:
            has_top_ears = True
            l_ears = side_top_pts[side_top_pts[:, 0] > 0.0]
            r_ears = side_top_pts[side_top_pts[:, 0] < 0.0]
            if len(l_ears) and len(r_ears):
                lt = l_ears[int(np.argmax(l_ears[:, 2]))]
                rt = r_ears[int(np.argmax(r_ears[:, 2]))]
                ear_tip_l, _ = _sym_pair(lt, rt)
                base_z = max(mid_top_z - 0.02 * z_span, float(eye_l[2]) + 0.16 * z_span)
                ear_base_l = np.array([float(ear_tip_l[0]) * 0.72, float(ear_tip_l[1]) - 0.04, float(base_z)], dtype=np.float32)

    ear_base_r = ear_base_l * np.array([-1.0, 1.0, 1.0], dtype=np.float32)
    ear_tip_r = ear_tip_l * np.array([-1.0, 1.0, 1.0], dtype=np.float32)

    def _p(arr: np.ndarray) -> List[float]:
        return [round(float(x), 5) for x in arr]

    return {
        "neck_base": _p(neck_base),
        "head_pivot": _p(head_pivot),
        "head_top": _p(head_top),
        "jaw_pivot": _p(jaw_pivot),
        "nose_tip": _p(nose_tip),
        "chin_tip": _p(chin_tip),
        "mouth_center": _p(mouth_center),
        "mouth_l": _p(mouth_l),
        "mouth_r": _p(mouth_r),
        "eye_l": _p(eye_l),
        "eye_r": _p(eye_r),
        "eyelid_up_l": _p(eyelid_up_l),
        "eyelid_up_r": _p(eyelid_up_r),
        "eyelid_dn_l": _p(eyelid_dn_l),
        "eyelid_dn_r": _p(eyelid_dn_r),
        "brow_in_l": _p(brow_in_l),
        "brow_mid_l": _p(brow_mid_l),
        "brow_out_l": _p(brow_out_l),
        "brow_in_r": _p(brow_in_r),
        "brow_mid_r": _p(brow_mid_r),
        "brow_out_r": _p(brow_out_r),
        "ear_base_l": _p(ear_base_l),
        "ear_tip_l": _p(ear_tip_l),
        "ear_base_r": _p(ear_base_r),
        "ear_tip_r": _p(ear_tip_r),
        "eye_radius": round(float(eye_radius), 5),
        "bbox_min": _p(mn),
        "bbox_max": _p(mx),
        "is_snouted": is_snouted,
        "has_top_ears": has_top_ears,
        "present_parts": present_parts,
    }
