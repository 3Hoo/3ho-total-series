"""Estimate metric eye spacing and eye-to-mouth distance from projected observations."""

import numpy as np

from .fiducials import anchors, screen_features
from .mesh_io import global_faces
from .transfer import margins


def features(screen):
    # Magnitude of the projected horizontal camera offset, invariant under reflection.
    a = np.asarray(screen, dtype=np.float64)
    if a.shape[-1] != 10 or not np.isfinite(a).all():
        raise ValueError("Expected ten finite screen statistics")
    yaw = np.minimum(a[..., 5], 3.5) / 3
    return np.stack([np.ones_like(yaw), yaw**2, np.minimum(a[..., 6], 1.5)], axis=-1)


def scales(screen, model):
    coeff = model["framing_matrix"]
    if coeff.shape != (3, 2) or not np.isfinite(coeff).all():
        raise ValueError("Broken framing head")
    return np.exp(features(screen) @ coeff).clip(0.065, 0.15)


def field(states, parts, goal):
    from scipy.interpolate import CubicHermiteSpline

    a = anchors(states[0], parts)
    half = (a[0, 0] - a[1, 0]) * 0.5
    eye = a[:2].mean(0)
    mouth = a[5]
    height = eye[2] - mouth[2]
    if height <= 0.05 or half <= 0.015:
        raise ValueError("Degenerate facial landmarks")
    ratio = np.clip(goal[0] / (2 * half), 0.54, 1.18)
    shift = np.clip(goal[1] - height, -0.10, 0.16)
    # Taper the vertical displacement to zero at the mouth and the crown.
    delta = np.zeros_like(states)
    x, y, z = states.transpose(2, 0, 1)
    # Protect the upper roots and their lining even when the teeth are
    # positioned well above the lip seam. Use one plane over every control.
    top = 0
    for name, count, _ in parts:
        if name == "Teeth.Upper":
            break
        top += count
    else:
        raise ValueError("Missing upper arch")
    roof = max(mouth[2], z[:, top : top + count].max() + 0.018)
    interval = max(eye[2] - roof, 0.35 * height)
    w = (z - roof) / interval
    rise = np.clip(w, 0, 1)
    fade = np.clip((1 - z) / (1 - eye[2]), 0, 1)
    yz = rise**2 * (3 - 2 * rise) * fade**2 * (3 - 2 * fade)
    # Smooth lateral map with a constant scale on the inner eye and a
    # strictly increasing transition to the temples. Preserve cheek width.
    width = max(abs(states[0, : parts[0][1], 0]).max(), half * 1.85)
    border = min(1.54 * half, 0.75 * width)
    # Match the derivative on the medial segment to the requested scale.
    lateral = CubicHermiteSpline(
        [0, border, width], [0, ratio * border, width], [ratio, ratio, 1.0]
    )
    dx = np.sign(x) * (lateral(abs(x).clip(0, width)) - abs(x).clip(0, width))
    front = np.clip((eye[1] + 0.52 - y) / 0.40, 0, 1)
    lower = np.clip((w - 0.10) / 0.58, 0, 1)
    upper = np.clip((1 - z) / (1 - eye[2]) / 0.62, 0, 1)
    taper = (
        front**2
        * (3 - 2 * front)
        * lower**2
        * (3 - 2 * lower)
        * upper**2
        * (3 - 2 * upper)
    )
    delta[:, :, 0] = dx * taper
    delta[:, :, 2] = yz * shift
    # Transport the orbital rim, lids and cornea in the same field.
    # Compress all axes near the eyes instead of flattening the iris laterally.
    dy = y - eye[1]
    dz = z - eye[2]
    dist = (
        ((abs(x) - half) / (1.28 * half)) ** 2
        + (dy / 0.33) ** 2
        + (dz / (0.51 * height)) ** 2
    )
    influence = np.exp(-0.53 * dist) * taper
    delta[:, :, 1] = (ratio - 1) * dy * influence
    delta[:, :, 2] += (ratio - 1) * dz * influence
    return delta


def adjust(states, parts, faces, reference, model, alpha, info):
    if alpha <= 0:
        return states, {"framing_rate": 0.0}
    obs = screen_features(np.asarray(info["screen_anchors_24"]))
    if obs[0] < 0.55 or obs[1] < 1.5 or min(np.asarray(info["peak"])[[0, 1, 4]]) < 0.10:
        return states, {"framing_rate": 0.0}
    goal = scales(obs, model) * obs[:2]
    delta = field(states, parts, goal)
    idx = global_faces(parts, faces)
    ref = reference
    for fraction in (0.85, 0.65, 0.45, 0.25, 0.12, 0.03, 0.01):
        rate = float(alpha * fraction)
        out = states + delta * rate
        dot = margins(out, idx, ref)
        if dot.min() > 0.02 and np.abs(out).max() <= 1.005:
            return out, {
                "framing_rate": rate,
                "framing_goal": goal.tolist(),
                "min_normal_dot": float(dot.min()),
            }
    raise ValueError("No orientation-safe framing adjustment")
