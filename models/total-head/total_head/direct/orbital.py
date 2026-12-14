"""Adjust the welded orbital assembly in a common head-width frame."""

import numpy as np

from .contour import smooth
from .transfer import BASE

OUT = BASE / "orbital"


def parameters(cur, span, aperture, estimate):
    cx, _, w, h, slope = cur
    trust = aperture["regression_weight"]
    old = np.array(aperture["goal"])
    if (
        estimate.shape != (3,)
        or not np.isfinite(estimate).all()
        or min(estimate) <= 0
        or not 0 <= trust <= 1
    ):
        raise ValueError("Invalid eye frame")
    ratio = estimate[1:] / estimate[0]
    # A novel family may have different eye proportions. Keep the local
    # detector and keep spacing from the preceding geometry in that case.
    goal = old[:2] + trust * (ratio - old[:2])
    goal[0] = trust * goal[0] + (1 - trust) * max(goal[0], w)
    shift = trust * np.clip(estimate[0] * span / cx - 1.0, -0.42, 0.14)
    dx = shift * cx
    gx = np.clip(goal[0] * (1 + shift) / w, 0.68, 1.18)
    gz = np.clip(goal[1] * (1 + shift) / h, 0.83, 1.42)
    tilt = np.clip(old[2] * gx - slope * gz, -0.13, 0.13)
    return np.array([dx, gx - 1, gz - 1, tilt])


def warp(b, l, layout, cur, param, faces, regions):
    cx, cz = cur[:2]
    dx, du, dz, shear = param
    rim = b[0, : len(l)][l[:, :4].max(1) > 0.5]
    inner = abs(rim[:, 0]).min()
    low = rim[:, 2].min() - 0.065
    high = rim[:, 2].max() + 0.095
    floor = b[0, 1176, 2] + 0.05
    top = b[0, :, 2].max() - 0.075
    if not floor < low < cz < high < top or inner <= 0:
        raise ValueError("Unexpected orbital frame")
    x, y, z = b.astype(float).transpose(2, 0, 1)
    u = abs(x)
    fade = (
        smooth((z - floor) / (low - floor))
        * smooth((top - z) / (top - high))
        * smooth((-0.015 - y) / 0.20)
    )
    j = 0
    for name, n, _ in layout:
        if name.startswith(("Eye.", "Iris.", "Highlight.", "Lash.")):
            fade[:, j : j + n] = 1
        if name.startswith(("Tongue", "Teeth")):
            fade[:, j : j + n] = 0
        j += n
    # Continue the inward shift to zero at the nose bridge. Preserve a
    # nonzero medial wall even for tightly spaced orbits.
    start = inner * 0.92
    offset = max(dx - du * cx, (-0.62 - du) * start)
    delta = du * u + offset * np.minimum(u / start, 1.0)
    delta = np.maximum(delta, -0.66 * u)
    result = b.copy()
    mouth = faces[: len(regions)][np.asarray(regions) >= 5]
    fade[:, np.unique(mouth[mouth >= 0])] = 0
    result[:, :, 0] += fade * np.sign(x) * delta
    result[:, :, 1] += (
        du * fade * (y - (b[0, : len(l), 1].min() if du < 0 else rim[:, 1].mean()))
    )
    result[:, :, 1] -= fade * max(0.0, -dx - 0.034, 0.18 * dz - 0.012)
    delta_z = dz * (z - cz) + shear * (u - cx)
    result[:, :, 2] += fade * delta_z
    return result


