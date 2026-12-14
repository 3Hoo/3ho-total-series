"""Measured eyebrow ribbons on the original paired meshes and groom curves."""

import numpy as np

from .transfer import BASE

OUT = BASE / "brow"
S = np.linspace(0.045, 0.955, 15)


def profile(points, tri=None):
    x, z = points[:, [0, 2]].astype(float).T
    x = abs(x)
    if tri is None:
        lo, hi = np.quantile(x, [0.005, 0.995])
    else:
        lo, hi = x.min(), x.max()
        i, j = tri.ravel(), np.roll(tri, -1, axis=1).ravel()
    if not hi > lo:
        raise ValueError("Empty brow span")
    heights = []
    widths = []
    for u in lo + S * (hi - lo):
        if tri is None:
            sel = abs(x - u) < 0.035 * (hi - lo)
            a, b = np.quantile(z[sel], [0.035, 0.965])
        else:
            keep = (x[i] < u) != (x[j] < u)
            a0, b0 = i[keep], j[keep]
            y = z[a0] + (z[b0] - z[a0]) * (u - x[a0]) / (x[b0] - x[a0])
            if not len(y):
                raise ValueError("Disconnected brow")
            a, b = y.min(), y.max()
        heights.append(0.5 * (a + b))
        widths.append(b - a)
    return np.r_[lo, hi, heights, widths]


def normalize(row, eye, span):
    a = np.array(row, dtype=float)
    a[..., 2:17] -= eye
    return a / span


def denormalize(row, eye, span):
    a = np.asarray(row) * span
    a[..., 2:17] += eye
    return a


def measure(v, t, eye, span):
    both = np.vstack([q for name, q in t.items() if name.split(".")[0] == "Brow"])
    values = []
    for sign in (1.0, -1.0):
        tri = both[sign * v[both, 0].mean(1) > 0]
        ids, idx = np.unique(tri, return_inverse=True)
        values.append(profile(v[ids], idx.reshape(tri.shape)))
    return normalize(values, eye, span)


def forehead(v, t, pts):
    face = v[t].astype(float)
    lo = pts.min(0)
    hi = pts.max(0)
    keep = ((face[:, :, [0, 2]].max(1) >= lo) & (face[:, :, [0, 2]].min(1) <= hi)).all(
        1
    )
    a, b, c = face[keep].transpose(1, 0, 2)
    e = b - a
    g = c - a
    delta = e[:, 0] * g[:, 2] - g[:, 0] * e[:, 2]
    det = np.where(abs(delta) > 1.0e-12, delta, 1.0)
    x = pts[:, 0, None] - a[:, 0]
    z = pts[:, 1, None] - a[:, 2]
    u = (x * g[:, 2] - z * g[:, 0]) / det
    w = (z * e[:, 0] - x * e[:, 2]) / det
    valid = (
        (abs(delta) > 1.0e-12)
        & (u >= -1.0e-8)
        & (w >= -1.0e-8)
        & (u + w <= 1.0 + 1.0e-8)
    )
    y = np.where(valid, a[:, 1] + u * e[:, 1] + w * g[:, 1], np.inf).min(
        1, initial=np.inf
    )
    if not np.isfinite(y).all() or (y >= 0).any():
        raise ValueError("Brow outside forehead")
    return y


def heat(x, detector):
    from scipy.ndimage import gaussian_filter

    a = x @ detector
    return gaussian_filter(
        a.reshape(24, 24, 4, 4).transpose(0, 2, 1, 3).reshape(96, 96), 0.65
    )


def regions(score, threshold):
    from scipy.ndimage import label

    labels, _count = label(score > max(threshold, 0.34 * score.max()))
    out = []
    counts = np.bincount(labels.ravel())
    for i in np.argsort(-counts[1:])[:6] + 1:
        if counts[i] < 9:
            continue
        z, x = np.where(labels == i)
        w = score[z, x].clip(0.0, 1.0) ** 1.5
        w /= w.sum()
        out.append((float(x @ w), float(z @ w), len(x), int(np.ptp(x)) + 1))
    return out


