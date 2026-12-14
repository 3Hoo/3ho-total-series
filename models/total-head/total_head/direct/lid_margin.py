"""Extend the outer eyelid rim with a tapered, skin-connected inner margin."""

import numpy as np

from .sheet import triangles

ARC = np.array([551, 510, 469, 426, 389, 361, 336, 314, 286, 267, 263])


def overlap(line, layer):
    # Intersect projected lid segments with triangles. The three
    # barycentric weights are linear in the segment parameter.
    a, b = line[:-1], line[1:]
    l = layer.min(1)
    h = layer.max(1)
    i, j = np.where(
        ((np.maximum(a, b)[:, None] >= l) & (np.minimum(a, b)[:, None] <= h))[
            :, :, [0, 2]
        ].all(2)
    )
    tri = layer[j]
    o = tri[:, 0]
    e = tri[:, 1] - o
    f = tri[:, 2] - o

    def cross(x, y):
        return x[:, 0] * y[:, 2] - x[:, 2] * y[:, 0]

    det = cross(e, f)
    good = abs(det) > 1.0e-12
    den = np.where(good, det, 1.0)

    def weights(p):
        w = cross(p - o, f) / den
        z = cross(e, p - o) / den
        return np.column_stack([1.0 - w - z, w, z])

    start = weights(a[i])
    delta = weights(b[i]) - start
    points = -start / np.where(abs(delta) > 1.0e-12, delta, 1.0)
    lo = np.maximum(0.0, np.where(delta > 1.0e-12, points, -np.inf).max(1))
    hi = np.minimum(1.0, np.where(delta < -1.0e-12, points, np.inf).min(1))
    valid = good & (hi >= lo) & ~((abs(delta) <= 1.0e-12) & (start < 0)).any(1)
    v = np.flatnonzero(valid)
    t = np.r_[lo[v], hi[v]]
    v = np.tile(v, 2)
    k = i[v]
    dist = ((start[v] + t[:, None] * delta[v]) * tri[v, :, 1]).sum(1) - (
        a[k, 1] + t * (b[k, 1] - a[k, 1])
    )
    return k, t, dist


def thickness(rim, parts):
    # Rest and full-blink depths, with the strip ending directly at
    # the two original corners. Treat an intersection as a hard upper limit.
    n = len(rim[0]) - 2
    rows = []
    rhs = []
    lower = 0.00014
    for t in np.linspace(0.0, 1.0, 13):
        line = rim[0] * (1.0 - t) + rim[1] * t
        i, u, gap = overlap(line, parts)
        ok = gap < 0.14
        i, u, gap = i[ok], u[ok], gap[ok]
        C = np.zeros((len(i), n + 2))
        idx = np.arange(len(i))
        C[idx, i] = 1 - u
        C[idx, i + 1] = u
        C = C[:, 1:-1]
        rows.append(np.hstack([C * (1.0 - t), C * t]))
        rhs.append(gap - 0.00030)
    A = np.vstack(rows)
    b = np.concatenate(rhs)
    if b.min(initial=1) < lower:
        raise ValueError("No thickness budget")
    goal = np.clip(rim[0, 1:-1, 1] - rim[1, 1:-1, 1] + 0.01, 0.002, 0.116)
    depth = np.r_[np.full(n, 0.021), goal]
    for _ in range(2):
        excess = A @ depth - b
        for j in np.flatnonzero(excess > 0)[np.argsort(-excess[excess > 0])]:
            if A[j] @ depth <= b[j]:
                continue
            avail = depth - lower
            fac = (b[j] - lower * A[j].sum()) / (A[j] @ avail)
            mask = A[j] > 0.00000001
            depth[mask] = lower + avail[mask] * fac
    # Reserve clearance between sampled controls. Limit changes in
    # thickness along the rim to keep a continuous curved profile.
    final = depth.reshape(2, n) * 0.83
    for _ in range(2):
        final = np.minimum(
            final,
            0.5 * (np.roll(final, 1, axis=1) + np.roll(final, -1, axis=1)) + 0.008,
        )
    return final


def line(m, v, f, l, atlas):
    _, n, c = m["parts"][0]
    tri = triangles(m["parts"], f)
    s = {}
    j = 0
    for k, r, _ in m["parts"]:
        s[k] = slice(j, j + r)
        j += r

    def local(name):
        part = s[name]
        return tri[(tri[:, 0] >= part.start) & (tri[:, 0] < part.stop)]

    added = []
    quads = []
    label = []
    coords = []
    metrics = {}
    for side, blink in [("R", 2), ("L", 1)]:
        ids = ARC if side == "R" else 2357 - ARC[::-1]
        arc = v[[0, blink]][:, ids].astype(float)
        eye = v[0, local("Eye." + side)]
        iris = np.vstack([local("Iris." + side), local("Highlight." + side)])
        layers = np.vstack(
            [eye]
            + [
                v[h, iris] + v[k, iris] - v[0, iris]
                for h in (0, 6, 7)
                for k in (0, 8, 9)
            ]
        )
        lo = arc.min((0, 1))
        hi = arc.max((0, 1))
        ok = ((layers.max(1) >= lo - 0.01) & (layers.min(1) <= hi + 0.15))[
            :, [0, 2]
        ].all(1)
        dep = thickness(arc, layers[ok])
        metrics[side] = dep.tolist()
        shifted = v[:, ids[1:-1]].copy()
        shifted[:, :, 1] += dep[0]
        shifted[blink, :, 1] = v[blink, ids[1:-1], 1] + dep[1]
        added.append(shifted)
        t = np.r_[ids[0], np.arange(n, n + len(shifted[0])), ids[-1]]
        n += len(shifted[0])
        # Arc length on the source_0 Komachi rig. UVs must stay independent
        # of identity, encoder rounding and eye aspect ratio.
        u = np.array(
            [
                1.11,
                1.178932,
                1.257471,
                1.335496,
                1.402913,
                1.462442,
                1.533024,
                1.626163,
                1.738214,
                1.836805,
                1.89,
            ]
        )
        if side == "L":
            u = 3.0 - u[::-1]
        base = 0.18 if side == "R" else 0.23
        for j in range(len(ids) - 1):
            row = [ids[j + 1], ids[j], t[j], t[j + 1]]
            strip = [
                [u[j + 1], base],
                [u[j], base],
                [u[j], base + 0.026],
                [u[j + 1], base + 0.026],
            ]
            if j == 0:
                row.pop(2)
                strip.pop(2)
            if j == len(ids) - 2:
                row.pop()
                strip.pop()
            quads.append(row + [-1] * (4 - len(row)))
            coords.append(strip + [[0.0, 0.0]] * (4 - len(strip)))
            start = 0 if side == "L" else 2
            label.append(
                start
                + 1
                + int(
                    l[ids[j : j + 2], start + 1].sum() > l[ids[j : j + 2], start].sum()
                )
            )
    a = np.concatenate([v[:, : m["parts"][0][1]], *added, v[:, m["parts"][0][1] :]], 1)
    new = np.vstack([f[:c], quads, f[c:]])
    uv = np.vstack([atlas[:c], coords, atlas[c:]]).astype(np.float32)
    return (
        {
            **m,
            "parts": [["Skin", n, c + len(quads)], *m["parts"][1:]],
            "skin_region": m["skin_region"] + label,
        },
        a,
        new,
        np.concatenate([l, l[ARC[1:-1]], l[2357 - ARC[-2:0:-1]]]),
        uv,
        metrics,
    )
