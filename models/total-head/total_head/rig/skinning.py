"""Anatomical facial bone hierarchy, top-4 normalized weights, and 9-channel expression pose library."""

from __future__ import annotations

from typing import Dict, List

import numpy as np

STANDARD_EXPR_CHANNELS: List[str] = [
    "Blink_L",
    "Blink_R",
    "JawOpen",
    "Smile_L",
    "Smile_R",
    "LookLeft",
    "LookRight",
    "LookUp",
    "LookDown",
]


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / (edge1 - edge0 if abs(edge1 - edge0) > 1e-6 else 1e-6), 0.0, 1.0)
    return (t * t * (3.0 - 2.0 * t)).astype(np.float32)


def _prune_top_k_normalize(w: np.ndarray, head_col: int, k: int = 4) -> np.ndarray:
    """Keep at most top-k bone weights per vertex and re-normalize to exact partition of unity."""
    n_v, n_b = w.shape
    out = np.maximum(w, 0.0).astype(np.float32)
    if n_b > k:
        # Zero all entries smaller than the k-th largest per row
        idx_keep = np.argpartition(-out, k - 1, axis=1)[:, :k]
        mask = np.zeros_like(out, dtype=bool)
        row_idx = np.arange(n_v)[:, None]
        mask[row_idx, idx_keep] = True
        out = np.where(mask, out, 0.0)
    s = out.sum(axis=1, keepdims=True)
    bad = s[:, 0] < 1e-6
    if np.any(bad):
        out[bad, :] = 0.0
        out[bad, head_col] = 1.0
        s = out.sum(axis=1, keepdims=True)
    return (out / s).astype(np.float32)


