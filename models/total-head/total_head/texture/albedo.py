"""CPU texel rasterization and fail-closed image observations in the intent camera."""

import numpy as np
from numba import njit
from PIL import Image
from scipy import ndimage as ndi

from total_head.assembly.solve import project


@njit(cache=True)
def rasterize(xyz, tri, height, width):
    owner = np.full((height, width), -1, np.int32)
    depth = np.full((height, width), np.inf, np.float32)
    bary = np.zeros((height, width, 3), np.float32)
    for i in range(len(tri)):
        p, q, r = xyz[tri[i, 0]], xyz[tri[i, 1]], xyz[tri[i, 2]]
        a, b = q[0] - p[0], q[1] - p[1]
        c, d = r[0] - p[0], r[1] - p[1]
        det = a * d - b * c
        if abs(det) < 1e-10:
            continue
        for y in range(max(0, int(min(p[1], q[1], r[1]))), min(height, 1 + int(max(p[1], q[1], r[1])))):
            for x in range(max(0, int(min(p[0], q[0], r[0]))), min(width, 1 + int(max(p[0], q[0], r[0])))):
                dx = x + 0.5 - p[0]
                dy = y + 0.5 - p[1]
                v = (dx * d - dy * c) / det
                w = (dy * a - dx * b) / det
                u = 1 - v - w
                if min(u, v, w) < -1e-6:
                    continue
                z = u * p[2] + v * q[2] + w * r[2]
                if z < depth[y, x]:
                    owner[y, x] = i
                    bary[y, x, 0] = u
                    bary[y, x, 1] = v
                    bary[y, x, 2] = w
                    depth[y, x] = z
    return owner, bary, depth


def uv_raster(corners, size):
    uv = corners.reshape(-1, 2)
    coords = np.c_[uv[:, 0] * size, (1 - uv[:, 1]) * size, np.zeros(len(uv), np.float32)]
    return rasterize(coords, np.arange(len(uv)).reshape(-1, 3), size, size)[:2]


def normalized_masks(d, shape):
    if not np.all(d["mask_valid"][[0, 5]]):
        raise ValueError("No trustworthy skin/occlusion channels")
    y, x = np.indices(shape)
    masks = d["masks"].astype(np.float32)
    coords = [(y + 0.5) * masks.shape[1] / shape[0] - 0.5, (x + 0.5) * masks.shape[2] / shape[1] - 0.5]
    return np.stack([ndi.map_coordinates(m, coords, order=1, mode="nearest") for m in masks])


def skin_samples(rgb, masks, visible):
    clean = (masks[0] > 0.7) & (masks[5] < 0.1) & (masks[1:5].max(0) < 0.45) & visible
    if clean.sum() < 16:
        raise ValueError("Too little unoccluded skin evidence")
    colors = rgb.astype(np.float32)
    bins = np.floor((colors[clean] + 4) / 8).astype(int)
    codes = bins @ [1089, 33, 1]
    top = np.bincount(codes, weights=masks[0][clean]).argmax()
    palette = np.median(colors[clean][codes == top], axis=0)
    delta = np.linalg.norm(colors - palette, axis=2)
    support = clean & (ndi.maximum_filter(delta, 3) < 10)
    if support.sum() < 8:
        raise ValueError("Skin palette has no clean interior")
    return support, palette


def observe(directory, rgb, d, cam, h):
    shape = rgb.shape[:2]
    if shape != (cam["height_px"], cam["width_px"]):
        raise ValueError("Camera/image mismatch")
    masks = normalized_masks(d, shape)
    xy, z = project(h["V"], cam)
    owner, _, depth = rasterize(np.c_[xy, z], h["tri"], *shape)
    visible = (owner >= 0) & (h["slot"][owner] == 0)
    support, base = skin_samples(rgb, masks, visible)
    audit = np.asarray(rgb * 0.32, np.uint8)
    audit[support] = rgb[support]
    Image.fromarray(audit).save(directory / "accepted.png")
    Image.fromarray(rgb).save(directory / "input.png")
    return support, base, depth, masks


def project_skin(directory, obs, rgb, cam, points):
    support, base, depth, masks = obs
    px, z = project(points, cam)
    x, y = np.floor(px).astype(int).T
    valid = (x >= 0) & (x < depth.shape[1]) & (y >= 0) & (y < depth.shape[0])
    y, x = y.clip(0, depth.shape[0] - 1), x.clip(0, depth.shape[1] - 1)
    valid &= support[y, x] & (abs(depth[y, x] - z) < 0.012)
    if not valid.any():
        raise ValueError("Camera sees no clean skin texels")
    used = np.zeros_like(support)
    used[y[valid], x[valid]] = True
    Image.fromarray(used.astype(np.uint8) * 255).save(directory / "sources.png")
    color = np.broadcast_to(base, (len(x), 3)).copy()
    weight = masks[0, y[valid], x[valid]] * (1 - masks[5, y[valid], x[valid]])
    color[valid] += (rgb[y[valid], x[valid]] - base) * weight[:, None]
    return color, {
        "palette_srgb8": base.tolist(),
        "source_pixels": int(used.sum()),
        "projected_texels": int(valid.sum()),
        "palette_texels": int((~valid).sum()),
        "occluded_pixels_used": int((used & (masks[5] >= 0.1)).sum()),
        "max_source_color_distance": float(np.linalg.norm(rgb[used] - base, axis=1).max()),
        "max_depth_error": float(abs(depth[y[valid], x[valid]] - z[valid]).max()),
    }


def gutter(image, valid, radius=12):
    band = ndi.maximum_filter(valid, size=2 * radius + 1) & ~valid
    near = ndi.distance_transform_edt(~valid, return_distances=False, return_indices=True)
    image[band] = image[near[0, band], near[1, band]]
    return image
