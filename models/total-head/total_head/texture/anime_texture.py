"""Hybrid Anime Skin Albedo Baking + Procedural Face SDF Shadow Map Generator."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
from PIL import Image
from scipy.ndimage import binary_dilation, binary_erosion, distance_transform_edt, gaussian_filter, map_coordinates

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / (edge1 - edge0 if abs(edge1 - edge0) > 1e-6 else 1e-6), 0.0, 1.0)
    return (t * t * (3.0 - 2.0 * t)).astype(np.float32)


def rasterize_uv_attributes(
    uv_tris_uv: np.ndarray,
    uv_tris_pos: np.ndarray,
    uv_tris_nrm: np.ndarray,
    tex_size: int = 1024,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rasterize (T, 3, 2) UV triangles into (H, W, 3) 3D pos/normal maps and (H, W) validity mask."""
    pos_map = np.zeros((tex_size, tex_size, 3), dtype=np.float32)
    nrm_map = np.zeros((tex_size, tex_size, 3), dtype=np.float32)
    valid = np.zeros((tex_size, tex_size), dtype=bool)
    scale = float(tex_size - 1)

    for tri_uv, tri_p, tri_n in zip(uv_tris_uv, uv_tris_pos, uv_tris_nrm):
        px = tri_uv[:, 0] * scale
        py = (1.0 - tri_uv[:, 1]) * scale
        area = (px[1] - px[0]) * (py[2] - py[0]) - (px[2] - px[0]) * (py[1] - py[0])
        if abs(area) < 1e-6:
            continue

        x0 = max(0, int(np.floor(px.min())) - 1)
        x1 = min(tex_size - 1, int(np.ceil(px.max())) + 1)
        y0 = max(0, int(np.floor(py.min())) - 1)
        y1 = min(tex_size - 1, int(np.ceil(py.max())) + 1)
        if x1 < x0 or y1 < y0:
            continue

        gx = np.arange(x0, x1 + 1, dtype=np.float32)[None, :]
        gy = np.arange(y0, y1 + 1, dtype=np.float32)[:, None]

        inv_a = 1.0 / area
        w0 = ((px[1] - gx) * (py[2] - gy) - (px[2] - gx) * (py[1] - gy)) * inv_a
        w1 = ((px[2] - gx) * (py[0] - gy) - (px[0] - gx) * (py[2] - gy)) * inv_a
        w2 = 1.0 - w0 - w1

        inside = (w0 >= -2e-3) & (w1 >= -2e-3) & (w2 >= -2e-3)
        if not np.any(inside):
            continue

        bary = np.stack([w0[inside], w1[inside], w2[inside]], axis=1)  # (K, 3)
        p_interp = bary @ tri_p
        n_interp = bary @ tri_n
        nn = np.maximum(np.linalg.norm(n_interp, axis=1, keepdims=True), 1e-6)
        n_interp = n_interp / nn

        ys, xs = np.nonzero(inside)
        pos_map[y0 + ys, x0 + xs] = p_interp
        nrm_map[y0 + ys, x0 + xs] = n_interp
        valid[y0 + ys, x0 + xs] = True

    return pos_map, nrm_map, valid


