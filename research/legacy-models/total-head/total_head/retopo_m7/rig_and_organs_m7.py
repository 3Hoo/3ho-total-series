"""Procedural facial assembly. Coordinates and deltas are canonical Blender XYZ."""

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial.transform import Rotation

CHANNELS = (
    "Blink_L",
    "Blink_R",
    "JawOpen",
    "Smile_L",
    "Smile_R",
    "BrowUp",
    "LookLeft",
    "LookRight",
    "LookUp",
    "LookDown",
)

EXTENDED_CHANNELS = (
    "Viseme_A",
    "Viseme_I",
    "Viseme_U",
    "Viseme_E",
    "Viseme_O",
    "Angry",
    "Sad",
    "Surprised",
)

CHANNELS_18 = CHANNELS + EXTENDED_CHANNELS
_MOUTH_CH_10 = (2, 3, 4)
_MOUTH_CH_18 = (2, 3, 4, 10, 11, 12, 13, 14, 15, 16, 17)
_OPEN_MOUTH_LOCAL = (0, 3, 6, 7, 10)


def _unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


def _grid(n, m, wrap=False):
    idx = np.arange(n * m).reshape(n, m)
    if wrap:
        idx = np.column_stack((idx, idx[:, 0]))
    return np.stack(
        (idx[:-1, :-1], idx[1:, :-1], idx[1:, 1:], idx[:-1, 1:]), axis=-1
    ).reshape(-1, 4)


def _graph(v, f):
    pairs = np.column_stack((f.ravel(), np.roll(f, 1, axis=1).ravel()))
    a, b = np.unique(np.sort(pairs, axis=1), axis=0).T
    w = np.linalg.norm(v[a] - v[b], axis=1)
    graph = csr_matrix((w, (a, b)), shape=(len(v), len(v)))
    return graph + graph.T


def _dist(graph, source):
    return dijkstra(graph, indices=np.asarray(source, int), min_only=True)


def _falloff(distance, radius):
    t = np.clip(1 - distance / radius, 0, 1)
    return t * t * (3 - 2 * t)


def _rows(feature, kind):
    upper, lower = (
        np.asarray(feature[s + "_" + kind], int) for s in ("upper", "lower")
    )
    rings = np.asarray(feature["rings"], int)
    ring = np.r_[upper, lower[-2:0:-1]]
    if not np.array_equal(np.sort(ring), np.sort(rings[0])):
        raise ValueError("Port margin and ring disagree")
    order = np.argsort(rings[0])[np.searchsorted(np.sort(rings[0]), ring)]
    cuff = np.asarray(feature["cuff_rings"], int)
    return upper, lower, rings[:, order], cuff[:, order]


def _interp(x, t):
    return np.stack([np.interp(t, np.linspace(0, 1, len(x)), c) for c in x.T], axis=-1)


def _blink(v, u, l):
    a, b = v[u], v[l]
    width = np.linalg.norm(a[-1] - a[0])
    n = min(len(a), len(b))
    t = np.linspace(0, 1, n)
    seam = 0.40 * _interp(a, t) + 0.60 * _interp(b, t)
    baseline = a[0, 2] + t * (a[-1, 2] - a[0, 2])
    seam[:, 2] = baseline + (seam[:, 2] - baseline) * (4 * t * (1 - t)) ** 2
    seam[:, 1] = np.minimum(
        _interp(a, t)[:, 1], _interp(b, t)[:, 1]
    ) - 0.03 * width * 4 * t * (1 - t)

    def close(arc):
        counts = np.diff(np.rint(np.linspace(0, len(arc) - 1, n))).astype(int)
        stations = np.r_[
            np.concatenate(
                [
                    np.linspace(i, i + 1, count, endpoint=False)
                    for i, count in enumerate(counts)
                ]
            )
            / (n - 1),
            1.0,
        ]
        return _interp(seam, stations) - arc

    return np.vstack((close(a), close(b)[-2:0:-1]))