def local_height(brow, eye, half_spacing):
    from itertools import combinations

    bs = regions(brow, 0.075)
    eyes = regions(eye, 0.13)
    pairs = []
    for a, b in combinations(eyes, 2):
        if b[0] < a[0]:
            a, b = b, a
        d = b[0] - a[0]
        if not 10.0 < d < 55.0 or abs(a[1] - b[1]) > 0.18 * d:
            continue
        gaps = []
        for x, z, _, _ in (a, b):
            choices = [
                r
                for r in bs
                if abs(r[0] - x) < 0.27 * d and 0.14 * d < z - r[1] < 0.92 * d
            ]
            if choices:
                _, height, size, length = max(choices, key=lambda r: r[2])
                gaps.append((z - height, size, length))
        if not gaps:
            continue
        g = np.array(gaps)
        # Foreshortening reduces eye spacing as one brow disappears.
        yaw = min(a[2], b[2]) / max(a[2], b[2])
        spacing = d / max(0.69, 1.0 - 0.48 * (1.0 - yaw))
        height = np.average(g[:, 0], weights=g[:, 1]) * 2.0 * half_spacing / spacing
        pairs.append(((a[2] + b[2]) * len(gaps), float(height)))
    if not pairs:
        return None
    return max(pairs)[1]


def combine(prior, regression, observed, trust):
    if (
        regression.shape != (2, 32)
        or not np.isfinite(regression).all()
        or not 0 <= trust <= 1
    ):
        raise ValueError("Unexpected eyebrow estimate")
    result = regression.copy()
    if trust < 1:
        # Unfamiliar shapes retain the native taper. Use vertical separation
        # from the two image heatmaps when a paired observation is available.
        coarse = 0.55 * regression + 0.45 * prior
        if observed is not None:
            mean = coarse[:, 2:17].mean()
            coarse[:, 2:17] += 0.82 * (np.clip(observed, 0.19, 0.85) - mean)
        coarse[:, 17:] = 0.72 * regression[:, 17:] + 0.28 * prior[:, 17:]
        result = trust * regression + (1.0 - trust) * coarse
    return result


def curve(v, goal, span):
    from scipy.interpolate import PchipInterpolator
    from scipy.ndimage import gaussian_filter1d

    sign = np.sign(v[0, 0])
    order = np.arange(47) if sign > 0 else np.arange(46, -1, -1)
    base = v[order]
    if len(v) != 47 or (base[:, 0] * sign <= 0).any():
        raise ValueError("Unexpected brow chart")
    x = abs(base[:, 0].astype(float))
    u = (x - x[0]) / (x[-1] - x[0])
    lo = np.clip(goal[0], 0.027 * span, 0.5 * span)
    hi = np.clip(goal[1], lo + 0.17 * span, 0.78 * span)
    center = gaussian_filter1d(goal[2:17], 0.72)
    thickness = gaussian_filter1d(goal[17:].clip(0.009 * span, 0.155 * span), 0.7)
    sense = PchipInterpolator(S, center)
    size = PchipInterpolator(S, thickness)
    result = base.astype(float).copy()
    result[:, 0] = sign * (lo + u * (hi - lo))
    result[:, 2] = sense(u.clip(0.01, 0.99))
    # Each of the fifteen existing cross sections has a ridge and two borders.
    rows = np.arange(1, 46).reshape(15, 3)
    low, crest, high = np.take_along_axis(
        rows, np.argsort(base[rows, 2], axis=1), axis=1
    ).T
    width = size(u[crest].clip(S[0], S[-1]))
    result[high, 2] += 0.5 * width
    result[low, 2] -= 0.5 * width
    depth = np.full(len(v), 0.006 * span)
    depth[crest] += (0.085 * width + 0.001 * span) * np.minimum(
        1.0, np.minimum(u[crest], 1.0 - u[crest]) * 6.0
    )
    return result[order], depth[order]