def dilate_uv_margins(
    img: np.ndarray,
    valid_mask: np.ndarray,
    radius: int = 12,
    outer_fill: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Dilate valid UV texels outward by radius pixels into gutters to eliminate seam bleeding."""
    out = img.copy()
    if np.all(valid_mask) or not np.any(valid_mask):
        return out
    dists, indices = distance_transform_edt(~valid_mask, return_distances=True, return_indices=True)
    near = (~valid_mask) & (dists <= float(radius))
    out[near] = img[indices[0, near], indices[1, near]]
    far = (~valid_mask) & (dists > float(radius))
    if np.any(far):
        if outer_fill is not None:
            out[far] = outer_fill
        else:
            out[far] = img[indices[0, far], indices[1, far]]
    return out


def generate_procedural_face_sdf(
    pos_map: np.ndarray,
    nrm_map: np.ndarray,
    valid_mask: np.ndarray,
    landmarks: Optional[Dict] = None,
) -> np.ndarray:
    """Generate an anime-style Face SDF Shadow Map in [0.02, 0.98].

    Lower values (< 0.5) correspond to +X (left face), higher values (> 0.5) to -X (right face),
    modulated by anatomical nose-bridge shadow wedge, eye-socket brow overhang, and jawline contour.
    """
    h, w = valid_mask.shape
    sdf = np.full((h, w), 0.50, dtype=np.float32)
    if not np.any(valid_mask):
        return sdf

    vp = pos_map[valid_mask]
    vn = nrm_map[valid_mask]
    px, py, pz = vp[:, 0], vp[:, 1], vp[:, 2]

    eye_z = float(landmarks["eye_l"][2]) if landmarks and "eye_l" in landmarks else 0.20
    nose_z = float(landmarks["nose_tip"][2]) if landmarks and "nose_tip" in landmarks else -0.10
    chin_z = float(landmarks["chin_tip"][2]) if landmarks and "chin_tip" in landmarks else -0.58
    eye_rad = float(landmarks.get("eye_radius", 0.16)) if landmarks else 0.16

    # Horizontal azimuthal sweep across -Y face (+X -> < 0.5, -X -> > 0.5)
    phi = np.arctan2(px, -py + 1e-6)  # [-pi, pi]
    # Blend surface azimuth & normal azimuth for clean anime cel contour
    n_phi = np.arctan2(vn[:, 0], -vn[:, 1] + 1e-6)
    blend_phi = 0.65 * phi + 0.35 * n_phi
    raw_offset = np.clip(blend_phi / np.pi, -1.0, 1.0) * 0.44

    # Anatomical nose-bridge & brow-ridge threshold shaping
    z_nose_band = np.exp(-((pz - (0.5 * (eye_z + nose_z))) ** 2) / (2.0 * 0.24**2))
    nose_wedge = np.sign(px) * 0.08 * z_nose_band * np.exp(-(px**2) / (2.0 * 0.14**2))

    # Brow / eye-socket overhang
    eye_x = abs(float(landmarks["eye_l"][0])) if landmarks and "eye_l" in landmarks else 0.26
    brow_band = _smoothstep(eye_z - 0.5 * eye_rad, eye_z + 0.9 * eye_rad, pz)
    brow_shadow = np.sign(px) * 0.05 * brow_band * np.exp(-((np.abs(px) - eye_x) ** 2) / (2.0 * 0.18**2))

    # Lower cheek / chin curvature flattening
    chin_soft = _smoothstep(chin_z, eye_z, pz)
    val = 0.50 - (raw_offset * (0.85 + 0.15 * chin_soft) + nose_wedge + brow_shadow)
    val = np.clip(val, 0.03, 0.97).astype(np.float32)

    sdf_raw = np.full((h, w), 0.50, dtype=np.float32)
    sdf_raw[valid_mask] = val

    # Smooth within valid region using normalized Gaussian convolution so gutters stay clean
    num = gaussian_filter(np.where(valid_mask, sdf_raw, 0.0), sigma=2.5)
    den = gaussian_filter(valid_mask.astype(np.float32), sigma=2.5)
    sdf = np.where(valid_mask & (den > 1e-4), num / np.maximum(den, 1e-4), 0.50)
    sdf = np.clip(sdf, 0.02, 0.98).astype(np.float32)
    return dilate_uv_margins(sdf, valid_mask, radius=14, outer_fill=np.asarray(0.50, dtype=np.float32))


def _dump_uv_mesh_from_blend(uv_blend_path: Path) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Extract Skin UV-expanded triangle attributes directly from Blender _uv.blend."""
    tmp = Path(tempfile.mkdtemp(prefix="dump_uv_"))
    out_npz = tmp / "skin_uv_tris.npz"
    bscript = f"""
import bpy, bmesh
import numpy as np

bpy.ops.wm.open_mainfile(filepath={str(uv_blend_path.resolve())!r})
o = bpy.data.objects.get("Skin")
if o is None:
    o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
bm = bmesh.new()
bm.from_mesh(o.data)
bmesh.ops.triangulate(bm, faces=bm.faces[:])
bm.verts.ensure_lookup_table()
bm.normal_update()
uv_lay = bm.loops.layers.uv.active

uvs = []
poss = []
nrms = []
for f in bm.faces:
    if len(f.loops) != 3:
        continue
    uvs.append([[l[uv_lay].uv.x, l[uv_lay].uv.y] for l in f.loops])
    poss.append([list(l.vert.co[:]) for l in f.loops])
    nrms.append([list(l.vert.normal[:]) for l in f.loops])
bm.free()

np.savez_compressed(
    {str(out_npz.resolve())!r},
    uv=np.asarray(uvs, dtype=np.float32),
    pos=np.asarray(poss, dtype=np.float32),
    nrm=np.asarray(nrms, dtype=np.float32),
)
"""
    spy = tmp / "dump.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    d = np.load(out_npz, allow_pickle=False)
    return d["uv"], d["pos"], d["nrm"]


def _extract_foreground_bbox_and_palette(front_img_path: Path) -> Dict:
    im = Image.open(front_img_path).convert("RGBA")
    arr = np.asarray(im, dtype=np.float32) / 255.0
    rgb = arr[:, :, :3]
    alpha = arr[:, :, 3]
    h, w, _ = rgb.shape

    if float(alpha.min()) < 0.90:
        fg = alpha > 0.50
    else:
        border = np.concatenate(
            [rgb[:12, :, :].reshape(-1, 3), rgb[-12:, :, :].reshape(-1, 3), rgb[:, :12, :].reshape(-1, 3), rgb[:, -12:, :].reshape(-1, 3)],
            axis=0,
        )
        bg_col = np.median(border, axis=0)
        dist = np.linalg.norm(rgb - bg_col[None, None, :], axis=2)
        fg = dist > 0.06

    # Keep central foreground & remove isolated speckles
    fg = binary_erosion(fg, iterations=2)
    fg = binary_dilation(fg, iterations=2)
    ys, xs = np.nonzero(fg)
    if len(xs) < 100:
        x0, x1, y0, y1 = int(0.2 * w), int(0.8 * w), int(0.15 * h), int(0.85 * h)
        fg = np.zeros((h, w), dtype=bool)
        fg[y0:y1, x0:x1] = True
    else:
        x0, x1 = int(xs.min()), int(xs.max())
        y0, y1 = int(ys.min()), int(ys.max())

    # Estimate clean skin palette from forehead/lower-cheek region (low saturation, bright)
    fx0 = x0 + int(0.25 * (x1 - x0))
    fx1 = x0 + int(0.75 * (x1 - x0))
    fy0 = y0 + int(0.22 * (y1 - y0))
    fy1 = y0 + int(0.78 * (y1 - y0))
    face_patch = rgb[fy0:fy1, fx0:fx1]
    fg_patch = fg[fy0:fy1, fx0:fx1]
    pts = face_patch[fg_patch]
    if len(pts) > 50:
        lum = 0.299 * pts[:, 0] + 0.587 * pts[:, 1] + 0.114 * pts[:, 2]
        chroma = pts.max(axis=1) - pts.min(axis=1)
        clean_skin = pts[(lum > 0.68) & (chroma < 0.26) & (pts[:, 0] >= pts[:, 2])]
        skin_base = np.median(clean_skin, axis=0) if len(clean_skin) > 20 else np.median(pts, axis=0)
    else:
        skin_base = np.array([0.96, 0.85, 0.78], dtype=np.float32)

    # Sample green/emerald brow/iris palette from eye/brow band
    by0 = y0 + int(0.36 * (y1 - y0))
    by1 = y0 + int(0.62 * (y1 - y0))
    eye_band = rgb[by0:by1, fx0:fx1]
    ep = eye_band.reshape(-1, 3)
    green_mask = (ep[:, 1] > ep[:, 0] + 0.08) & (ep[:, 1] > ep[:, 2] * 0.90) & (ep.mean(axis=1) > 0.18)
    iris_col = np.median(ep[green_mask], axis=0) if np.any(green_mask) else np.array([0.18, 0.62, 0.42], dtype=np.float32)
    brow_col = (iris_col * 0.55 + np.array([0.05, 0.12, 0.08], dtype=np.float32)).clip(0.02, 0.95)
    blush_col = np.clip(skin_base * np.array([1.0, 0.86, 0.82], dtype=np.float32), 0.0, 1.0)

    # Core interior mask (eroded 10px to avoid dark anime line outlines projecting onto sides/ears)
    fg_core = binary_erosion(fg, iterations=10)

    # Crop crisp 512x512 eye texture centered around character's left eye (+X half -> screen right)
    ex_c = int(round(x0 + 0.64 * (x1 - x0)))
    ey_c = int(round(y0 + 0.55 * (y1 - y0)))
    half_e = max(24, int(round(0.11 * (x1 - x0))))
    ex0, ex1 = max(0, ex_c - half_e), min(w, ex_c + half_e)
    ey0, ey1 = max(0, ey_c - half_e), min(h, ey_c + half_e)
    eye_crop = Image.fromarray((np.clip(rgb[ey0:ey1, ex0:ex1], 0.0, 1.0) * 255.0).astype(np.uint8)).resize(
        (512, 512), Image.Resampling.LANCZOS
    )

    return {
        "rgb": rgb,
        "fg": fg,
        "fg_core": fg_core,
        "bbox": (x0, y0, x1, y1),
        "skin_base": skin_base.astype(np.float32),
        "blush_col": blush_col.astype(np.float32),
        "iris_col": iris_col.astype(np.float32),
        "brow_col": brow_col.astype(np.float32),
        "eye_crop": eye_crop,
    }


def bake_hybrid_anime_textures(
    uv_blend_path: Path,
    front_image_path: Path,
    out_dir: Path,
    stem: str,
    landmarks_json: Optional[Path] = None,
    tex_size: int = 1024,
    inpaint_mask_2d: Optional[np.ndarray] = None,
) -> Dict:
    """Bake Hybrid Skin Albedo (Front concept face + procedural clean base) and Procedural Face SDF."""
    out_dir.mkdir(parents=True, exist_ok=True)
    lm = json.loads(landmarks_json.read_text(encoding="utf-8")) if (landmarks_json and landmarks_json.exists()) else None

    uv_t, pos_t, nrm_t = _dump_uv_mesh_from_blend(uv_blend_path)
    pos_map, nrm_map, valid = rasterize_uv_attributes(uv_t, pos_t, nrm_t, tex_size=tex_size)

    src = _extract_foreground_bbox_and_palette(front_image_path)
    rgb = src["rgb"].copy()
    if inpaint_mask_2d is not None:
        m2d = np.asarray(inpaint_mask_2d, dtype=bool)
        if m2d.shape[:2] == rgb.shape[:2] and np.any(m2d):
            _, nearest_idx = distance_transform_edt(m2d, return_distances=True, return_indices=True)
            filled = rgb[nearest_idx[0], nearest_idx[1]]
            smooth_fill = np.stack([gaussian_filter(filled[:, :, c], sigma=2.5) for c in range(3)], axis=2)
            rgb[m2d] = smooth_fill[m2d]
    fg_core = src["fg_core"].astype(np.float32)
    fx0, fy0, fx1, fy1 = src["bbox"]
    skin_base = src["skin_base"]
    blush_col = src["blush_col"]

    # Procedural seamless anime Skin base across entire head (cheeks, nose warmth, under-chin subtle shade)
    vp = pos_map[valid]
    vn = nrm_map[valid]
    vx, vy, vz = vp[:, 0], vp[:, 1], vp[:, 2]

    skin_mn, skin_mx = vp.min(axis=0), vp.max(axis=0)
    eye_z = float(lm["eye_l"][2]) if lm and "eye_l" in lm else float(skin_mn[2] + 0.56 * (skin_mx[2] - skin_mn[2]))
    eye_x = abs(float(lm["eye_l"][0])) if lm and "eye_l" in lm else 0.25
    nose_z = float(lm["nose_tip"][2]) if lm and "nose_tip" in lm else float(skin_mn[2] + 0.42 * (skin_mx[2] - skin_mn[2]))
    chin_z = float(lm["chin_tip"][2]) if lm and "chin_tip" in lm else float(skin_mn[2] + 0.16 * (skin_mx[2] - skin_mn[2]))

    proc = np.broadcast_to(skin_base[None, :], vp.shape).copy()
    # Soft cheek blush
    cheek_d2 = (np.abs(vx) - eye_x * 1.05) ** 2 + (vz - (0.5 * (eye_z + nose_z))) ** 2 + (vy + 0.45) ** 2 * 0.4
    blush_w = 0.30 * np.exp(-cheek_d2 / (2.0 * 0.18**2)) * _smoothstep(0.05, -0.35, vy)
    proc = proc * (1.0 - blush_w[:, None]) + blush_col[None, :] * blush_w[:, None]
    # Subtle neck warm ambient shadow below chin
    neck_sh = 0.08 * _smoothstep(chin_z, float(skin_mn[2]), vz)
    proc = proc * (1.0 - neck_sh[:, None] * np.array([0.35, 0.70, 0.75], dtype=np.float32))

    # Orthographic alignment of clean interior face from front_image_path onto front-facing Skin texels
    nx_norm = (vx - float(skin_mn[0])) / max(float(skin_mx[0] - skin_mn[0]), 1e-5)
    nz_norm = (float(skin_mx[2]) - vz) / max(float(skin_mx[2] - skin_mn[2]), 1e-5)
    px_img = fx0 + nx_norm * float(fx1 - fx0)
    py_img = fy0 + nz_norm * float(fy1 - fy0)

    r_s = map_coordinates(rgb[:, :, 0], [py_img, px_img], order=1, mode="nearest")
    g_s = map_coordinates(rgb[:, :, 1], [py_img, px_img], order=1, mode="nearest")
    b_s = map_coordinates(rgb[:, :, 2], [py_img, px_img], order=1, mode="nearest")
    fg_s = map_coordinates(fg_core, [py_img, px_img], order=1, mode="constant", cval=0.0)
    proj_rgb = np.stack([r_s, g_s, b_s], axis=1)

    # Blend sharply on front face core (-ny > 0.38, y < 0.08, away from silhouette outlines)
    x_span_half = 0.5 * max(float(skin_mx[0] - skin_mn[0]), 1e-5)
    front_w = (
        _smoothstep(0.32, 0.70, -vn[:, 1])
        * _smoothstep(0.08, -0.22, vy)
        * _smoothstep(0.90 * x_span_half, 0.68 * x_span_half, np.abs(vx))
        * np.clip(fg_s, 0.0, 1.0)
    )
    blended = proc * (1.0 - front_w[:, None]) + proj_rgb * front_w[:, None]

    albedo = np.broadcast_to(skin_base[None, None, :], (tex_size, tex_size, 3)).copy()
    albedo[valid] = np.clip(blended, 0.0, 1.0)
    albedo = dilate_uv_margins(albedo, valid, radius=14, outer_fill=skin_base)

    sdf_map = generate_procedural_face_sdf(pos_map, nrm_map, valid, landmarks=lm)

    skin_albedo_path = out_dir / f"{stem}_skin_albedo.png"
    face_sdf_path = out_dir / f"{stem}_face_sdf.png"
    eye_albedo_path = out_dir / f"{stem}_eye_albedo.png"
    palette_path = out_dir / f"{stem}_palette.json"

    Image.fromarray((np.clip(albedo, 0.0, 1.0) * 255.0).astype(np.uint8)).save(skin_albedo_path)
    Image.fromarray((np.clip(sdf_map, 0.0, 1.0) * 255.0).astype(np.uint8)).save(face_sdf_path)
    src["eye_crop"].save(eye_albedo_path)

    pal = {
        "skin_base": [round(float(x), 4) for x in skin_base],
        "blush_col": [round(float(x), 4) for x in blush_col],
        "iris_col": [round(float(x), 4) for x in src["iris_col"]],
        "brow_col": [round(float(x), 4) for x in src["brow_col"]],
        "uv_coverage_frac": round(float(valid.mean()), 4),
        "skin_albedo_png": str(skin_albedo_path.resolve()),
        "face_sdf_png": str(face_sdf_path.resolve()),
        "eye_albedo_png": str(eye_albedo_path.resolve()),
    }
    palette_path.write_text(json.dumps(pal, indent=2), encoding="utf-8")
    return pal