def _mouth_keys(v, u, l, extended=False):
    a, b = v[u], v[l]
    w = np.linalg.norm(a[-1] - a[0])
    seam = (a + b) * 0.5
    t = np.linspace(-1, 1, len(a))
    count = len(_MOUTH_CH_18) if extended else len(_MOUTH_CH_10)
    delta = np.zeros((count, len(a) + len(b) - 2, 3))
    for arc, ids, upper in (
        (a, slice(len(a)), True),
        (b[-2:0:-1], slice(len(a), None), False),
    ):
        sel = slice(None) if upper else slice(-2, 0, -1)
        s = t[sel]
        phi = 1.0 - s * s
        psi = s * s
        delta[0, ids] = w * (
            phi[:, None]
            * np.array([0, 0, 0.035] if upper else [0, 0.07, -0.27])
            + [0, 0, -0.024]
        )
        for j, side in enumerate((1, -1)):
            influence = np.clip(0.5 + side * s, 0, 1)[:, None]
            ramp = (0.5 * np.abs(s) + 0.5 * s * s)[:, None]
            lift = w * ramp * np.array([0.048 * side, 0.006, 0.056])
            delta[1 + j, ids] = influence * (seam[sel] - arc + lift)
        if not extended:
            continue
        # Viseme_A (wide vertical /a/)
        delta[3, ids] = w * np.column_stack(
            (
                -0.028 * s,
                np.zeros_like(s) if upper else 0.055 * phi,
                (0.042 * phi - 0.012) if upper else (-0.225 * phi - 0.018),
            )
        )
        # Viseme_I (wide lateral stretch /i/ with narrow dental aperture)
        delta[4, ids] = w * np.column_stack(
            (
                0.064 * s,
                0.010 * psi if upper else np.full_like(s, 0.012),
                (0.018 * phi + 0.016 * psi) if upper else (-0.056 * phi + 0.016 * psi),
            )
        )
        # Viseme_U (rounded forward pucker /u/ with outer corners meeting smoothly)
        close_u = psi[:, None] * (seam[sel] - arc)
        delta[5, ids] = close_u + w * np.column_stack(
            (
                -0.125 * s * (0.45 + 0.55 * phi),
                (-0.046 if upper else -0.044) * (0.30 + 0.70 * phi),
                (0.022 if upper else -0.044) * phi * phi,
            )
        )
        # Viseme_E (half-open spread /e/)
        delta[6, ids] = w * np.column_stack(
            (
                0.038 * s,
                0.006 * psi if upper else 0.032 * phi,
                (0.028 * phi + 0.010 * psi) if upper else (-0.125 * phi - 0.010),
            )
        )
        # Viseme_O (rounded vertical oval /o/)
        delta[7, ids] = w * np.column_stack(
            (
                -0.082 * s,
                -0.030 * (0.25 + 0.75 * phi) if upper else (-0.018 + 0.042 * phi),
                (0.038 * phi - 0.008) if upper else (-0.172 * phi - 0.012),
            )
        )
        # Angry (tense furrowed snarl frown)
        close_a = psi[:, None] * (seam[sel] - arc)
        delta[8, ids] = close_a + w * np.column_stack(
            (
                np.zeros_like(s),
                -0.008 * phi if upper else np.full_like(s, 0.008),
                (0.014 if upper else -0.018) * phi * phi - 0.040 * (np.abs(s) ** 1.4),
            )
        )
        # Sad (gentle downturned frown preserving lip cuff separation)
        close_s = psi[:, None] * (seam[sel] - arc)
        delta[9, ids] = close_s + w * np.column_stack(
            (
                0.012 * s,
                0.006 * psi,
                -0.052 * (np.abs(s) ** 1.35) + (0.010 if upper else -0.004) * phi,
            )
        )
        # Surprised (oval startled gasp)
        delta[10, ids] = w * np.column_stack(
            (
                -0.038 * s,
                -0.010 * phi if upper else 0.036 * phi,
                0.032 * phi if upper else (-0.145 * phi - 0.010),
            )
        )
    return delta


def _field(graph, dist, rows, cuff, delta, scale, blink):
    # Interpolate from the last complete strip; nearest-vertex transfer alone
    # produces visible radial creases at irregular valence transitions.
    sources = rows[-1]
    d = dijkstra(graph, indices=sources)
    valid = np.isfinite(d).any(axis=0)
    influence = np.zeros_like(d)
    influence[:, valid] = np.exp(-(d[:, valid] - d[:, valid].min(0)) / (scale * 0.09))
    influence /= np.maximum(influence.sum(0), 1e-12)
    fade = _falloff(dist, scale)
    result = (influence.T @ delta) * fade[None, :, None]
    for ring in rows:
        result[:, ring] = delta * fade[ring, None]
    result[:, rows[0]] = delta
    for i, row in enumerate(cuff):
        t = (i + 1) / len(cuff)
        result[:, row] = delta * (1 - 0.22 * t if blink else 1 - 0.46 * t)
        if not blink:
            decay = (1 - t) ** 2
            for ch_idx in range(1, len(delta)):
                if ch_idx in _OPEN_MOUTH_LOCAL:
                    # Keep vertical/receding jaw pocket opening smooth while damping X/forward-Y pinch
                    result[ch_idx, row, 0] *= decay
                    fwd = result[ch_idx, row, 1] < 0
                    result[ch_idx, row, 1] = np.where(fwd, result[ch_idx, row, 1] * decay, result[ch_idx, row, 1])
                else:
                    result[ch_idx, row] *= decay
    return result