def constrain_lashes(a, layout, f):
    """Restore the signed-area floor by projecting the blink endpoint along the area gradient."""
    from .eye_targets import tri

    i = j = 0
    for name, n, c in layout:
        if name in ("Lash.L", "Lash.R"):
            q = tri(f[j : j + c])
            key = 1 if name.endswith("L") else 2
            base = a[0, i : i + n].astype(float)
            end = a[key, i : i + n].astype(float)
            e = base[q[:, 1:]] - base[q[:, 0, None]]
            norm = np.cross(e[:, 0], e[:, 1])
            area = np.linalg.norm(norm, axis=1)
            norm /= area[:, None]
            for _ in range(12):
                change = end[q[:, 1:]] - end[q[:, 0, None]] - e

                def dot(w, norm=norm):
                    return (w * norm).sum(1)

                linear = dot(
                    np.cross(change[:, 0], e[:, 1]) + np.cross(e[:, 0], change[:, 1])
                )
                quad = dot(np.cross(change[:, 0], change[:, 1]))
                t = np.where(
                    quad > 0,
                    (-0.5 * linear / np.maximum(quad, 1e-18)).clip(0.0, 1.0),
                    (linear + quad < 0).astype(float),
                )
                low = area + t * (linear + t * quad)
                row = (low / area).argmin()
                if low[row] > 0.009 * area[row]:
                    break
                point = e[row] + t[row] * change[row]
                a1 = np.cross(point[1], norm[row])
                a2 = np.cross(norm[row], point[0])
                gradient = t[row] * np.stack([-a1 - a2, a1, a2])
                end[q[row]] += gradient * (
                    (0.016 * area[row] - low[row]) / np.sum(gradient**2)
                )
            a[key, i : i + n] = end
        i += n
        j += c
    return a


def tips(v, raw, m, f, gain):
    # Track the authored motion toward each tip while keeping the new
    # root triangle fixed. Distances are counted in edge rings.
    a = v.copy()
    i = j = 0
    for name, n, c in m["parts"]:
        if name in ("Lash.L", "Lash.R"):
            q = f[j : j + c].copy()
            q[q[:, 3] < 0, 3] = q[q[:, 3] < 0, 0]
            a0, b0 = q.ravel(), np.roll(q, -1, axis=1).ravel()
            u, w = np.r_[a0, b0], np.r_[b0, a0]
            lane = (
                np.arange(n) >= 125
                if name == "Lash.L"
                else ((np.arange(n) >= 91) & (np.arange(n) < 159))
            )
            root = np.array(m["canthus"]["roots"][name[-1]]).ravel()
            rings = np.full(n, 10)
            rings[root] = 0
            for _ in range(5):
                np.minimum.at(rings, w, rings[u] + 1)
            if rings[lane].max() >= 10:
                raise ValueError("Unknown lash paths")
            weight = smooth(rings.astype(float) / 3.3) * lane
            pts = a[:, i : i + n]
            original = raw[:, i - 18 : i - 18 + n]
            pts += (original - pts) * (weight[None, :, None] * gain)
        i += n
        j += c
    return a


def relax(b, a, f, l, r, steps=45):
    """Smooth the common displacement on authored skin edges, holding the lid and lip seams."""
    from scipy.sparse import coo_matrix, diags

    labels = np.asarray(r)
    q = f[: len(r)]
    quad = q[labels == 0].copy()
    quad[quad[:, 3] < 0, 3] = quad[quad[:, 3] < 0, 0]
    i, j = quad.ravel(), np.roll(quad, -1, axis=1).ravel()
    original = b[0, : len(l)].astype(float)
    delta = a[0, : len(l)] - original
    w = 1.0 / np.maximum(np.linalg.norm(original[i] - original[j], axis=1), 0.003)
    graph = coo_matrix((w, (i, j)), shape=(len(l),) * 2).tocsr()
    graph = graph + graph.T
    avg = diags(1 / np.asarray(graph.sum(1)).ravel().clip(min=1e-8)) @ graph
    x, y, z = original.T
    low = original[l[:, :4].max(1) > 0.5, 2].min()
    height = original[1176, 2]
    cheek = (
        smooth((low + 0.10 - z) / 0.13)
        * smooth((z - height + 0.1) / 0.15)
        * smooth((-y - 0.015) / 0.20)
    )
    # Relax the transition toward the temples outside the orbital rim.
    lateral = smooth(
        (abs(x) - abs(original[l[:, :4].max(1) > 0.5, 0]).max() - 0.006) / 0.11
    )
    flank = (
        smooth((0.09 - y) / 0.20)
        * smooth((z - height + 0.03) / 0.21)
        * smooth((0.73 - z) / 0.35)
    )
    rate = 0.68 * np.maximum(cheek, lateral * flank)
    fixed = q[labels != 0]
    rate[np.unique(fixed[fixed >= 0])] = 0
    work = delta.copy()
    for _ in range(steps):
        work += rate[:, None] * (avg @ work - work)
    # Keep nasal depth and the philtrum profile.
    work[:, 1] *= 1.0 - 0.70 * smooth((0.14 - abs(x)) / 0.14) * smooth(
        (low - 0.025 - z) / 0.14
    )
    a[:, : len(l)] += work - delta
    return a


