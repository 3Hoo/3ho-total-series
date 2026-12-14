"""Image-conditioned jaw, cheek and ear proportions in a common eye-to-chin frame."""

import numpy as np

from .transfer import BASE, pool

OUT = BASE / "contour"
LEVELS = np.array([0.06, 0.12, 0.2, 0.3, 0.42, 0.55, 0.7, 0.85, 1.0, 1.16, 1.32])
CUT = {
    "komachi": -0.20,
    "vincent": -0.17,
    "gabby_mid": 0.0,
    "einar_groom": -0.42,
    "sam": -0.42,
    "inspector": -0.32,
    "amarillo": -0.32,
}


def proportions(skin, eye, name):
    x, y, z = skin.astype(float).T
    x = abs(x)
    ear = y > 0.06
    # Einar includes the shoulders. Exclude them from the head span.
    if name == "einar_groom":
        ear &= z > -0.05
    span = x[ear].max()
    tip = ear & (x >= span * 0.95)
    floor = z[y < CUT[name]].min()
    height = eye - floor
    if not 0.25 < height < 1.9 or not 0.23 < span < 1.5 or tip.sum() < 2:
        raise ValueError("Unexpected portrait scale")
    relative = (z - floor) / height
    good = (y < 0) & (relative > -0.06)
    widths = (x[good, None] / span - 16 * (relative[good, None] - LEVELS) ** 2).max(0)
    return np.r_[
        widths, height / span, (z[tip].mean() - eye) / span, np.ptp(z[tip]) / span
    ]


def predict(patch, model):
    return (pool(patch) @ model["matrix"] + model["bias"]).clip(
        model["low"], model["high"]
    )


def smooth(x):
    x = x.clip(0, 1)
    return x * x * (3 - 2 * x)


def reshape(a, base, parts, eye, width, shape):
    from scipy.interpolate import PchipInterpolator
    from scipy.ndimage import gaussian_filter1d

    from .sheet import points

    ref = points(a[0], parts)[0, 2]
    reference = proportions(a[0, :2358], ref, "komachi")
    factors = shape[:11] / reference[:11]
    # The narrowest section gets a softer limit on stretch near the tip.
    limit = np.array([1.7, 1.52, 1.34, 1.22, 1.18, 1.15, 1.12, 1.08, 1.06, 1.05, 1.05])
    factors = gaussian_filter1d(np.clip(factors, 0.8, limit), 0.97)
    x, y, z = a.transpose(2, 0, 1)
    r = (z + 1) / (1 + ref)
    w = width / 0.932
    effect = PchipInterpolator(LEVELS, factors)(r.clip(LEVELS[0], LEVELS[-1]))
    # Blend more gradually across the lateral cheek than at the lips.
    transition = 0.29 + 0.16 * smooth((abs(x) - 0.31) / 0.24)
    mask = smooth((-0.315 - z) / transition)
    effect = effect + (factors[3] - effect) * smooth((0.38 - abs(x)) / 0.13) * smooth(
        (z + 0.96) / 0.11
    )
    q = base.copy()
    # The articulated mouth and all its layers use the same lateral map.
    q[:, :, 0] += mask * (x * w * effect - base[:, :, 0])
    # Interpolate at the back of the cheek and at the ear attachment.
    side = smooth((y + 0.12) / 0.39) * smooth((abs(x) - 0.39) / 0.32)
    ear = smooth((y + 0.21) / 0.50) * smooth((abs(x) - 0.25) / 0.45)
    q[:, :, 0] += side * (x * w - q[:, :, 0]) * 0.76
    center = eye + np.clip(shape[-2], -0.18, 0.14) * width
    scale = w * np.clip(shape[-1] / reference[-1], 0.86, 1.54)
    bottom = np.maximum(center - 0.17 * scale, -0.56)
    upper = np.minimum(center + 0.17 * scale, 0.78)
    ez = PchipInterpolator(
        [-1.0, -0.318, -0.148, 0.022, 1.0],
        [min(-0.69, float(base[0, 1195, 2])), bottom, center, upper, 1.0],
    )(z.clip(-1.0, 1.0))
    q[:, :, 2] += ear * (ez - base[:, :, 2]) * 0.88
    curve = np.clip((shape[0] - reference[0]) / 0.14, 0, 1)
    tip = z + 1.0
    q[:, :, 2] -= (
        curve
        * np.minimum(0.80, 0.50 * (base[0, 1177, 2] - base[0, 1195, 2]) / 0.288)
        * tip
        * np.exp(-np.square(tip / 0.15))
    )
    # Fit the width of the temple above the eye line while preserving the orbital opening.
    temple = (
        smooth((z + 0.37) / 0.38)
        * smooth((1.0 - z) / 0.40)
        * smooth((y + 0.31) / 0.33)
        * smooth((abs(x) - 0.46) / 0.35)
        * smooth((0.35 - y) / 0.26)
    )
    q[:, :, 0] *= 1.0 + temple * (effect - 1.0) * 0.68
    # The lower end of the jaw curve must not expand the neck socket.
    neck = (
        smooth((y + 0.09) / 0.21)
        * smooth((-0.47 - z) / 0.21)
        * smooth((0.59 - abs(x)) / 0.24)
    )
    q[:, :, 0] += neck * (x * w - q[:, :, 0])
    q[:, :, 2] += neck * (base[:, :, 2] - q[:, :, 2])
    return q


def build(patch, model, data, net):
    from .cranial import complete
    from .ocular import seat
    from .oral import fit

    if model["credits"].item() != net["credits"].item():
        raise ValueError("Mismatched contour training fold")
    shape = predict(patch, net)
    if shape.shape != (14,) or not np.isfinite(shape).all():
        raise ValueError("Invalid proportions")
    m, a, f, l = complete(patch, model, data, shape)
    m, a, f, l = seat(m, a, f, l)
    m, a, f, l = fit(m, a, f, l)
    m["contour"] = {"proportions": shape.tolist(), "levels": LEVELS.tolist()}
    m["changes"] += (
        " Learned image-conditioned facial widths, chin curvature and ear proportions."
    )
    return m, a, f, l
