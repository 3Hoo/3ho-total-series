"""Visibility-constrained inverse projection to an individual material slot."""

from dataclasses import dataclass

from numba import njit
import numpy as np

from .camera import OrthographicView
from .geometry import Scene
from .raster import _alpha_pass, _barycentric, _material_arrays, _raster


@dataclass(frozen=True)
class Observation:
    camera: OrthographicView
    triangle: np.ndarray
    depth_m: np.ndarray
    rgb: np.ndarray
    mask: np.ndarray


@dataclass(frozen=True)
class Projection:
    triangle: np.ndarray
    linear_rgb: np.ndarray
    weight: np.ndarray


def _target(scene, part, slot, size):
    if type(size) is not int or not 1 <= size <= 2048:
        raise ValueError("Invalid texture size")
    matches = [i for i, s in enumerate(scene.surfaces) if (s["part"], s["slot"]) == (part, slot)]
    if len(matches) != 1:
        raise ValueError("Expected one matching part and slot")
    indices = np.flatnonzero(scene.surface_ids == matches[0])
    uv = scene.corners[indices, :, 6:]
    if not len(uv) or uv.min() < 0 or uv.max() > 1:
        raise ValueError("Expected non-repeating atlas UV coordinates")
    sides, masks = _material_arrays(scene)
    local, _, bary = _raster(uv * size - 0.5, np.ones(uv.shape[:2]), size, scene.surface_ids[indices],
                              np.ones_like(sides), uv, scene.alpha, masks, True)
    valid = local >= 0
    if not valid.any():
        raise ValueError("Target has no valid texels")
    local[valid] = indices[local[valid]]
    return local, bary


