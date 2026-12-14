"""Fit smooth, image-conditioned support constraints to the entire animated head."""

import numpy as np
from scipy.spatial.distance import cdist

from .fiducials import anchors, screen_features
from .mesh_io import global_faces
from .transfer import margins, pool

HEIGHTS = np.linspace(-0.91, 0.91, 15)
ANGLES = np.linspace(0, np.pi, 9)
DIRECTIONS = np.column_stack([np.sin(ANGLES), -np.cos(ANGLES)])
CURVATURE = 5.5


def support(v, gradients=False):
    # Maximize a directional projection penalized by distance to each section.
    # The penalty keeps a sparsely sampled section from going empty.
    v = v.astype(np.float64)
    q = v.copy()
    q[:, 0] = abs(q[:, 0])
    score = (q[:, :2] @ DIRECTIONS.T)[:, None, :] - CURVATURE * (
        q[:, 2, None, None] - HEIGHTS[None, :, None]
    ) ** 2
    peak = score.max(0)
    if not gradients:
        return peak
    weight = np.exp((score - peak) * 115.0)
    weight /= weight.sum(0)
    center = weight.reshape(len(v), -1).T @ q
    normal = np.column_stack(
        [
            np.tile(DIRECTIONS, (len(HEIGHTS), 1)),
            2 * CURVATURE * (np.repeat(HEIGHTS, len(ANGLES)) - center[:, 2]),
        ]
    )
    return peak, center, normal


def depth_features(depth):
    depth = np.asarray(depth, dtype=np.float64)
    if depth.shape != (96, 96) or not np.isfinite(depth).all():
        raise ValueError("Invalid depth frame")
    lo, hi = np.percentile(depth, [4, 98])
    if hi - lo < 1.0e-6:
        raise ValueError("No depth contrast")
    a = ((depth - lo) / (hi - lo)).clip(-0.1, 1.1)
    y = a.reshape(12, 8, 12, 8).mean((1, 3))
    s = 0.5 * (y + y[:, ::-1])
    return np.r_[
        s[:, :6].ravel(),
        np.diff(s[:, :6], axis=0).ravel(),
        np.diff(s[:, :6], axis=1).ravel(),
    ]


def prediction(patch, info, model, depth=None):
    marks = np.asarray(info["screen_anchors_24"])
    aux = (screen_features(marks) - model["land_mean"]) / model["land_scale"]
    x = np.r_[pool(patch), aux.clip(-3, 3)]
    if "depth_mean" in model:
        if depth is None:
            raise ValueError("A matching relative depth frame is required")
        response = (depth_features(depth) - model["depth_mean"]) / model["depth_scale"]
        x = np.r_[x, response.clip(-3, 3)]
    return (x @ model["support_matrix"] + model["support_bias"]).reshape(
        len(HEIGHTS), len(ANGLES)
    )


def fuse(current, parts, patch, depth, model, info, goal):
    from scipy.ndimage import gaussian_filter1d

    from .evidence import measure, source_mix

    features = pool(patch)
    mix = source_mix(features, model["source_centers"], model["source_margin"].item())
    w = model["old_w"] + mix * (model["w"] - model["old_w"])
    marks, _, widths = measure(patch, w)
    eye = marks[:2].mean(0)
    mouth = marks[4]
    aux = (screen_features(marks) - model["land_mean"]) / model["land_scale"]
    # Extrapolation from very few characters is unreliable for unusual crops.
    # Give measurements in the actual image more weight in this regime.
    atypical = np.max(abs(aux[:5]))
    observed = np.clip((atypical - 1.5) / 1.5, 0.0, 1.0)
    points = anchors(current, parts)
    mouth_z = points[5, 2]
    eye_z = points[:2, 2].mean()
    top = 1.0
    bottom = 24.0
    rows = np.arange(24) + 0.5
    projected = np.interp(
        HEIGHTS, [-1.0, mouth_z, eye_z, 1.0], [bottom, mouth[1], eye[1], top]
    )
    widths = gaussian_filter1d(widths, 0.85)
    middle = (rows > eye[1] - 2) & (rows < mouth[1] + 1)
    if middle.sum() < 3 or widths[middle].mean() < 1:
        return goal
    size = np.quantile(widths[middle], 0.8) / 21.0
    mask_w = np.interp(projected, rows, widths) / 21.0
    # A drop in both coverage and relative depth below the mouth indicates
    # a narrow neck. Trust the image less where hair fills the upper frame.
    small = depth.reshape(24, 4, 24, 4).mean((1, 3))
    lo, hi = np.percentile(small, [4, 98])
    relative = ((small - lo) / (hi - lo)).clip(0, 1.15)
    center = np.interp(rows, [eye[1], mouth[1]], [eye[0], mouth[0]])
    central = np.exp(-0.5 * ((rows[None, :] - center[:, None]) / 1.05) ** 2)
    depth_line = (relative * central).sum(1) / central.sum(1)
    relief = np.interp(projected, rows, gaussian_filter1d(depth_line, 0.65))
    delta = (relief - np.quantile(depth_line[middle], 0.85)).clip(-0.55, 0.12)
    crown = np.clip((projected - 1.0) / 4.0, 0, 1)
    lower = np.clip((projected - mouth[1]) / 3.0, 0, 1)
    narrow = np.clip((0.72 - mask_w / size) * 2.0, 0, 1) * lower
    # Approximate the local cross-section from its measured lateral radius,
    # central relief and a depth prior. This provides support values only.
    fwd = size + 1.25 * delta
    aft = size - 0.25 * delta
    fwd *= 1.0 - 0.75 * narrow
    aft *= 1.0 - 0.57 * narrow
    width = mask_w
    y = (aft + fwd) / 2
    offset = (aft - fwd) / 2
    xdir, ydir = DIRECTIONS.T
    measured = (
        np.hypot(width[:, None] * xdir, y[:, None] * ydir) + offset[:, None] * ydir
    )
    weight = (0.1 + 0.77 * observed) * crown
    weight *= np.clip(1.0 - 0.1 * abs(eye[0] - 12.0), 0.5, 1.0)
    fused = goal + weight[:, None] * (measured - goal).clip(-0.5, 0.5)
    # Suppress false extensions of the jaw into a visible neck. Estimate
    # the transition from the depth gradient and mask taper independently.
    valid = (rows > mouth[1] + 0.5) & (rows < 23)
    if valid.any():
        depth_smoothed = gaussian_filter1d(depth_line, 0.6)
        slope = -np.gradient(depth_smoothed)
        low = np.where(valid)[0]
        peak = low[np.argmax(slope[valid])]
        waist = widths[low].min() / 21.0
        neck_score = np.clip((slope[peak] - 0.045) * 9, 0.0, 1.0) * np.clip(
            (0.8 - waist / size) * 2.0, 0.0, 1.0
        )
        if neck_score > 0:
            observed_chin = 1.0 - 2.0 * (rows[peak] - top) / max(
                bottom - top, rows[peak] + 5.0 - top
            )
            boundary = (
                np.clip((observed_chin - HEIGHTS + 0.05) / 0.23, 0.0, 1.0) * neck_score
            )
            neck = waist + 0.065 * ydir
            fused += boundary[:, None] * (neck - fused)
    # Attenuate a flared collar below a narrower waist in the second experiment.
    if "preserve_globes" in model and valid.any() and low.size >= 5:
        shoulder = max(0.0, widths[low[-2:]].mean() / 21.0 - waist)
        taper = np.clip(shoulder / 0.09, 0.0, 1.0) * np.clip(
            (-HEIGHTS - 0.59) / 0.28, 0.0, 1.0
        )
        fused -= taper[:, None] * np.maximum(fused - (waist + 0.065 * ydir), 0.0)
    return fused


