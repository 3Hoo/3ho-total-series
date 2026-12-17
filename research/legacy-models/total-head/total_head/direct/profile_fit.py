"""Learned section constraints and a smooth correction of the registered facial rig."""

import numpy as np

from .transfer import BASE, pool, slots

OUT = BASE / "profile_fit"
LEVELS = np.linspace(0.04, 1.30, 33)


def crossings(x, faces, z):
    tri = faces[:, :3]
    if faces.shape[1] == 4:
        tri = np.vstack([tri, faces[faces[:, 3] >= 0][:, [0, 2, 3]]])
    edges = np.stack([tri.ravel(), np.roll(tri, -1, axis=1).ravel()], axis=1)
    # Each face boundary contributes once, even across UV splits.
    edges = np.unique(np.sort(edges, axis=1), axis=0)
    a, b = edges.T
    for h in z:
        ok = (x[a, 2] <= h) != (x[b, 2] <= h)
        i, j = a[ok], b[ok]
        t = (h - x[i, 2]) / (x[j, 2] - x[i, 2])
        p = x[i] + t[:, None] * (x[j] - x[i])
        idx = np.flatnonzero(p[:, 1] <= 0)
        if not len(idx):
            raise ValueError("Missing face section")
        ids = idx[[p[idx, 0].argmin(), p[idx, 0].argmax()]]
        yield i[ids], j[ids], t[ids], p[ids, 0]


def measure(x, faces, eye, cut, shoulders=False):
    x = x.astype(float)
    span = np.max(
        abs(x[(x[:, 1] > 0.06) & ((x[:, 2] > -0.05) if shoulders else True), 0])
    )
    bottom = x[x[:, 1] < cut, 2].min()
    h = eye - bottom
    if not 0.23 < span < 1.5 or not 0.25 < h < 1.9:
        raise ValueError("Invalid face scale")
    widths = [
        (v[1] - v[0]) / (2 * span) for *_, v in crossings(x, faces, bottom + h * LEVELS)
    ]
    return np.r_[widths, h / span]


def predict(patch, net):
    if not np.array_equal(net["levels"], LEVELS):
        raise ValueError("Wrong section samples")
    y = (pool(patch) @ net["matrix"] + net["bias"]).clip(net["low"], net["high"])
    if y.shape != (len(LEVELS) + 1,) or not np.isfinite(y).all():
        raise ValueError("Invalid section prediction")
    return y


def field(x, half, chin, height):
    from scipy.interpolate import BSpline

    from .contour import smooth

    u, y, z = x.T
    r = ((z - chin) / height).clip(0, 1.85)
    # Smooth lateral displacement, limited around the ear, throat and lips.
    a = abs(u) / half
    jaw = smooth((0.245 - r) / 0.17) * smooth((-y - 0.035) / 0.19)
    outer = smooth((a - 0.315) / 0.24)
    mask = outer + jaw * (1 - outer) * smooth(a / 0.23)
    socket = smooth((r - 0.48) / 0.32) * smooth((-0.16 - y) / 0.22)
    weight = (
        np.sign(u)
        * mask
        * smooth((0.20 - y) / 0.27)
        * smooth((1.8 - r) / 0.50)
        * (1.0 - socket)
    )
    knots = np.r_[[0.0] * 3, np.linspace(0, 1.86, 15), [1.86] * 3]
    return weight[:, None] * BSpline.design_matrix(r, knots, 3).toarray()


def solve(v, f, eye, goal, relax):
    skin = v[:2358]
    half = np.max(abs(skin[skin[:, 1] > 0.06, 0]))
    chin = skin[skin[:, 1] < -0.2, 2].min()
    height = eye - chin
    basis = field(v, half, chin, height)
    filtered = relax(basis[:2358])
    residual = filtered - basis[:2358]
    basis[:2358] = filtered
    m = basis.shape[1]
    D = np.diff(np.eye(m), n=2, axis=0)
    rid = 0.045 * np.eye(m) + 0.58 * D.T @ D
    beta = np.zeros(m)
    moved = skin.copy()
    for _ in range(3):
        jac = []
        values = []
        for i, j, t, p in crossings(moved, f[:2392], chin + height * LEVELS):
            g = basis[i] + t[:, None] * (basis[j] - basis[i])
            jac.append(0.5 * (g[1] - g[0]))
            values.append(0.5 * (p[1] - p[0]) / half)
        A = np.stack(jac)
        b = goal[:-1] - values + A @ beta
        beta = np.linalg.solve(A.T @ A + rid, A.T @ b).clip(-0.125, 0.125)
        moved[:, 0] = skin[:, 0] + half * (basis[:2358] @ beta)
    return half, chin, height, beta, residual @ beta


