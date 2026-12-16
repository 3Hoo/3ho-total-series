"""Extract M5 Smear-Free Constructive Evidence Packets (total.head.constructive_m5/1):
MoGe-2-ViT-L 3D bare-skin cranial pointcloud + SAM 3 sub-organ graphic contours (32-pt aperture, 32-pt lash wing envelope,
iris/pupil ellipse + 128x128 de-occluded RGBA decal, 24-pt brow medial-axis + variable half-width profile w(t)).
Phase-1 PoC: mouth_enabled = False.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage
import torch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SAM3_SRC = (__import__("total_core.paths", fromlist=["resolve_comfy_dir"]).resolve_comfy_dir() / "models/hairdeck/third_party/sam3_src")
SAM3_CKPT = (__import__("total_core.paths", fromlist=["resolve_comfy_dir"]).resolve_comfy_dir() / "models/hairdeck/third_party/weights/sam3/sam3.pt")
MOGE_ROOT = (__import__("total_core.paths", fromlist=["resolve_comfy_dir"]).resolve_comfy_dir() / "custom_nodes/ComfyUI-Trellis2")
MOGE_CKPT = (__import__("total_core.paths", fromlist=["resolve_comfy_dir"]).resolve_comfy_dir() / "models/Ruicheng/moge-2-vitl/model.pt")

for ext_p in (SAM3_SRC, MOGE_ROOT):
    if str(ext_p) not in sys.path:
        sys.path.insert(0, str(ext_p))

from total_head import contracts as c  # noqa: E402
from total_head.gpu_lease import acquire_gpu_lease  # noqa: E402
from total_head.intent.model_v2 import TotalHeadIntentNet  # noqa: E402
from total_head.intent.predict import extract_dinov2_tokens  # noqa: E402
from total_head.intent.train import load_master_context  # noqa: E402


def _sam3_masks(processor: Any, pil_img: Image.Image, prompt: str, score_thresh: float = 0.30) -> List[Dict[str, Any]]:
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        st = processor.set_image(pil_img)
        out = processor.set_text_prompt(state=st, prompt=prompt)
    masks = out["masks"]
    scores = out["scores"]
    if len(scores) == 0:
        return []
    m_np = masks.detach().float().cpu().numpy()
    s_np = scores.detach().float().cpu().numpy()
    items = []
    for i, sc in enumerate(s_np):
        if float(sc) < score_thresh:
            continue
        m2d = (m_np[i, 0] if m_np.ndim == 4 else m_np[i]) > 0.5
        area = int(m2d.sum())
        if area < 14:
            continue
        items.append({"score": float(sc), "mask": m2d, "area": area})
    items.sort(key=lambda x: x["score"], reverse=True)

    # Deduplicate overlapping & nested iris-inside-eye sub-masks
    kept: List[Dict[str, Any]] = []
    for cand in items:
        m = cand["mask"]
        dup = False
        for prev in kept:
            pm = prev["mask"]
            inter = float(np.logical_and(m, pm).sum())
            union = float(np.logical_or(m, pm).sum()) + 1e-6
            contain = inter / (min(float(m.sum()), float(pm.sum())) + 1e-6)
            if (inter / union) > 0.60 or contain > 0.78:
                if prev["area"] < cand["area"] and contain > 0.78:
                    prev.update(cand)
                dup = True
                break
        if not dup:
            kept.append(cand)
    return kept


def _extract_single_eye_graphic_evidence(
    rgb_u8: np.ndarray,
    eye_mask: np.ndarray,
    hair_occ_mask: np.ndarray,
    skin_rgb: np.ndarray,
) -> Optional[Dict[str, Any]]:
    """Decompose an eye instance mask + surrounding pixels into 32-pt upper/lower aperture,
    32-pt character-specific upper eyelash outer silhouette, iris/pupil ellipse, palette, and 128x128 clean RGBA crop.
    """
    h, w, _ = rgb_u8.shape
    ys, xs = np.nonzero(eye_mask)
    if len(xs) < 16:
        return None

    # Determine orientation: normal horizontal vs ~90-deg vertical forehead eye
    bw_px = float(xs.max() - xs.min() + 1)
    bh_px = float(ys.max() - ys.min() + 1)
    cx_px = 0.5 * float(xs.min() + xs.max())
    cy_px = 0.5 * float(ys.min() + ys.max())

    is_vertical_90 = bh_px > 1.32 * bw_px
    # Medial-to-lateral ordering: for left/right horizontal eyes, medial is closer to face center x = w/2
    if is_vertical_90:
        rot_rad = math.pi * 0.5
    else:
        rot_rad = 0.0

    rgb_f = rgb_u8.astype(np.float32) / 255.0
    lum = 0.299 * rgb_f[..., 0] + 0.587 * rgb_f[..., 1] + 0.114 * rgb_f[..., 2]
    sat = rgb_f.max(axis=-1) - rgb_f.min(axis=-1)

    # Expand search band slightly upward/outward for thick graphic upper eyelashes/wings (excluding hair bangs!)
    dil_eye = ndimage.binary_dilation(eye_mask, iterations=5) & (~hair_occ_mask)
    eye_lums = lum[dil_eye]
    dark_thresh = min(float(np.percentile(eye_lums, 30)) + 0.03, 0.36) if len(eye_lums) > 0 else 0.30
    dark_lash_cand = dil_eye & (lum <= dark_thresh)

    # Work in local (u_loc, v_loc) coordinates where u_loc runs medial -> lateral and +v_loc points DOWNWARD
    yy, xx = np.nonzero(eye_mask | dark_lash_cand)
    dx = xx.astype(np.float32) - cx_px
    dy = yy.astype(np.float32) - cy_px
    if is_vertical_90:
        # Rotate -90 deg so vertical major axis becomes horizontal u_loc (bottom->top), +v_loc points right
        u_all = -dy
        v_all = dx
        eye_only = eye_mask[yy, xx]
        flip_medial = False
    else:
        # Medial is closer to image midline w * 0.5
        flip_medial = cx_px < (0.48 * w)
        # If eye is on viewer's left (cx_px < 0.5*w, anatomical right eye), medial is +x -> lateral is -x
        u_all = -dx if flip_medial else dx
        v_all = dy
        eye_only = eye_mask[yy, xx]

    u_eye = u_all[eye_only]
    v_eye = v_all[eye_only]
    u_min, u_max = float(np.percentile(u_eye, 1.0)), float(np.percentile(u_eye, 99.0))
    if u_max - u_min < 4.0:
        return None

    # 32 cosine-spaced stations from medial canthus (t=0) to lateral canthus (t=1)
    t_32 = 0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, 32, dtype=np.float32)))
    u_32 = u_min + t_32 * (u_max - u_min)
    half_bin = max(1.35, (u_max - u_min) / 26.0)

    is_lash_pt = dark_lash_cand[yy, xx]
    is_open_pt = eye_only & (~(is_lash_pt & (v_all < np.median(v_eye))))

    v_up_ap = np.zeros((32,), dtype=np.float32)
    v_lo_ap = np.zeros((32,), dtype=np.float32)
    v_lash_out = np.zeros((32,), dtype=np.float32)

    for i, uc in enumerate(u_32):
        in_col_eye = eye_only & (np.abs(u_all - uc) <= half_bin)
        if not np.any(in_col_eye):
            in_col_eye = eye_only & (np.abs(u_all - uc) <= half_bin * 2.2)
        ve = v_all[in_col_eye] if np.any(in_col_eye) else v_eye
        v_lo = float(np.percentile(ve, 94.0))

        in_col_open = is_open_pt & (np.abs(u_all - uc) <= half_bin)
        if np.any(in_col_open):
            v_up = float(np.percentile(v_all[in_col_open], 8.0))
        else:
            v_up = float(np.percentile(ve, 14.0))

        # Outer upper eyelash envelope (negative v is upward!)
        in_col_lash = (eye_only | is_lash_pt) & (np.abs(u_all - uc) <= half_bin * 1.2)
        if np.any(in_col_lash):
            v_out = min(v_up - 0.9, float(np.percentile(v_all[in_col_lash], 3.0)))
        else:
            v_out = v_up - 1.5

        v_up_ap[i] = min(v_up, v_lo - 0.6)
        v_lo_ap[i] = v_lo
        v_lash_out[i] = min(v_out, v_up_ap[i] - 0.8)

    # Light Savitzky/moving-average smoothing while pinning exact shared medial/lateral canthi on aperture
    kernel = np.array([0.2, 0.6, 0.2], dtype=np.float32)
    for arr in (v_up_ap, v_lo_ap, v_lash_out):
        if len(arr) >= 5:
            sm = np.convolve(np.pad(arr, (1, 1), mode="edge"), kernel, mode="valid")
            arr[:] = sm
    canthus_med_v = 0.5 * (v_up_ap[0] + v_lo_ap[0])
    canthus_lat_v = 0.5 * (v_up_ap[-1] + v_lo_ap[-1])
    v_up_ap[0] = v_lo_ap[0] = canthus_med_v
    v_up_ap[-1] = v_lo_ap[-1] = canthus_lat_v
    # Keep character outer lash wing flare extending slightly past lateral canthus if dark liner wing exists!
    v_lash_out = np.minimum(v_lash_out, v_up_ap - 0.75)

    def to_uv_norm(u_arr: np.ndarray, v_arr: np.ndarray) -> np.ndarray:
        if is_vertical_90:
            px_x = cx_px + v_arr
            px_y = cy_px - u_arr
        else:
            px_x = cx_px + (-u_arr if flip_medial else u_arr)
            px_y = cy_px + v_arr
        return np.stack([np.clip(px_x / w, 0.01, 0.99), np.clip(px_y / h, 0.01, 0.99)], axis=-1).astype(np.float32)

    ap_upper_2d = to_uv_norm(u_32, v_up_ap)
    ap_lower_2d = to_uv_norm(u_32, v_lo_ap)
    lash_outer_2d = to_uv_norm(u_32, v_lash_out)

    # Measure canthal tilt refinement on horizontal eyes
    if not is_vertical_90:
        med_xy, lat_xy = ap_upper_2d[0], ap_upper_2d[-1]
        rot_rad = float(math.atan2(-(lat_xy[1] - med_xy[1]), abs(lat_xy[0] - med_xy[0]) + 1e-5))

    # Iris & Pupil extraction inside eye_mask
    eye_rgb_pts = rgb_f[eye_mask]
    eye_lum_pts = lum[eye_mask]
    eye_sat_pts = sat[eye_mask]
    sclera_sel = (eye_lum_pts > np.percentile(eye_lum_pts, 72)) & (eye_sat_pts < np.percentile(eye_sat_pts, 45) + 0.08)
    sclera_rgb = np.median(eye_rgb_pts[sclera_sel], axis=0) if np.any(sclera_sel) else np.array([0.95, 0.95, 0.97], dtype=np.float32)

    lash_pts = rgb_f[dark_lash_cand] if np.any(dark_lash_cand) else eye_rgb_pts[eye_lum_pts <= np.percentile(eye_lum_pts, 20)]
    lash_rgb = np.median(lash_pts, axis=0) if len(lash_pts) > 0 else np.array([0.10, 0.08, 0.11], dtype=np.float32)

    iris_mask = eye_mask & (~dark_lash_cand) & (~((lum > np.percentile(eye_lum_pts, 75)) & (sat < 0.14)))
    if int(iris_mask.sum()) < 10:
        iris_mask = eye_mask
    iy, ix = np.nonzero(iris_mask)
    icx = float(np.mean(ix)) / w
    icy = float(np.mean(iy)) / h
    irx = max(0.015, float(np.percentile(ix, 95) - np.percentile(ix, 5)) * 0.5 / w)
    iry = max(0.015, float(np.percentile(iy, 95) - np.percentile(iy, 5)) * 0.5 / h)

    iris_rgbs = rgb_f[iy, ix]
    upper_half = iy <= np.median(iy)
    lower_half = ~upper_half
    iris_dark_rgb = np.median(iris_rgbs[upper_half], axis=0) if np.any(upper_half) else np.median(iris_rgbs, axis=0) * 0.7
    iris_base_rgb = np.median(iris_rgbs[lower_half], axis=0) if np.any(lower_half) else np.median(iris_rgbs, axis=0)

    # Pupil core aspect ratio (detects slit vs oval vs round)
    iris_lums = lum[iy, ix]
    pup_sel = iris_lums <= np.percentile(iris_lums, 25)
    if int(pup_sel.sum()) >= 5:
        px_p, py_p = ix[pup_sel], iy[pup_sel]
        prx = float(np.clip((np.percentile(px_p, 92) - np.percentile(px_p, 8)) * 0.5 / (irx * w * 2.0 + 1e-4) * 2.0, 0.18, 0.65))
        pry = float(np.clip((np.percentile(py_p, 92) - np.percentile(py_p, 8)) * 0.5 / (iry * h * 2.0 + 1e-4) * 2.0, 0.22, 0.75))
    else:
        prx, pry = 0.38, 0.44

    # De-occluded 128x128 RGBA eye decal crop
    union_pts = np.vstack([ap_upper_2d, ap_lower_2d, lash_outer_2d])
    bu0, bv0 = union_pts.min(axis=0)
    bu1, bv1 = union_pts.max(axis=0)
    pad_u = max(0.015, 0.22 * float(bu1 - bu0))
    pad_v = max(0.015, 0.26 * float(bv1 - bv0))
    cu0, cv0 = float(max(0.0, bu0 - pad_u)), float(max(0.0, bv0 - pad_v))
    cu1, cv1 = float(min(1.0, bu1 + pad_u)), float(min(1.0, bv1 + pad_v))

    x0_i, y0_i = int(math.floor(cu0 * w)), int(math.floor(cv0 * h))
    x1_i, y1_i = max(x0_i + 4, int(math.ceil(cu1 * w))), max(y0_i + 4, int(math.ceil(cv1 * h)))
    clean_rgb = rgb_u8.copy()
    clean_rgb[hair_occ_mask] = np.clip(skin_rgb * 255.0, 0, 255).astype(np.uint8)
    alpha_full = ndimage.gaussian_filter(((eye_mask | dark_lash_cand) & (~hair_occ_mask)).astype(np.float32), sigma=0.85)
    alpha_u8 = np.clip(alpha_full * 255.0 * 1.15, 0, 255).astype(np.uint8)
    rgba_crop = np.dstack([clean_rgb[y0_i:y1_i, x0_i:x1_i], alpha_u8[y0_i:y1_i, x0_i:x1_i]])
    rgba_128 = np.asarray(Image.fromarray(rgba_crop, mode="RGBA").resize((128, 128), Image.Resampling.BICUBIC), dtype=np.uint8)

    palette = np.stack([sclera_rgb, iris_base_rgb, iris_dark_rgb, lash_rgb], axis=0).astype(np.float32)
    return {
        "rot_rad": float(rot_rad),
        "aperture_upper_2d": ap_upper_2d,
        "aperture_lower_2d": ap_lower_2d,
        "lash_outer_2d": lash_outer_2d,
        "iris_ellipse_2d": np.array([icx, icy, irx, iry], dtype=np.float32),
        "pupil_params": np.array([prx, pry, float(rot_rad if is_vertical_90 else 0.0)], dtype=np.float32),
        "palette_rgb": np.clip(palette, 0.0, 1.0),
        "rgba_atlas": rgba_128,
        "uv_box_2d": np.array([x0_i / w, y0_i / h, x1_i / w, y1_i / h], dtype=np.float32),
    }


def _split_and_dedup_brow_masks(brow_dets: List[Dict[str, Any]], hair_occ: np.ndarray) -> List[np.ndarray]:
    """Split disconnected left/right brow components inside paired SAM-3 brow masks and deduplicate."""
    comps: List[Tuple[float, np.ndarray]] = []
    for bd in brow_dets:
        clean_m = bd["mask"] & (~hair_occ)
        if int(clean_m.sum()) < 10:
            clean_m = bd["mask"]
        labeled, n_cc = ndimage.label(clean_m)
        for cc_i in range(1, n_cc + 1):
            sub = labeled == cc_i
            area = int(sub.sum())
            if area < 18:
                continue
            ys, xs = np.nonzero(sub)
            # Reject false brow-ridge spans wider than 42% of the entire 256px portrait width unless genuinely connected dark ink
            if (xs.max() - xs.min()) > 108:
                continue
            comps.append((float(bd["score"]) * math.sqrt(area), sub))

    comps.sort(key=lambda x: x[0], reverse=True)
    kept: List[np.ndarray] = []
    for _, cm in comps:
        dup = False
        for pm in kept:
            inter = float(np.logical_and(cm, pm).sum())
            contain = inter / (min(float(cm.sum()), float(pm.sum())) + 1e-6)
            iou = inter / (float(np.logical_or(cm, pm).sum()) + 1e-6)
            if iou > 0.45 or contain > 0.70:
                dup = True
                break
        if not dup:
            kept.append(cm)
    return kept
def _extract_brows_evidence(
    rgb_u8: np.ndarray,
    brow_masks: List[np.ndarray],
    hair_occ_mask: np.ndarray,
    midline_u: float = 0.5,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Extract 24-pt brow medial-axis centerline + variable half-width profile w(t) + contralateral amodal completion."""
    h, w, _ = rgb_u8.shape
    rgb_f = rgb_u8.astype(np.float32) / 255.0
    centers, halfws, colors, amodals = [], [], [], []

    raw_brows = []
    dil_hair = ndimage.binary_dilation(hair_occ_mask, iterations=2)
    for bm in brow_masks:
        ys, xs = np.nonzero(bm)
        if len(xs) < 10:
            continue
        touches_hair = bool(np.any(bm & dil_hair))
        span_px = float(xs.max() - xs.min() + 1)
        raw_brows.append((bm, span_px, touches_hair, float(xs.mean()) / w))

    max_span = max([b[1] for b in raw_brows] or [0.0])
    filtered_brows = [
        b[0]
        for b in raw_brows
        if not (max_span > 16.0 and b[1] < 0.42 * max_span)
    ]

    for bm in filtered_brows:
        ys, xs = np.nonzero(bm)
        if len(xs) < 10:
            continue
        cx = float(xs.mean()) / w
        flip_med = cx < midline_u
        u_vals = (-xs.astype(np.float32) if flip_med else xs.astype(np.float32))
        u_min, u_max = float(np.percentile(u_vals, 2.0)), float(np.percentile(u_vals, 98.0))
        if u_max - u_min < 3.0:
            continue
        u_24 = np.linspace(u_min, u_max, 24, dtype=np.float32)
        hbin = max(1.25, (u_max - u_min) / 18.0)
        cl = np.zeros((24, 2), dtype=np.float32)
        hw = np.zeros((24,), dtype=np.float32)
        for i, uc in enumerate(u_24):
            sel = np.abs(u_vals - uc) <= hbin
            if not np.any(sel):
                sel = np.abs(u_vals - uc) <= hbin * 2.5
            yv = ys[sel].astype(np.float32) if np.any(sel) else ys.astype(np.float32)
            y_top, y_bot = float(np.percentile(yv, 8.0)), float(np.percentile(yv, 92.0))
            px_x = -uc if flip_med else uc
            cl[i] = [np.clip(px_x / w, 0.01, 0.99), np.clip(0.5 * (y_top + y_bot) / h, 0.01, 0.99)]
            hw[i] = float(np.clip(0.5 * (y_bot - y_top + 1.2) / h, 0.004, 0.045))

        k3 = np.array([0.25, 0.5, 0.25], dtype=np.float32)
        cl[:, 1] = np.convolve(np.pad(cl[:, 1], (1, 1), mode="edge"), k3, mode="valid")
        hw[:] = np.convolve(np.pad(hw, (1, 1), mode="edge"), k3, mode="valid")

        vis_bm = bm & (~hair_occ_mask)
        col = np.median(rgb_f[vis_bm if np.any(vis_bm) else bm], axis=0).astype(np.float32)
        centers.append(cl)
        halfws.append(hw)
        colors.append(np.clip(col, 0.0, 1.0))
        amodals.append(0)

    # Amodal contralateral brow completion from the character's OWN observed brow (never Mint!) if bangs hid one side
    if len(centers) == 1:
        c0 = centers[0]
        mean_u = float(c0[:, 0].mean())
        if abs(mean_u - midline_u) > 0.035:
            mir = c0.copy()
            mir[:, 0] = np.clip(2.0 * midline_u - c0[:, 0], 0.02, 0.98)
            centers.append(mir)
            halfws.append(halfws[0].copy())
            colors.append(colors[0].copy())
            amodals.append(1)

    if not centers:
        return (
            np.zeros((0, 24, 2), dtype=np.float32),
            np.zeros((0, 24), dtype=np.float32),
            np.zeros((0, 3), dtype=np.float32),
            np.zeros((0,), dtype=np.uint8),
        )
    return (
        np.stack(centers).astype(np.float32),
        np.stack(halfws).astype(np.float32),
        np.stack(colors).astype(np.float32),
        np.array(amodals, dtype=np.uint8),
    )