def follow(a, m, f, l, goals, amount, span, extra=0.0):
    from .eye_targets import parts

    v, layout = parts(a[0], f, m["parts"])
    result = a.copy()
    start = 0
    info = {}
    for name, n, _ in m["parts"]:
        sl = slice(start, start + n)
        start += n
        if not name.startswith("Brow."):
            continue
        side = int(name[-1] == "R")
        key = 10 + side
        old = v[sl]
        pos, gap = curve(old, goals[side], span)
        pos = old + amount * (pos - old)
        # Maintain a visible gap even for raised lashes on the same side.
        lash = a[:, layout["Lash." + name[-1]]]
        q = layout[name] - (start - n)
        outline = pos[q]
        lo = lash[:, :, :, 0].min((0, 2))
        hi = lash[:, :, :, 0].max((0, 2))
        ii, jj = np.where(
            (lo[:, None] <= outline[:, :, 0].max(1) + 0.005)
            & (hi[:, None] >= outline[:, :, 0].min(1) - 0.005)
        )
        difference = lash[:, :, :, 2].max((0, 2))[ii] - outline[:, :, 2].min(1)[jj]
        lift = max(0.0, float(difference.max(initial=-1.0) + 0.018 * span))
        pos[:, 2] += lift
        for state in (0, key):
            b = pos + (a[state, sl] - old)
            b[:, 1] = forehead(v, layout["Skin"], b[:, [0, 2]]) - gap - extra * span
            if not state:
                result[:, sl] = b
            else:
                result[key, sl] = b
        blink = side + 1
        diff = forehead(a[blink], layout["Skin"], pos[:, [0, 2]]) - forehead(
            v, layout["Skin"], pos[:, [0, 2]]
        )
        # All three vertices in a section follow the most exposed point.
        cross = diff[1:-1].reshape(15, 3)
        cross[:] = cross.min(1, keepdims=True)
        diff[0] = min(diff[0], diff[1])
        diff[-1] = min(diff[-1], diff[-2])
        result[blink, sl, 1] += np.minimum(diff, 0.0)
        info[name] = lift
    return result, info


def finish(m, a, f, uv):
    """Turn each opposing pair of cap triangles into two quad strips."""
    b = []
    faces = f.copy()
    atlas = uv.copy()
    layout = []
    i = j = 0
    for name, n, c in m["parts"]:
        x = a[:, i : i + n]
        if name in ("Brow.L", "Brow.R"):
            if n != 47 or c != 32:
                raise ValueError("Unexpected brow topology")
            caps = []
            for p in range(j, j + 4):
                row = f[p, :3]
                ridge = int(row[0])
                if ridge not in (1, 45) or f[p, 3] != -1:
                    raise ValueError("Unknown brow end")
                tip = 0 if ridge == 1 else 46
                h = 1 if row[1] == tip else 2
                edge = int(row[3 - h])
                if row[h] != tip:
                    raise ValueError("Missing tip")
                # Follow the outer arc but allow room for the end of the ridge.
                corner = (
                    x[:, tip]
                    + 0.24 * (x[:, edge] - x[:, tip])
                    + 0.39 * (x[:, edge] - x[:, ridge])
                )
                caps.append(corner)
                tex = uv[p, :3].copy()
                # Keep the new UV quadrilateral in the original triangular wedge.
                texcorner = 0.56 * tex[h] + 0.44 * tex[3 - h]
                tex[h] = 0.88 * tex[h] + 0.12 * tex[0]
                faces[p] = np.insert(row, 2, n + len(caps) - 1)
                atlas[p] = np.insert(tex, 2, texcorner, axis=0)
                uv0 = uv[p, :3].astype(float)
                ref = np.linalg.det(uv0[1:] - uv0[0])
                e = np.roll(atlas[p], -1, axis=0) - atlas[p]
                if np.any(
                    np.linalg.det(np.stack((e, np.roll(e, -1, axis=0)), axis=1))
                    * np.sign(ref)
                    <= 1.0e-8
                ):
                    raise ValueError("Folded brow UV")
            x = np.concatenate([x, np.stack(caps, axis=1)], axis=1)
        layout.append([name, x.shape[1], c])
        b.append(x)
        i += n
        j += c
    return {**m, "parts": layout, "_uv": atlas}, np.concatenate(b, axis=1), faces


