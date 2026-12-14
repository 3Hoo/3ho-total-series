"""Extract 2D anime facial feature curves (eyebrows, upper/lower eyelashes, eye openings, mouth)
from a front portrait image and project them onto the 3D Stage 1 outer head mesh.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import trimesh
from PIL import Image, ImageDraw
from scipy.ndimage import binary_dilation, binary_erosion, label
from scipy.spatial import cKDTree

from total_head.geometry import compute_vertex_normals, padded_quads_to_tris


def _smooth_1d_curve(pts: np.ndarray, iters: int = 2) -> np.ndarray:
    """Smooth interior 2D polyline points while keeping inner/outer endpoints fixed."""
    out = pts.copy()
    for _ in range(iters):
        if len(out) >= 3:
            nxt = out.copy()
            nxt[1:-1] = 0.25 * out[:-2] + 0.50 * out[1:-1] + 0.25 * out[2:]
            out = nxt
    return out


def _bin_curve_along_x(
    xs: np.ndarray,
    ys: np.ndarray,
    n_pts: int,
    inner_to_outer: bool,
    mid_x: float,
    min_half_w: float = 2.0,
    y_quantile: float = 0.50,
    max_half_w: float = 14.0,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Bin scattered curve pixels into n_pts smoothed points ordered inner->outer, plus top/bot/half_width."""
    x_lo, x_hi = float(xs.min()), float(xs.max())
    edges = np.linspace(x_lo, x_hi, n_pts + 1)
    cx_list, cy_list, yt_list, yb_list, hw_list = [], [], [], [], []
    last_y = float(np.quantile(ys, y_quantile))
    last_hw = min_half_w
    for i in range(n_pts):
        m = (xs >= edges[i]) & (xs <= edges[i + 1] + 1e-3)
        bx = 0.5 * (edges[i] + edges[i + 1])
        if np.any(m):
            by_arr = ys[m]
            cy = float(np.quantile(by_arr, y_quantile))
            yt = float(np.quantile(by_arr, 0.10))
            yb = float(np.quantile(by_arr, 0.90))
            hw = float(np.clip(0.5 * (yb - yt), min_half_w, max_half_w))
            last_y, last_hw = cy, hw
        else:
            cy, hw = last_y, last_hw
            yt, yb = cy - hw, cy + hw
        cx_list.append(bx)
        cy_list.append(cy)
        yt_list.append(yt)
        yb_list.append(yb)
        hw_list.append(hw)

    pts = _smooth_1d_curve(np.column_stack([cx_list, cy_list]).astype(np.float32), iters=2)
    y_top = np.asarray(yt_list, dtype=np.float32)
    y_bot = np.asarray(yb_list, dtype=np.float32)
    hws = np.asarray(hw_list, dtype=np.float32)

    # Order inner (closer to mid_x) -> outer (farther from mid_x)
    if inner_to_outer and abs(pts[0, 0] - mid_x) > abs(pts[-1, 0] - mid_x):
        pts = pts[::-1].copy()
        y_top = y_top[::-1].copy()
        y_bot = y_bot[::-1].copy()
        hws = hws[::-1].copy()
    return pts, y_top, y_bot, hws


def _resample_2d(pts: np.ndarray, n_out: int) -> np.ndarray:
    if len(pts) == n_out:
        return pts.astype(np.float32)
    diffs = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(diffs)])
    tot = max(float(s[-1]), 1e-6)
    s /= tot
    t_new = np.linspace(0.0, 1.0, n_out)
    return np.column_stack([np.interp(t_new, s, pts[:, 0]), np.interp(t_new, s, pts[:, 1])]).astype(np.float32)