def _fuse_moge2_and_cranial_support_points(
    moge_depth: np.ndarray,
    moge_mask: np.ndarray,
    bare_skin_mask: np.ndarray,
    pred_verts_can: np.ndarray,
    skin_vert_mask: np.ndarray,
    neck_idx: np.ndarray,
    c2w_4x4: np.ndarray,
    proj_gl_4x4: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Build ray-consistent 3D cranial SDF pointcloud + outward normals + weights + 16-vertex neck ring.
    Combines MoGe-2 bare-skin depth relief along exact camera rays with smooth 360-deg feature-stripped cranial/jaw support.
    """
    h, w = moge_depth.shape
    w2c = np.linalg.inv(c2w_4x4)

    # 1. Feature-stripped smooth cranial support from predicted coarse head volume (excluding pinched eye/lip loops!)
    neck_ring = pred_verts_can[neck_idx].astype(np.float32)
    skin_v = pred_verts_can[skin_vert_mask].astype(np.float32)
    center_3d = skin_v.mean(axis=0)

    # Filter out internal mouth/eye fold vertices by keeping clean outer hull envelope points
    rel = skin_v - center_3d[None, :]
    rad = np.linalg.norm(rel, axis=-1, keepdims=True) + 1e-6
    outward_n = (rel / rad).astype(np.float32)
    # Downsample to ~900 evenly spread cranial envelope points
    step_s = max(1, len(skin_v) // 900)
    env_pts = skin_v[::step_s]
    env_nrm = outward_n[::step_s]
    # De-weight frontal interior points on the coarse prior so MoGe-2 bare-skin relief dominates the front face!
    is_front_face = (env_pts[:, 1] < -0.25) & (np.abs(env_pts[:, 0]) < 0.42) & (env_pts[:, 2] > -0.32) & (env_pts[:, 2] < 0.35)
    env_w = np.where(is_front_face, 0.35, 0.90).astype(np.float32)

    # 2. Unproject MoGe-2 bare-skin pixels along exact calibrated weak-perspective camera rays
    valid_skin = bare_skin_mask & moge_mask & np.isfinite(moge_depth)
    ys, xs = np.nonzero(valid_skin)
    moge_pts_list, moge_nrm_list, moge_w_list = [], [], []

    if len(xs) >= 40:
        # Project outer skin vertices into camera space to calibrate MoGe-2 depth scale & offset
        ones = np.ones((len(skin_v), 1), dtype=np.float32)
        v_cam = (w2c @ np.hstack([skin_v, ones]).T).T[:, :3]
        front_sel = v_cam[:, 2] < 0.0  # OpenGL camera looks down -Z (or check sign via proj_gl)
        v_clip = (proj_gl_4x4 @ (w2c @ np.hstack([skin_v, ones]).T)).T
        v_ndc = v_clip[:, :3] / np.maximum(np.abs(v_clip[:, 3:4]), 1e-6)
        px_u = np.clip(((v_ndc[:, 0] * 0.5 + 0.5) * w).astype(int), 0, w - 1)
        px_v = np.clip(((0.5 - v_ndc[:, 1] * 0.5) * h).astype(int), 0, h - 1)

        on_bare = valid_skin[px_v, px_u] & (v_cam[:, 2] > np.percentile(v_cam[:, 2], 45))
        if int(on_bare.sum()) >= 20:
            z_can_cam = v_cam[on_bare, 2]
            d_moge_at_v = moge_depth[px_v[on_bare], px_u[on_bare]]
            # MoGe depth increases away from camera, OpenGL z_cam decreases away from camera -> negative slope!
            med_d = float(np.median(d_moge_at_v))
            med_zc = float(np.median(z_can_cam))
            iqr_d = max(float(np.percentile(d_moge_at_v, 80) - np.percentile(d_moge_at_v, 20)), 1e-3)
            iqr_zc = float(np.percentile(z_can_cam, 80) - np.percentile(z_can_cam, 20))
            scale_z = float(np.clip(iqr_zc / iqr_d, 0.15, 1.35))

            # Subsample bare-skin pixels on a stride-3 grid (~600-1,200 points)
            sel_pix = np.arange(0, len(xs), 3)
            xs_s, ys_s = xs[sel_pix], ys[sel_pix]
            ndc_x = (xs_s.astype(np.float32) + 0.5) / w * 2.0 - 1.0
            ndc_y = 1.0 - (ys_s.astype(np.float32) + 0.5) / h * 2.0
            z_c = med_zc - np.clip((moge_depth[ys_s, xs_s] - med_d) * scale_z, -0.22, 0.22)

            # Invert ortho/weak-perspective proj_gl_4x4: ndc_x = P00 * x_c + P03, ndc_y = P11 * y_c + P13
            x_c = (ndc_x - proj_gl_4x4[0, 3]) / max(abs(float(proj_gl_4x4[0, 0])), 1e-5)
            y_c = (ndc_y - proj_gl_4x4[1, 3]) / max(abs(float(proj_gl_4x4[1, 1])), 1e-5)
            pts_cam = np.stack([x_c, y_c, z_c, np.ones_like(z_c)], axis=-1)
            pts_can = (c2w_4x4 @ pts_cam.T).T[:, :3].astype(np.float32)

            n_m = pts_can - center_3d[None, :]
            n_m /= np.maximum(np.linalg.norm(n_m, axis=-1, keepdims=True), 1e-6)
            moge_pts_list.append(pts_can)
            moge_nrm_list.append(n_m.astype(np.float32))
            moge_w_list.append(np.ones((len(pts_can),), dtype=np.float32))

            # Bilateral symmetry completion for occluded opposite cheek/forehead
            sym_pts = pts_can.copy()
            sym_pts[:, 0] *= -1.0
            sym_n = n_m.copy()
            sym_n[:, 0] *= -1.0
            moge_pts_list.append(sym_pts)
            moge_nrm_list.append(sym_n.astype(np.float32))
            moge_w_list.append(np.full((len(sym_pts),), 0.55, dtype=np.float32))

    # 3. Pin exact 16-vertex TotalBody neck socket ring with highest weight
    neck_n = neck_ring - np.array([[0.0, neck_ring[:, 1].mean(), neck_ring[:, 2].mean()]], dtype=np.float32)
    neck_n[:, 2] = 0.0
    neck_n /= np.maximum(np.linalg.norm(neck_n, axis=-1, keepdims=True), 1e-6)

    all_pts = np.vstack([env_pts, *moge_pts_list, neck_ring]).astype(np.float32)
    all_nrm = np.vstack([env_nrm, *moge_nrm_list, neck_n]).astype(np.float32)
    all_w = np.concatenate([env_w, *moge_w_list, np.full((len(neck_ring),), 2.0, dtype=np.float32)]).astype(np.float32)
    return all_pts, all_nrm, all_w, neck_ring


def _render_evidence_card(
    rgb_u8: np.ndarray,
    eyes: List[Dict[str, Any]],
    brow_cl: np.ndarray,
    brow_hw: np.ndarray,
    brow_amodal: np.ndarray,
    mode_label: str,
    title: str,
) -> Image.Image:
    im = Image.fromarray(rgb_u8.copy())
    dr = ImageDraw.Draw(im)
    h, w, _ = rgb_u8.shape

    for e in eyes:
        up = e["aperture_upper_2d"] * np.array([[w, h]])
        lo = e["aperture_lower_2d"] * np.array([[w, h]])
        lash = e["lash_outer_2d"] * np.array([[w, h]])
        icx, icy, irx, iry = e["iris_ellipse_2d"]
        dr.ellipse([(icx - irx) * w, (icy - iry) * h, (icx + irx) * w, (icy + iry) * h], outline=(180, 120, 255), width=1)
        dr.line([tuple(p) for p in lo], fill=(0, 240, 210), width=2)
        dr.line([tuple(p) for p in up], fill=(0, 255, 140), width=2)
        dr.line([tuple(p) for p in lash], fill=(255, 70, 160), width=2)

    for bi in range(len(brow_cl)):
        cl = brow_cl[bi] * np.array([[w, h]])
        hw_px = brow_hw[bi] * h
        col = (140, 220, 255) if brow_amodal[bi] else (255, 210, 40)
        top_c = [(float(cl[j, 0]), float(cl[j, 1] - hw_px[j])) for j in range(len(cl))]
        bot_c = [(float(cl[j, 0]), float(cl[j, 1] + hw_px[j])) for j in range(len(cl) - 1, -1, -1)]
        dr.polygon(top_c + bot_c, outline=col)

    dr.rectangle([0, 0, w - 1, 20], fill=(14, 17, 24))
    dr.text((4, 4), f"{title} | {mode_label} | E={len(eyes)} B={len(brow_cl)}", fill=(240, 245, 255))
    return im


def main() -> int:
    from moge.model.v2 import MoGeModel
    from sam3.model.sam3_image_processor import Sam3Processor
    from sam3.model_builder import build_sam3_image_model

    out_root = ROOT / "runs/m5_constructive_packets"
    out_root.mkdir(parents=True, exist_ok=True)
    master_dir = ROOT / "runs/masters_v1/mint_v1"
    h1_ckpt_p = ROOT / "runs/m4_h1_sam3_identity_loss/best.pt"

    base_sources = [
        {"src_id": "vipe_1509_v0", "img": ROOT / "data/vipe/renders/vipe_1509_v0.png", "tok": ROOT / "data/vipe/tokens/vipe_1509.npz", "vi": 0, "default_mode": "anime_25d_constructed"},
        {"src_id": "vipe_2603_v0", "img": ROOT / "data/vipe/renders/vipe_2603_v0.png", "tok": ROOT / "data/vipe/tokens/vipe_2603.npz", "vi": 0, "default_mode": "anime_25d_constructed"},
        {"src_id": "vipe_2517_v2", "img": ROOT / "data/vipe/renders/vipe_2517_v2.png", "tok": ROOT / "data/vipe/tokens/vipe_2517.npz", "vi": 2, "default_mode": "anime_25d_constructed"},
        {"src_id": "ict_0000_v0", "img": ROOT / "data/ict/renders/ict_0000_v0.png", "tok": ROOT / "data/ict/tokens/ict_0000.npz", "vi": 0, "default_mode": "spherical_globe_3d"},
        {"src_id": "nonstd_triclops_3eye_vert90", "img": ROOT / "runs/m4_sam3_cache/nonstandard_eval/nonstd_triclops_3eye_vert90.png", "tok": None, "vi": 0, "default_mode": "anime_25d_constructed"},
    ]

    t0 = time.time()
    cards: List[Image.Image] = []
    manifest_rows: List[Dict[str, Any]] = []

    with acquire_gpu_lease("m5_extract_evidence", estimated_vram_gib=7.5, exclusive=False):
        device = torch.device("cuda")
        # 1. Load SAM 3, MoGe-2-ViT-L, and M4-H1 Camera/Coarse Envelope Predictor
        sam_model = build_sam3_image_model(checkpoint_path=str(SAM3_CKPT), device="cuda", eval_mode=True, load_from_HF=False)
        sam_proc = Sam3Processor(sam_model, resolution=1008, device="cuda", confidence_threshold=0.25)
        moge_model = MoGeModel.from_pretrained(str(MOGE_CKPT)).to(device).eval()

        catalog, master_ctx, arch_lm = load_master_context(master_dir, device)
        intent_net = TotalHeadIntentNet(dino_dim=1024, d_model=192, num_heads=6, num_patches=256).to(device)
        intent_net.load_state_dict(torch.load(h1_ckpt_p, map_location=device, weights_only=False)["model_state"], strict=False)
        intent_net.eval()

        neck_idx = master_ctx.loop_indices["neck"].detach().cpu().numpy()
        skin_vmask = (master_ctx.vert_slots.detach().cpu().numpy() == 0)

        for src in base_sources:
            pil = Image.open(src["img"]).convert("RGB").resize((256, 256), Image.Resampling.BILINEAR)
            rgb_u8 = np.asarray(pil, dtype=np.uint8)
            rgb_f = rgb_u8.astype(np.float32) / 255.0

            # SAM 3 masks
            eye_dets = _sam3_masks(sam_proc, pil, "eye", score_thresh=0.42)
            brow_dets = _sam3_masks(sam_proc, pil, "eyebrow", score_thresh=0.40)
            hair_dets = _sam3_masks(sam_proc, pil, "hair", score_thresh=0.30)
            face_dets = _sam3_masks(sam_proc, pil, "face", score_thresh=0.25)

            hair_occ = np.zeros((256, 256), dtype=bool)
            for hd in hair_dets:
                hair_occ |= hd["mask"]
            clean_brow_masks = _split_and_dedup_brow_masks(brow_dets, hair_occ)
            all_brows_m = np.zeros((256, 256), dtype=bool)
            for bm in clean_brow_masks:
                all_brows_m |= bm

            # Filter any eye false-positive that is actually an eyebrow above an eyepatch
            filtered_eye_dets = []
            for ed in eye_dets:
                em = ed["mask"]
                brow_overlap = float(np.logical_and(em, all_brows_m).sum()) / (float(em.sum()) + 1e-6)
                if brow_overlap > 0.45:
                    continue
                filtered_eye_dets.append(ed)
            eye_dets = filtered_eye_dets

            all_eyes_m = np.zeros((256, 256), dtype=bool)
            for ed in eye_dets:
                all_eyes_m |= ed["mask"]
            # Strip any upper-eyelash bleed from clean_brow_masks
            eye_guard = ndimage.binary_dilation(all_eyes_m, iterations=2)
            clean_brow_masks = [bm & (~eye_guard) for bm in clean_brow_masks if int((bm & (~eye_guard)).sum()) >= 10]
            face_m = np.zeros((256, 256), dtype=bool)
            for fd in face_dets:
                face_m |= fd["mask"]
            if int(face_m.sum()) < 200:
                # Studio background fallback
                bg = np.median(np.vstack([rgb_f[:6].reshape(-1, 3), rgb_f[-6:].reshape(-1, 3)]), axis=0)
                face_m = (np.linalg.norm(rgb_f - bg[None, None, :], axis=-1) > 0.08) & (~hair_occ)

            bare_skin_m = face_m & (~hair_occ) & (~ndimage.binary_dilation(all_eyes_m | all_brows_m, iterations=3))
            skin_rgb = np.median(rgb_f[bare_skin_m], axis=0).astype(np.float32) if int(bare_skin_m.sum()) >= 30 else np.array([0.92, 0.80, 0.77], dtype=np.float32)

            # MoGe-2 depth & mask
            ten_img = torch.tensor(rgb_f, dtype=torch.float32, device=device).permute(2, 0, 1)
            with torch.no_grad():
                moge_out = moge_model.infer(ten_img, use_fp16=True)
            moge_depth = moge_out["depth"].detach().float().cpu().numpy()
            moge_mask = moge_out["mask"].detach().cpu().numpy().astype(bool)

            # Calibrated camera & coarse outer hull envelope
            if src["tok"] is not None and src["tok"].exists():
                tk = c.load_npz_strict(src["tok"])
                p_t = torch.as_tensor(tk["patches"][src["vi"]][None], dtype=torch.float32, device=device)
                c_t = torch.as_tensor(tk["cls"][src["vi"]][None], dtype=torch.float32, device=device)
            else:
                p_t, c_t, _ = extract_dinov2_tokens(src["img"], device)
            rgb128 = torch.as_tensor(
                (np.asarray(pil.resize((128, 128), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0).transpose(2, 0, 1)[None],
                dtype=torch.float32,
                device=device,
            )
            with torch.no_grad():
                i_out = intent_net(
                    patches=p_t, cls_tok=c_t, master=master_ctx, arch_landmarks=arch_lm,
                    arch_id=0, image_hw=(256, 256), mask_hw=(128, 128), rgb_128=rgb128,
                )
            c2w = i_out["camera_to_canonical"][0].detach().cpu().numpy().astype(np.float32)
            proj_gl = i_out["projection_gl"][0].detach().cpu().numpy().astype(np.float32)
            pred_v = i_out["pred_verts"][0].detach().cpu().numpy().astype(np.float32)

            c_pts, c_nrms, c_w, neck_ring = _fuse_moge2_and_cranial_support_points(
                moge_depth, moge_mask, bare_skin_m, pred_v, skin_vmask, neck_idx, c2w, proj_gl
            )

            # Sub-organ eye graphic decomposition (sorted left-to-right then top-to-bottom)
            eyes_ev: List[Dict[str, Any]] = []
            for ed in eye_dets:
                ev = _extract_single_eye_graphic_evidence(rgb_u8, ed["mask"], hair_occ, skin_rgb)
                if ev is not None:
                    eyes_ev.append(ev)
            eyes_ev.sort(key=lambda e: (round(float(e["iris_ellipse_2d"][1]), 1), float(e["iris_ellipse_2d"][0])))

            # Project 3D head midline x=0 to 2D u_mid for accurate brow contralateral completion under yaw!
            w2c = np.linalg.inv(c2w)
            mid_clip = proj_gl @ (w2c @ np.array([0.0, -0.45, 0.08, 1.0], dtype=np.float32))
            u_mid = float(np.clip((mid_clip[0] / max(abs(float(mid_clip[3])), 1e-6)) * 0.5 + 0.5, 0.25, 0.75))
            brow_cl, brow_hw, brow_col, brow_am = _extract_brows_evidence(
                rgb_u8, clean_brow_masks, hair_occ, midline_u=u_mid
            )

            # Emit packets: for vipe_1509_v0, emit ALL THREE TotalEye modes so M5 PoC proves 3-style topology switching on the identical input!
            modes_to_emit = (
                list(c.CONSTRUCTIVE_EYE_MODES)
                if src["src_id"] == "vipe_1509_v0"
                else [src["default_mode"]]
            )
            img_sha = c.sha256_file(src["img"])

            for mode_name in modes_to_emit:
                pkt_id = f"{src['src_id']}__{mode_name}" if len(modes_to_emit) > 1 else src["src_id"]
                k_e = len(eyes_ev)
                k_b = len(brow_cl)
                mode_id = c.CONSTRUCTIVE_EYE_MODE_TO_ID[mode_name]

                arrays = {
                    "cranium_pts_3d": c_pts,
                    "cranium_normals_3d": c_nrms,
                    "cranium_weights": c_w,
                    "neck_ring_3d": neck_ring,
                    "skin_albedo_rgb": skin_rgb,
                    "eye_mode_id": np.full((k_e,), mode_id, dtype=np.int32),
                    "eye_rot_rad": np.array([e["rot_rad"] for e in eyes_ev], dtype=np.float32) if k_e else np.zeros((0,), dtype=np.float32),
                    "eye_aperture_upper_2d": np.stack([e["aperture_upper_2d"] for e in eyes_ev]) if k_e else np.zeros((0, 32, 2), dtype=np.float32),
                    "eye_aperture_lower_2d": np.stack([e["aperture_lower_2d"] for e in eyes_ev]) if k_e else np.zeros((0, 32, 2), dtype=np.float32),
                    "eye_lash_outer_2d": np.stack([e["lash_outer_2d"] for e in eyes_ev]) if k_e else np.zeros((0, 32, 2), dtype=np.float32),
                    "eye_iris_ellipse_2d": np.stack([e["iris_ellipse_2d"] for e in eyes_ev]) if k_e else np.zeros((0, 4), dtype=np.float32),
                    "eye_pupil_params": np.stack([e["pupil_params"] for e in eyes_ev]) if k_e else np.zeros((0, 3), dtype=np.float32),
                    "eye_palette_rgb": np.stack([e["palette_rgb"] for e in eyes_ev]) if k_e else np.zeros((0, 4, 3), dtype=np.float32),
                    "eye_rgba_atlas": np.stack([e["rgba_atlas"] for e in eyes_ev]) if k_e else np.zeros((0, 128, 128, 4), dtype=np.uint8),
                    "eye_uv_box_2d": np.stack([e["uv_box_2d"] for e in eyes_ev]) if k_e else np.zeros((0, 4), dtype=np.float32),
                    "brow_centerline_2d": brow_cl,
                    "brow_halfwidth_2d": brow_hw,
                    "brow_color_rgb": brow_col,
                    "brow_amodal_completed": brow_am,
                }
                meta = {
                    "schema": c.CONSTRUCTIVE_M5_SCHEMA_V1,
                    "run_id": "m5_poc_v1",
                    "sample_id": pkt_id,
                    "source_image": str(src["img"].relative_to(ROOT)),
                    "image_sha256": img_sha,
                    "mouth_enabled": False,
                    "num_eyes": k_e,
                    "num_brows": k_b,
                    "eye_modes": [mode_name] * k_e,
                    "camera": {
                        "camera_to_canonical_4x4": c2w.tolist(),
                        "projection_gl_4x4": proj_gl.tolist(),
                        "image_hw": [256, 256],
                    },
                }
                c.validate_constructive_m5_packet(meta, arrays)
                p_dir = out_root / "packets" / pkt_id
                p_dir.mkdir(parents=True, exist_ok=True)
                npz_p = c.atomic_save_npz(p_dir / "constructive.npz", arrays)
                meta["payload_sha256"] = c.sha256_file(npz_p)
                c.atomic_write_json(p_dir / "constructive.json", meta)

                manifest_rows.append(
                    {
                        "packet_id": pkt_id,
                        "eye_mode": mode_name,
                        "num_eyes": k_e,
                        "num_brows": k_b,
                        "cranium_points": int(len(c_pts)),
                        "packet_dir": str(p_dir.relative_to(ROOT)),
                    }
                )
                if mode_name == modes_to_emit[0]:
                    cards.append(_render_evidence_card(rgb_u8, eyes_ev, brow_cl, brow_hw, brow_am, mode_name[:9], src["src_id"][:15]))

        peak_vram = float(torch.cuda.max_memory_allocated(device) / (1024**3))

    cols = 3
    rows_n = (len(cards) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * 256, rows_n * 256), (16, 18, 24))
    for i, card in enumerate(cards):
        sheet.paste(card, ((i % cols) * 256, (i // cols) * 256))
    sheet.save(out_root / "m5_evidence_audit_sheet.png")

    summary = {
        "schema": c.CONSTRUCTIVE_M5_SCHEMA_V1,
        "elapsed_s": round(time.time() - t0, 2),
        "peak_vram_gib": round(peak_vram, 3),
        "packets": manifest_rows,
        "audit_sheet": "runs/m5_constructive_packets/m5_evidence_audit_sheet.png",
    }
    c.atomic_write_json(out_root / "summary.json", summary)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