def check(a, m, f):
    from .eye_targets import parts
    from .oral_bound import continuous
    from .rig_bound import minimum

    _v, groups = parts(a[0], f, m["parts"])
    reports = {}
    for side in ("L", "R"):
        key = "Brow." + side
        own = groups[key]
        for name, q in (
            ("self", own),
            ("skin", groups["Skin"]),
            ("lashes", groups["Lash." + side]),
        ):
            r = continuous(a, own, q, margin=0.0001, depth=14, relative=True)
            if r["unresolved"]:
                raise ValueError(key + "/" + name)
            reports[key + "/" + name] = r
    start = offset = 0
    fans = []
    for name, n, c in m["parts"]:
        if name.startswith("Brow."):
            q = f[offset : offset + c] + start
            fans.extend(np.roll(q, -j, axis=1)[:, :3] for j in range(4))
        start += n
        offset += c
    low = minimum(a, np.vstack(fans))
    if low <= 0.001:
        raise ValueError("Brow area")
    return low, reports


def predict(patch, net):
    from .aperture import predict as regression
    from .aperture import sample

    x = sample(patch)
    return (
        regression(patch, net).reshape(2, 32),
        heat(x, net["brow"]),
        heat(x, net["eye"]),
    )


def refine(m, a, f, l, prediction):
    from .aperture import moments
    from .eye_targets import mask, parts
    from .mesh_io import validate_prediction
    from .rig_bound import minimum
    from .sheet import directions, triangles

    if "sagittal" not in m or "brow" in m:
        raise ValueError("Expected a sagittal rig")
    v, t = parts(a[0], f, m["parts"])
    skin = v[np.unique(t["Skin"])]
    span = float(abs(skin[skin[:, 1] > 0.06, 0]).max())
    center, eye = moments(mask(v, t, res=960, portable=True))[:2]
    prior = measure(v, t, eye, span)
    regression, bh, eh = prediction
    observed = local_height(bh, eh, center / span)
    trust = m["aperture"]["regression_weight"]
    goal = combine(prior, regression, observed, trust)
    target = denormalize(goal, eye, span)
    tri = np.vstack([t["Brow.L"], t["Brow.R"]])
    ref = directions(a, tri)
    last = None
    for amount in (1.0, 0.85, 0.7, 0.5, 0.3, 0.1, 0.0):
        for extra in (0.0, 0.003, 0.006):
            try:
                b, lifts = follow(a, m, f, l, target, amount, span, extra)
                alignment = float((directions(b, tri) * ref).sum(-1).min())
                if alignment < 0.20:
                    raise ValueError("Excessive brow rotation")
                revised, b, g = finish(m, b, f, m["_uv"])
                low, report = check(b, revised, g)
                bound = minimum(b, triangles(revised["parts"], g))
                if bound <= 0.001:
                    raise ValueError("Blended orientation")
                if not validate_prediction(revised, b[0], g, l, 0, b)[3]:
                    raise ValueError("Over budget")
            except ValueError as exc:
                last = str(exc)
                continue
            meta = {
                **revised,
                "canthus": {**m["canthus"], "minimum_area_ratio": bound},
                "oral": {**m["oral"], "minimum_area_ratio": bound},
            }
            meta["brow"] = {
                "gain": amount,
                "extra": extra,
                "alignment": alignment,
                "minimum_area_ratio": low,
                "reports": report,
                "lifts": lifts,
                "regression": regression.tolist(),
                "observed": observed,
                "target": goal.tolist(),
                "eye_height": float(eye),
                "span": span,
                "last_rejection": last,
            }
            meta["changes"] = (
                m.get("changes", "")
                + " Predicted separate brow outlines, converted all brow tip triangles to quads, fitted the ridges to the forehead and transferred skin depth to blink keys."
            )
            return meta, b, g, l
    raise ValueError("Unverified eyebrow assembly")


def build(patch, model, data, net, profile, eye, orbit, depth, brow):
    from .sagittal import build as assemble

    if depth["credits"].item() != brow["credits"].item():
        raise ValueError("Brow fold mismatch")
    return refine(
        *assemble(patch, model, data, net, profile, eye, orbit, depth),
        predict(patch, brow),
    )
