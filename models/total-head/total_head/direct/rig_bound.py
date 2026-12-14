"""Projected area certificate for linearly blended control triangles."""

import numpy as np


def area_bound(states, tri, controls):
    """Lower bound on signed projected double area, relative to rest, throughout a blend cube."""
    from itertools import product

    ids = np.asarray(controls)
    a, b, c = tri.T
    u = states[:, b].astype(float) - states[:, a]
    v = states[:, c].astype(float) - states[:, a]
    normal = np.cross(u[0], v[0])
    normal /= np.square(normal).sum(1, keepdims=True).clip(1.0e-24)
    du = u[ids] - u[0]
    dv = v[ids] - v[0]
    # Corner interpolation of a quadratic is exact apart from t_i^2 - t_i.
    # The worst downward correction for a positive coefficient is -1/4.
    diagonal = (np.cross(du, dv) * normal).sum(2)
    penalty = 0.25 * diagonal.clip(0).sum(0)
    lower = np.ones(len(tri))
    for corner in product((0.0, 1.0), repeat=len(ids)):
        w = np.asarray(corner)
        left = u[0] + np.einsum("i,ijk->jk", w, du)
        right = v[0] + np.einsum("i,ijk->jk", w, dv)
        lower = np.minimum(lower, (np.cross(left, right) * normal).sum(1))
    return lower - penalty


def tighten(states, tri, controls, lower):
    from itertools import product

    for i in np.where(lower <= 0.01)[0]:
        q = tri[i : i + 1]
        moving = [j for j in controls if (states[j, q] != states[0, q]).any()]
        clipped = states[:, q[0], :].astype(np.float64)
        step = clipped[moving] - clipped[0]
        base = clipped[0]
        normal = np.cross(base[1] - base[0], base[2] - base[0])
        if len(moving) == 1:
            e = base[1:] - base[:1]
            delta = step[0, 1:] - step[0, :1]
            linear = (
                (np.cross(e[0], delta[1]) + np.cross(delta[0], e[1]))
                @ normal
                / (normal @ normal)
            )
            quadratic = np.cross(*delta) @ normal / (normal @ normal)
            t = (
                np.clip(-linear / (2 * quadratic), 0, 1)
                if quadratic > 0
                else float(linear + quadratic < 0)
            )
            lower[i] = 1 + t * (linear + t * quadratic)
            continue
        values = []
        for start in product((0.0, 0.5), repeat=len(moving)):
            x = base + np.einsum("i,ijk->jk", start, step)
            # Convert the bound to the original rest plane.
            p = normal / (normal @ normal)
            diagonal = np.cross(step[:, 1] - step[:, 0], step[:, 2] - step[:, 0]) @ p
            t = np.asarray(list(product((0.0, 0.5), repeat=len(moving))))
            v = x[None] + np.einsum("ni,ijk->njk", t, step)
            values.append(
                min(np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]) @ p)
                - 0.0625 * diagonal.clip(0).sum()
            )
        lower[i] = max(lower[i], min(values))
    return lower


def minimum(states, tri):
    if len(states) != 12 or not np.isfinite(states).all():
        raise ValueError("Invalid control array")
    active = (states[1:] != states[0]).any(2)
    controls = active[:, tri].any(2)
    # Each brow can follow forehead depth during a blink as well as rise.
    # Certify both controls jointly on exactly those triangles.
    bound = 1.0
    mixed = controls[:5].any(0) & controls[9:].any(0)
    for blink, raise_key in ((1, 10), (2, 11)):
        allowed = np.array([blink, raise_key]) - 1
        subset = mixed & controls[allowed].all(0) & (controls.sum(0) == 2)
        if subset.any():
            q = tri[subset]
            keys = [blink, raise_key]
            low = tighten(states, q, keys, area_bound(states, q, keys))
            bound = min(bound, float(low.min()))
            controls[:, subset] = False
    groups = []
    for keys in ([1, 2, 3, 4, 5], [6, 7, 8, 9], [10, 11]):
        subset = controls[np.array(keys) - 1].any(0)
        groups.append(subset)
        if subset.any():
            q = tri[subset]
            low = tighten(states, q, keys, area_bound(states, q, keys))
            bound = min(bound, float(low.min()))
    if np.any(np.sum(groups, axis=0) > 1):
        raise ValueError("Unmodelled interactions between control groups")
    return bound


def constrain(states, tri):
    for scale in (1.0, 0.94, 0.88, 0.80, 0.70, 0.60):
        v = states.copy()
        if scale < 1:
            v[4:6] = states[0] + scale * (states[4:6] - states[0])
        low = minimum(v, tri)
        if low > 0.001:
            return v, {"minimum_area_ratio": low, "smile_scale": scale}
    raise ValueError("No continuously oriented blend range")