def compute_rig_bones_and_weights(
    verts: np.ndarray,
    faces: np.ndarray,
    face_parts: np.ndarray,
    landmarks: Dict,
) -> Dict:
    """Build bone hierarchy, normalized per-part top-4 weights, and pose library for STANDARD_EXPR_CHANNELS."""
    v = np.asarray(verts, dtype=np.float32)
    f = np.asarray(faces, dtype=np.int32)
    fp = np.asarray(face_parts, dtype=np.uint8)

    def _pt(name: str) -> np.ndarray:
        return np.asarray(landmarks[name], dtype=np.float32)

    def _make_bone(name: str, parent: str | None, head: np.ndarray, tail: np.ndarray) -> Dict:
        h = np.asarray(head, dtype=np.float32)
        t = np.asarray(tail, dtype=np.float32)
        if float(np.linalg.norm(t - h)) < 0.05:
            t = h + np.array([0.0, -0.07, 0.0], dtype=np.float32)
        return {
            "name": name,
            "parent": parent,
            "head": [round(float(x), 5) for x in h],
            "tail": [round(float(x), 5) for x in t],
            "roll": 0.0,
        }

    eye_rad = max(float(landmarks["eye_radius"]), 0.08)
    eye_l = _pt("eye_l")
    eye_r = _pt("eye_r")
    mouth_c = _pt("mouth_center")
    mouth_l = _pt("mouth_l")
    mouth_r = _pt("mouth_r")
    head_pivot = _pt("head_pivot")
    head_top = _pt("head_top")
    neck_base = _pt("neck_base")
    jaw_pivot = _pt("jaw_pivot")
    chin_tip = _pt("chin_tip")
    nose_tip = _pt("nose_tip")

    mn = np.asarray(landmarks["bbox_min"], dtype=np.float32)
    mx = np.asarray(landmarks["bbox_max"], dtype=np.float32)
    span = np.maximum(mx - mn, 1e-4)
    x_span, y_span, z_span = float(span[0]), float(span[1]), float(span[2])

    is_snouted = bool(landmarks.get("is_snouted", False))
    has_top_ears = bool(landmarks.get("has_top_ears", False))
    present_parts = list(landmarks.get("present_parts", ["skin"]))
    include_brows = bool((not is_snouted) or ("brow_lash" in present_parts))

    bones: List[Dict] = [
        _make_bone("Neck", None, neck_base, head_pivot),
        _make_bone("Head", "Neck", head_pivot, head_top),
        _make_bone("Jaw", "Head", jaw_pivot, chin_tip),
        _make_bone("Eye_L", "Head", eye_l, eye_l + np.array([0.0, -max(eye_rad, 0.14), 0.0], dtype=np.float32)),
        _make_bone("Eye_R", "Head", eye_r, eye_r + np.array([0.0, -max(eye_rad, 0.14), 0.0], dtype=np.float32)),
        _make_bone("Eyelid_Up_L", "Head", eye_l, _pt("eyelid_up_l")),
        _make_bone("Eyelid_Up_R", "Head", eye_r, _pt("eyelid_up_r")),
        _make_bone("Eyelid_Dn_L", "Head", eye_l, _pt("eyelid_dn_l")),
        _make_bone("Eyelid_Dn_R", "Head", eye_r, _pt("eyelid_dn_r")),
        _make_bone("Lip_Corner_L", "Head", mouth_l, mouth_l + np.array([0.05, -0.05, 0.02], dtype=np.float32)),
        _make_bone("Lip_Corner_R", "Head", mouth_r, mouth_r + np.array([-0.05, -0.05, 0.02], dtype=np.float32)),
        _make_bone("Lip_Up", "Head", mouth_c + np.array([0.0, 0.05, 0.03], dtype=np.float32), mouth_c + np.array([0.0, -0.05, 0.03], dtype=np.float32)),
        _make_bone("Lip_Dn", "Jaw", mouth_c + np.array([0.0, 0.05, -0.03], dtype=np.float32), mouth_c + np.array([0.0, -0.05, -0.03], dtype=np.float32)),
    ]

    if include_brows:
        for bname in ("Brow_In_L", "Brow_Mid_L", "Brow_Out_L", "Brow_In_R", "Brow_Mid_R", "Brow_Out_R"):
            hp = _pt(bname.lower())
            bones.append(_make_bone(bname, "Head", hp, hp + np.array([0.0, -0.05, 0.04], dtype=np.float32)))

    if has_top_ears:
        bones.append(_make_bone("Ear_L", "Head", _pt("ear_base_l"), _pt("ear_tip_l")))
        bones.append(_make_bone("Ear_R", "Head", _pt("ear_base_r"), _pt("ear_tip_r")))

    bone_names = [b["name"] for b in bones]
    bi = {name: i for i, name in enumerate(bone_names)}
    n_b = len(bones)
    head_col = bi["Head"]

    part_vertex_indices: Dict[str, np.ndarray] = {}
    part_weights: Dict[str, np.ndarray] = {}

    # Secondary part weights (100% rigid/local separation matching ZZZ asset structure)
    for pid, pname in ((1, "Eye_L"), (2, "Eye_R")):
        m = fp == pid
        if not np.any(m):
            continue
        used = np.unique(f[m][f[m] >= 0]).astype(np.int32)
        if len(used) == 0:
            continue
        w = np.zeros((len(used), n_b), dtype=np.float32)
        w[:, bi[pname]] = 1.0
        part_vertex_indices[pname] = used
        part_weights[pname] = w

    # Brow_Lash
    m_br = fp == 3
    if np.any(m_br):
        used = np.unique(f[m_br][f[m_br] >= 0]).astype(np.int32)
        if len(used) > 0:
            w = np.zeros((len(used), n_b), dtype=np.float32)
            bv = v[used]
            if include_brows:
                l_mask = bv[:, 0] >= 0.0
                for side_mask, bcols in (
                    (l_mask, ["Brow_In_L", "Brow_Mid_L", "Brow_Out_L"]),
                    (~l_mask, ["Brow_In_R", "Brow_Mid_R", "Brow_Out_R"]),
                ):
                    if not np.any(side_mask):
                        continue
                    pts_s = bv[side_mask]
                    for bname in bcols:
                        anchor = _pt(bname.lower())
                        d2 = np.sum((pts_s - anchor) ** 2, axis=1)
                        w[side_mask, bi[bname]] = np.exp(-d2 / (2.0 * (0.14 * x_span) ** 2))
            else:
                w[:, head_col] = 1.0
            part_vertex_indices["Brow_Lash"] = used
            part_weights["Brow_Lash"] = _prune_top_k_normalize(w, head_col, k=4)

    # Oral (split by lip midline into Head vs Jaw)
    m_or = fp == 4
    if np.any(m_or):
        used = np.unique(f[m_or][f[m_or] >= 0]).astype(np.int32)
        if len(used) > 0:
            w = np.zeros((len(used), n_b), dtype=np.float32)
            ov = v[used]
            lower = ov[:, 2] < float(mouth_c[2])
            w[lower, bi["Jaw"]] = 1.0
            w[~lower, head_col] = 1.0
            part_vertex_indices["Oral"] = used
            part_weights["Oral"] = w

    # Skin part weights
    m_sk = fp == 0
    if np.any(m_sk):
        sub_f = f[m_sk]
        used = np.unique(sub_f[sub_f >= 0]).astype(np.int32)
        sv = v[used]
        n_sv = len(used)
        rm = np.full((len(v),), -1, dtype=np.int32)
        rm[used] = np.arange(n_sv, dtype=np.int32)

        w = np.zeros((n_sv, n_b), dtype=np.float32)
        sx, sy, sz = sv[:, 0], sv[:, 1], sv[:, 2]

        # Neck blend (strictly below head_pivot.z & behind chin)
        neck_ramp = _smoothstep(float(head_pivot[2]) + 0.08 * z_span, float(neck_base[2]) + 0.02 * z_span, sz)
        front_chin_guard = np.where(
            (sz > float(chin_tip[2]) - 0.05 * z_span) & (sy < float(chin_tip[1]) + 0.25 * y_span),
            0.0,
            1.0,
        ).astype(np.float32)
        w[:, bi["Neck"]] = 0.88 * neck_ramp * front_chin_guard

        # Jaw weight (strictly below mouth_center.z & forward of jaw_pivot)
        jaw_z_ramp = _smoothstep(float(mouth_c[2]) + 0.025, float(mouth_c[2]) - 0.085, sz)
        jaw_y_ramp = _smoothstep(float(jaw_pivot[1]) + 0.14 * y_span, float(mouth_c[1]) + 0.04, sy)
        jaw_x_ramp = _smoothstep(0.46 * x_span, 0.24 * x_span, np.abs(sx))
        # Fade out below chin toward neck base
        jaw_low_fade = _smoothstep(float(neck_base[2]) + 0.03 * z_span, float(chin_tip[2]) - 0.02 * z_span, sz)
        w_jaw = 0.94 * jaw_z_ramp * jaw_y_ramp * jaw_x_ramp * jaw_low_fade
        w[sz >= float(mouth_c[2]) + 0.02, :] = w[sz >= float(mouth_c[2]) + 0.02, :]  # keep intact
        w_jaw[sz >= float(mouth_c[2]) + 0.02] = 0.0
        w[:, bi["Jaw"]] = w_jaw

        # Upper / lower lip buffers
        d_lip = np.sqrt((sx * 0.65) ** 2 + (sy - float(mouth_c[1])) ** 2 + (sz - float(mouth_c[2])) ** 2)
        w[:, bi["Lip_Up"]] = 0.45 * np.exp(-(d_lip**2) / (2.0 * 0.09**2)) * _smoothstep(float(mouth_c[2]), float(mouth_c[2]) + 0.03, sz) * _smoothstep(float(nose_tip[2]) + 0.02, float(mouth_c[2]) + 0.04, sz)
        w[:, bi["Lip_Dn"]] = 0.30 * np.exp(-(d_lip**2) / (2.0 * 0.08**2)) * _smoothstep(float(mouth_c[2]) + 0.005, float(mouth_c[2]) - 0.03, sz) * (sz < float(mouth_c[2])).astype(np.float32)

        # Mouth corners (Smile_L / Smile_R)
        sig_lip = 0.13 * x_span
        for cname, anchor, s_cond in (
            ("Lip_Corner_L", mouth_l, sx > -0.02),
            ("Lip_Corner_R", mouth_r, sx < 0.02),
        ):
            d2 = np.sum((sv - anchor) ** 2, axis=1)
            no_nose_bleed = _smoothstep(float(nose_tip[2]) + 0.06, float(mouth_c[2]) + 0.04, sz)
            w[:, bi[cname]] = 0.80 * np.exp(-d2 / (2.0 * sig_lip**2)) * no_nose_bleed * s_cond.astype(np.float32)

        # Eyelids (strictly localized around front socket rim above/below eye_z)
        sig_lid = 0.62 * eye_rad
        for lname, rname, l_anch, r_anch, is_up in (
            ("Eyelid_Up_L", "Eyelid_Up_R", _pt("eyelid_up_l"), _pt("eyelid_up_r"), True),
            ("Eyelid_Dn_L", "Eyelid_Dn_R", _pt("eyelid_dn_l"), _pt("eyelid_dn_r"), False),
        ):
            for bname, anch, side_sign in ((lname, l_anch, 1.0), (rname, r_anch, -1.0)):
                eye_ctr = eye_l if side_sign > 0 else eye_r
                d2 = np.sum((sv - anch) ** 2, axis=1)
                front_eye = _smoothstep(float(eye_ctr[1]) + 0.45 * eye_rad, float(eye_ctr[1]) - 0.25 * eye_rad, sy)
                side_ok = (sx * side_sign) > 0.02
                if is_up:
                    vert_ok = _smoothstep(float(eye_ctr[2]) - 0.15 * eye_rad, float(eye_ctr[2]) + 0.12 * eye_rad, sz)
                    brow_guard = _smoothstep(float(eye_ctr[2]) + 1.38 * eye_rad, float(eye_ctr[2]) + 0.90 * eye_rad, sz)
                    w[:, bi[bname]] = 0.90 * np.exp(-d2 / (2.0 * sig_lid**2)) * front_eye * side_ok * vert_ok * brow_guard
                else:
                    vert_ok = _smoothstep(float(eye_ctr[2]) + 0.15 * eye_rad, float(eye_ctr[2]) - 0.12 * eye_rad, sz)
                    w[:, bi[bname]] = 0.72 * np.exp(-d2 / (2.0 * (0.55 * eye_rad) ** 2)) * front_eye * side_ok * vert_ok

        # Subtle forehead weights for Brow bones when present
        if include_brows:
            sig_br = 0.10 * x_span
            for bname in ("Brow_In_L", "Brow_Mid_L", "Brow_Out_L", "Brow_In_R", "Brow_Mid_R", "Brow_Out_R"):
                anch = _pt(bname.lower())
                d2 = np.sum((sv - anch) ** 2, axis=1)
                side_ok = (sx >= 0.0) if bname.endswith("_L") else (sx <= 0.0)
                z_ok = sz > (float(eye_l[2]) + 0.65 * eye_rad)
                w[:, bi[bname]] = 0.55 * np.exp(-d2 / (2.0 * sig_br**2)) * (side_ok & z_ok).astype(np.float32)

        # Animal ears
        if has_top_ears:
            for bname, base_k, tip_k, s_sign in (
                ("Ear_L", "ear_base_l", "ear_tip_l", 1.0),
                ("Ear_R", "ear_base_r", "ear_tip_r", -1.0),
            ):
                eb, et = _pt(base_k), _pt(tip_k)
                span_e = max(float(et[2] - eb[2]), 0.10)
                ramp_e = _smoothstep(float(eb[2]) - 0.04, float(et[2]) - 0.04, sz)
                side_ok = (sx * s_sign) > (abs(float(eb[0])) * 0.55)
                dist_axis = np.linalg.norm(sv[:, :2] - np.array([eb[0], eb[1]], dtype=np.float32), axis=1)
                rad_ok = _smoothstep(0.45 * x_span, 0.16 * x_span, dist_axis)
                w[:, bi[bname]] = 0.96 * ramp_e * rad_ok * side_ok.astype(np.float32) * min(1.0, span_e * 3.0)

        # Remaining weight goes to Head
        other_sum = w.sum(axis=1)
        scale_down = np.where(other_sum > 0.95, 0.95 / np.maximum(other_sum, 1e-6), 1.0)
        w *= scale_down[:, None]
        w[:, head_col] = np.maximum(0.05, 1.0 - w.sum(axis=1))
        w = w / np.maximum(w.sum(axis=1, keepdims=True), 1e-6)

        # 2-pass Laplacian smoothing on Skin vertex graph while locking mouth-line Jaw & eye-line Eyelid separations
        nbrs: List[List[int]] = [[] for _ in range(n_sv)]
        for row in sub_f:
            vs = [int(rm[int(x)]) for x in row if int(x) >= 0 and rm[int(x)] >= 0]
            k_v = len(vs)
            for idx_i in range(k_v):
                a, b = vs[idx_i], vs[(idx_i + 1) % k_v]
                if a != b:
                    nbrs[a].append(b)
                    nbrs[b].append(a)
        src_l, dst_l = [], []
        for ui, nlist in enumerate(nbrs):
            for vi in set(nlist):
                src_l.append(vi)
                dst_l.append(ui)
        if src_l:
            src_arr = np.asarray(src_l, dtype=np.int64)
            dst_arr = np.asarray(dst_l, dtype=np.int64)
            for _ in range(2):
                nb_sum = np.zeros_like(w)
                nb_cnt = np.zeros((n_sv, 1), dtype=np.float32)
                np.add.at(nb_sum, dst_arr, w[src_arr])
                np.add.at(nb_cnt, dst_arr, 1.0)
                has_nb = nb_cnt[:, 0] > 0
                w_sm = w.copy()
                w_sm[has_nb] = 0.65 * w[has_nb] + 0.35 * (nb_sum[has_nb] / nb_cnt[has_nb])
                # Re-enforce hard mouth line & eye midline splits so Jaw/Eyelid never bleed across seam
                w_sm[sz >= float(mouth_c[2]) + 0.02, bi["Jaw"]] = 0.0
                w_sm[sz < float(eye_l[2]) - 0.14 * eye_rad, bi["Eyelid_Up_L"]] = 0.0
                w_sm[sz < float(eye_r[2]) - 0.14 * eye_rad, bi["Eyelid_Up_R"]] = 0.0
                w_sm[sz > float(eye_l[2]) + 0.14 * eye_rad, bi["Eyelid_Dn_L"]] = 0.0
                w_sm[sz > float(eye_r[2]) + 0.14 * eye_rad, bi["Eyelid_Dn_R"]] = 0.0
                w = w_sm

        part_vertex_indices["Skin"] = used
        part_weights["Skin"] = _prune_top_k_normalize(w, head_col, k=4)

    # Canonical world/armature XYZ pose library (roll-invariant!)
    # +X right-hand rotation rotates -Y front downward (-Z) for JawOpen/Eyelid_Up closing
    # +Z right-hand rotation turns -Y front toward +X (anatomical left) for LookLeft
    smile_dx = round(0.026 * x_span, 4)
    smile_dy = round(0.018 * y_span, 4)
    smile_dz = round(0.034 * z_span, 4)
    lip_up_dz = round(0.008 * z_span, 4)

    pose_library: Dict[str, Dict[str, Dict[str, List[float]]]] = {
        "Blink_L": {
            "Eyelid_Up_L": {"rot_deg": [25.0, 0.0, 0.0], "trans": [0.0, 0.0, 0.0]},
            "Eyelid_Dn_L": {"rot_deg": [-7.0, 0.0, 0.0], "trans": [0.0, 0.0, 0.0]},
        },
        "Blink_R": {
            "Eyelid_Up_R": {"rot_deg": [25.0, 0.0, 0.0], "trans": [0.0, 0.0, 0.0]},
            "Eyelid_Dn_R": {"rot_deg": [-7.0, 0.0, 0.0], "trans": [0.0, 0.0, 0.0]},
        },
        "JawOpen": {
            "Jaw": {"rot_deg": [21.0, 0.0, 0.0], "trans": [0.0, 0.0, 0.0]},
        },
        "Smile_L": {
            "Lip_Corner_L": {"rot_deg": [0.0, 0.0, 0.0], "trans": [smile_dx, smile_dy, smile_dz]},
            "Lip_Up": {"rot_deg": [0.0, 0.0, 0.0], "trans": [0.0, 0.0, lip_up_dz]},
        },
        "Smile_R": {
            "Lip_Corner_R": {"rot_deg": [0.0, 0.0, 0.0], "trans": [-smile_dx, smile_dy, smile_dz]},
            "Lip_Up": {"rot_deg": [0.0, 0.0, 0.0], "trans": [0.0, 0.0, lip_up_dz]},
        },
        "LookLeft": {
            "Eye_L": {"rot_deg": [0.0, 0.0, 22.0], "trans": [0.0, 0.0, 0.0]},
            "Eye_R": {"rot_deg": [0.0, 0.0, 22.0], "trans": [0.0, 0.0, 0.0]},
        },
        "LookRight": {
            "Eye_L": {"rot_deg": [0.0, 0.0, -22.0], "trans": [0.0, 0.0, 0.0]},
            "Eye_R": {"rot_deg": [0.0, 0.0, -22.0], "trans": [0.0, 0.0, 0.0]},
        },
        "LookUp": {
            "Eye_L": {"rot_deg": [-18.0, 0.0, 0.0], "trans": [0.0, 0.0, 0.0]},
            "Eye_R": {"rot_deg": [-18.0, 0.0, 0.0], "trans": [0.0, 0.0, 0.0]},
            "Eyelid_Up_L": {"rot_deg": [-6.0, 0.0, 0.0], "trans": [0.0, 0.0, 0.0]},
            "Eyelid_Up_R": {"rot_deg": [-6.0, 0.0, 0.0], "trans": [0.0, 0.0, 0.0]},
        },
        "LookDown": {
            "Eye_L": {"rot_deg": [18.0, 0.0, 0.0], "trans": [0.0, 0.0, 0.0]},
            "Eye_R": {"rot_deg": [18.0, 0.0, 0.0], "trans": [0.0, 0.0, 0.0]},
            "Eyelid_Up_L": {"rot_deg": [9.0, 0.0, 0.0], "trans": [0.0, 0.0, 0.0]},
            "Eyelid_Up_R": {"rot_deg": [9.0, 0.0, 0.0], "trans": [0.0, 0.0, 0.0]},
        },
    }
    if has_top_ears:
        pose_library["EarTwitch"] = {
            "Ear_L": {"rot_deg": [12.0, -10.0, 0.0], "trans": [0.0, 0.0, 0.0]},
            "Ear_R": {"rot_deg": [12.0, 10.0, 0.0], "trans": [0.0, 0.0, 0.0]},
        }

    return {
        "bones": bones,
        "bone_names": bone_names,
        "part_vertex_indices": part_vertex_indices,
        "part_weights": part_weights,
        "pose_library": pose_library,
    }
