"""First visible triangle at each integer-centred sample in a guide."""

import math

from numba import njit
import numpy as np


@njit(cache=True)
def _alpha_pass(alpha, config, uv, a, b, c):
    offset, width, height, cutoff = config
    if width == 0:
        return True
    x = (a * uv[0, 0] + b * uv[1, 0] + c * uv[2, 0]) * width - 0.5
    y = (a * uv[0, 1] + b * uv[1, 1] + c * uv[2, 1]) * height - 0.5
    i, j = math.floor(x), math.floor(y)
    fx, fy = x - i, y - j
    w, h = int(width), int(height)
    top, bottom = int(offset) + (j % h) * w, int(offset) + ((j + 1) % h) * w
    left, right = i % w, (i + 1) % w
    v0 = (1 - fx) * alpha[top + left] + fx * alpha[top + right]
    v1 = (1 - fx) * alpha[bottom + left] + fx * alpha[bottom + right]
    return (1 - fy) * v0 + fy * v1 >= cutoff * 255


@njit(cache=True, inline="always")
def _barycentric(p, q, r, x, y, det):
    dx, dy = x - p[0], y - p[1]
    b = (dx * (r[1] - p[1]) - dy * (r[0] - p[0])) / det
    c = (dy * (q[0] - p[0]) - dx * (q[1] - p[1])) / det
    return 1 - b - c, b, c


@njit(cache=True)
def _raster(xy, z, size, ids, sides, uv, alpha, masks, atlas=False):
    owner = np.full((size, size), -1, np.int32)
    depth = np.zeros((size, size), np.float64)
    weights = np.zeros((size, size, 3), np.float64)
    for t in range(len(xy)):
        p, q, r = xy[t]
        abx, aby = q[0] - p[0], q[1] - p[1]
        acx, acy = r[0] - p[0], r[1] - p[1]
        det = abx * acy - aby * acx
        # +Y points down in the image, so a front-facing triangle has negative area.
        if abs(det) < 1e-12 or (det > 0 and not sides[ids[t]]):
            continue
        x0 = max(0, math.ceil(min(p[0], q[0], r[0])))
        x1 = min(size - 1, math.floor(max(p[0], q[0], r[0])))
        y0 = max(0, math.ceil(min(p[1], q[1], r[1])))
        y1 = min(size - 1, math.floor(max(p[1], q[1], r[1])))
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                a, b, c = _barycentric(p, q, r, x, y, det)
                if min(a, b, c) < -1e-12:
                    continue
                distance = a * z[t, 0] + b * z[t, 1] + c * z[t, 2]
                if not _alpha_pass(alpha, masks[ids[t]], uv[t], a, b, c):
                    continue
                if owner[y, x] >= 0:
                    if atlas:
                        if min(a, b, c) <= 1e-12:
                            continue
                        if weights[y, x].min() > 1e-12:
                            raise ValueError("Overlapping UV interiors")
                    elif distance >= depth[y, x]:
                        continue
                depth[y, x] = distance
                owner[y, x] = t
                weights[y, x, 0] = a
                weights[y, x, 1] = b
                weights[y, x, 2] = c
    return owner, depth, weights


def _material_arrays(scene):
    sides = np.array([s["two_sided"] for s in scene.surfaces], dtype=bool)
    masks = np.array([[s["alpha_offset"], s["width"], s["height"], s["cutoff"]]
                      for s in scene.surfaces], dtype=np.float64)
    return sides, masks


def render_visibility(scene, view):
    xy, z = view.world_to_pixel(scene.corners[..., :3])
    sides, masks = _material_arrays(scene)
    owner, depth, weights = _raster(xy, z, view.size, scene.surface_ids, sides,
                                    scene.corners[..., 6:], scene.alpha, masks)
    valid = owner >= 0
    if not valid.any():
        raise ValueError(f"Empty guide: {view.view_id}")
    normals = np.zeros_like(weights, dtype=np.float32)
    n = np.einsum("ij,ijk->ik", weights[valid], scene.corners[owner[valid], :, 3:6])
    length = np.linalg.norm(n, axis=1, keepdims=True)
    if np.any(length < 1e-10):
        raise ValueError("Undefined surface normal")
    normals[valid] = n / length
    ab, ac = xy[:, 1] - xy[:, 0], xy[:, 2] - xy[:, 0]
    reversed_winding = ab[:, 0] * ac[:, 1] > ab[:, 1] * ac[:, 0]
    backface = valid & reversed_winding[owner]
    normals[backface] *= -1
    return owner, depth, normals, backface
