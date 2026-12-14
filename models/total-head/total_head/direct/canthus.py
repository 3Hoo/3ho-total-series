"""Fit the outer white eye boundary to the animated lids in an oblique view."""

import numpy as np

from .lip_contact import constraints, orientation_rows
from .sheet import directions, triangles
from .transfer import BASE

OUT = BASE / "canthus"

# Komachi face rim and the corresponding white-cup border, temple to cheek.
RIM = np.array([263, 267, 286, 314, 336, 361, 389, 426, 469])
ARC = {"R": [4, 5, 11, 14, 20, 24, 29], "L": [80, 79, 73, 70, 64, 60, 55]}
OUTER = {"R": [15, 22, 27], "L": [69, 62, 57]}


def linear_rows(ids, weights, active, n):
    lookup = np.full(n, len(active), int)
    lookup[active] = np.arange(len(active))
    out = np.zeros((len(ids), len(active) + 1))
    np.add.at(out, (np.arange(len(ids))[:, None], lookup[ids]), weights)
    return out[:, :-1]


def clearance(white, tri, x, q, active, guard):
    p = np.vstack([white, x])[:, [0, 2, 1]]
    ids, weights = constraints(p, tri, q + len(white))
    gap = (p[ids, 2] * weights).sum(1)
    close = gap < 0.034
    rows = linear_rows(ids[close], weights[close], active, len(p))
    return rows, gap[close] - guard


def solve(rows, upper, desired):
    # Halfspace projections in the seven depth coordinates, in canonical units.
    norm = np.linalg.norm(rows, axis=1)
    sel = (norm > 1e-10) & (abs(rows) @ abs(desired) + 1.0e-8 >= upper * 0.25)
    A = rows[sel] / norm[sel, None]
    b = upper[sel] / norm[sel]
    move = desired.copy()
    for _ in range(320):
        e = A @ move - b
        if e.max(initial=0.0) < 1.0e-9:
            break
        k = e.argmax()
        move -= e[k] * A[k]
    if (rows @ move - upper).max(initial=0) > 2.0e-7:
        raise ValueError("Missed depth bound")
    return move


def fit(white, t, skin, q, iris, j, side, extent=1.0):
    blink = 1 if side == "L" else 2
    eye = np.array(ARC[side])
    x = skin[0, 2357 - RIM if side == "L" else RIM]
    w = white.copy()
    e = eye[-3:]
    w[e, 2] += extent * np.array([0.02, 0.11, 0.25]) * (w[OUTER[side], 2] - w[e, 2])
    if side == "R":
        height = np.array([12, 17, 33, 39])
        guide = np.array([2, 8, 34, 41])
    else:
        height = np.array([72, 67, 51, 45])
        guide = np.array([82, 76, 50, 43])
    w[height, 2] += (
        extent * np.array([0.18, 0.08, 0.20, 0.08]) * (w[guide, 2] - w[height, 2])
    )
    # Match the leading border of the far eye under a 60-degree yaw.
    radius = 1.0 / np.tan(np.deg2rad(60.0))
    boundary = np.abs(x[:, 0]) * radius - x[:, 1]
    order = np.argsort(x[:, 2])
    edge = abs(w[eye, 0]) * radius - w[eye, 1]
    diff = np.interp(w[eye, 2], x[order, 2], boundary[order]) - edge
    allowance = np.array([0.0015, 0.0015, 0.0015, 0.003, 0.006, 0.010, 0.004])
    target = np.clip(diff + allowance, 0.0, 0.032) * extent
    eye = np.r_[eye, height]
    target = np.r_[target, 0.0, 0.0, 0.014, 0.004]
    changed = t[np.isin(t, eye).any(1)]
    rows = []
    for weight in [0.0, 0.12, 0.25, 0.4, 0.55, 0.7, 0.85, 1.0]:
        pose = skin[0] + weight * (skin[blink] - skin[0])
        rows.append(clearance(w, changed, pose, q, eye, 0.0007))
    for h in (0, 6, 7):
        for v in (0, 8, 9):
            rows.append(
                clearance(w, changed, iris[h] + iris[v] - iris[0], j, eye, 0.0007)
            )
    A, d = map(np.concatenate, zip(*rows, strict=True))
    # Keep the ordering of overlapping parts of the white cup itself.
    p = w[:, [0, 2, 1]]
    B, margin = orientation_rows(
        p, np.column_stack([t, t[:, 0]]), directions(p, t), np.arange(len(p))
    )
    ix, weights = constraints(p, t, t)
    distance = (p[ix, 2] * weights).sum(1)
    positive = distance > 1.0e-10
    C = linear_rows(ix[positive], weights[positive], eye, len(p))
    G = np.vstack([B[:, eye], C, A])
    b = np.r_[-margin, distance[positive] * 0.55, d]
    shift = solve(G, b, target)
    w[eye, 1] -= shift
    orientation = float((directions(w, t) * directions(white, t)).sum(1).min())
    if not np.isfinite(w).all() or orientation < 0.2:
        raise ValueError("Unstable white orientation")
    return w, {
        "min_dot": orientation,
        "max_depth": float(abs(shift).max()),
        "clearance": float((d + 0.0007 - A @ shift).min(initial=1)),
        "extent": extent,
    }