def _eye_emotion_skin(graph, v, u, rings, cuff, owner_mask, width, side):
    arch = rings[-1, 1 : len(u) - 1]
    n_arch = len(arch)
    s_arch = np.linspace(0.0, 1.0, n_arch)
    # Center eye ("C") uses symmetric radial profile; L/R use medial(0)->lateral(1)
    if side == "C":
        med = 1.0 - np.abs(2.0 * s_arch - 1.0)
        lat = np.abs(2.0 * s_arch - 1.0)
        sx = 0.0
    else:
        med = 1.0 - s_arch
        lat = s_arch
        sx = -1.0 if side == "L" else 1.0

    d_arch = dijkstra(graph, indices=arch)
    valid = np.isfinite(d_arch).any(axis=0)
    infl = np.zeros_like(d_arch)
    infl[:, valid] = np.exp(-(d_arch[:, valid] - d_arch[:, valid].min(0)) / max(width * 0.14, 1e-6))
    infl /= np.maximum(infl.sum(0), 1e-12)

    lift = _falloff(_dist(graph, arch), width * 0.42)
    lift *= np.clip((v[:, 2] - v[u, 2].mean()) / (0.20 * width), 0.0, 1.0)
    lift[~owner_mask] = 0.0
    lift[np.r_[rings[0], cuff.ravel()]] = 0.0

    med_v = infl.T @ med
    lat_v = infl.T @ lat
    bell_v = infl.T @ np.sin(s_arch * np.pi)

    out = np.zeros((3, len(v), 3))
    # Angry: medial brow-ridge downward furrow + inward draw, subtle lateral flare
    out[0] = width * lift[:, None] * np.column_stack(
        (
            0.022 * sx * med_v,
            -0.016 * (0.4 + 0.6 * med_v),
            -0.072 * (med_v ** 1.2) + 0.028 * (lat_v ** 1.3),
        )
    )
    # Sad: medial brow-ridge lift + lateral droop
    out[1] = width * lift[:, None] * np.column_stack(
        (
            np.zeros(len(v)),
            -0.014 * (0.4 + 0.6 * med_v),
            0.070 * (med_v ** 1.3) - 0.045 * (lat_v ** 1.2),
        )
    )
    # Surprised: high broad brow-ridge lift
    out[2] = width * lift[:, None] * np.column_stack(
        (
            np.zeros(len(v)),
            -0.022 * (0.5 + 0.5 * bell_v),
            0.095 * (0.55 + 0.45 * bell_v),
        )
    )
    return out


def _skin(g, extended=False):
    v, f = np.asarray(g["v"], float), np.asarray(g["f"], int)
    graph = _graph(v, f)
    neck = np.asarray(g["neck"], int)
    collar = v[neck]
    radius = np.linalg.norm(collar - np.roll(collar, 1, axis=0), axis=1).sum() / np.pi
    w = _falloff(_dist(graph, neck), radius)
    n_ch = len(CHANNELS_18) if extended else len(CHANNELS)
    keys = np.zeros((n_ch, len(v), 3))
    central = np.zeros_like(v)
    features = [(eye, "lid") for eye in g["eyes"]] + [
        (mouth, "lip") for mouth in g["mouths"]
    ]
    ports = [_rows(feature, kind) for feature, kind in features]
    distances = np.stack([_dist(graph, rings[0]) for _, _, rings, _ in ports])
    owners = distances.argmin(0)
    for i, (_, _, rings, cuff) in enumerate(ports):
        owners[np.r_[rings.ravel(), cuff.ravel()]] = i
    mouth_indices = _MOUTH_CH_18 if extended else _MOUTH_CH_10
    for i, ((feature, kind), (u, l, rings, cuff)) in enumerate(zip(features, ports)):
        width = np.linalg.norm(v[u[-1]] - v[u[0]])
        blink = kind == "lid"
        delta = _blink(v, u, l)[None] if blink else _mouth_keys(v, u, l, extended=extended)
        motion = _field(
            graph,
            distances[i],
            rings,
            cuff,
            delta,
            width * (0.83 if blink else 1.05),
            blink,
        )
        motion[:, owners != i] = 0
        if blink:
            side = feature["side"]
            if side == "C":
                central += motion[0]
                keys[:2] += motion
            else:
                keys[("L", "R").index(side)] += motion[0]
            arch = rings[-1, 1 : len(u) - 1]
            lift = _falloff(_dist(graph, arch), width * 0.38)
            lift *= np.clip((v[:, 2] - v[u, 2].mean()) / (0.22 * width), 0, 1)
            lift[owners != i] = 0
            lift[np.r_[rings[0], cuff.ravel()]] = 0
            keys[5] += width * lift[:, None] * [0, -0.02, 0.07]
            if extended:
                keys[15:18] += _eye_emotion_skin(graph, v, u, rings, cuff, owners == i, width, side)
        else:
            for local_i, ch_i in enumerate(mouth_indices):
                keys[ch_i] += motion[local_i]
    keys[:, neck] = 0
    central[neck] = 0
    return {
        "v": v,
        "f": f,
        "keys": keys,
        "center_blink": central,
        "weights": np.column_stack((w, 1 - w)),
    }


