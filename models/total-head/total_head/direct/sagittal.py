"""Face-depth profiles in an eye-to-chin coordinate system."""

import numpy as np

from .transfer import BASE

OUT = BASE / "sagittal"
LEVELS = np.linspace(0.04, 1.22, 49)
ANGLES = np.array([0.0, 22.5, 45.0])


def sections(v, t, chin, eye, levels=LEVELS, angles=ANGLES, basis=None):
    """Intersect the actual triangles at fixed heights, then project the visible envelope."""
    h = eye - chin
    if not 0.25 < h < 1.95:
        raise ValueError("Invalid eye-to-chin span")
    faces = np.vstack([q for name, q in t.items() if name in ("Skin", "Mouth", "Nose")])
    i, j = faces.ravel(), np.roll(faces, -1, axis=1).ravel()
    p = v.astype(float)
    valid = (np.minimum(p[i, 2], p[j, 2]) <= chin + h * levels[-1]) & (
        np.maximum(p[i, 2], p[j, 2]) >= chin + h * levels[0]
    )
    i, j = i[valid], j[valid]
    slopes = np.tan(np.deg2rad(angles))
    rows = []
    derivatives = []
    for z in chin + h * levels:
        ok = (p[i, 2] < z) != (p[j, 2] < z)
        a, b = i[ok], j[ok]
        if not len(a):
            raise ValueError("Missing face section")
        d = p[b] - p[a]
        ratio = (z - p[a, 2]) / d[:, 2]
        x, y = (p[a, :2] + d[:, :2] * ratio[:, None]).T
        # Average both sides after reflecting one to the other.
        values = []
        jac = []
        for sign in (-1, 1):
            projected = sign * x[:, None] * slopes - y[:, None]
            values.append(projected.max(0))
            if basis is not None:
                idx = projected.argmax(0)
                jac.append(
                    (1.0 - ratio[idx, None]) * basis[a[idx]]
                    + ratio[idx, None] * basis[b[idx]]
                )
        rows.append(0.5 * (values[0] + values[1]))
        if jac:
            derivatives.append(0.5 * (jac[0] + jac[1]))
    if basis is not None:
        return np.stack(rows) / h, np.stack(derivatives)
    return np.stack(rows) / h


def centered(q):
    return q - q[:, 0].mean()


def field(v, m, f, l, chin, eye):
    from .contour import smooth

    h = eye - chin
    x, y, z = v.astype(float).T
    r = (z - chin) / h
    broad = smooth((0.16 - y) / 0.39) * smooth((2.08 - r) / 0.4)
    nose = r[1140]
    mouth = r[1177]
    rim = v[: len(l)][l[:, :4].max(1) > 0.5]
    inner = abs(rim[:, 0]).min()
    high = min(0.735, (rim[:, 2].min() - chin) / h - 0.07)
    # Roll off the shear below the labiomental fold.
    if high <= mouth + 0.095 or inner <= 0.005:
        raise ValueError("Invalid perioral span")
    upper = ((r - mouth) / (high - mouth)).clip(max=1.0)
    upper = np.where(upper < 0, np.tanh(upper * 1.36) / 1.36, upper)
    tip = smooth((0.238 - r) / 0.26)
    central = np.exp(-0.5 * (x / (0.10 * h)) ** 2)
    central *= 1.0 - smooth((r - high + 0.095) / 0.10) * smooth(
        (abs(x) / inner - 0.30) / 0.6
    )
    centers = np.array([nose - 0.115, nose - 0.035, nose + 0.045, nose + 0.125])
    trust = m["aperture"]["regression_weight"]
    bump = (
        np.exp(-0.5 * ((r[:, None] - centers) / 0.078) ** 2)
        * central[:, None]
        * smooth((r - mouth - 0.12) / 0.15)[:, None]
    )
    # Preserve a single nasal contour when depth is ambiguous.
    bump *= smooth((nose + 0.167 - r) / 0.106)[:, None] * trust
    basis = broad[:, None] * np.column_stack([1.0 - upper, upper, tip, bump])
    labels = np.asarray(m["skin_region"])
    verts = f[: len(labels)]
    ix = verts[(labels > 0) & (labels < 5)]
    ids = np.unique(ix[ix >= 0])
    basis[ids] = 0.0
    basis[ids, 1] = 1.0
    i = 0
    for name, n, _ in m["parts"]:
        if name.startswith(("Eye.", "Iris.", "Highlight.", "Lash.", "Brow.")):
            basis[i : i + n] = 0.0
            basis[i : i + n, 1] = 1.0
        i += n
    return basis