def project(m, b, f, goal, ref, strength=1.0):
    from .fair import relaxation

    c = m["cranial"]
    v = b.astype(float) * c["divisor"] + np.array(c["origin"])
    ob = slots(v[0], m["parts"])
    eye = np.mean([ob[k][:, 2].mean() for k in ("Iris.L", "Iris.R")])
    relax = relaxation(f, m, ref)
    skin = v[0, : len(ref)]
    base = ref * (np.ptp(skin, axis=0) / np.ptp(ref, axis=0))
    delta = relax(skin - base) - (skin - base)
    adjusted = v[0].copy()
    adjusted[: len(ref)] += delta
    half, chin, h, beta, residual = solve(adjusted, f, eye, goal, relax)
    out = v.copy()
    out[:, : len(ref)] += delta
    out[:, : len(ref), 0] += strength * half * residual
    for k in range(len(b)):
        out[k, :, 0] += (
            strength * half * (field(adjusted + (v[k] - v[0]), half, chin, h) @ beta)
        )
    aspect = 1.0 + strength * np.clip(goal[-1] * half / h - 1.0, -0.075, 0.20)
    out[:, :, 2] = eye + (out[:, :, 2] - eye) * aspect
    origin = 0.5 * (out[0].min(0) + out[0].max(0))
    divisor = float(abs(out - origin).max())
    coords = ((out - origin) / divisor).astype(np.float32)
    info = {
        "strength": strength,
        "aspect": float(aspect),
        "coefficients": beta.tolist(),
        "profile": goal.tolist(),
    }
    return {
        **m,
        "cranial": {**c, "origin": origin.tolist(), "divisor": divisor},
        "profile_fit": info,
    }, coords


def confidence(patch, net):
    from .contour import smooth

    x = pool(patch)
    score = (net["centers"] @ x).max() / np.linalg.norm(x).clip(1.0e-9)
    low, high = net["limits"]
    if not np.isfinite(score) or high <= low:
        raise ValueError("Invalid calibration")
    return float(score), float(smooth((score - low) / (high - low)))


def correct(m, b, f, l, goal, score, trust, ref):
    from .oral import check
    from .rig_bound import minimum
    from .sheet import directions, triangles

    tri = triangles(m["parts"], f)
    prior = directions(b, tri)
    for mult in (1.0, 0.78, 0.55, 0.32):
        new, a = project(m, b, f, goal, ref, trust * mult)
        low = minimum(a, tri)
        if low <= 0.001 or (directions(a, tri) * prior).sum(-1).min() < 0.2:
            continue
        try:
            contact = check(a, f, new)
        except ValueError:
            continue
        new["profile_fit"].update(minimum_area_ratio=low, similarity=score, trust=trust)
        new["oral"] = {**m["oral"], "contact": contact, "minimum_area_ratio": low}
        new["changes"] = (
            m.get("changes", "")
            + " Fitted the predicted horizontal cross-sections and vertical aspect with a shared smooth field."
        )
        return new, a, f, l
    raise ValueError("Unstable facial sections")


def build(patch, model, data, net, profile):
    from .contour import build as assemble

    if net["credits"].item() != profile["credits"].item():
        raise ValueError("Mismatched section fold")
    m, b, f, l = assemble(patch, model, data, net)
    return correct(
        m,
        b,
        f,
        l,
        predict(patch, profile),
        *confidence(patch, profile),
        model["controls"][0, :2358],
    )
