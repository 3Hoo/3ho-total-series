"""Join the five open lash roots on each side to the authored eyelid accent band."""

import numpy as np

# Face in the thick band, start corner on the left, and its matching
# three-point strand opening in local vertex order.
STRIPS = [
    (51, 0, (125, 128, 127), (155, 158, 156)),
    (31, 2, (135, 138, 137), (145, 148, 146)),
    (29, 3, (148, 151, 150), (132, 135, 133)),
    (26, 2, (161, 164, 163), (119, 122, 120)),
    (32, 2, (177, 181, 179), (102, 106, 104)),
]


def roots(v, q, uv, side, shorten=0.76):
    rows = []
    charts = []
    left = side == "L"
    reverse = np.array([0, 3, 2, 1])
    t = np.array([[0.32, 0.40], [0.68, 0.40], [0.5, 0.79]])
    a, b = t.T
    basis = np.stack([(1 - a) * (1 - b), a * (1 - b), a * b, (1 - a) * b], 1)
    source = q.copy()
    keep = np.ones(len(q), bool)
    for face, start, L, R in STRIPS:
        order = np.roll(np.arange(4), -start)
        if not left:
            order = reverse[order]
        ring = source[face, order]
        first = np.array(L if left else (R[1], R[0], R[2]))
        region = set(first.tolist())
        while True:
            near = q[np.isin(q, list(region)).any(1)]
            join = set(near[near >= 0].tolist())
            if join == region:
                break
            region = join
        if not 10 <= len(region) <= 16:
            raise ValueError("Unexpected strand")
        ids = np.array(sorted(region))
        anchor = basis @ v[:, ring]
        old = v[:, first].mean(1, keepdims=True)
        v[:, ids] = anchor.mean(1, keepdims=True) + (v[:, ids] - old) * shorten
        touched = first
        visited = set(first.tolist())
        delta = anchor - v[:, first]
        for blend in (0.72, 0.37, 0.13):
            links = {}
            for face_q in q[np.isin(q, touched).any(1)]:
                valid = face_q[face_q >= 0]
                for h, id0 in enumerate(valid):
                    if id0 in touched:
                        for id1 in (valid[h - 1], valid[(h + 1) % len(valid)]):
                            if id1 not in visited:
                                links[int(id0)] = int(id1)
            if len(set(links.values())) != 3:
                break
            touched = np.array([links[i] for i in touched])
            visited.update(touched.tolist())
            v[:, touched] += blend * delta
        v[:, first] = anchor
        vertices = np.r_[ring, first]
        tex = uv[face, order]
        tile = np.vstack([tex, basis @ tex])
        loops = [[0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 6], [3, 0, 4, 6]]
        for loop in loops:
            if not left:
                loop = loop[:1] + loop[:0:-1]
            ptr = np.full(4, -1, dtype=q.dtype)
            ptr[: len(loop)] = vertices[loop]
            image = np.zeros((4, 2), dtype=uv.dtype)
            image[: len(loop)] = tile[loop]
            rows.append(ptr)
            charts.append(image)
        keep[face] = False
    # Restore authored diagonals on the returned caps and the triangular
    # strand tips. These pairs fold around a crease and cannot be treated
    # as a single convex quad across the entire rig.
    fan = np.flatnonzero(keep)
    cuts = (
        [1, 3, 59, 60, 69, 70, 79, 87, 98, 110, 124]
        if left
        else [1, 3, 60, 74, 87, 98, 109, 117, 118, 127, 128]
    )
    split = fan[cuts]
    if (q[split, 3] < 0).any():
        raise ValueError("Unexpected tip topology")
    keep[split] = False
    for corners in ([0, 1, 2], [0, 2, 3]):
        for idx in split:
            rows.insert(0, np.r_[q[idx, corners], -1].astype(q.dtype))
            charts.insert(0, np.vstack([uv[idx, corners], np.zeros((1, 2), uv.dtype)]))
    return np.vstack([q[keep], rows]), np.concatenate([uv[keep], charts])


def attach(m, v, f, uv):
    i = j = 0
    b = v.copy()
    parts = []
    faces = []
    charts = []
    for name, n, c in m["parts"]:
        q = f[j : j + c]
        tex = uv[j : j + c]
        x = b[:, i : i + n]
        if name in ("Lash.L", "Lash.R"):
            q, tex = roots(x, q, tex, name[-1])
        if name == "Highlight.R":
            x[:, 207:336, 1] -= 0.00012
        parts.append([name, n, len(q)])
        faces.append(q)
        charts.append(tex)
        i += n
        j += c
    return {**m, "parts": parts}, b, np.vstack(faces), np.concatenate(charts)
