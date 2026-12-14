"""Resolve contralateral eye and antagonistic tooth-row contacts across all authored keys."""

import numpy as np

from .mesh_io import global_faces
from .transfer import margins


def tooth_axis(upper, lower):
    # Choose one normal for all keys. Each key can have its own separating
    # plane offset. Separation is then preserved under convex interpolation.
    slopes = np.linspace(-0.55, 0.55, 111, dtype=np.float32)

    def projections(a):
        return a[:, :, 2, None] + slopes * a[:, :, 1, None]

    penetration = projections(lower).max(1) - projections(upper).min(1)
    i = int(np.argmin(penetration.max(0)))
    return float(slopes[i]), penetration[:, i]


def separate(controls, parts, faces, reference, bite="rigid"):
    spans = {}
    start = 0
    for name, n, _ in parts:
        spans[name] = slice(start, start + n)
        start += n
    result = controls.copy()
    report = {}
    for side, sign in [("L", 1.0), ("R", -1.0)]:
        globe = result[:, spans["Eye." + side]]
        radius = float(np.ptp(globe[0, :, 0])) * 0.5
        both = [globe, result[:, spans["Cornea." + side]]]
        before = min(float((sign * p[:, :, 0]).min()) for p in both)
        gap = 0.009 * radius
        amount = max(0.0, gap - before)
        extent = 0.65 * radius
        if amount > extent * 0.4:
            raise ValueError("Orbit separation out of range")
        for mesh in both:
            x = mesh[:, :, 0]
            # Smooth, strictly increasing displacement at the medial pole.
            t = np.clip((x * sign - before) / extent, 0, 1)
            x += sign * amount * (1 - t * t * (3 - 2 * t))
        after = min(float((sign * p[:, :, 0]).min()) for p in both)
        if after < gap - 1e-6:
            raise ValueError("Unresolved eye separation")
        report[side] = {
            "min_medial_before": before,
            "min_medial_after": after,
            "max_displacement": amount,
        }
    if bite == "pairwise":
        # The dental policy applies the final constraint after lip transport.
        return result, {"separation": report}
    upper = result[:, spans["Teeth.Upper"]]
    lower = result[:, spans["Teeth.Lower"]]
    slope, penetration = tooth_axis(upper, lower)
    gap = 0.001
    offset = max(0.0, float(penetration.max()) + gap) * 0.5
    if offset > 0.026:
        raise ValueError("Bite separation outside rig limits")
    if bite == "rigid":
        upper[:, :, 2] += offset
        lower[:, :, 2] -= offset
    elif bite in ("local", "crown"):
        # A single normal and one plane per key suffice for all convex blends.
        # Restrict each correction to teeth crossing the separating plane.
        u = upper[:, :, 2] + slope * upper[:, :, 1]
        l = lower[:, :, 2] + slope * lower[:, :, 1]
        level = 0.5 * (u.min(1) + l.max(1))
        for name, sign, row, position in (
            ("Teeth.Upper", 1, upper, u),
            ("Teeth.Lower", -1, lower, l),
        ):
            if row.shape[1] != 16 * 41:
                raise ValueError("Unexpected tooth layout")
            delta = (
                (0.5 * gap - sign * (position - level[:, None]))
                .reshape(len(row), 16, 41)
                .max(-1)
                .clip(0.0)
            )
            movement = np.repeat(delta, 41, axis=-1)
            if bite == "crown":
                depth = (sign * position).reshape(len(row), 16, 41)
                span = np.ptp(depth, axis=-1)
                fraction = (depth.max(-1, keepdims=True) - depth) / span[
                    :, :, None
                ].clip(1.0e-6)
                # Up to 30% of the tooth height is resolved by a monotone
                # compression, translating any remainder as one rigid unit.
                compression = np.minimum(delta, 0.30 * span)
                movement -= (compression[:, :, None] * (1.0 - fraction)).reshape(
                    movement.shape
                )
            row[:, :, 2] += sign * movement
    else:
        raise ValueError("Bite mode")
    margins_z = (upper[:, :, 2] + slope * upper[:, :, 1]).min(1) - (
        lower[:, :, 2] + slope * lower[:, :, 1]
    ).max(1)
    if margins_z.min() < gap - 1.0e-6:
        raise ValueError("Unresolved jaw contact")
    report["bite"] = {
        "method": bite,
        "axis_y": slope,
        "max_displacement": offset,
        "min_margin_before": float(-penetration.max()),
        "min_margin_after": float(margins_z.min()),
    }
    dot = margins(result, global_faces(parts, faces), reference)
    if not np.isfinite(dot).all() or dot.min() <= 0.02:
        raise ValueError("Clearance changed control orientation")
    return result, {
        "separation": report,
        "min_normal_dot": float(dot.min()),
        "orientation_outliers_by_control": (dot <= 0).sum(-1).tolist(),
    }
