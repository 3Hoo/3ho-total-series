"""Contact constraints on the authored upper and lower vermilion strips."""

import numpy as np


def cross(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def ratio(x, s):
    return np.divide(x, s, out=np.full_like(x, -1.0), where=abs(s) > 1e-12)


def constraints(v, u, l):
    # The separation is affine inside each projected triangle pair. Its
    # extremum occurs at an edge crossing or a contained triangle vertex.
    x = v[u, :2].astype(np.float64)
    y = v[l, :2].astype(np.float64)
    overlap = ((x.min(1)[:, None] <= y.max(1)) & (x.max(1)[:, None] >= y.min(1))).all(2)
    i, j = np.where(overlap)
    good = ~(u[i, :, None] == l[j, None, :]).any((1, 2))
    i, j = i[good], j[good]
    p, q = x[i], y[j]
    a, b = u[i], l[j]
    rows = []
    coeffs = []
    for points, triangle, ids, others, sign in ((p, q, a, b, 1.0), (q, p, b, a, -1.0)):
        d = points - triangle[:, :1]
        e = triangle[:, 1:2] - triangle[:, :1]
        f = triangle[:, 2:] - triangle[:, :1]
        det = cross(e, f)
        h = ratio(cross(d, f), det)
        k = ratio(cross(e, d), det)
        r, c = np.where((h >= 0) & (k >= 0) & (h + k <= 1))
        rows.append(np.column_stack([ids[r, c], others[r]]))
        coeffs.append(
            sign
            * np.column_stack(
                [np.ones(len(r)), h[r, c] + k[r, c] - 1, -h[r, c], -k[r, c]]
            )
        )
    e = (np.roll(p, -1, axis=1) - p)[:, :, None, :]
    f = (np.roll(q, -1, axis=1) - q)[:, None, :, :]
    d = q[:, None, :, :] - p[:, :, None, :]
    det = cross(e, f)
    s = ratio(cross(d, f), det)
    t = ratio(cross(d, e), det)
    r, c, z = np.where((s >= 0) & (s <= 1) & (t >= 0) & (t <= 1))
    s = s[r, c, z]
    t = t[r, c, z]
    rows.append(
        np.column_stack([a[r, c], a[r, (c + 1) % 3], b[r, z], b[r, (z + 1) % 3]])
    )
    coeffs.append(np.column_stack([1 - s, s, t - 1, -t]))
    return np.concatenate(rows), np.concatenate(coeffs)


def orientation_rows(pose, faces, ref, local):
    # As only z changes, oriented double area is affine in all displacements.
    a, b, c, d = faces.T
    u = pose[c] - pose[a]
    w = pose[d] - pose[b]
    normal = np.cross(u, w)
    prior = np.sum(normal * ref, axis=1)
    first = w[:, 0] * ref[:, 1] - w[:, 1] * ref[:, 0]
    second = u[:, 1] * ref[:, 0] - u[:, 0] * ref[:, 1]
    coeff = np.column_stack([-first, -second, first, second])
    sparse = np.zeros((len(faces), len(local) + 1))
    j = np.searchsorted(local, faces)
    j[local[j.clip(max=len(local) - 1)] != faces] = len(local)
    np.add.at(sparse, (np.arange(len(faces))[:, None], j), coeff)
    return sparse[:, :-1], -0.55 * prior


def separate(v, upper, lower, faces, ref):
    # The metric penalizes relative motion along edges. Constraints are
    # projected separately for each key, with orientation taking priority.
    all_tri = np.vstack([upper, lower])
    local = np.unique(all_tri)
    edges = np.unique(
        np.sort(
            np.stack([all_tri.ravel(), np.roll(all_tri, 1, axis=1).ravel()], 1), axis=1
        ),
        axis=0,
    )
    a, b = np.searchsorted(local, edges.T)
    diff = np.eye(len(local))[a] - np.eye(len(local))[b]
    H = np.eye(len(local)) + 0.5 * diff.T @ diff
    inv = np.linalg.inv(H)
    touched = np.isin(faces, local).any(1)
    faces = faces[touched]
    ref = np.broadcast_to(ref, (len(v), len(touched), 3))[:, touched]
    out = v.copy()
    log = []
    for i, pose in enumerate(v):
        idx, coef = constraints(pose, upper, lower)
        C = np.zeros((len(idx), len(local)))
        C[np.arange(len(idx))[:, None], np.searchsorted(local, idx)] = coef
        rhs = 0.0003 - C @ pose[local, 2]
        initial = float(rhs.max(initial=0))
        active = rhs > -0.045
        C, rhs = C[active], rhs[active]
        step = np.zeros(len(local))
        if initial > 0:
            guard, limit = orientation_rows(pose, faces, ref[i], local)
            norm = np.linalg.norm(guard, axis=1).clip(1e-10)
            guard /= norm[:, None]
            limit /= norm
            A = np.vstack([C, guard])
            target = np.r_[rhs, limit]
            proj = A @ inv
            proj /= np.sum(A * proj, 1, keepdims=True).clip(1e-12)
            for _ in range(12):
                violation = target - A @ step
                order = np.flatnonzero(violation > 1.0e-6)
                if not len(order):
                    break
                for j in order[np.argsort(violation[order])[::-1]]:
                    diff_z = target[j] - A[j] @ step
                    if diff_z > 0:
                        step += diff_z * proj[j]
            for _ in range(100):
                residual = limit - guard @ step
                j = residual.argmax()
                if residual[j] < 1.0e-7:
                    break
                step += residual[j] * proj[len(C) + j]
            out[i, local, 2] += step
        log.append(
            [initial, float(abs(step).max()), float((rhs - C @ step).max(initial=0))]
        )
    return out, np.array(log)


def lip_triangles(faces, weights, inner=False):
    import hashlib

    if (
        hashlib.sha256(faces.astype("<i8").tobytes()).hexdigest()
        != "d0660eed32f21457f10db6093fd5bd7eb6a10ac07810a2ea12498c9a200145ec"
    ):
        raise ValueError("Wrong connectivity")
    edges = {}
    for i, row in enumerate(faces[:2908]):
        q = row[row >= 0]
        for j, x in enumerate(q):
            edges[q[j - 1], x] = i, j
    ids = []
    seeds = [(k, 1) for k in (1425, 1426, 1685, 1723)]
    if inner:
        seeds.extend([(2021, 0), (2893, 1)])
    for seed, j in seeds:
        i = seed
        for _ in range(28):
            ids.append(i)
            i, j = edges[faces[i, j], faces[i, j - 1]]
            j = (j + 2) % 4
        if i != seed:
            raise ValueError("Lip strip changed")
    strips = faces[ids]
    side = weights[strips, 4:6].mean(1).argmax(1)
    return [
        np.vstack([q[:, :3], q[:, [0, 2, 3]]])
        for q in (strips[side == 0], strips[side == 1])
    ]


def correct(v, parts, faces, ref, model):
    from .mesh_io import global_faces
    from .transfer import margins

    idx = global_faces(parts, faces)
    corrected, log = separate(v, model["lip_upper"], model["lip_lower"], idx, ref)
    dot = margins(corrected, idx, ref)
    if not np.isfinite(dot).all() or dot.min() <= 0.02 or log[:, 1].max() > 0.025:
        raise ValueError("Unsafe lip correction")
    return corrected, {
        "lip_constraint_log": log.tolist(),
        "min_normal_dot": float(dot.min()),
    }
