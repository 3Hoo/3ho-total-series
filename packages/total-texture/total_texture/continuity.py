"""Trace a projected filter footprint through verified, visible surface neighbours."""

from collections import defaultdict

from numba import njit
import numpy as np

from .raster import _barycentric, _material_arrays


def _links(scene, triangles, vertices):
    corners = scene.corners[:, :, :3]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-20)
    links = np.full((len(corners), 3), -1, dtype=np.int32)
    edges = defaultdict(list)
    for index, face in zip(triangles, vertices, strict=True):
        for i in range(3):
            a, b = face[(i + 1) % 3], face[(i + 2) % 3]
            edges[min(a, b), max(a, b)].append((index, i, a))
    for uses in edges.values():
        if len(uses) == 1:
            continue
        if len(uses) != 2 or uses[0][2] == uses[1][2]:
            raise ValueError("Ambiguous decal surface edge")
        (a, i, _), (b, j, _) = uses
        left = scene.corners[a, [(i+1) % 3, (i+2) % 3], 3:6]
        right = scene.corners[b, [(j+2) % 3, (j+1) % 3], 3:6]
        # Split UV corners can carry independently quantized copies of the same smooth normal.
        smooth = np.all(np.sum(left * right, axis=1) >= np.cos(np.deg2rad(0.5)))
        facing = normals[a] @ normals[b]
        if facing > 0 and (smooth or facing >= np.cos(np.pi / 6)):
            links[a, i], links[b, j] = b, a
    return links


def _tiles(xy, det, sides, size):
    width = (size + 7) // 8
    bins = [[] for _ in range(width * width)]
    lo = np.maximum(0, np.floor((xy.min(axis=1) - 1) / 8).astype(int))
    hi = np.minimum(width - 1, np.floor((xy.max(axis=1) + 1) / 8).astype(int))
    for i in np.flatnonzero((np.abs(det) > 1e-12) & (sides | (det < 0))):
        for y in range(lo[i, 1], hi[i, 1] + 1):
            for x in range(lo[i, 0], hi[i, 0] + 1):
                bins[y * width + x].append(i)
    offsets = np.cumsum([0] + [len(row) for row in bins])
    return width, offsets, np.array([t for row in bins for t in row], dtype=np.int32)


@njit(cache=True)
def _span(tri, det, x, y, u, v):
    p, q, r = tri
    a = _barycentric(p, q, r, x, y, det)
    b = _barycentric(p, q, r, u, v, det)
    start, end, edge = 0., 1., -1
    for i in range(3):
        if a[i] < -1e-11:
            if b[i] < -1e-11:
                return 1., 0., -1, a, b
            start = max(start, a[i] / (a[i] - b[i]))
        elif b[i] < -1e-11:
            cross = a[i] / (a[i] - b[i])
            if cross < end:
                end, edge = cross, i
    return start, end, edge, a, b


@njit(cache=True)
def _dot(a, b):
    return a[0]*b[0] + a[1]*b[1] + a[2]*b[2]


@njit(cache=True)
def _trace(xy, z, det, links, tiles, samples, source, dest, xs, ys, tolerance, normals):
    width, offsets, bins = tiles
    accepted = np.zeros(len(xs), np.bool_)
    for i in range(len(xs)):
        x, y = samples[i]
        u, v = xs[i], ys[i]
        key = int(y) // 8 * width + int(x) // 8
        current = source[i]
        pos = 0.
        initial = np.empty(3, np.float64)
        while current >= 0 and det[current] < -1e-12:
            start, end, edge, a, b = _span(xy[current], det[current], x, y, u, v)
            if start > pos + 1e-8 or end <= pos + 1e-12:
                break
            if pos == 0:
                for axis in range(3):
                    initial[axis] = _dot(normals[current, :, axis], a)
            corner = np.empty(3, np.float64)
            for axis in range(3):
                n = normals[current, :, axis]
                corner[axis] = _dot(n, a) * (1-end) + _dot(n, b) * end
            if _dot(initial, corner) < np.cos(np.pi/6) * np.sqrt(_dot(initial, initial) * _dot(corner, corner)):
                break
            d0, d1 = _dot(z[current], a), _dot(z[current], b)
            # Two planar depths are affine over their shared interval. Check both ends.
            blocked = False
            for j in range(offsets[key], offsets[key + 1]):
                other = bins[j]
                if other == current:
                    continue
                low, high, _, c, d = _span(xy[other], det[other], x, y, u, v)
                low, high = max(pos, low), min(end, high)
                if high <= low + 1e-11:
                    continue
                r0, r1 = _dot(z[other], c) - d0, _dot(z[other], d) - d1
                if min(r0 + low * (r1-r0), r0 + high * (r1-r0)) < -tolerance:
                    blocked = True
                    break
            if blocked:
                break
            if current == dest[i]:
                accepted[i] = end >= 1 - 1e-11
                break
            if edge < 0:
                break
            current = links[current, edge]
            pos = end
    return accepted


def adjacent_taps(scene, topology, view, samples, target, xy, z):
    triangles, vertices = topology
    links = _links(scene, triangles, vertices)
    ab, ac = xy[:, 1] - xy[:, 0], xy[:, 2] - xy[:, 0]
    det = ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0]
    sides, _ = _material_arrays(scene)
    size = view.camera.size
    tiles = _tiles(xy, det, sides[scene.surface_ids], size)
    base = np.floor(samples).astype(int)
    for offset in ((0, 0), (1, 0), (0, 1), (1, 1)):
        x, y = (base + offset).T
        ids = np.flatnonzero((x >= 0) & (x < size) & (y >= 0) & (y < size))
        dest = view.triangle[y[ids], x[ids]]
        ids = ids[(dest >= 0) & (dest != target[ids]) & view.mask[y[ids], x[ids]]]
        if not len(ids):
            continue
        u, v = x[ids], y[ids]
        good = _trace(xy, z, det, links, tiles, samples[ids], target[ids], view.triangle[v, u],
                      u, v, 1e-9 / view.camera.pixels_per_meter, scene.corners[:, :, 3:6])
        ids = ids[good]
        weight = (1 - abs(x[ids] - samples[ids, 0])) * (1 - abs(y[ids] - samples[ids, 1]))
        yield ids, x[ids], y[ids], weight
