"""Calibrate metric facial landmarks from image heat maps and patch descriptors."""

import numpy as np

from .mesh_io import global_faces
from .transfer import margins, pool, slots


def anchors(v, parts):
    """Neutral eyes, brows, nose tip, lip seam, commissures in Vincent order."""
    p = slots(v, parts)
    if len(p["Skin"]) != 2924:
        raise ValueError("Expected unrefined Vincent indices")
    skin = p["Skin"]
    return np.stack(
        [
            *(p[k].mean(0) for k in ("Eye.L", "Eye.R", "Brow.L", "Brow.R")),
            skin[2565],
            skin[[2273, 2281]].mean(0),
            skin[1460],
            skin[2252],
        ]
    )


def screen_features(points):
    eye = points[:2].mean(0)
    mouth = points[4]
    brow = points[2:4].mean(0)
    gap = points[0, 0] - points[1, 0]
    sep = mouth[1] - eye[1]
    return np.array(
        [
            gap,
            sep,
            eye[1] - 12.0,
            mouth[1] - 12.0,
            eye[1] - brow[1],
            abs(eye[0] - 12.0),
            abs(mouth[0] - eye[0]),
            (points[2, 0] - points[3, 0]),
            gap / max(1.5, sep),
            abs(points[0, 1] - points[1, 1]),
        ],
        np.float64,
    )


def predict(patch, marks, model):
    raw = screen_features(marks)
    features = ((raw - model["land_mean"]) / model["land_scale"]).clip(-3.0, 3.0)
    x = np.r_[pool(patch), features]
    return (x @ model["land_matrix"] + model["land_bias"]).reshape(8, 3)


def kernel(x, nodes, widths):
    # Evaluate without allocating a [poses, vertices, centers, coordinates] array.
    from scipy.spatial.distance import cdist

    return np.exp(-0.5 * cdist(x.reshape(-1, 3), nodes, "sqeuclidean") / widths**2)


def deform(states, parts, faces, ref, patch, model, alpha, info):
    observed = np.asarray(info["screen_anchors_24"])
    confidence = np.asarray(info["peak"])
    if (
        alpha <= 0
        or confidence[[0, 1, 4]].min() < 0.1
        or observed[4, 1] - observed[:2, 1].mean() < 1.5
    ):
        return states, {"landmark_update": 0.0}
    # Beyond three standard deviations, clipping makes the regressor unable
    # to distinguish highly elongated faces. Decay the residual at that limit.
    z = (screen_features(observed) - model["land_mean"]) / model["land_scale"]
    extreme = max(0.0, abs(z[:5]).max() - 3.0)
    reliability = np.exp(-1.5 * extreme**2)
    alpha *= reliability
    src = anchors(states[0], parts)
    predicted = predict(patch, observed, model)
    if not np.isfinite(predicted).all():
        raise ValueError("Invalid landmark prediction")
    # Fit a symmetric rest field while preserving asymmetric facial controls.
    movement = (predicted - src).astype(np.float64)
    for i in (0, 2, 6):
        a, b = movement[i : i + 2]
        movement[i : i + 2, 0] = [0.5 * (a[0] - b[0]), 0.5 * (b[0] - a[0])]
        movement[i : i + 2, 1:] = (a[1:] + b[1:]) * 0.5
    movement[4:6, 0] = 0.0
    movement *= np.array(
        [[0.85, 0.84, 0.82]] * 2
        + [[0.7, 0.65, 0.65]] * 2
        + [[0.0, 0.9, 0.78], [0.0, 0.8, 0.86]]
        + [[0.85, 0.68, 0.8]] * 2
    )
    movement *= np.minimum(
        1.0, 0.245 / np.linalg.norm(movement, axis=1, keepdims=True).clip(0.001)
    )
    # Fixed points of the input control cage keep the neck, skull and ears stable.
    skin = states[0, : parts[0][1]]
    keep = np.unique(
        np.r_[skin.argmin(0)[[0, 2]], skin.argmax(0), skin[:, 2].argsort()[:1]]
    )
    nodes = np.concatenate([src, skin[keep]]).astype(np.float64)
    widths = np.r_[
        [0.29, 0.29, 0.25, 0.25, 0.19, 0.22, 0.21, 0.21], np.full(len(keep), 0.31)
    ]
    K = kernel(nodes, nodes, widths)
    scale = np.r_[[1.0, 1.0, 0.6, 0.6, 1.0, 1.0, 0.75, 0.75], np.full(len(keep), 2.0)]
    A = K * scale[:, None]
    targets = np.zeros_like(nodes)
    targets[:8] = movement
    # Tikhonov damping keeps nearby landmarks from fighting through the eyelids.
    coef = np.linalg.solve(
        A.T @ A + 0.027 * np.eye(len(nodes)), A.T @ (targets * scale[:, None])
    )
    delta = (kernel(states, nodes, widths) @ coef).reshape(states.shape)
    # Both dental arches follow the lip region rigidly. A spatially varying
    # displacement across a row could introduce artificial bite curvature.
    offset = 0
    arches = []
    for name, n, _ in parts:
        if name.startswith("Teeth."):
            arches.extend(range(offset, offset + n))
        offset += n
    if not model.get("arch_transport",False):
        delta[:, arches] = np.mean(delta[0, arches], axis=0)
    ids = global_faces(parts, faces)
    for fraction in (1.0, 0.8, 0.6, 0.4, 0.2, 0.1):
        rate = fraction * alpha
        out = states + rate * delta
        out -= (out[0].max(0) + out[0].min(0)) * 0.5
        out = (out / np.abs(out).max()).astype(np.float32)
        dot = margins(out, ids, ref)
        if np.isfinite(dot).all() and dot.min() > 0.02:
            return out, {
                "landmark_update": float(rate),
                "landmark_reliability": float(reliability),
                "landmark_target": predicted.tolist(),
                "landmark_start": src.tolist(),
                "min_normal_dot": float(dot.min()),
            }
    raise ValueError("No valid landmark step")