def extract_2d_facial_contours(front_image_path: Path, debug_out: Optional[Path] = None) -> Dict:
    """Extract Tatsumaki-exact 2D brow, lash, eyelid opening, mouth contours and skin inpaint mask."""
    im_pil = Image.open(front_image_path).convert("RGB")
    rgb = np.asarray(im_pil, dtype=np.float32) / 255.0
    H, W, _ = rgb.shape

    bg = np.median(
        np.concatenate([rgb[:16, :].reshape(-1, 3), rgb[-16:, :].reshape(-1, 3), rgb[:, :16].reshape(-1, 3), rgb[:, -16:].reshape(-1, 3)], axis=0),
        axis=0,
    )
    fg = np.linalg.norm(rgb - bg[None, None, :], axis=2) > 0.06
    fg = binary_dilation(binary_erosion(fg, iterations=2), iterations=2)
    ys, xs = np.nonzero(fg)
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    mid_x = 0.5 * (x0 + x1)
    fw, fh = max(x1 - x0, 1), max(y1 - y0, 1)

    # Estimate clean skin reference color in mid cheek/forehead
    fx0, fx1 = x0 + int(0.30 * fw), x0 + int(0.70 * fw)
    fy0, fy1 = y0 + int(0.24 * fh), y0 + int(0.70 * fh)
    lum = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    skin_patch = rgb[fy0:fy1, fx0:fx1]
    sp_lum = lum[fy0:fy1, fx0:fx1]
    sp_chr = skin_patch.max(axis=2) - skin_patch.min(axis=2)
    skin_ok = skin_patch[(sp_lum > 0.72) & (sp_chr < 0.22)]
    skin_col = np.median(skin_ok, axis=0) if len(skin_ok) > 20 else np.array([0.96, 0.87, 0.81], dtype=np.float32)
    skin_lum = float(0.299 * skin_col[0] + 0.587 * skin_col[1] + 0.114 * skin_col[2])

    green_mask = (rgb[:, :, 1] > rgb[:, :, 0] + 0.035) & (rgb[:, :, 1] > rgb[:, :, 2] * 0.92) & (lum < 0.75) & fg
    dark_mask = (lum < skin_lum - 0.30) & fg

    brow_eye_band = np.zeros((H, W), dtype=bool)
    brow_eye_band[y0 + int(0.32 * fh) : y0 + int(0.60 * fh), x0 + int(0.14 * fw) : x0 + int(0.86 * fw)] = True
    eye_band = np.zeros((H, W), dtype=bool)
    eye_band[y0 + int(0.42 * fh) : y0 + int(0.64 * fh), x0 + int(0.14 * fw) : x0 + int(0.86 * fw)] = True

    gx_grid = np.arange(W)[None, :]
    gy_grid = np.arange(H)[:, None]
    sides = {
        "l": gx_grid > mid_x + 0.03 * fw,   # Screen RIGHT = anatomical Left (+X)
        "r": gx_grid < mid_x - 0.03 * fw,   # Screen LEFT  = anatomical Right (-X)
    }

    inpaint = np.zeros((H, W), dtype=bool)
    curves: Dict[str, np.ndarray] = {}
    hws: Dict[str, np.ndarray] = {}

    for side, s_mask in sides.items():
        # 1) Separate Eyebrow (UPPER green component) from Iris (LOWER round green component)
        g_lbl, g_nc = label(green_mask & brow_eye_band & s_mask)
        g_comps = []
        for cid in range(1, g_nc + 1):
            cm = g_lbl == cid
            area = int(cm.sum())
            if area < 40:
                continue
            cy_i, cx_i = np.nonzero(cm)
            g_comps.append((float(cy_i.mean()), float(cx_i.mean()), area, cm))
        g_comps.sort(key=lambda t: t[0])  # Top to bottom!

        if len(g_comps) >= 2:
            # Topmost green component is Eyebrow; next green component below is Iris
            _, _, _, bm_sel = g_comps[0]
            iy_mean, ix_mean, _, iris_sel = g_comps[1]
            iy_pts, ix_pts = np.nonzero(iris_sel)
            ix_c, iy_c = float(np.median(ix_pts)), float(np.median(iy_pts))
            iris_top = float(iy_pts.min())
            iris_bot = float(iy_pts.max())
            by, bx = np.nonzero(bm_sel)
            inpaint |= binary_dilation(bm_sel, iterations=6)
        elif len(g_comps) == 1:
            ym, _, _, cm = g_comps[0]
            if ym < y0 + 0.46 * fh:
                bm_sel = cm
                by, bx = np.nonzero(bm_sel)
                inpaint |= binary_dilation(bm_sel, iterations=6)
                ix_c, iy_c = float(bx.mean()), y0 + 0.52 * fh
                iris_top, iris_bot = iy_c - 0.035 * fh, iy_c + 0.035 * fh
            else:
                iy_pts, ix_pts = np.nonzero(cm)
                ix_c, iy_c = float(np.median(ix_pts)), float(np.median(iy_pts))
                iris_top, iris_bot = float(iy_pts.min()), float(iy_pts.max())
                sgn = 1.0 if side == "l" else -1.0
                bx = np.linspace(mid_x + sgn * 0.08 * fw, mid_x + sgn * 0.28 * fw, 20)
                by = np.full_like(bx, y0 + 0.41 * fh)
        else:
            sgn = 1.0 if side == "l" else -1.0
            bx = np.linspace(mid_x + sgn * 0.08 * fw, mid_x + sgn * 0.28 * fw, 20)
            by = np.full_like(bx, y0 + 0.41 * fh)
            ix_c, iy_c = float(bx.mean()), y0 + 0.52 * fh
            iris_top, iris_bot = iy_c - 0.035 * fh, iy_c + 0.035 * fh

        # Also include the dark outer tip pixels directly adjacent to the green eyebrow
        if len(g_comps) >= 1 and g_comps[0][0] < y0 + 0.46 * fh:
            tip_win = binary_dilation(bm_sel, iterations=18) & (lum < skin_lum - 0.18) & brow_eye_band & s_mask & (gy_grid < iris_top - 6.0)
            by, bx = np.nonzero(bm_sel | tip_win)
            inpaint |= binary_dilation(bm_sel | tip_win, iterations=6)

        b_pts, _, _, b_hw = _bin_curve_along_x(
            bx.astype(np.float32), by.astype(np.float32), 9, True, mid_x, min_half_w=3.2, y_quantile=0.50, max_half_w=9.0
        )
        curves[f"brow_{side}"] = b_pts
        hws[f"brow_{side}"] = b_hw

        # 2) Upper eyelash arch: dark connected component strictly BELOW eyebrow and AROUND/ABOVE iris top
        brow_lowest_y = float(b_pts[:, 1].max())
        up_win = (
            dark_mask
            & eye_band
            & s_mask
            & (gy_grid > min(brow_lowest_y + 4.0, iris_top - 6.0))
            & (gy_grid < iy_c + 0.002 * fh)
        )
        if len(g_comps) >= 1 and g_comps[0][0] < y0 + 0.46 * fh:
            up_win &= ~binary_dilation(g_comps[0][3], iterations=4)

        ulbl, unc = label(up_win)
        if unc > 0:
            usizes = np.bincount(ulbl.ravel())[1:]
            best_u = int(np.argmax(usizes)) + 1
            up_sel = ulbl == best_u
            uy, ux = np.nonzero(up_sel)
            inpaint |= binary_dilation(up_sel, iterations=6)
        else:
            ux = b_pts[:, 0]
            uy = np.full_like(ux, iris_top)

        # Track upper arch ridge (quantile 0.25) so central pupil connection never pulls the lash curve downward
        ul_pts, ul_top, ul_bot, ul_hw = _bin_curve_along_x(
            ux.astype(np.float32), uy.astype(np.float32), 9, True, mid_x, min_half_w=3.2, y_quantile=0.25, max_half_w=7.0
        )
        curves[f"upper_lash_{side}"] = ul_pts
        hws[f"upper_lash_{side}"] = ul_hw
        # Upper eyelid opening tracks smoothly just beneath the upper eyelash arch
        up_lid = np.column_stack([ul_pts[:, 0], ul_pts[:, 1] + 5.5]).astype(np.float32)
        up_lid[0, 1] += 4.0
        up_lid[-1, 1] += 3.0
        up_lid = _smooth_1d_curve(up_lid, iters=2)
        curves[f"upper_lid_{side}"] = up_lid

        # 3) Lower eyelash / lower lid rim directly below iris bottom (clipped between inner and outer lash corners)
        ul_x0, ul_x1 = float(ul_pts[:, 0].min()), float(ul_pts[:, 0].max())
        lo_win = (
            (lum < skin_lum - 0.11)
            & eye_band
            & s_mask
            & (gy_grid >= iris_bot - 4.0)
            & (gy_grid <= iris_bot + 16.0)
            & (gx_grid >= ul_x0 + 0.08 * (ul_x1 - ul_x0))
            & (gx_grid <= ul_x1 - 0.14 * (ul_x1 - ul_x0))
        )
        ly, lx = np.nonzero(lo_win)
        if len(lx) >= 10:
            ll_pts, _, _, ll_hw = _bin_curve_along_x(
                lx.astype(np.float32), ly.astype(np.float32), 9, True, mid_x, min_half_w=1.8, y_quantile=0.60, max_half_w=4.5
            )
            ll_pts[0] = 0.25 * ll_pts[0] + 0.75 * up_lid[0] + np.array([0.0, 4.0], dtype=np.float32)
            ll_pts[-1] = 0.25 * ll_pts[-1] + 0.75 * up_lid[-1] + np.array([0.0, 3.0], dtype=np.float32)
            ll_pts = _smooth_1d_curve(ll_pts, iters=3)
            inpaint |= binary_dilation(lo_win, iterations=6)
        else:
            ll_pts = up_lid.copy()
            ll_pts[:, 1] = iris_bot + 2.0
            ll_pts[0] = up_lid[0] + np.array([0.0, 4.0], dtype=np.float32)
            ll_pts[-1] = up_lid[-1] + np.array([0.0, 3.0], dtype=np.float32)
            ll_pts = _smooth_1d_curve(ll_pts, iters=2)
            ll_hw = np.full(9, 1.8, dtype=np.float32)
        curves[f"lower_lash_{side}"] = ll_pts
        hws[f"lower_lash_{side}"] = ll_hw
        curves[f"lower_lid_{side}"] = ll_pts.copy()

        # Paint whole sclera+iris eye polygon into skin inpaint mask
        poly_eye = np.concatenate([up_lid, ll_pts[::-1]], axis=0)
        mask_im = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask_im).polygon([tuple(map(float, p)) for p in poly_eye], fill=255)
        eye_fill = np.asarray(mask_im) > 0
        inpaint |= binary_dilation(eye_fill, iterations=7)

    # 4) Mouth lip crease in tight lower center face band (keep both halves across central highlight gap)
    mouth_band = np.zeros((H, W), dtype=bool)
    mouth_band[y0 + int(0.66 * fh) : y0 + int(0.74 * fh), x0 + int(0.39 * fw) : x0 + int(0.61 * fw)] = True
    m_dark = (lum < skin_lum - 0.14) & mouth_band & fg
    my, mx = np.nonzero(m_dark)
    if len(mx) >= 6:
        y_med_m = float(np.median(my))
        keep_m = np.abs(my - y_med_m) <= 10.0
        mx, my = mx[keep_m], my[keep_m]
    if len(mx) >= 6:
        mx_lo, mx_hi = float(np.quantile(mx, 0.02)), float(np.quantile(mx, 0.98))
        my_mid = float(np.median(my))
        half_m = float(np.clip(0.5 * (mx_hi - mx_lo), 16.0, 0.11 * fw))
        cx_m = 0.5 * (mx_lo + mx_hi)
        my_lo_pts = []
        t_u = np.linspace(0.0, np.pi, 7)[:-1]
        for th in t_u:
            my_lo_pts.append([cx_m - half_m * np.cos(th), my_mid - 3.2 * np.sin(th)])
        for th in t_u:
            my_lo_pts.append([cx_m + half_m * np.cos(th), my_mid + 3.8 * np.sin(th)])
        curves["mouth_outer"] = np.asarray(my_lo_pts, dtype=np.float32)
    else:
        cx_m, cy_m = mid_x, y0 + 0.70 * fh
        th = np.linspace(0.0, 2.0 * np.pi, 12, endpoint=False)
        curves["mouth_outer"] = np.column_stack([cx_m - 22.0 * np.cos(th), cy_m + 4.0 * np.sin(th)]).astype(np.float32)

    # Eye iris crop centered cleanly around character's left eye (+X = screen right)
    ex_c = int(round(float(curves["upper_lid_l"][:, 0].mean())))
    ey_c = int(round(0.5 * (float(curves["upper_lid_l"][:, 1].mean()) + float(curves["lower_lid_l"][:, 1].mean()))))
    half_e = max(24, int(round(0.11 * fw)))
    eye_crop = im_pil.crop((max(0, ex_c - half_e), max(0, ey_c - half_e), min(W, ex_c + half_e), min(H, ey_c + half_e))).resize(
        (512, 512), Image.Resampling.LANCZOS
    )

    if debug_out is not None:
        debug_out.parent.mkdir(parents=True, exist_ok=True)
        dbg = im_pil.copy()
        drw = ImageDraw.Draw(dbg)
        drw.rectangle([x0, y0, x1, y1], outline=(180, 180, 180), width=2)
        palette_dbg = [
            ("brow_l", (40, 220, 90)),
            ("brow_r", (40, 220, 90)),
            ("upper_lash_l", (240, 50, 50)),
            ("upper_lash_r", (240, 50, 50)),
            ("lower_lash_l", (255, 160, 40)),
            ("lower_lash_r", (255, 160, 40)),
            ("upper_lid_l", (40, 220, 255)),
            ("upper_lid_r", (40, 220, 255)),
            ("lower_lid_l", (80, 140, 255)),
            ("lower_lid_r", (80, 140, 255)),
            ("mouth_outer", (255, 230, 50)),
        ]
        for k, col in palette_dbg:
            pts = curves[k]
            coords = [tuple(map(float, p)) for p in pts]
            if k == "mouth_outer":
                coords.append(coords[0])
            drw.line(coords, fill=col, width=3)
            for p in pts:
                drw.ellipse([p[0] - 2.5, p[1] - 2.5, p[0] + 2.5, p[1] + 2.5], fill=col)
        dbg.crop((max(0, x0 - 30), max(0, y0 - 20), min(W, x1 + 30), min(H, y1 + 20))).save(debug_out)

    return {
        "image_size": (W, H),
        "fg_bbox": (x0, y0, x1, y1),
        "curves": curves,
        "half_widths_px": hws,
        "skin_inpaint_mask": inpaint,
        "eye_crop": eye_crop,
    }


