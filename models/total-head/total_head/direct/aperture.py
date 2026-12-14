"""Image-conditioned aperture fitting on the whole layered eye rig."""

import numpy as np

from .transfer import BASE, pool

OUT = BASE / "aperture"


def moments(mask):
    if mask.ndim != 2 or mask.shape[0] != mask.shape[1] or len(mask) % 2:
        raise ValueError("Invalid projected region")
    res = len(mask)
    summary = []
    for region in [mask[:, res // 2 :], mask[:, : res // 2][:, ::-1]]:
        y, x = np.nonzero(region)
        if len(x) < 32:
            raise ValueError("Insufficient eye coverage")
        u = (x + 0.5) * 2.0 / res
        z = 1.0 - (y + 0.5) * 2.0 / res
        x0 = u.mean()
        z0 = z.mean()
        x = u - x0
        slope = (x @ (z - z0)) / (x @ x)
        residual = z - z0 - slope * x
        summary.append([x0, z0, 2 * x.std() / x0, 2 * residual.std() / x0, slope])
    summary = np.mean(summary, axis=0)
    if not np.isfinite(summary).all() or min(summary[[0, 2, 3]]) <= 0:
        raise ValueError("Ill-conditioned opening")
    return summary


def predict(patch, net):
    return (pool(patch) @ net["matrix"] + net["bias"]).clip(net["low"], net["high"])


def sample(patch):
    x = patch[:1024].astype(np.float32).reshape(1024, -1).T * 32
    return np.column_stack([x, np.ones(len(x), np.float32)])


def observed(patch, detector):
    from scipy.ndimage import gaussian_filter, label

    pred = sample(patch) @ detector
    heat = gaussian_filter(
        pred.reshape(24, 24, 4, 4).transpose(0, 2, 1, 3).reshape(96, 96), 0.72
    )
    regions, _count = label(heat > max(0.13, 0.34 * heat.max()))
    size = np.bincount(regions.ravel())
    candidates = []
    for j in np.argsort(-size[1:])[:6] + 1:
        if size[j] < 14:
            continue
        z, x = np.where(regions == j)
        w = heat[z, x].clip(0.0, 1.0) ** 1.5
        w /= w.sum()
        y = -z.astype(float)
        cx, cz = x @ w, y @ w
        u = x - cx
        s = ((u * w) @ y) / (u**2 @ w)
        h = y - cz - s * u
        candidates.append(
            (cx, cz, 4 * np.sqrt(u**2 @ w), 4 * np.sqrt(h**2 @ w), s, float(size[j]))
        )
    if len(candidates) < 2:
        return None
    from itertools import combinations

    options = []
    for a, b in combinations(candidates, 2):
        if a[0] > b[0]:
            a, b = b, a
        d = b[0] - a[0]
        if (
            not 9 < d < 58
            or abs(a[1] - b[1]) > d * 0.22
            or min(a[-1], b[-1]) < 0.25 * max(a[-1], b[-1])
        ):
            continue
        target = np.array(
            [0.5 * (a[2] + b[2]) / d, 0.5 * (a[3] + b[3]) / d, (b[4] - a[4]) * 0.5]
        )
        if not (0.17 < target[0] < 1 and 0.09 < target[1] < 1.5):
            continue
        options.append((a[-1] + b[-1], target))
    if not options:
        return None
    return max(options, key=lambda r: r[0])[1]


def warp(b, l, cur, goal, layout, strength=1.0):
    from .contour import smooth

    cx, cz, w, h, slope = cur
    # Restrict changes in the horizontal reach of both eye corners.
    xgain = 1.0 + strength * np.clip(goal[0] / w - 1.0, -0.035, 0.14)
    zgain = 1.0 + strength * np.clip(goal[1] / h - 1.0, -0.19, 1.16)
    shear = strength * np.clip(goal[2] * xgain - slope * zgain, -0.19, 0.19)
    rim = b[0, : len(l)][l[:, :4].max(1) > 0.5]
    low = rim[:, 2].min() - 0.018
    high = rim[:, 2].max() + 0.014
    floor = b[0, 1176, 2] + 0.05
    ceil = b[0, :, 2].max() - 0.05
    if not floor < low < cz < high < ceil:
        raise ValueError("Unknown eye range")
    zgain = min(
        zgain,
        1.0 + 0.50 * (low - floor) / (cz - low),
        1.0 + 0.53 * (ceil - high) / (high - cz),
    )
    x, y, z = b.astype(float).transpose(2, 0, 1)
    u = abs(x)
    # Taper the change across the surrounding skin and lid accents.
    outer = smooth((1.08 - u) / 0.40)
    weight = smooth(u / (cx * 0.42)) * outer * smooth((-0.015 - y) / 0.24)
    top = ((z - high) / (ceil - high)).clip(0, 1)
    bottom = ((low - z) / (low - floor)).clip(0, 1)
    fade = 1.0 - smooth(top + bottom)
    # Redistribute stretch away from the canthi.
    ratio = abs(u - cx) / (cx * w)
    shape = smooth((goal[1] / goal[0] - 0.47) / 0.60)
    edge = smooth((ratio - 1.44) / 0.77)

    stretch = (zgain - 1.0) * (1.0 + shape * (0.012 - 0.62 * edge))
    offset = stretch * (z.clip(low, high) - cz) + shear * (u - cx) * (1.0 - 0.38 * edge)
    out = b.copy()
    out[:, :, 2] += weight * fade * offset
    out[:, :, 0] += weight * fade * np.sign(x) * (xgain - 1.0) * (u - cx)
    # A smooth falloff through the thin iris can make the rear face
    # protrude at the top edge. Transport all three layers together.
    j = 0
    for name, n, _ in layout:
        if name.startswith(("Iris.", "Highlight.", "Eye.")):
            ids = slice(j, j + n)
            out[:, ids, 0] = x[:, ids] + np.sign(x[:, ids]) * (xgain - 1.0) * (
                u[:, ids] - cx
            )
            out[:, ids, 2] = (
                z[:, ids]
                + (zgain - 1.0) * (1.0 + shape * 0.012) * (z[:, ids] - cz)
                + shear * (u[:, ids] - cx)
            )
        j += n
    return out, [float(xgain), float(zgain), float(shear)]


def estimate(m, b, f, l, patch, net):
    from .eye_targets import mask, parts

    cur = moments(mask(*parts(b[0], f, m["parts"]), res=512, portable=True))
    guess = predict(patch, net)
    local = observed(patch, net["detector"])
    trust = m["profile_fit"]["trust"] ** 2
    if local is None:
        goal = cur[2:] + trust * (guess - cur[2:])
    else:
        goal = trust * guess + (1.0 - trust) * local
    return cur, goal, guess, local


def correct(m, b, f, l, cur, goal):
    from .oral import check
    from .rig_bound import minimum
    from .sheet import directions, triangles

    if np.shape(goal) != (3,) or not np.isfinite(goal).all() or min(goal[:2]) <= 0:
        raise ValueError("Invalid aperture target")
    tri = triangles(m["parts"], f)
    prior = directions(b, tri)
    for strength in (1.0, 0.85, 0.70, 0.55, 0.40, 0.25, 0.1):
        a, transform = warp(b, l, cur, goal, m["parts"], strength)
        if np.max(abs(a)) > 1.005:
            continue
        low = minimum(a, tri)
        if low <= 0.001 or np.min(np.sum(directions(a, tri) * prior, axis=-1)) < 0.2:
            continue
        try:
            contacts = check(a, f, m)
        except ValueError:
            continue
        meta = {
            **m,
            "oral": {**m["oral"], "minimum_area_ratio": low, "contact": contacts},
        }
        meta["aperture"] = {
            "starting": cur.tolist(),
            "goal": goal.tolist(),
            "strength": strength,
            "transform": transform,
            "minimum_area_ratio": low,
        }
        meta["changes"] = (
            m.get("changes", "")
            + " Adjusted eye opening and tilt across all layers and keys using a paired coverage detector and regressor."
        )
        return meta, a, f, l
    raise ValueError("No feasible aperture correction")


def build(patch, model, data, net, profile, eye):
    from .profile_fit import build as head

    if net["credits"].item() != eye["credits"].item():
        raise ValueError("Mismatched aperture folds")
    m, b, f, l = head(patch, model, data, net, profile)
    cur, goal, pred, local = estimate(m, b, f, l, patch, eye)
    m, a, f, l = correct(m, b, f, l, cur, goal)
    m["aperture"].update(
        regression=pred.tolist(),
        observed=None if local is None else local.tolist(),
        regression_weight=float(m["profile_fit"]["trust"] ** 2),
    )
    return m, a, f, l