def field(current, parts, goal, preserve=False):
    from scipy.linalg import solve

    n = parts[0][1]
    skin = current[:n]
    h, centers, normals = support(skin, True)
    # Paired constraints in canonical space. Opposite slope on the mirrored
    # side preserves asymmetric muscle motion without inducing a yaw bias.
    values = (goal - h).ravel().clip(-0.24, 0.24)
    length = np.linalg.norm(normals, axis=1).clip(1.0)
    values /= length
    normals /= length[:, None]
    mirror = [-1.0, 1.0, 1.0]
    loc = np.vstack([centers, centers * mirror])
    directions = np.vstack([normals, normals * mirror])
    rhs = np.tile(values, 2)
    # Protect the already fitted facial landmarks and neck endpoints.
    ap = anchors(current, parts)
    pins = np.vstack([ap, skin[skin[:, 2].argmin()], skin[skin[:, 2].argmax()]])
    if preserve:
        from .transfer import slots

        p = slots(current, parts)
        # Constrain the actual eye surface, not only its center.
        for name in ("Eye.L", "Eye.R"):
            eye = p[name]
            idx = np.unique(np.r_[eye.argmin(0), eye.argmax(0)])
            pins = np.vstack([pins, eye[idx]])
    loc = np.vstack([loc, np.repeat(pins, 3, axis=0)])
    directions = np.vstack([directions, np.tile(np.eye(3), (len(pins), 1))])
    rhs = np.r_[rhs, np.zeros(len(pins) * 3)]
    radius = 0.32
    K = np.exp(-0.5 * cdist(loc, loc, "sqeuclidean") / radius**2)
    A = K * (directions @ directions.T)
    damping = np.full(len(loc), 0.48)
    damping[-3 * len(pins) :] = 0.065
    A.flat[:: len(loc) + 1] += damping
    dual = solve(A, rhs, assume_a="pos")
    coeff = directions * dual[:, None]
    return loc, coeff, radius


def apply(states, parts, faces, reference, patch, model, alpha, info, depth=None):
    if alpha == 0.0:
        return states, {"support_rate": 0.0}
    goal = prediction(patch, info, model, depth)
    if depth is not None and "depth_mean" in model:
        goal = fuse(states[0], parts, patch, depth, model, info, goal)
    if not np.isfinite(goal).all():
        raise ValueError("Invalid support target")
    loc, coeff, radius = field(states[0], parts, goal, "preserve_globes" in model)
    # Evaluate identical displacement for coincident points on different
    # objects and in different poses. Use small chunks to bound peak memory.
    xyz = states.reshape(-1, 3)
    delta = np.empty_like(xyz)
    for i in range(0, len(xyz), 4096):
        kernel = cdist(xyz[i : i + 4096], loc, "sqeuclidean")
        kernel *= -0.5 / radius**2
        np.exp(kernel, out=kernel)
        delta[i : i + 4096] = kernel @ coeff
    delta = delta.reshape(states.shape)
    ids = global_faces(parts, faces)
    n = parts[0][1]

    def objective(x):
        return float(np.abs(support(x[0, :n]) - goal).mean())

    start = objective(states)
    for eta in (1.0, 0.8, 0.6, 0.4, 0.2, 0.1):
        amount = eta * alpha
        out = states + amount * delta
        out -= (out[0].min(0) + out[0].max(0)) * 0.5
        out /= np.abs(out).max()
        dot = margins(out, ids, reference)
        if not np.isfinite(dot).all() or dot.min() <= 0.02:
            continue
        loss = objective(out)
        if loss <= start:
            return out, {
                "support_rate": amount,
                "support_fit_before": start,
                "support_fit_after": loss,
                "min_normal_dot": float(dot.min()),
            }
    raise ValueError("No support improvement within pose limits")