def project_2d_contours_to_3d(
    contours_2d: Dict,
    target_verts: np.ndarray,
    target_faces: np.ndarray,
) -> Dict:
    """Raycast 2D extracted contours onto target 3D outer shell (-Y front ortho projection)."""
    tv = np.asarray(target_verts, dtype=np.float32)
    tris = padded_quads_to_tris(np.asarray(target_faces, dtype=np.int32))
    tm = trimesh.Trimesh(vertices=tv, faces=tris, process=False)
    vnrm = compute_vertex_normals(tv, tris)
    front_mask = vnrm[:, 1] < -0.10
    fv = tv[front_mask] if np.any(front_mask) else tv
    fn = vnrm[front_mask] if np.any(front_mask) else vnrm
    ftree = cKDTree(fv)

    x_min, x_max = float(tv[:, 0].min()), float(tv[:, 0].max())
    z_min, z_max = float(tv[:, 2].min()), float(tv[:, 2].max())
    x0, y0, x1, y1 = contours_2d["fg_bbox"]
    fw = max(float(x1 - x0), 1.0)
    fh = max(float(y1 - y0), 1.0)
    px_to_world = max((x_max - x_min) / fw, (z_max - z_min) / fh)

    def _raycast_pts(pts_2d: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        nx = (pts_2d[:, 0] - x0) / fw
        nz = (pts_2d[:, 1] - y0) / fh
        wx = x_min + nx * (x_max - x_min)
        wz = z_max - nz * (z_max - z_min)
        origins = np.column_stack([wx, np.full(len(wx), -2.5), wz]).astype(np.float64)
        dirs = np.tile([0.0, 1.0, 0.0], (len(wx), 1)).astype(np.float64)
        locs, idx_ray, idx_tri = tm.ray.intersects_location(origins, dirs, multiple_hits=False)

        out_p = np.zeros((len(wx), 3), dtype=np.float32)
        out_n = np.tile([0.0, -1.0, 0.0], (len(wx), 1)).astype(np.float32)
        hit_done = np.zeros(len(wx), dtype=bool)
        for loc, ri, ti in zip(locs, idx_ray, idx_tri):
            out_p[ri] = loc.astype(np.float32)
            nm = np.asarray(tm.face_normals[ti], dtype=np.float32)
            if nm[1] > 0:
                nm = -nm
            out_n[ri] = nm / max(float(np.linalg.norm(nm)), 1e-6)
            hit_done[ri] = True

        for ri in np.where(~hit_done)[0]:
            q = np.array([wx[ri], float(fv[:, 1].min()), wz[ri]], dtype=np.float32)
            _, nn = ftree.query(q)
            out_p[ri] = fv[int(nn)]
            out_n[ri] = fn[int(nn)]
        return out_p, out_n

    curves_3d: Dict[str, np.ndarray] = {}
    nrms_3d: Dict[str, np.ndarray] = {}
    for k, pts2 in contours_2d["curves"].items():
        p3, n3 = _raycast_pts(pts2)
        curves_3d[k] = p3
        nrms_3d[k] = n3

    hws_3d = {
        k: (arr * np.float32(px_to_world)).astype(np.float32)
        for k, arr in contours_2d["half_widths_px"].items()
    }

    # Build canonical (58, 3) LANDMARK_SLICES array
    lm58 = np.concatenate(
        [
            curves_3d["upper_lid_l"],                   # 0..9
            curves_3d["lower_lid_l"],                   # 9..18
            curves_3d["upper_lid_r"],                   # 18..27
            curves_3d["lower_lid_r"],                   # 27..36
            _resample_2d(contours_2d["curves"]["brow_l"], 5) if False else curves_3d["brow_l"][::2][:5],  # 36..41
            curves_3d["brow_r"][::2][:5],               # 41..46
            curves_3d["mouth_outer"],                   # 46..58
        ],
        axis=0,
    ).astype(np.float32)
    # Resample 3D brow curves cleanly to 5 exact points for canonical 58 landmarks
    for idx_sl, key in ((slice(36, 41), "brow_l"), (slice(41, 46), "brow_r")):
        b = curves_3d[key]
        s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(b, axis=0), axis=1))])
        s /= max(float(s[-1]), 1e-6)
        t5 = np.linspace(0.0, 1.0, 5)
        lm58[idx_sl] = np.column_stack([np.interp(t5, s, b[:, c]) for c in range(3)]).astype(np.float32)

    return {
        "landmarks_58": lm58,
        "curves_3d": curves_3d,
        "nrms_3d": nrms_3d,
        "half_widths_3d": hws_3d,
    }