def clearance(v, f, m):
    from .eye_targets import tri
    from .oral_bound import continuous

    labels = np.asarray(m["skin_region"])
    skin = f[: len(labels)]
    return continuous(
        v,
        tri(skin[labels == 7]),
        tri(skin[labels < 5]),
        margin=1e-6,
        depth=15,
        relative=True,
    )


def refine(m, v, f, l, raw, estimate):
    from .aperture import moments
    from .canthus import confirm
    from .eye_targets import mask, parts
    from .mesh_io import validate_prediction
    from .oral import check
    from .sheet import directions, triangles

    if "canthus" not in m or "orbital" in m or raw.shape[1] + 18 != v.shape[1]:
        raise ValueError("Expected the joined canthus rig and its source")
    span = abs(v[0, : len(l), 0]).max()
    t = triangles(m["parts"], f)
    ref = directions(v, t)
    last = None
    for length in (1.0, 0.75, 0.0):
        w = tips(v, raw, m, f, length)
        cur = moments(mask(*parts(w[0], f, m["parts"]), res=960, portable=True))
        param = parameters(cur, span, m["aperture"], estimate)
        for gain in (1.0, 0.85, 0.7, 0.5, 0.3, 0.1, 0.0):
            a = warp(w, l, m["parts"], cur, param * gain, f, m["skin_region"])
            a = constrain_lashes(a, m["parts"], f)
            a = relax(v, a, f, l, m["skin_region"])
            if abs(a).max() > 1.005 or (directions(a, t) * ref).sum(-1).min() < 0.2:
                last = "Bounds or face orientation"
                continue
            try:
                low, stats = confirm(m, a, f, m["_uv"])
                wall = clearance(a, f, m)
                if wall["unresolved"]:
                    raise ValueError("Oral wall contact")
                report = check(a, f, m)
            except ValueError as exc:
                last = str(exc)
                continue
            meta = {
                **m,
                "oral": {**m["oral"], "minimum_area_ratio": low, "contact": report},
                "canthus": {
                    **m["canthus"],
                    "contact": stats,
                    "minimum_area_ratio": low,
                },
            }
            meta["orbital"] = {
                "upstream_canthus_frame": ["white", "margin"],
                "target": estimate.tolist(),
                "span": float(span),
                "initial": cur.tolist(),
                "gain": gain,
                "tip_recovery": length,
                "transform": (param * gain).tolist(),
                "lining_skin": wall,
                "previous_rejection": last,
            }
            meta["changes"] = (
                m.get("changes", "")
                + " Recovered lash tip paths, adjusted eye spacing, width and height in a learned head frame and constrained lid motion."
            )
            if not validate_prediction(meta, a[0], f, l, 0, a)[3]:
                raise ValueError("Over budget")
            return meta, a, f, l
    raise ValueError("Unable to validate orbital rig")


def build(patch, model, data, net, profile, eye, orbit):
    from .aperture import build as assemble
    from .aperture import predict
    from .canthus import refine as join

    if orbit["credits"].item() != eye["credits"].item():
        raise ValueError("Mismatched eye training folds")
    inputs = assemble(patch, model, data, net, profile, eye)
    return refine(*join(*inputs), inputs[1], predict(patch, orbit))