def _clearance(tri, pivot):
    # Closest points of both triangle interiors and edges, including the cuff.
    a = tri - pivot
    e = np.roll(a, -1, axis=1) - a
    t = np.clip(-(a * e).sum(-1) / np.maximum((e * e).sum(-1), 1e-20), 0, 1)
    edge = np.linalg.norm(a + e * t[:, :, None], axis=-1).min()
    normal = _unit(np.cross(e[:, 0], e[:, 1]))
    side = (np.cross(a, e) * normal[:, None]).sum(-1)
    valid = (side >= 0).all(1) & (np.linalg.norm(normal, axis=1) > 0.99)
    plane = np.abs((normal * a[:, 0]).sum(1))
    return min(edge, plane[valid].min(initial=np.inf))


def _radius(skin, eye, eyes):
    pivot = np.asarray(eye["eyeball_center_3d"], float)
    nominal = float(eye["eyeball_radius"])
    r = nominal
    for other in eyes:
        if eye is not other:
            share = nominal / (nominal + float(other["eyeball_radius"]))
            r = min(
                r, 0.986 * share * np.linalg.norm(pivot - other["eyeball_center_3d"])
            )
    tri = skin["f"][:, [0, 1, 2, 0, 2, 3, 0, 1, 3, 1, 2, 3]].reshape(-1, 3)
    a = skin["v"][tri]
    k = skin["keys"][int(eye["side"] == "R")][tri]
    near = (
        (np.minimum(a, a + k).min(1) <= pivot + r)
        & (np.maximum(a, a + k).max(1) >= pivot - r)
    ).all(1)
    a, k = a[near], k[near]
    if len(a):
        speed = np.linalg.norm(k, axis=-1).max()
        # The distance to a moving triangle is Lipschitz in its fastest corner.
        count = max(1, int(np.ceil(speed / (0.025 * nominal))))
        safe = min(_clearance(a + t * k, pivot) for t in np.linspace(0, 1, count + 1))
        r = min(r, safe - speed / (2 * count) - nominal * 0.008)
    if r <= 0:
        raise ValueError("Eye pivot outside usable orbit")
    return r


