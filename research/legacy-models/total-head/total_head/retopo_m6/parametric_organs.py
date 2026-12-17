"""Independent orbital optics, tapered ribbon sweeps and intraoral arches."""

import numpy as np
from PIL import Image
from scipy.interpolate import CubicSpline
from scipy.ndimage import gaussian_filter1d, minimum_filter

from total_head.texture.albedo import rasterize

from .surface_slide_skin import harmonic, laplace, ring_after, unit


def grid(rows, cols, wrap=False):
    idx = np.arange(rows * cols).reshape(rows, cols)
    if wrap:
        idx = np.c_[idx, idx[:, 0]]
    return np.stack(
        [idx[:-1, :-1], idx[1:, :-1], idx[1:, 1:], idx[:-1, 1:]], -1
    ).reshape(-1, 4)


def tris(f):
    return f[:, [0, 1, 2, 0, 2, 3]].reshape(-1, 3)


def normals(v, f):
    a, b, c, e = v[f].transpose(1, 0, 2)
    n = np.cross(c - a, e - b)
    vn = np.zeros_like(v)
    for col in f.T:
        np.add.at(vn, col, n)
    return unit(vn)


def eye(d, j):
    center = d["eyeball_center_3d"][j]
    radius = d["eyeball_radius"][j]
    iris = d["iris_radius"][j]
    axis = unit(d["iris_forward_dir_3d"][j])
    right = unit(np.cross([0, 0, 1], axis))
    up = np.cross(axis, right)
    # Limit the entire swept envelope only when the packet radius approaches
    # temple or interocular clearance; avoid artificial 0.836 frontal setback.
    limit = min(radius * 0.965, abs(center[0]) * 0.978)
    r = np.r_[
        iris * np.array([0.18, 0.34, 0.50, 0.68, 0.84, 1]),
        np.linspace(iris, 0.805 * limit, 4)[1:],
    ]
    depth = np.sqrt(limit**2 - r * r)
    depth[:6] = depth[5] - 0.009 * (1 - (r[:6] / iris) ** 2)
    t = np.linspace(0, np.pi / 2, 8)[1:]
    r = np.r_[r, limit * (0.805 + 0.065 * np.sin(2 * t)) * np.cos(t * 0.79)]
    depth = np.r_[depth, depth[-1] * np.cos(t * 1.98)]
    r[-len(t) :] += 0.068 * limit * np.sin(2 * t) ** 6
    count = 32
    a = np.arange(count) * 2 * np.pi / count
    xy = np.c_[np.cos(a), np.sin(a)]
    plane = xy[:, 0, None] * right + xy[:, 1, None] * up
    # Preserve the packet's polar radius. Leave the dish circular; expand the
    # posterior meridians continuously between limbus and equator.
    polar = np.clip((depth[5] - depth) / depth[5], 0, 1)
    polar = polar**2 * (3 - 2 * polar)
    envelope = np.sqrt(np.maximum(0, radius**2 - depth**2))
    vertical = r + polar * (envelope - r) * np.clip(r / (0.62 * limit), 0, 1)
    v = (
        center
        + depth[:, None, None] * axis
        + r[:, None, None] * plane
        + (vertical - r)[:, None, None] * xy[None, :, 1, None] ** 3 * up
    )
    q = grid(len(r), count, True)
    tex = np.r_[0.26 * r[:6] / iris, np.linspace(0.31, 0.46, len(r) - 6)]
    uv = (0.5 + tex[:, None, None] * xy).reshape(-1, 2)
    v = v.reshape(-1, 3)
    # Coons caps with a uniform eight-edge square boundary, no polar fans.
    for back in [False, True]:
        k = count // 4
        ii, jj = np.indices((k + 1, k + 1))
        boundary = np.minimum.reduce([ii, jj, k - ii, k - jj]) == 0
        index = np.zeros_like(ii)
        idx = np.arange((k + 1) ** 2).reshape(k + 1, k + 1)
        perimeter = np.r_[idx[0, :-1], idx[:-1, -1], idx[-1, :0:-1], idx[:0:-1, 0]]
        index.ravel()[perimeter] = (
            np.arange(count) + (len(r) - 1 if back else 0) * count
        )
        index[~boundary] = np.arange((k - 1) ** 2) + len(v)
        cap = index.ravel()[grid(k + 1, k + 1)]
        if not back:
            cap = cap[:, ::-1]
        m = np.arange(len(v) + (k - 1) ** 2) < len(v)
        xyz = np.zeros((len(m), 5))
        xyz[m] = np.c_[v, uv]
        xyz = harmonic(laplace(cap, len(m)), xyz, m, 0)
        v, uv = xyz[:, :3], xyz[:, 3:]
        offset = v[~m] - center
        rr = np.linalg.norm(offset - (offset @ axis)[:, None] * axis, axis=1)
        v[~m] -= (
            axis
            * (0.004 if back else 0.009 * (r[0] / iris) ** 2)
            * (1 - (rr / r[-1 if back else 0]) ** 2)[:, None]
        )
        q = np.vstack([q, cap])
    return v, q, uv[q]


