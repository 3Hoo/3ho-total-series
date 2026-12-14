"""Preserve the authored eye charts while separating the lid accents and seating each layer."""

from __future__ import annotations

import numpy as np

from .mesh_io import validate_prediction
from .rig_bound import minimum
from .sheet import triangles
from .transfer import BASE

OUT = BASE / "ocular"


def separate(m, states, faces, weights):
    if (
        m.get("source_sha256")
        != "99240161060510cbefaa03e19b63ab28c3bd23356316c0edfb493b39a65a6cc1"
        or "cranial" not in m
    ):
        raise ValueError("Unexpected facial atlas")
    if m["poses"][1:3] != ["Blink_L", "Blink_R"] or "ocular" in m:
        raise ValueError("Expected original layered controls")
    front = []
    lower = []
    off = j = 0
    for name, n, k in m["parts"]:
        f = faces[j : j + k]
        uv = m["_uv"][j : j + k]
        v = states[:, off : off + n]
        if name.startswith("Eye."):
            # The dark lower accent and sclera meet at six shared vertices on
            # the source, but belong to different UV islands and move differently.
            ink = uv[:, :, 0] < 0.5
            flag = ink[:, 0]
            if np.any((ink != flag[:, None]) & (f >= 0)) or flag.sum() != 28:
                raise ValueError("Unexpected eyelid UV chart")
            for select, dst, key, num in (
                (~flag, front, name, 85),
                (flag, lower, "Lash.Lower." + name[-1], 36),
            ):
                q = f[select]
                ids = np.unique(q[q >= 0])
                if len(ids) != num:
                    raise ValueError("Wrong ocular chart")
                local = np.where(q >= 0, np.searchsorted(ids, q), -1)
                dst.append((key, v[:, ids].copy(), local, uv[select]))
        else:
            front.append((name, v.copy(), f, uv))
        off += n
        j += k
    regions = front + lower
    if len(regions) != 16 or len(lower) != 2:
        raise ValueError("Missing source parts")
    parts = [[k, v.shape[1], len(f)] for k, v, f, _ in regions]
    return (
        parts,
        {k: v for k, v, _, _ in regions},
        np.vstack([f for _, _, f, _ in regions]),
        np.vstack([uv for _, _, _, uv in regions]),
    )


def follow_lower(v, skin, rim, blink, scale):
    # Transfer the skin displacement with a continuous, side-local kernel.
    x = v[0, :, 0, None]
    a = skin[0, rim]
    w = np.exp(-0.5 * ((x - a[None, :, 0]) / (0.021 * scale)) ** 2)
    if w.sum(1).min() < 1.0e-8:
        raise ValueError("Lower lash lacks support")
    motion = w @ (skin[blink, rim] - a) / w.sum(1, keepdims=True)
    v[blink] += motion * np.array([1.0, 1.15, 0.95])


def match_rims(states, lid):
    for side in (0, 1):
        pose = states[side + 1]
        up, lo = [np.flatnonzero(lid[:, side * 2 + i] > 0.5) for i in range(2)]
        ids = np.union1d(up, lo)
        ids = ids[np.argsort(pose[ids, 0])]
        if len(ids) != 28 or len(np.intersect1d(up, lo)) != 2:
            raise ValueError("Unexpected eye boundary")
        x = pose[ids, 0].astype(float)

        def basis(arc, ids=ids, x=x):
            order = np.flatnonzero(np.isin(ids, arc))
            if (
                order[0] != 0
                or order[-1] != len(ids) - 1
                or np.any(np.diff(x[order]) <= 0)
            ):
                raise ValueError("Irregular lid order")
            j = np.searchsorted(x[order], x[1:-1]).clip(1, len(order) - 1)
            a, b = order[j - 1], order[j]
            t = (x[1:-1] - x[a]) / (x[b] - x[a])
            w = np.zeros((len(j), len(ids)))
            index = np.arange(len(j))
            w[index, a] = 1 - t
            w[index, b] = t
            return w

        C = basis(up) - basis(lo)
        d = C[:, 1:-1]
        gap = C @ pose[ids, 1:].astype(float)
        target = np.zeros_like(gap)
        target[:, 1] = 0.001 * (x[-1] - x[0])
        H = np.eye(len(d)) + 12 * d.T @ d
        step = np.linalg.solve(H, 12 * d.T @ (target - gap))
        lower = 0.42 * target[:, 1]
        for i in range(70):
            residual = lower - (gap[:, 1] + d @ step[:, 1])
            if residual.max() < 1.0e-9:
                break
            row = d[residual.argmax()]
            step[:, 1] += residual.max() / np.sum(row**2) * row
        pose[ids[1:-1], 1:] += step
    return states


def seat(m, states, faces, weights):
    parts, values, f, uv = separate(m, states, faces, weights)
    scale = 1.0 / m["cranial"]["divisor"]
    from .socket_fit import fit

    idx = 0
    local = {}
    for name, n, c in parts:
        local[name] = triangles([[name, n, c]], f[idx : idx + c])
        idx += c
    bounds = {}
    offsets = {
        "Iris": 0.018,
        "Highlight": 0.012,
        "Lash.Lower": -0.009,
        "Brow": -0.019,
        "Lash": -0.018,
    }
    for blink, side in enumerate(("L", "R"), 1):
        suffix = "." + side
        skin = values["Skin"]
        rim = np.flatnonzero(weights[:, 2 * blink - 1] > 0.5)
        follow_lower(values["Lash.Lower" + suffix], skin, rim, blink, scale)
        for name, distance in offsets.items():
            values[name + suffix][:, :, 1] += distance * scale
        values["Lash" + suffix][blink, :, 1] -= 0.042 * scale
        eye = "Eye" + suffix
        iris = "Iris" + suffix
        result, step = fit(
            values[eye],
            local[eye],
            skin,
            local["Skin"],
            values[iris],
            local[iris],
            blink,
            scale,
            amount=0.022,
        )
        values[eye][:] = result
        bounds[eye] = {"maximum": float(step.max()), "median": float(np.median(step))}
    match_rims(values["Skin"], weights)
    b = np.concatenate(list(values.values()), axis=1)
    ratio = minimum(b, triangles(parts, f))
    if ratio <= 0.001:
        raise ValueError("Invalid ocular trajectory")
    meta = m.copy()
    meta.update(
        parts=parts,
        _uv=uv,
        materials=[*m["materials"], 21, 21],
        ocular={
            "white_offset": bounds,
            "offsets": offsets,
            "minimum_area_ratio": ratio,
        },
    )
    meta["changes"] += (
        " Separated two lower lash charts, transferred lower lid movement, fitted layer depths."
    )
    if not validate_prediction(meta, b[0], f, weights, 0, b)[3]:
        raise ValueError("Budget")
    return meta, b, f, weights