def _globe(skin, eye, eyes, extended=False):
    center = np.asarray(eye["eyeball_center_3d"], float)
    axis = _unit(np.asarray(eye["iris_forward_dir_3d"], float))
    vertical = [0.0, 0.0, 1.0] if abs(axis[2]) < 0.99 else [0.0, 1.0, 0.0]
    right = _unit(np.cross(vertical, axis))
    up = np.cross(axis, right)
    radius = _radius(skin, eye, eyes)
    iris = min(float(eye["iris_radius"]), 0.87 * radius)
    alpha = np.arcsin(iris / radius)
    theta = np.linspace(alpha, np.pi - 0.26, 13)
    r = np.r_[iris * np.array([0.2, 0.42, 0.65, 0.84]), radius * np.sin(theta)]
    depth = np.r_[np.zeros(4), radius * np.cos(theta)]
    depth[:4] = depth[4] - 0.055 * iris * (1 - (r[:4] / iris) ** 2)
    count = 32
    phi = np.arange(count) * 2 * np.pi / count
    xy = np.column_stack((np.cos(phi), np.sin(phi)))
    plane = xy @ np.stack((right, up))
    points = center + depth[:, None, None] * axis + r[:, None, None] * plane
    uv_r = np.r_[0.26 * r[:4] / iris, np.linspace(0.26, 0.47, len(theta))]
    uv = (0.5 + uv_r[:, None, None] * xy).reshape(-1, 2)
    v = points.reshape(-1, 3)
    f = _grid(len(r), count, True)
    # Concentric square-to-disk parameterization: no pole fans or split meridian.
    k = count // 4
    idx = np.arange((k + 1) ** 2).reshape(k + 1, k + 1)
    edge = np.r_[idx[0, :-1], idx[:-1, -1], idx[-1, :0:-1], idx[:0:-1, 0]]
    interior = idx[1:-1, 1:-1].ravel()
    i, j = np.unravel_index(interior, idx.shape)
    x, y = j * 2 / k - 1, i * 2 / k - 1
    rho = np.maximum(abs(x), abs(y))
    x, y = x / np.maximum(rho, 1e-12), y / np.maximum(rho, 1e-12)
    # Map sectors by their boundary station, including the square corners.
    a = (
        np.where(
            abs(x) > abs(y),
            np.where(x > 0, 1.5 + 0.5 * y, 3.5 - 0.5 * y),
            np.where(y > 0, 2.5 - 0.5 * x, 0.5 + 0.5 * x),
        )
        * np.pi
        / 2
    )
    disk = rho[:, None] * np.column_stack((np.cos(a), np.sin(a)))
    for back in (False, True):
        row = -1 if back else 0
        index = np.empty(idx.size, int)
        index[edge] = np.arange(count) + (len(r) - 1) * count * back
        index[interior] = len(v) + np.arange(len(interior))
        cap = index[_grid(k + 1, k + 1)]
        f = np.vstack((f, cap if back else cap[:, ::-1]))
        z = (
            -np.sqrt(radius**2 - (rho * r[-1]) ** 2)
            if back
            else depth[4] - 0.055 * iris * (1 - (rho * r[0] / iris) ** 2)
        )
        v = np.vstack(
            (v, center + z[:, None] * axis + r[row] * disk @ np.stack((right, up)))
        )
        uv = np.vstack((uv, 0.5 + uv_r[row] * disk))
    n_ch = len(CHANNELS_18) if extended else len(CHANNELS)
    keys = np.zeros((n_ch, len(v), 3))
    for j, angle in enumerate((18, -18, -12, 12)):
        rot = Rotation.from_euler("z" if j < 2 else "x", angle, degrees=True)
        keys[6 + j] = rot.apply(v - center) - (v - center)
    return _part(
        v, f, uv[f], keys, eye.get("eye_rgba"), [(eye["name"], 0, len(v), center)]
    )


def _part(v, f, uv, keys, rgba, sections, central=None):
    return {
        "v": v,
        "f": f,
        "uv": uv,
        "keys": keys,
        "rgba": rgba,
        "sections": sections,
        "center_blink": np.zeros_like(v) if central is None else central,
        "weights": np.tile([0.0, 1.0], (len(v), 1)),
    }


def _stand_off(strip, skin_v, faces, gap):
    from scipy.ndimage import gaussian_filter1d, maximum_filter1d

    # A lateral canthus may sit far behind the adjacent cheek in projection.
    xy = strip[:, [0, 2]]
    bounds = skin_v[faces][:, :, [0, 2]]
    local = (bounds.max(1) >= xy.min(0)).all(1) & (bounds.min(1) <= xy.max(0)).all(1)
    tris = skin_v[faces[local][:, [0, 1, 2, 0, 2, 3, 1, 2, 3, 1, 3, 0]].reshape(-1, 3)]
    xz = tris[:, :, [0, 2]]
    i, j = np.nonzero(((xy[:, None] >= xz.min(1)) & (xy[:, None] <= xz.max(1))).all(2))
    a, b, c = xz[j].transpose(1, 0, 2)

    def cross(p, q):
        return p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]

    det = cross(b - a, c - a)
    denom = np.where(abs(det) > 1e-12, det, 1)
    u = cross(xy[i] - a, c - a) / denom
    w = cross(b - a, xy[i] - a) / denom
    valid = (abs(det) > 1e-12) & (u >= 0) & (w >= 0) & (u + w <= 1)
    depth = (tris[j, :, 1] * np.stack((1 - u - w, u, w), axis=1)).sum(1)
    shift = np.zeros(len(strip))
    np.maximum.at(shift, i[valid], (strip[i, 1] - depth + gap)[valid])
    rows = shift.reshape(-1, 5).max(1)
    envelope = gaussian_filter1d(maximum_filter1d(rows, 5), 1)
    strip[:, 1] -= np.repeat(np.maximum(envelope, rows), 5)
    return strip


