"""Separating-axis bounds for affine shape keys over a continuous control box."""

import numpy as np


def axes(p, planar=False):
    # Two face normals and all nine edge cross products at the box centre.
    e = np.roll(p, 1, axis=2) - p
    n = np.cross(e[:, :, 0], e[:, :, 1])
    c = np.cross(e[:, 0, :, None], e[:, 1, None, :]).reshape(len(p), 9, 3)
    a = np.concatenate((n, c), axis=1)
    if planar:
        # In-plane separators are necessary when the two root faces
        # lie on the same sheet. Normal axes alone cannot certify them.
        lateral = np.cross(n[:, :, None], e).reshape(len(p), 6, 3)
        a = np.concatenate((a, lateral), axis=1)
    return a / np.linalg.norm(a, axis=2, keepdims=True).clip(min=1e-14)


def residual(p, d, margin, planar=False):
    # Each of the 3x3 cross-mesh vertex differences is affine. Account
    # for correlated motion before applying the absolute-value bound.
    diff = p[:, 0, :, None] - p[:, 1, None, :]
    change = d[:, :, 0, :, None] - d[:, :, 1, None, :]
    ax = axes(p, planar)
    center = np.einsum("bnc,btc->bnt", diff.reshape(len(p), 9, 3), ax)
    radius = np.abs(
        np.einsum("bknc,btc->bknt", change.reshape(len(p), d.shape[1], 9, 3), ax)
    ).sum(1)
    gap = np.maximum((center - radius).min(1), (-center - radius).min(1)).max(1)
    return gap <= margin


def continuous(v, left, right, margin=1e-5, depth=12, relative=False):
    # v is already quantized to the Blender float32 shape keys.
    v = v.astype(float)
    shift = (v[1:] - v[0]) * 0.5
    mid = v[0] + shift.sum(0)
    if relative:
        # Subtract one shared translation per control. Pairwise differences
        # are unchanged, and the swept boxes no longer include common gaze motion.
        ids = np.unique(np.vstack([left, right]))
        shift -= np.median(shift[:, ids], axis=1, keepdims=True)
    extent = np.abs(shift).sum(0)

    def box(t):
        return (mid - extent)[t].min(1), (mid + extent)[t].max(1)

    a, b = box(left)
    c, d = box(right)
    mask = ((c <= b.max(0) + margin) & (d >= a.min(0) - margin)).all(1)
    i, j = np.where(
        ((a[:, None] <= d[mask] + margin) & (b[:, None] >= c[mask] - margin)).all(2)
    )
    pairs = np.stack([left[i], right[mask][j]], axis=1)
    disjoint = ~(pairs[:, 0, :, None] == pairs[:, 1, None, :]).any((1, 2))
    pairs = pairs[disjoint]
    active = (shift[:, pairs] != 0).any((1, 2, 3, 4))
    steps = shift[active]
    if not len(steps):
        steps = shift[:1]
    p = mid[pairs]
    delta = steps[:, pairs].transpose(1, 0, 2, 3, 4)
    stats = []
    for level in range(depth + 1):
        if not len(p):
            break
        if len(p) > 30000:
            raise ValueError("Unresolved collision interval")
        bad = residual(p, delta, margin, relative)
        stats.append(len(p))
        p = p[bad]
        delta = delta[bad]
        if not len(p) or level == depth:
            break
        move = delta[:, :, 0, :, None] - delta[:, :, 1, None, :]
        key = np.square(move).sum((2, 3, 4)).argmax(1)
        ids = np.arange(len(p))
        delta[ids, key] *= 0.5
        step = delta[ids, key]
        p = np.concatenate((p - step, p + step))
        delta = np.concatenate((delta, delta))
    return {
        "pairs": int(len(left) * len(right)),
        "candidate_boxes": stats,
        "unresolved": len(p),
        "margin": margin,
    }