def skin_keys(g):
    v = g["v"]
    f = g["f"]
    keys = np.zeros((10, len(v), 3))
    up = g["upper_lid_l"]
    lo = g["lower_lid_l"]
    L = laplace(f, len(v))
    x, y, z = v.T
    # Both unequal lid paths sample a single piecewise linear closure curve.
    # Extra lower stations subdivide segments rather than changing curvature.
    t = (x[up] - x[up[0]]) / (x[up[-1]] - x[up[0]])
    profile = 4 * t * (1 - t)
    shut = v[up[0]] + t[:, None] * (v[up[-1]] - v[up[0]])
    shut[:, 1] -= 0.045 * profile
    shut[:, 2] -= 0.039 * profile
    stations = np.sort(np.r_[t, (t[3:5] + t[4:6]) * 0.5])
    lower_curve = np.column_stack([np.interp(stations, t, col) for col in shut.T])
    lower_curve[:, 2] -= 0.00008 * 4 * stations * (1 - stations)
    keys[0, up] = shut - v[up]
    keys[0, lo] = lower_curve - v[lo]
    mask = (x < 0.087) | (y > -0.38) | (z < -0.24) | (z > 0.16)
    mask[np.r_[up, lo]] = True
    keys[0] = harmonic(L, keys[0], mask, 1.1)
    keys[1] = keys[0, g["mirror"]] * [-1, 1, 1]
    upper = g["upper_lip"]
    lower = g["lower_lip"]
    mid = v[upper[len(upper) // 2]]
    t = np.clip(1 - (x[lower] / x[lower[-1]]) ** 2, 0, 1)
    keys[2, lower, 2] = -0.105 * t - 0.009
    keys[2, lower, 1] = 0.03 * t
    keys[2, upper, 2] = 0.014 * t - 0.009
    mask = (z > mid[2] + 0.145) | (abs(x) > 0.39) | (y > -0.21)
    mask[np.r_[upper, lower]] = True
    for i, ring in enumerate(g["oral_rings"]):
        a = np.sin(np.arange(24) * np.pi / 12)
        keys[2, ring, 2] = (
            -0.011 + 0.018 * np.maximum(a, 0) + 0.106 * np.minimum(a, 0)
        ) * (1 - 0.07 * i)
        keys[2, ring, 1] = -0.025 * np.minimum(a, 0)
        mask[ring] = True
    # Continue the opening field across each lip strip by station, not by
    # vertex distance. Dense corner rows must follow the same commissure.
    lip = np.r_[upper, lower[-2:0:-1]]
    rings = []
    ring = lip
    exterior = f[~g["inside"]]
    for fade in (1.0, 0.96, 0.88, 0.78, 0.68):
        row = ring_after(exterior, ring)
        exterior = exterior[~np.isin(exterior, ring).any(1)]
        keys[2, row] = fade * keys[2, lip]
        mask[row] = True
        rings.append(row)
        ring = row
    chin = [76, 525, 80, 125, 124]
    keys[2, chin, 2] = -0.052
    mask[chin] = True
    keys[2] = harmonic(L, keys[2], mask, 0.8)
    keys[2] = (keys[2] + keys[2, g["mirror"]] * [-1, 1, 1]) * 0.5
    lift = np.exp(
        -(((x - 0.189) / 0.123) ** 2) - ((z - mid[2]) / 0.127) ** 2
    ) * np.clip((-y - 0.335) / 0.165, 0, 1)
    lift *= np.clip(x / 0.10, 0, 1)
    keys[3] = lift[:, None] * [0.026, 0.004, 0.040]
    keys[3, :, 1] *= np.clip((x - 0.12) / 0.065, 0, 1)
    # Align all three coordinates so the lip seal also holds in oblique views.
    seam = (v[upper] + v[lower]) / 2
    width = seam[-1, 0]
    side = np.clip(0.5 + seam[:, 0] / (0.8 * width), 0, 1)
    arch = (seam[:, 0] / width) ** 2
    for loop, sign in ((upper, 1), (lower, -1)):
        target = seam[:, 2] + 0.040 * arch + sign * 0.000035 * (1 - arch)
        keys[3, loop, 2] = side * (target - z[loop])
    fixed = (abs(z - mid[2]) > 0.11) | (abs(x) > width * 1.45) | (y > -0.51)
    fixed[np.r_[upper, lower]] = True
    keys[3, lower, :2] = keys[3, upper, :2] + side[:, None] * (
        v[upper, :2] - v[lower, :2]
    )
    for row, fade in zip(rings, (0.94, 0.84, 0.71, 0.56, 0.40), strict=True):
        keys[3, row, 2] = fade * keys[3, lip, 2] + (1 - fade) * keys[3, row, 2]
    keys[3, :, 1] = harmonic(L, keys[3, :, 1], fixed, 0.55)
    keys[4] = keys[3, g["mirror"]] * [-1, 1, 1]
    keys[:, g["neck"]] = 0
    return keys


def depth_view(v, f):
    size = 1536
    p = (v[:, [0, 2, 1]] + [0.7, 0.5, 0]) * size
    depth = minimum_filter(rasterize(p, tris(f), size, 2 * size)[2], size=7) / size

    def safe(q, margin):
        u, w = ((q[:, [0, 2]] + [0.7, 0.5]) * size).astype(int).T
        return np.minimum(q[:, 1], depth[w, u] - margin)

    return safe


def ribbon(d, j, name, depth, closed, skin):
    side = 1 - 2 * j

    def smooth(x):
        a = np.linspace(0, 1, len(x))
        return CubicSpline(a, gaussian_filter1d(x, 1.3, axis=0, mode="nearest"))(
            np.linspace(0, 1, 49)
        )

    p = smooth(d[name + "_bezier_3d"][j].astype(float))
    brow = name == "brow"
    width = smooth(d[name + ("_halfwidth" if brow else "_width")][j]) * (
        1 if brow else (0.92 if name == "lash_upper" else 0.5)
    )
    width *= (
        0.27 + 0.73 * np.minimum(1, np.sin(np.linspace(0, np.pi, len(p))) * 6) ** 0.68
    )
    normal = (
        unit(smooth(d[name + "_normal_3d"][j]))
        if name != "lash_lower"
        else np.broadcast_to([0.0, -1, 0], p.shape)
    )
    tangent = unit(np.gradient(p, axis=0))
    across = unit(np.cross(0.4 * normal + [0, -0.6, 0], tangent)) * side
    a = np.linspace(-1, 1, 5)
    edge = width[:, None, None] * a[None, :, None]
    q = (
        p[:, None, :]
        + edge * across[:, None, :]
        + 0.16 * width[:, None, None] * (1 - a * a)[None, :, None] * normal[:, None, :]
    )
    q = q.reshape(-1, 3)
    offset = 0.008 if brow else (0.015 if name == "lash_upper" else 0.005)
    q[:, 1] = depth(q, offset)
    q[:, 1] = (
        gaussian_filter1d(q[:, 1].reshape(-1, 5), 1.1, axis=0, mode="nearest").ravel()
        - 0.002
    )
    if brow:
        target = q + [0, -0.02, 0.058]
        target[:, 1] = depth(target, 0.008)
    else:
        lid = (
            ("upper" if name == "lash_upper" else "lower")
            + "_lid_"
            + ("l" if j == 0 else "r")
        )
        loop = skin[lid][::side]
        base = skin["v"][loop]
        delta = skin["keys"][j, loop]
        target = q.copy()
        shut = base + delta
        coord = q[:, 0] * side
        for k in (1, 2):
            target[:, k] = CubicSpline(shut[:, 0] * side, shut[:, k])(coord)
        target[:, 1] -= offset
        line = target[:, 2]
        target[:, 2] = (
            line
            + (q[:, 2] - np.repeat(p[:, 2], len(a)))
            + (0.002 if name == "lash_upper" else -0.002)
        )
        target[:, 1] = closed(target, offset + 0.0035) - 0.0015
    face = grid(len(p), 5)
    if side < 0:
        face = face[:, ::-1]
    return q, face, target - q


def palette(rows, folder, name):
    v = []
    f = []
    uv = []
    keys = []
    colors = np.empty((1024, 1024, 4), np.uint8)
    for i, (points, quads, delta, color) in enumerate(rows):
        a, b = i / len(rows), (i + 1) / len(rows)
        colors[:, round(1024 * a) : round(1024 * b), :3] = np.rint(
            np.array(color) * 255
        )
        colors[:, :, 3] = 255
        rect = np.array([[0.18, 0.12], [0.82, 0.12], [0.82, 0.88], [0.18, 0.88]]) * [
            b - a,
            1,
        ] + [a, 0]
        uv.append(np.tile(rect, (len(quads), 1, 1)))
        f.append(quads + sum(map(len, v)))
        keys.append(delta)
        v.append(points)
    Image.fromarray(colors).save(folder / (name + ".png"))
    return np.vstack(v), np.vstack(f), np.vstack(uv), np.concatenate(keys, axis=1)


def oral(g, folder):
    v = g["v"]
    origin = v[g["upper_lip"]].mean(0)
    rows = []

    def add(p, col, follow):
        q = grid(*p.shape[:2])
        pts = p.reshape(-1, 3)
        delta = np.zeros((10, len(pts), 3))
        delta[2] = np.broadcast_to(np.asarray(follow), p.shape[:2]).reshape(-1, 1) * [
            0,
            0.018,
            -0.078,
        ]
        rows.append((pts, q, delta, col))

    # Compact intraoral cavity anchored directly behind the curved lip mucosal cuff.
    t = np.linspace(-1, 1, 25)[:, None]
    a = np.linspace(-1, 1, 13)[None, :]
    x = 0.088 * t * np.sqrt(1 - 0.38 * a * a)
    z = 0.044 * a * np.sqrt(1 - 0.48 * t * t)
    wall = np.stack([x, 0.162 - 0.016 * t * t - 0.008 * a * a, z], -1) + origin
    add(wall, [0.25, 0.065, 0.11], 0.23 - 0.22 * a)
    for upper in (True, False):
        s = 1 if upper else -1
        t = np.linspace(-1, 1, 37)[:, None]
        path = np.array(
            [
                [-0.003, 0.019],
                [-0.005, 0.008],
                [-0.004, 0.002],
                [0, 0],
                [0.010, 0.002],
                [0.014, 0.009],
                [0.013, 0.019],
            ]
        )
        ripple = 0.0012 * np.cos(8 * np.pi * t)
        x = 0.082 * t + path[:, 0] * t * 0.35
        y = 0.050 + 0.044 * t * t + path[:, 0] + (0.0 if upper else 0.011)
        z = s * (0.015 + path[:, 1] * (1 - 0.45 * t * t) + ripple - 0.002 * t * t)
        p = np.stack([x, y, z], -1) + origin
        add(
            p[:, ::-s],
            [1.0, 0.958, 0.908] if upper else [0.97, 0.876, 0.832],
            0 if upper else 0.85,
        )
    a = np.linspace(0, 1, 14)[None, :]
    t = np.linspace(-1, 1, 25)[:, None]
    x = 0.062 * t * (0.7 + 0.3 * np.sin(a * np.pi))
    y = 0.084 + 0.032 * a + 0.014 * t * t
    z = -0.028 + 0.012 * np.sin(a * np.pi) - 0.007 * t * t - 0.003 * np.exp(-t * t * 55)
    add(np.stack([x, y, z], -1) + origin, [0.806, 0.32, 0.386], 0.37)
    return palette(rows, folder, "Oral")


def canthal_margin(g, j):
    # Compact inner tear-duct rim return (< 1.2 mm) staying strictly outside the flush globe.
    side = "lr"[j]
    upper = g["upper_lid_" + side][:: 1 - 2 * j]
    lower = g["lower_lid_" + side][:: 1 - 2 * j]
    edge = np.r_[lower[3:0:-1], upper[:4]]
    t = np.linspace(0, 1, 4)[None, :]
    lateral = np.linspace(-1, 1, len(edge))[:, None]
    q = np.broadcast_to(g["v"][edge, None], (len(edge), t.size, 3)).copy()
    q[:, :, 1] += 0.0012 + 0.0085 * t
    q[:, :, 0] -= (1 - 2 * j) * 0.0035 * t
    q[:, :, 2] += 0.0035 * t * t * lateral
    motion = np.repeat(g["keys"][:, edge], t.size, axis=1)
    f = grid(*q.shape[:2])
    return (
        q.reshape(-1, 3),
        f if j else f[:, ::-1],
        motion,
        np.array([0.72, 0.52, 0.48]),
    )


def fornix(d, j, skin):
    # Compact medial caruncle tucked strictly medial to the tear duct so it never curtains the sclera.
    center = d["eyeball_center_3d"][j]
    radius = d["eyeball_radius"][j]
    side = "lr"[j]
    rim = np.r_[skin["upper_lid_" + side], skin["lower_lid_" + side][-2:0:-1]]
    waterline = skin["v"][ring_after(skin["f"], rim)]
    medial = waterline[np.argmin(abs(waterline[:, 0]))]
    u = np.linspace(0, 1, 9)[:, None]
    z = np.linspace(-1, 1, 13)[None, :]
    sign = 1 - 2 * j
    med_x = max(abs(medial[0]) - 0.012, 0.03)
    x = sign * (0.015 + (med_x - 0.015) * (1 - u) ** 1.5 + 0.002 * z * z)
    start = medial[1] + 0.016
    end_y = min(center[1], start + 0.045)
    y = start + (end_y - start) * u + 0.004 * z * z
    height = np.ptp(waterline[:, 2]) * 0.42
    p = np.stack([x, y, medial[2] + z * height * (1 - 0.25 * u)], -1)
    q = grid(*p.shape[:2])
    if j:
        q = q[:, ::-1]
    return (
        p.reshape(-1, 3),
        q,
        np.zeros((10, p.size // 3, 3)),
        np.array([0.66, 0.45, 0.43]),
    )


def organs(d, g, folder):
    keys = skin_keys(g)
    g["keys"] = keys
    result = []
    cards = []
    visible = depth_view(g["v"], g["f"])
    for j, side in enumerate(("L", "R")):
        v, f, uv = eye(d, j)
        Image.fromarray(d["eye_texture_rgba"][j]).save(
            folder / ("Eye_" + side + ".png")
        )
        from scipy.spatial.transform import Rotation

        delta = np.zeros((10, len(v), 3))
        for k, angle in enumerate([18, -18, -12, 12]):
            rot = Rotation.from_euler("z" if k < 2 else "x", angle, degrees=True)
            offset = v - d["eyeball_center_3d"][j]
            delta[k + 6] = rot.apply(offset) - offset
        result.append((v, f, uv, delta))
        closed = depth_view(g["v"] + keys[j], g["f"])
        for name in ("lash_upper", "lash_lower", "brow"):
            v, f, movement = ribbon(d, j, name, visible, closed, g)
            delta = np.zeros((10, len(v), 3))
            delta[5 if name == "brow" else j] = movement
            cards.append(
                (
                    v,
                    f,
                    delta,
                    d["brow_color_rgb" if name == "brow" else "lash_color_rgb"][j],
                )
            )
    cards.extend(canthal_margin(g, j) for j in range(2))
    cards.extend(fornix(d, j, g) for j in range(2))
    return [*result, palette(cards, folder, "Eyebrow_Eyelash"), oral(g, folder)]