def _card(skin, eye, name, extended=False):
    u, l, rows, _ = _rows(eye, "lid")
    upper = name != "lash_lower"
    brow = name == "brow"
    ids = u if upper else l
    v = skin["v"]
    margin = v[ids]
    size = np.linalg.norm(margin[-1] - margin[0])
    ctrl = eye.get(name + "_ctrl_3d")
    widths = eye.get(name + "_width")
    t = np.linspace(0, 1, 41)
    if ctrl is None:
        ctrl = v[rows[-1, : len(u)]] + [0.0, 0.0, 0.12 * size] if brow else margin
    ctrl = np.asarray(ctrl, float)
    if np.linalg.norm(ctrl[0] - margin[-1]) < np.linalg.norm(ctrl[0] - margin[0]):
        ctrl = ctrl[::-1]
        if widths is not None:
            widths = np.asarray(widths)[::-1]
    if widths is None:
        widths = np.full(
            len(ctrl), size * (0.042 if brow else (0.039 if upper else 0.013))
        )

    def sample(data):
        return CubicSpline(np.linspace(0, 1, len(data)), data)(t)

    p = sample(ctrl)
    width = np.maximum(sample(widths), 0.001 * size) * (
        0.05 + 0.95 * np.sin(t * np.pi) ** 0.70
    )
    a = np.linspace(-1, 1, 5)

    def strip(curve):
        from scipy.ndimage import gaussian_filter1d

        tang = gaussian_filter1d(np.gradient(curve, axis=0), sigma=2.0, axis=0, mode="nearest")
        axis = _unit(np.cross([0.0, -1.0, 0.0], tang))
        q = (
            curve[:, None, :]
            + axis[:, None, :] * width[:, None, None] * a[None, :, None]
        )
        q[:, :, 1] -= size * (0.045 if upper else 0.02) + 0.18 * width[:, None] * (
            1 - a * a
        )
        return q.reshape(-1, 3)

    p[:, 1] = np.minimum(p[:, 1], sample(margin)[:, 1])
    gap = size * (0.033 if upper else 0.011)
    points = _stand_off(strip(p), v, skin["f"], gap)
    n_ch = len(CHANNELS_18) if extended else len(CHANNELS)
    keys = np.zeros((n_ch, len(points), 3))
    center = np.zeros_like(points)
    if brow:
        target = points + size * np.array([0, -0.05, 0.20])
        keys[5] = _stand_off(target, v + skin["keys"][5], skin["f"], gap) - points
        if extended:
            side = eye["side"]
            if side == "C":
                med = 1.0 - np.abs(2.0 * t - 1.0)
                lat = np.abs(2.0 * t - 1.0)
                sx = 0.0
            else:
                med = 1.0 - t
                lat = t
                sx = -1.0 if side == "L" else 1.0
            bell = np.sin(t * np.pi)
            brow_shifts = (
                (
                    15,
                    size
                    * np.column_stack(
                        (
                            0.030 * sx * med,
                            np.full_like(t, -0.055),
                            -0.115 * (med ** 1.2) + 0.065 * (lat ** 1.3),
                        )
                    ),
                ),
                (
                    16,
                    size
                    * np.column_stack(
                        (
                            np.zeros_like(t),
                            np.full_like(t, -0.050),
                            0.140 * (med ** 1.3) - 0.068 * (lat ** 1.2),
                        )
                    ),
                ),
                (
                    17,
                    size
                    * np.column_stack(
                        (
                            np.zeros_like(t),
                            np.full_like(t, -0.058),
                            0.220 * (0.65 + 0.35 * bell),
                        )
                    ),
                ),
            )
            blink_skin = skin["keys"][0] + skin["keys"][1] - skin["center_blink"]
            for ch_idx, shift in brow_shifts:
                shifted_curve = p + shift
                base_strip = strip(shifted_curve)
                t_solo = _stand_off(base_strip.copy(), v + skin["keys"][ch_idx], skin["f"], gap)
                t_blink = _stand_off(base_strip.copy(), v + skin["keys"][ch_idx] + blink_skin, skin["f"], gap)
                t_env = t_solo.copy()
                t_env[:, 1] = np.minimum(t_solo[:, 1], t_blink[:, 1])
                keys[ch_idx] = t_env - points
    else:
        j = int(eye["side"] == "R")
        stations = u if len(u) <= len(l) else l
        closed = v + skin["keys"][j]
        target = strip(_interp(closed[stations], t))
        movement = _stand_off(target, closed, skin["f"], gap) - points
        if eye["side"] == "C":
            keys[:2] = movement
            center = movement
        else:
            keys[j] = movement
        if extended:
            blink_skin = skin["keys"][0] + skin["keys"][1] - skin["center_blink"]
            for ch_idx in (15, 16, 17):
                t_solo = _stand_off(points.copy(), v + skin["keys"][ch_idx], skin["f"], gap)
                t_blink = _stand_off(points.copy() + movement, v + skin["keys"][ch_idx] + blink_skin, skin["f"], gap) - movement
                t_env = t_solo.copy()
                t_env[:, 1] = np.minimum(t_solo[:, 1], t_blink[:, 1])
                keys[ch_idx] = t_env - points
    return points, _grid(len(t), len(a)), keys, center