def solve(v, m, f, l, chin, eye, goal):
    from .eye_targets import parts

    h = eye - chin
    _, groups = parts(v, f, m["parts"])
    b = field(v, m, f, l, chin, eye)
    upper = np.array([0.05, 0.05, 0.101, 0.025, 0.028, 0.054, 0.039])
    beta = np.zeros(b.shape[1])
    ridge = np.diag([1.1, 1.1, 0.51, 0.42, 0.42, 0.42, 0.42])
    diff = np.diff(np.eye(4), axis=0)
    ridge[3:, 3:] += 0.45 * diff.T @ diff
    weight = np.array([1.0, 0.72, 0.52])
    x = v.astype(float).copy()
    for _ in range(3):
        q, J = sections(x, groups, chin, eye, basis=b)
        rows = (J - J[:, 0].mean(0)) * weight[None, :, None]
        A = rows.reshape(-1, len(beta))
        target = ((goal - centered(q)) * weight).ravel() + A @ beta
        beta = np.linalg.solve(A.T @ A + ridge, A.T @ target).clip(-upper, upper)
        beta[3:] = np.maximum(beta[3:], [-0.006, -0.009, -0.018, -0.029])
        x[:, 1] = v[:, 1] - h * (b @ beta)
    beta[:2] -= beta[1]
    beta[0] = np.clip(beta[0], -0.035, 0.081)
    return h * (b @ beta), beta


def displace(a, m, f, l, chin, eye, delta, beta):
    # The entire mouth, including upper lining, tongue, teeth and all
    # their keys, must follow the same affine depth shear.
    h = eye - chin
    z = a[:, :, 2].astype(float)
    r = (z - chin) / h
    mouth = r[0, 1177]
    rim = a[0, : len(l)][l[:, :4].max(1) > 0.5]
    high = min(0.735, (rim[:, 2].min() - chin) / h - 0.07)
    labels = np.asarray(m["skin_region"])
    q = f[: len(labels)][labels >= 5]
    ids = np.r_[
        np.unique(q[q >= 0]), np.arange(len(l), sum(item[1] for item in m["parts"][:4]))
    ]
    t = (r[:, ids] - mouth) / (high - mouth)
    move = np.broadcast_to(delta, z.shape).copy()
    from .contour import smooth

    proximity = (
        smooth((r[0, : len(l)] - 0.185) / 0.132)
        * smooth((high - r[0, : len(l)]) / 0.095)
        * smooth((-a[0, : len(l), 1] - 0.06) / 0.24)
    )
    stretch = (r[:, : len(l)] - mouth) / (high - mouth)
    common = h * (beta[0] + stretch * (beta[1] - beta[0]))
    move[:, : len(l)] += proximity * (common - move[:, : len(l)])
    move[:, ids] = h * (beta[0] + t * (beta[1] - beta[0]))
    return move * (0.55 + 0.45 * m["aperture"]["regression_weight"])


def predict(patch, net):
    from .transfer import pool

    y = (pool(patch) @ net["matrix"] + net["bias"]).clip(net["low"], net["high"])
    if y.shape != (len(LEVELS) * len(ANGLES),) or not np.isfinite(y).all():
        raise ValueError("Invalid sagittal targets")
    return centered(y.reshape(len(LEVELS), len(ANGLES)))


def refine(m, a, f, l, target):
    from .aperture import moments
    from .canthus import confirm
    from .eye_targets import mask, parts
    from .mesh_io import validate_prediction
    from .oral import check
    from .orbital import clearance
    from .sheet import directions, triangles

    if "orbital" not in m or "sagittal" in m:
        raise ValueError("Expected the orbital rig")
    chin = float(a[0, :2358, 2].min())
    eye = float(moments(mask(*parts(a[0], f, m["parts"]), res=960, portable=True))[1])
    delta, beta = solve(a[0], m, f, l, chin, eye, target)
    move = displace(a, m, f, l, chin, eye, delta, beta)
    t = triangles(m["parts"], f)
    normals = directions(a, t)
    last = None
    for gain in (1.0, 0.85, 0.7, 0.55, 0.4, 0.25, 0.1, 0.0):
        v = a.copy()
        v[:, :, 1] -= gain * move
        if np.abs(v).max() > 1.005 or (directions(v, t) * normals).sum(-1).min() < 0.2:
            last = "Extent or orientation"
            continue
        try:
            low, contacts = confirm(m, v, f, m["_uv"])
            wall = clearance(v, f, m)
            if wall["unresolved"]:
                raise ValueError("Lining and skin contact")
            report = check(v, f, m)
        except ValueError as exc:
            last = str(exc)
            continue
        meta = {
            **m,
            "oral": {**m["oral"], "minimum_area_ratio": low, "contact": report},
            "canthus": {**m["canthus"], "contact": contacts, "minimum_area_ratio": low},
            "orbital": {**m["orbital"], "lining_skin": wall},
        }
        meta["sagittal"] = {
            "eye": eye,
            "chin": chin,
            "gain": gain,
            "effective_gain": gain * (0.55 + 0.45 * m["aperture"]["regression_weight"]),
            "coefficients": beta.tolist(),
            "max_depth_change": float(np.abs(v - a).max()),
            "previous_rejection": last,
            "target": target.tolist(),
        }
        meta["changes"] = (
            m.get("changes", "")
            + " Fitted three facial depth profiles and applied a common shear to the mouth and dental layers."
        )
        if not validate_prediction(meta, v[0], f, l, 0, v)[3]:
            raise ValueError("Mesh budget")
        return meta, v, f, l
    raise ValueError("No validated profile fit")


def build(patch, model, data, net, profile, eye, orbit, depth):
    from .orbital import build as assemble

    if depth["credits"].item() != orbit["credits"].item():
        raise ValueError("Mismatched sagittal fold")
    return refine(
        *assemble(patch, model, data, net, profile, eye, orbit), predict(patch, depth)
    )
