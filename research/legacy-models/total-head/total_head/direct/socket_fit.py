"""Depth constraints on the original white cup, with the iris and lids in motion."""

import numpy as np

from .lip_contact import constraints, orientation_rows
from .sheet import directions


def overlap(white, shell, other, tri, gap):
    n = len(white)
    pose = np.vstack([white, other])[:, [0, 2, 1]]
    # A positive value means the painted layer lies in front of the white.
    idx, w = constraints(pose, shell, tri + n)
    rhs = gap - (pose[idx, 2] * w).sum(1)
    active = rhs > 1.0e-8
    ix = idx[active]
    C = np.zeros((len(ix), n + 1))
    np.add.at(C, (np.arange(len(ix))[:, None], np.minimum(ix, n)), w[active])
    return C[:, :n], rhs[active]


def fit(white, shell, skin, skin_tri, iris, ink, blink, scale, amount=0.023):
    neutral = white[0].copy()
    sign = 1 if blink == 1 else -1
    # Broaden coverage at the canthi. Keep the displacement tangent to the orbital bowl.
    dx = (
        sign
        * scale
        * amount
        * np.tanh((abs(neutral[:, 0]) - abs(neutral[:, 0]).mean()) / (0.115 * scale))
    )
    neutral[:, 0] += dx
    neutral[:, 1] += dx * sign * 0.32
    n = len(neutral)
    pairs = np.unique(
        np.sort(
            np.column_stack([shell.ravel(), np.roll(shell, 1, axis=1).ravel()]), axis=1
        ),
        axis=0,
    )
    a, b = pairs.T
    L = np.eye(n)[a] - np.eye(n)[b]
    H = np.linalg.inv(np.eye(n) + 0.26 * L.T @ L)
    # All moving layers share the same stationary cavity.
    blocks = []
    lo = neutral.min(0) - 0.13 * scale
    hi = neutral.max(0) + 0.13 * scale
    p = skin[0, skin_tri]
    valid = (p.min(1)[:, 1] < hi[1]) & (
        (p.min(1)[:, [0, 2]] < hi[[0, 2]]) & (p.max(1)[:, [0, 2]] > lo[[0, 2]])
    ).all(1)
    for t in (0, 0.35, 0.7, 1.0):
        pose = skin[0] + (skin[blink] - skin[0]) * t
        blocks.append(overlap(neutral, shell, pose, skin_tri[valid], 0.003 * scale))
    for i in (0, 6, 7):
        for j in (0, 8, 9):
            pose = iris[i] + iris[j] - iris[0]
            blocks.append(overlap(neutral, shell, pose, ink, 0.0045 * scale))
    C, rhs = map(np.concatenate, zip(*blocks, strict=True))
    # The metric projection of nonnegative barycentric rows is monotone.
    step = np.zeros(n)
    for j in np.argsort(-rhs):
        error = rhs[j] - C[j] @ step
        if error > 1.0e-8:
            d = H @ C[j]
            step += error / (C[j] @ d) * d
    q = np.column_stack([shell, shell[:, 0]])
    orig = neutral[:, [0, 2, 1]].astype(float)
    A, v = orientation_rows(orig, q, directions(orig, shell), np.arange(n))
    idx, w = constraints(orig, shell, shell)
    initial = (orig[idx, 2] * w).sum(1)
    positive = initial > 0.0
    idx, w = idx[positive], w[positive]
    Cself = np.zeros((len(idx), n))
    np.add.at(Cself, (np.arange(len(idx))[:, None], idx), w)
    A = np.vstack([A, Cself])
    v = np.concatenate([v, -0.60 * initial[positive]])
    norm = np.linalg.norm(A, axis=1).clip(1.0e-14)
    A /= norm[:, None]
    v /= norm
    for i in range(320):
        violation = v - A @ step
        if violation.max() < 1.0e-10:
            break
        row = A[violation.argmax()]
        step += violation.max() / np.square(row).sum() * row
    excess = (rhs - C @ step).max(initial=0.0)
    neutral[:, 1] += step + excess
    return neutral, step + excess