def _oral(skin, mouth, extended=False):
    u, _, _, cuff = _rows(mouth, "lip")
    mouth_idx = list(_MOUTH_CH_18 if extended else _MOUTH_CH_10)
    rows = np.concatenate((skin["v"][None], skin["keys"][mouth_idx]), axis=0)[:, cuff]
    top = rows[:, :, : len(u)]
    bottom = rows[:, :, np.r_[0, np.arange(rows.shape[2] - 1, len(u) - 2, -1)]]

    def sample(surface, t, depth):
        x = (t + 1) * 0.5 * (surface.shape[2] - 1)
        y = depth * (len(cuff) - 1)
        i, j = x.astype(int), y.astype(int)
        dx, dy = (x - i)[..., None], (y - j)[..., None]

        def at(k):
            return surface[:, k, i] * (1 - dx) + surface[:, k, i + 1] * dx

        return (1 - dy) * at(j) + dy * at(j + 1)

    n_ch = len(CHANNELS_18) if extended else len(CHANNELS)

    def patch(name, color, t, depth, level):
        t, depth, level = np.broadcast_arrays(t, depth, level)
        p = sample(top, t, depth) * level[..., None] + sample(bottom, t, depth) * (
            1 - level[..., None]
        )
        p = p.reshape(1 + len(mouth_idx), -1, 3)
        keys = np.zeros((n_ch, p.shape[1], 3))
        for local_i, ch_i in enumerate(mouth_idx):
            keys[ch_i] = p[1 + local_i]
        return name, color, (p[0], _grid(*t.shape), keys, np.zeros_like(p[0]))

    # Interpolate the *same* material coordinates on the moving inner pocket.
    t = np.linspace(-0.77, 0.77, 33)[:, None]
    a = np.linspace(0, 1, 9)[None, :]
    yield patch("Wall", [68, 17, 26], t, 0.95 - 0.05 * t * t, 0.07 + 0.86 * a)
    for upper in (True, False):
        depth = 0.27 + 0.10 * t * t + 0.12 * a + (0 if upper else 0.09)
        level = 0.64 + 0.23 * (2 * a - 1) ** 2 + 0.016 * np.cos(10 * np.pi * t)
        yield patch(
            "UpperTeeth" if upper else "LowerTeeth",
            [255, 242, 225],
            t * 0.79,
            depth,
            level if upper else 1 - level,
        )
    yield patch(
        "Tongue",
        [205, 81, 98],
        t * 0.68,
        0.58 + 0.25 * a + 0.08 * t * t,
        0.27 + 0.13 * np.sin(a * np.pi) - 0.035 * np.exp(-60 * t * t) - 0.09 * t * t,
    )


def _palette(rows):
    if not rows:
        return None
    v, f, uv, keys, central, sections = [], [], [], [], [], []
    colors = []
    offset = 0
    for i, (name, color, (points, faces, motion, center)) in enumerate(rows):
        v.append(points)
        f.append(faces + offset)
        keys.append(motion)
        central.append(center)
        rect = np.array([[0.25, 0.15], [0.75, 0.15], [0.75, 0.85], [0.25, 0.85]])
        rect[:, 0] = (i + rect[:, 0]) / len(rows)
        uv.append(np.tile(rect, (len(faces), 1, 1)))
        colors.append([*color, 255])
        sections.append((name, offset, offset + len(points), None))
        offset += len(points)
    rgba = np.tile(
        np.repeat(np.asarray(colors, np.uint8), 16, axis=0)[None], (16, 1, 1)
    )
    return _part(
        np.vstack(v),
        np.vstack(f),
        np.vstack(uv),
        np.concatenate(keys, axis=1),
        rgba,
        sections,
        np.vstack(central),
    )


def _eye_texture(eye, d, i):
    if eye.get("eye_rgba") is not None:
        return eye["eye_rgba"]
    if d is not None and i < len(d.get("eye_texture_rgba", ())):
        return d["eye_texture_rgba"][i]
    y, x = (np.indices((512, 512)) - 255.5) / (512 * 0.26)
    r = np.hypot(x, y)
    pupil = float(eye["pupil_radius"]) / float(eye["iris_radius"])
    light = np.clip(0.48 + 0.52 * y, 0, 1)
    light *= np.clip((r - pupil) * 25, 0, 1) * np.clip((0.96 - r) * 20, 0, 1)
    iris = [16, 25, 39] + light[:, :, None] * [64, 183, 142]
    rim = np.clip((1 - r) * 100, 0, 1)[:, :, None]
    rgb = rim * iris + (1 - rim) * [255, 249, 244]
    return np.dstack((rgb, np.full_like(r, 255))).astype(np.uint8)