def seal(m, b, f):
    if "aperture" not in m or "canthus" in m:
        raise ValueError("Expected aperture rig")
    s = {}
    i = 0
    for k, n, _ in m["parts"]:
        s[k] = slice(i, i + n)
        i += n
    tri = triangles(m["parts"], f)

    def group(k):
        g = s[k]
        return tri[(tri[:, 0] >= g.start) & (tri[:, 0] < g.stop)] - g.start

    a = b.copy()
    skin = a[:, s["Skin"]]
    q = group("Skin")
    info = {}
    for side in ["L", "R"]:
        eye = "Eye." + side
        iris = "Iris." + side
        white = b[0, s[eye]].astype(float)
        if white.shape != (85, 3) or not np.all(b[:, s[eye]] == white):
            raise ValueError("Unknown eye shell")
        p = skin[0, q]
        ok = (p.min(1)[:, 1] < white[:, 1].max() + 0.18) & (
            (p[:, :, [0, 2]].max(1) > white[:, [0, 2]].min(0) - 0.20)
            & (p[:, :, [0, 2]].min(1) < white[:, [0, 2]].max(0) + 0.20)
        ).all(1)
        for gain in (1.0, 0.70, 0.35, 0.0):
            try:
                w, report = fit(
                    white,
                    group(eye),
                    skin,
                    q[ok],
                    b[:, s[iris]],
                    group(iris),
                    side,
                    gain,
                )
            except ValueError:
                if gain == 0:
                    raise
                continue
            a[:, s[eye]] = w
            info[side] = report
            break
    return a, info


def confirm(meta, b, f, uv):
    from .oral_bound import continuous
    from .rig_bound import minimum

    tri = triangles(meta["parts"], f)
    ratio = minimum(b, tri)
    if ratio <= 0.001:
        raise ValueError("Insufficient blended triangle area")
    stats = {}
    start = offset = 0
    for name, n, count in meta["parts"]:
        local = b[:, start : start + n]
        t = tri[(tri[:, 0] >= start) & (tri[:, 0] < start + n)] - start
        if name == "Skin":
            inner = t[t.max(1) >= n - 18]
            stats["margin/skin"] = continuous(
                local, inner, t, margin=1.0e-6, depth=16, relative=True
            )
        if name in ("Lash.L", "Lash.R"):
            q = f[offset : offset + count]
            x = local[:, q[q[:, 3] >= 0]].astype(float)
            e = np.roll(x, -1, axis=2) - x
            normal = np.cross(e, np.roll(e, -1, axis=2))
            alignment = (normal * normal.sum(2)[:, :, None]).sum(-1)
            if alignment.min() <= 0:
                raise ValueError("Invalid upper lash quad")
            tile = uv[offset + count - 20 : offset + count]
            for ix in ([0, 1, 2], [0, 2, 3]):
                sel = q[-20:, ix[-1]] >= 0
                u, v, w = tile[sel][:, ix].transpose(1, 0, 2)
                area = np.linalg.det(np.stack([v - u, w - u], axis=1))
                if np.min(area * (-1 if name.endswith("L") else 1)) <= 1.0e-8:
                    raise ValueError("Flipped root UV")
            stats[name] = continuous(
                local, t, t, margin=1.0e-6, depth=15, relative=True
            )
        if name == "Highlight.R":
            stats[name] = continuous(
                local,
                t[t[:, 0] < 207],
                t[(t[:, 0] >= 207) & (t[:, 0] < 336)],
                margin=1.0e-6,
                depth=16,
                relative=True,
            )
        if name in ("Eye.L", "Eye.R"):
            stats[name] = continuous(
                local, t, t, margin=1.0e-6, depth=12, relative=True
            )
            stats["margin/" + name] = continuous(
                b, inner, t + start, margin=1.0e-6, depth=16, relative=True
            )
        start += n
        offset += count
    if any(r["unresolved"] for r in stats.values()):
        raise ValueError("Unresolved eye assembly interval")
    return ratio, stats


def refine(m, b, f, l):
    from hashlib import sha256

    from .lash_roots import STRIPS, attach
    from .lid_margin import line
    from .mesh_io import validate_prediction
    from .oral import check

    q = f[m["parts"][0][2] :]
    if (
        sha256(q.astype("<i8").tobytes()).hexdigest()
        != "a50b58e03c9cac51717085c3522abdd7f4a39b8ef136fdc024e7e1d172287e6d"
    ):
        raise ValueError("Unexpected attachment layout")
    a, depth = seal(m, b, f)
    meta, a, t, atlas = attach(m, a, f, m["_uv"])
    meta, a, t, l, atlas, thickness = line(meta, a, t, l, atlas)
    ratio, stats = confirm(meta, a, t, atlas)
    meta["_uv"] = atlas
    meta["oral"] = {
        **meta["oral"],
        "contact": check(a, t, meta),
        "minimum_area_ratio": ratio,
    }
    meta["canthus"] = {
        "white": depth,
        "minimum_area_ratio": ratio,
        "contact": stats,
        "margin": thickness,
        "roots": {
            "L": [list(row[2]) for row in STRIPS],
            "R": [list(row[3]) for row in STRIPS],
        },
    }
    meta["changes"] = (
        m.get("changes", "")
        + " Fitted white boundary depths and the lower extent, added tapered lower lid margins, joined ten lash roots with new UV corners, shortened their free lengths and separated the right catchlight."
    )
    if not validate_prediction(meta, a[0], t, l, 0, a)[3]:
        raise ValueError("Over budget")
    return meta, a, t, l


def build(patch, model, data, net, profile, eye):
    from .aperture import build as infer

    return refine(*infer(patch, model, data, net, profile, eye))