@njit(cache=True)
def _visible(xy, z, corners, surface_ids, sides, masks, alpha, samples, distance, target, size, tolerance):
    # Index subpixel samples, not guide pixels: a thin occluder can lie between pixel centres.
    tile = 8
    n = (size + tile - 1) // tile
    offsets = np.zeros(n * n + 1, np.int64)
    bins = np.empty(len(samples), np.int64)
    visible = np.ones(len(samples), np.bool_)
    for i in range(len(samples)):
        x, y = samples[i]
        if not (0 <= x <= size - 1 and 0 <= y <= size - 1):
            visible[i] = False
            bins[i] = -1
            continue
        k = int(y) // tile * n + int(x) // tile
        bins[i] = k
        offsets[k + 1] += 1
    offsets = np.cumsum(offsets)
    cursor = offsets.copy()
    order = np.empty(len(samples), np.int64)
    for i in range(len(samples)):
        k = bins[i]
        if k >= 0:
            order[cursor[k]] = i
            cursor[k] += 1

    for t in range(len(xy)):
        p, q, r = xy[t]
        det = (q[0]-p[0]) * (r[1]-p[1]) - (q[1]-p[1]) * (r[0]-p[0])
        sid = surface_ids[t]
        if abs(det) < 1e-12 or (det > 0 and not sides[sid]):
            continue
        x0, x1 = min(p[0], q[0], r[0]), max(p[0], q[0], r[0])
        y0, y1 = min(p[1], q[1], r[1]), max(p[1], q[1], r[1])
        if x1 < 0 or x0 > size - 1 or y1 < 0 or y0 > size - 1:
            continue
        for row in range(max(0, int(y0) // tile), min(n, int(y1) // tile + 1)):
            start = row * n + max(0, int(x0) // tile)
            end = row * n + min(n, int(x1) // tile + 1)
            for j in range(offsets[start], offsets[end]):
                i = order[j]
                if not visible[i] or target[i] == t:
                    continue
                x, y = samples[i]
                if not (x0 <= x <= x1 and y0 <= y <= y1):
                    continue
                a, b, c = _barycentric(p, q, r, x, y, det)
                if min(a, b, c) < -1e-12:
                    continue
                hit = a * z[t, 0] + b * z[t, 1] + c * z[t, 2]
                if hit > distance[i] + tolerance or (hit >= distance[i] - tolerance and t > target[i]):
                    continue
                if _alpha_pass(alpha, masks[sid], corners[t, :, 6:], a, b, c):
                    visible[i] = False
    return visible


def _taps(view, xy, target, projected, z):
    corners = projected[target]
    edge1 = corners[:, 1] - corners[:, 0]
    edge2 = corners[:, 2] - corners[:, 0]
    det = edge1[:, 0] * edge2[:, 1] - edge1[:, 1] * edge2[:, 0]
    base = np.floor(xy).astype(np.int64)
    for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):
        x, y = (base + [dx, dy]).T
        size = view.camera.size
        idx = np.flatnonzero((x >= 0) & (x < size) & (y >= 0) & (y < size))
        idx = idx[view.mask[y[idx], x[idx]] & (view.triangle[y[idx], x[idx]] == target[idx])]
        if not len(idx):
            continue
        a = edge1[idx]
        b = edge2[idx]
        delta = np.column_stack((x[idx], y[idx])) - corners[idx, 0]
        u = (delta[:, 0] * b[:, 1] - delta[:, 1] * b[:, 0]) / det[idx]
        v = (a[:, 0] * delta[:, 1] - a[:, 1] * delta[:, 0]) / det[idx]
        depth = z[target[idx]]
        expected = (1 - u - v) * depth[:, 0] + u * depth[:, 1] + v * depth[:, 2]
        actual = view.depth_m[y[idx], x[idx]]
        idx = idx[np.abs(actual - expected) <= 1e-9 / view.camera.pixels_per_meter]
        weight = (1 - abs(x[idx] - xy[idx, 0])) * (1 - abs(y[idx] - xy[idx, 1]))
        yield idx, x[idx], y[idx], weight


def _linear(rgb):
    color = rgb / 255.0
    return np.where(color <= 0.04045, color / 12.92, ((color + 0.055) / 1.055) ** 2.4)


def _samples(view, xy, target, projected, z):
    rgb = np.zeros((len(xy), 3))
    support = np.zeros(len(xy))
    for idx, x, y, weight in _taps(view, xy, target, projected, z):
        linear = _linear(view.rgb[y, x])
        support[idx] += weight
        rgb[idx] += linear * weight[:, None]
    valid = support > 0
    rgb[valid] /= support[valid, None]
    return rgb, valid


def _surface(scene, part, slot, size):
    owner, bary = _target(scene, part, slot, size)
    valid = owner >= 0
    target = owner[valid]
    surface = np.einsum("ij,ijk->ik", bary[valid], scene.corners[target, :, :6])
    xyz, normals = surface[:, :3], surface[:, 3:]
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    if (lengths < 1e-10).any():
        raise ValueError("Invalid target normal")
    normals /= lengths
    return owner, valid, target, xyz, normals, bary


def _visible_samples(scene, target, xyz, normals, cam):
    sides, masks = _material_arrays(scene)
    samples, distance = cam.world_to_pixel(xyz)
    projected, z = cam.world_to_pixel(scene.corners[..., :3])
    cosine = normals @ -cam.pixel_to_world_matrix[:3, 2]
    a, b = projected[:, 1] - projected[:, 0], projected[:, 2] - projected[:, 0]
    front = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0] < -1e-12
    ids = np.flatnonzero(front[target] & (cosine > 0))
    visible = _visible(projected, z, scene.corners, scene.surface_ids, sides, masks, scene.alpha,
                       samples[ids], distance[ids], target[ids], cam.size, 1e-9 / cam.pixels_per_meter)
    ids = ids[visible]
    return ids, samples[ids], projected, z, cosine[ids]


def project(scene: Scene, observations, part: str, slot: str, size: int) -> Projection:
    owner, valid, target, xyz, normals, _ = _surface(scene, part, slot, size)
    accum = np.zeros_like(xyz)
    weight = np.zeros(len(target))
    seen = set()
    for view in observations:
        cam = view.camera
        shape = (cam.size, cam.size)
        if (cam.view_id in seen or view.rgb.shape != (*shape, 3) or view.rgb.dtype != np.uint8
                or view.mask.shape != shape or view.mask.dtype != np.bool_
                or view.triangle.shape != shape or view.triangle.dtype != np.int32
                or view.depth_m.shape != shape or view.depth_m.dtype != np.float64
                or not np.isfinite(view.depth_m).all()):
            raise ValueError("Invalid or duplicate view")
        seen.add(cam.view_id)
        ids, samples, projected, z, cosine = _visible_samples(scene, target, xyz, normals, cam)
        rgb, supported = _samples(view, samples, target[ids], projected, z)
        ids = ids[supported]
        w = cosine[supported] ** 4
        accum[ids] += rgb[supported] * w[:, None]
        weight[ids] += w
    if not seen:
        raise ValueError("At least one observation is required")
    observed = weight > 0
    accum[observed] /= weight[observed, None]
    result = Projection(owner, np.zeros((size, size, 3), np.float32), np.zeros_like(owner, dtype=np.float32))
    result.weight[valid] = weight
    result.linear_rgb[valid] = accum
    return result