def _merge_eyes(parts):
    from PIL import Image

    if len(parts) == 1:
        return parts[0]
    uv, images, sections, faces = [], [], [], []
    size = max(p["rgba"].shape[0] for p in parts)
    offset = 0
    for i, p in enumerate(parts):
        tile = p["uv"].copy()
        tile[:, :, 0] = (tile[:, :, 0] + i) / len(parts)
        uv.append(tile)
        faces.append(p["f"] + offset)
        image = p["rgba"]
        images.append(np.asarray(Image.fromarray(image).resize((size, size))))
        sections.extend(
            (name, a + offset, b + offset, pivot) for name, a, b, pivot in p["sections"]
        )
        offset += len(p["v"])
    return _part(
        np.vstack([p["v"] for p in parts]),
        np.vstack(faces),
        np.vstack(uv),
        np.concatenate([p["keys"] for p in parts], axis=1),
        np.hstack(images),
        sections,
    )


def build_organs_and_rig_m7(d, g, *, extended=False) -> dict:
    """Return channels, Skin, Eye_L, Eye_R, Eye_Extra, Eyebrow_Eyelash, Oral, slots.

    Skin: v, f, keys[10|18,V,3], center_blink[V,3], weights[V,2] (Neck, Head).
    Organ parts add uv[F,4,2], rgba and sections [(name, start, stop, pivot_or_None)].
    Eye_Extra is a list; absent lateral eyes and Oral are None. slots maps the five
    export names to parts, packing extras into Eye_L with independent gaze pivots.
    Use either standalone parts or slots, never both. Assign the unwrapped UV to
    Skin separately. Subtract min(Blink_L,Blink_R)*center_blink after blending.
    """
    eyes = g["eyes"]
    if not eyes:
        raise ValueError("At least one eye is required")
    skin = _skin(g, extended=extended)
    parts = {"Skin": skin, "Eye_L": None, "Eye_R": None}
    extras = []
    cards = []
    for i, eye in enumerate(eyes):
        globe = _globe(skin, eye, eyes, extended=extended)
        globe["rgba"] = _eye_texture(eye, d, i)
        slot = "Eye_" + eye["side"]
        if slot in parts and parts[slot] is None:
            parts[slot] = globe
        else:
            extras.append(globe)
        for name in ("lash_upper", "lash_lower", "brow"):
            color_key = "brow_color_rgb" if name == "brow" else "lash_color_rgb"
            color = np.array([49, 33, 42] if name == "brow" else [29, 20, 29])
            if d is not None and color_key in d and i < len(d[color_key]):
                color = np.rint(255 * np.clip(d[color_key][i], 0, 1))
            cards.append((eye["name"] + "." + name, color, _card(skin, eye, name, extended=extended)))
    parts["Eyebrow_Eyelash"] = _palette(cards)
    parts["Oral"] = _palette(
        [
            (mouth["name"] + "." + name, color, data)
            for mouth in g["mouths"]
            for name, color, data in _oral(skin, mouth, extended=extended)
        ]
    )
    slots = parts.copy()
    if extras:
        slots["Eye_L"] = _merge_eyes(
            [p for p in [parts["Eye_L"], *extras] if p is not None]
        )
    active_channels = CHANNELS_18 if extended else CHANNELS
    return dict(channels=active_channels, Eye_Extra=extras, slots=slots, **parts)


def pose_part_m7(part, weights):
    """Evaluate 10 or 18 named inputs with max-linked central lids and rigid yaw/pitch."""
    n_keys = len(part["keys"])
    active = CHANNELS_18[:n_keys]
    w = np.array([weights.get(name, 0.0) for name in active])
    posed = (
        part["v"]
        + np.einsum("i,ijk->jk", w, part["keys"])
        - min(w[:2]) * part["center_blink"]
    )
    for _, start, stop, pivot in part.get("sections", ()):
        if pivot is not None:
            rot = Rotation.from_euler(
                "xz", [12 * (w[9] - w[8]), 18 * (w[6] - w[7])], degrees=True
            )
            posed[start:stop] = pivot + rot.apply(part["v"][start:stop] - pivot)
    return posed
