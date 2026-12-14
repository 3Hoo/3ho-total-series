"""Fit the neutral lip seam and lower dental arch to the layered Komachi rig."""

import hashlib
from itertools import combinations, product

import numpy as np
from scipy.sparse import coo_matrix, diags
from scipy.sparse.linalg import spsolve

from .lip_contact import constraints
from .rig_bound import minimum
from .sheet import directions, triangles
from .transfer import BASE

OUT = BASE / "oral"


def bands(q, r):
    lips = q[(r == 5) | (r == 6)]
    if lips.shape != (72, 4) or lips.min() < 0:
        raise ValueError("Unknown lip topology")
    nxt = {
        (i, j): (h, k) for f in lips for i, j, k, h in [np.roll(f, l) for l in range(4)]
    }
    x = (1169, 1174, 1176)
    arcs = []
    for _ in range(36):
        arcs.append(x)
        i, j = nxt[x[:2]]
        h, k = nxt[x[1:]]
        if h != j:
            raise ValueError("Mismatched lip columns")
        x = i, j, k
    a = np.array(arcs)
    if (
        x != (1169, 1174, 1176)
        or len(np.unique(a)) != 108
        or set(a.ravel()) != set(lips.ravel())
        or a[18, 2] != 1181
    ):
        raise ValueError("Mismatched ring")
    return a


def seal(x, q, r, gap, share=0.32):
    grid = bands(q, r)
    hi = grid[np.arange(-8, 9)]
    lo = grid[np.arange(26, 9, -1)]
    # Follow the same inner curve under both unilateral smiles.
    target = x[hi[:, 2]] * (1 - share) + x[lo[:, 2]] * share
    ids = np.r_[hi.ravel(), lo.ravel(), grid[[9, 27]].ravel()]
    delta = np.zeros_like(x, dtype=float)
    for a, sign in ((hi, 1), (lo, -1)):
        diff = target - x[a[:, 2]]
        diff[:, 2] += sign * gap / 2
        # Taper at the commissures. Offset the penultimate columns in
        # opposite lateral directions so the lining can slide past the seam.
        diff[[0, -1]] *= 0.64
        diff[[1, -2], 0] += np.array([-1.0, 1.0]) * sign * gap * 0.39
        delta[a] = diff[:, None, :]
    # Spread the movement over the skin adjacent to the two lip strips.
    u = q[r == 0]
    edges = np.vstack(
        [
            u[:, :2],
            u[:, 1:3],
            u[u[:, 3] >= 0, 2:],
            u[u[:, 3] >= 0][:, [3, 0]],
            u[u[:, 3] < 0][:, [2, 0]],
        ]
    )
    a, b = edges.T
    w = 1 / np.maximum(np.linalg.norm(x[a] - x[b], axis=1), 0.001)
    H = coo_matrix((w, (a, b)), shape=(len(x), len(x))).tocsr()
    H = H + H.T
    diag = np.asarray(H.sum(1)).ravel()
    A = diags(1.018 * diag) - H
    free = np.isin(np.arange(len(x)), grid[:, 0])
    for i in range(6):
        free |= H @ free.astype(float) > 0
    free[ids] = False
    fixed = np.unique(q[r != 0])
    free[fixed[fixed >= 0]] = False
    delta[free] = spsolve(A[free][:, free].tocsc(), -(A @ delta)[free])
    corners = grid[[27, 9]]
    delta[corners, 2] = 0.85 * (target[[0, -1], 2] - x[corners[:, 2], 2])[:, None]
    return delta


def arch(v, t, low, scale):
    # The lower arch and mandibular lining move differently under a smile.
    need = 0.0
    for w in product((0.0, 1.0), repeat=3):
        x = v[0].astype(float) + np.einsum("i,ijk->jk", w, v[3:6] - v[0])
        floor = t[directions(x, t)[:, 2] > 0.2]
        ij, c = constraints(x, low, floor)
        dz = -(x[ij, 2] * c).sum(1)
        need = max(need, dz.max(initial=0))
    return float(need + 0.002 * scale)


def assemble(v, f, m):
    if (
        "ocular" not in m
        or "oral" in m
        or m["poses"][3:6] != ["JawOpen", "Smile_L", "Smile_R"]
    ):
        raise ValueError("Expected the layered ocular rig")
    if (
        [p[0] for p in m["parts"][:4]]
        != ["Skin", "Teeth.Upper", "Teeth.Lower", "Tongue"]
        or v.shape[0] != 12
        or not np.isfinite(v).all()
    ):
        raise ValueError("Unexpected mouth controls")
    n = m["parts"][0][1]
    r = np.array(m["skin_region"])
    if (
        hashlib.sha256(f[: len(r)][r == 7].astype("<i8").tobytes()).hexdigest()
        != "c82b37633ecb29e401bce6e5eb890bd1c52e905763aca0286935f1d0929affb4"
    ):
        raise ValueError("Unknown mouth lining")
    scale = 1 / m["cranial"]["divisor"]
    tri = triangles(m["parts"], f)
    a = v.copy()
    d = seal(v[0, :n], f[: len(r)], r, gap=0.0009 * scale)
    a[np.arange(12) != 3, :n] += d
    # Keep the existing open-jaw endpoint and reserve space at the two corners.
    a[4:6] = a[0] + 0.8 * (v[4:6] - v[0])
    lining = f[: len(r)][r == 7]
    lin = triangles([["Skin", n, len(lining)]], lining)
    start = n + m["parts"][1][1]
    end = start + m["parts"][2][1]
    low = tri[(tri[:, 0] >= start) & (tri[:, 0] < end)]
    amount = arch(a, lin, low, scale)
    a[:, start:end, 2] += amount
    ratio = minimum(a, tri)
    if ratio <= 0.001 or amount > 0.065 * scale:
        raise ValueError("Oral articulation exceeds the validated range")
    report = check(a, f, m)
    return a, {
        "arch_lift": amount,
        "minimum_area_ratio": ratio,
        "smile_multiplier": 0.8,
        "contact": report,
    }


def check(v, f, m):
    from .oral_bound import continuous

    tri = triangles(m["parts"], f)
    surfaces = {}
    i = 0
    for name, n, _ in m["parts"][:4]:
        surfaces[name] = tri[(tri[:, 0] >= i) & (tri[:, 0] < i + n)]
        i += n
    regions = np.asarray(m["skin_region"])
    q = f[: len(regions)]

    def group(mask):
        part = q[mask]
        return triangles([["Skin", m["parts"][0][1], len(part)]], part)

    lining = group(regions == 7)
    lips = group((regions == 5) | (regions == 6))
    report = {
        x + "/" + y: continuous(v, surfaces[y], surfaces[x], depth=18)
        for x, y in combinations(surfaces, 2)
    }
    for key, x, y in [
        ("lips", lips, lips),
        ("lining", lining, lining),
        ("lip/lining", lips, lining),
    ]:
        report[key] = continuous(v, x, y, depth=18)
    if any(d["unresolved"] for d in report.values()):
        raise ValueError("Unresolved control interval in the oral rig")
    return report


def fit(meta, v, f, lid):
    a, metrics = assemble(v, f, meta)
    m = dict(meta, oral=metrics)
    m["changes"] += (
        " Fitted neutral lip contact, reduced corner travel and seated the lower arch for the full jaw range."
    )
    return m, a, f, lid
