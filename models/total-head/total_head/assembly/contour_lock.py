"""Hard image-plane constraints, independent artist depth and bounded local support."""

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.spatial import cKDTree

from total_head.assembly import solve


def frame(camera):
    offset = solve.project(np.zeros((1, 3)), camera)[0][0]
    basis = (solve.project(np.eye(3), camera)[0] - offset).T
    if abs(np.linalg.det(basis[:, [0, 2]])) < 1e-5:
        raise ValueError("Frontal socket chart cannot represent a profile camera")
    return basis, offset


def on_rays(pixels, depth, camera):
    basis, offset = frame(camera)
    target = np.asarray(pixels) - offset - np.asarray(depth)[..., None] * basis[:, 1]
    return target @ np.linalg.inv(basis[:, [0, 2]]).T


def rotation(angle):
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c, -s], [s, c]])


def arch(points, angle=0, steps=16):
    p = np.asarray(points, float)
    center = (p.min(0) + p.max(0)) / 2
    basis = rotation(angle)
    x, y = ((p - center) @ basis).T
    span = np.ptp(x)
    if span < 1e-5 or np.ptp(y) < 1e-5:
        raise ValueError("Degenerate aperture")
    u = (x - x.min()) / span
    start = y[u < 0.002].min()
    end = y[u > 0.998].min()
    h = y - (start + (end - start) * u)
    t = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, steps + 1))
    rows = []
    for sign in (-1, 1):
        keep = (sign * h > 0) & (u > 0.002) & (u < 0.998)
        ux, idx = np.unique(np.round(u[keep], 4), return_inverse=True)
        vals = np.zeros(len(ux))
        np.maximum.at(vals, idx, sign * h[keep])
        height = PchipInterpolator(np.r_[0, ux, 1], np.r_[0, vals, 0])(t)
        rows.append(start + (end - start) * t + sign * height)
    upper, lower = rows
    gap = np.maximum(0, span * 0.06 * np.sqrt(t * (1 - t)) - (lower - upper))
    return tuple(np.c_[x.min() + span * t, z] @ basis.T + center for z in (upper - gap / 2, lower + gap / 2))


def lock_aperture(points, angle, camera, surface):
    rows = arch(points, angle)
    result = []
    for px in rows:
        q = on_rays(px, -0.5, camera)
        for _ in range(12):
            q = on_rays(px, surface(q), camera)
        result.append(q)
    return result


def lock_mouth(v, loops, points, camera, jaw):

    upper, lower = map(np.asarray, (loops["upper_lip"], loops["lower_lip"]))
    rows = arch(points, steps=len(upper) - 1)
    anchors = np.r_[upper, lower[1:-1]]
    px = np.vstack((rows[0], rows[1][1:-1]))
    target = on_rays(px, v[anchors, 1], camera)
    source = v[anchors][:, [0, 2]]
    if source[0, 0] > source[len(upper) - 1, 0]:
        raise ValueError("Expected left-to-right lip arcs")
    center = v[anchors].mean(0)
    span = np.ptp(target, axis=0)
    size = span[0] / np.ptp(source[:, 0])
    if np.linalg.norm(target.mean(0) - source.mean(0)) > 0.18 or not 0.35 < size < 2.8:
        raise ValueError("Mouth outside oral patch")
    travel = jaw[upper, 2] - jaw[lower, 2]
    gap = on_rays(rows[0], v[upper, 1], camera)[:, 1] - on_rays(rows[1], v[lower, 1], camera)[:, 1]
    opened = np.clip(travel @ (gap - v[upper, 2] + v[lower, 2]) / (travel @ travel), 0, 0.55)
    moving = v + opened * jaw
    src = moving[anchors][:, [0, 2]]
    slope = np.polyfit(src[:, 0], target[:, 1] - src[:, 1], 1)
    shift = target.mean(0) - src.mean(0)
    delta = opened * jaw.copy()
    offset = moving[:, 0] - src[:, 0].mean()
    weight = np.clip((0.48 - np.linalg.norm((v - center) * [1.0, 1.5, 1.6], axis=1)) / 0.30, 0, 1)
    weight *= np.clip((-0.38 - v[:, 2]) / 0.10, 0, 1)
    weight = weight**2 * (3 - 2 * weight)
    delta[:, 0] += weight * (shift[0] + offset * (size - 1))
    delta[:, 2] += weight * (shift[1] + offset * slope[0])
    return delta, float(opened)


def condition_patch(xy, faces, free):
    from scipy.optimize import minimize

    mask = np.isin(faces, free).any(1)
    quads = faces[mask]
    ia, ib, ic = (np.roll(quads, k, axis=1).ravel() for k in (0, -1, 1))
    anchors = xy[free].copy()
    pos = xy.copy()
    scale = np.maximum(np.linalg.norm(pos[ib] - pos[ic], axis=1) ** 2, 0.00015)

    def energy(x):
        pos[free] = x.reshape(-1, 2)
        u = pos[ib] - pos[ia]
        v = pos[ic] - pos[ia]
        area = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
        residual = np.minimum(area / scale - 0.09, 0)
        w = (2 * residual / scale)[:, None]
        gu = w * v[:, ::-1] * [1, -1]
        gv = w * u[:, ::-1] * [-1, 1]
        g = np.zeros_like(pos)
        for ids, d in ((ib, gu), (ic, gv), (ia, -gu - gv)):
            np.add.at(g, ids, d)
        offset = pos[free] - anchors
        return float(residual @ residual + np.sum(offset**2)), (g[free] + 2 * offset).ravel()

    result = minimize(
        energy, anchors.ravel(), method="L-BFGS-B", jac=True, options={"maxiter": 180, "maxcor": 8}
    )
    return result.x.reshape(-1, 2)


def sample_cycle(points, count=256):
    p = np.vstack((points, points[0]))
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    if s[-1] < 1e-7:
        raise ValueError("Empty contour")
    return np.column_stack([np.interp(np.arange(count) * s[-1] / count, s, x) for x in p.T])


def symmetric_error(a, b):
    x, y = sample_cycle(a), sample_cycle(b)
    return float(0.5 * (cKDTree(x).query(y)[0].mean() + cKDTree(y).query(x)[0].mean()))


def identity(eyes, mouth, extent, midline=128):
    shapes = []
    for p in eyes:
        x, y = np.asarray(p).T
        left = y[x <= x.min() + 1e-4].min()
        right = y[x >= x.max() - 1e-4].min()
        width = np.ptp(x)
        if width < 1e-5:
            raise ValueError("Zero eye span")
        sign = 1 if x.mean() >= midline else -1
        skew = (x[y <= y.min() + 0.15 * np.ptp(y) + 1e-5].mean() - x.min()) / width
        shapes.append(
            [
                sign * np.degrees(np.arctan2(left - right, width)),
                skew if sign == 1 else 1 - skew,
                np.ptp(y) / width,
                width / extent[0],
            ]
        )

    def center(p):
        return (np.min(p, axis=0) + np.max(p, axis=0)) / 2

    c = np.array([center(e) for e in eyes])
    inter = abs(c[1, 0] - c[0, 0]) / extent[0] if len(c) >= 2 else None
    gap = abs(center(mouth)[1] - c[:, 1].mean()) / extent[1] if mouth is not None else None
    return [
        *np.mean(shapes, axis=0).tolist(),
        None if inter is None else float(inter),
        None if gap is None else float(gap),
    ]
