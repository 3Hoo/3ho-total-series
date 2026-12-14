"""Contact-aware displacement of the registered Vincent production cage."""

import numpy as np

from .lip_contact import constraints
from .mesh_io import global_faces
from .transfer import margins


def lining(states, model):
    # Share the same correction over the animation to keep interpolation stable.
    wall = model["skin_wall"]
    gum = model["skin_gum"]
    locations = np.unique(wall)
    blocks = []
    for frame in (0, 3, 4, 5):
        points = states[frame][:, [0, 2, 1]]
        ids, weights = constraints(points, gum, wall)
        gaps = (weights * points[ids, 2]).sum(1)
        active = gaps < 0.0005
        if active.any():
            idx = ids[active]
            movable = weights[active] < 0.0
            C = np.zeros((len(idx), len(locations)))
            C[
                np.nonzero(movable)[0], np.searchsorted(locations, idx[movable])
            ] = -weights[active][movable]
            blocks.append((C, 0.0005 - gaps[active]))
    if not blocks:
        return 0.0
    C, d = map(np.concatenate, zip(*blocks, strict=True))
    flexibility = np.where(model["skin_rest"][0, locations, 2] < -0.09, 0.045, 1.0)
    shift = np.zeros(len(locations))
    for _ in range(8):
        residual = d - C @ shift
        if residual.max() < 1e-8:
            break
        for j in np.argsort(-residual):
            error = d[j] - C[j] @ shift
            if error > 0:
                shift += (
                    error
                    * flexibility
                    * C[j]
                    / max(1.0e-10, C[j] @ (flexibility * C[j]))
                )
    states[:, locations, 1] -= shift
    return float(shift.max())


def fair(points, edge, times):
    i, j = edge.T
    degree = np.bincount(i, minlength=len(points)).clip(1)[:, None]
    x = points.copy()
    for _ in range(times):
        q = np.zeros_like(x)
        np.add.at(q, i, x[j])
        x += 0.45 * (q / degree - x)
    return x


def axes(x, y):
    a = np.roll(x, 1, axis=1) - x
    b = np.roll(y, 1, axis=1) - y
    h = np.cross(a[:, 0], a[:, 1])
    k = np.cross(b[:, 0], b[:, 1])
    d = np.cross(a[:, :, None], b[:, None, :]).reshape(-1, 9, 3)
    n = np.concatenate([h[:, None], k[:, None], d], axis=1)
    return n / np.linalg.norm(n, axis=-1, keepdims=True).clip(1.0e-12)


def projected(d, x, y):
    i = x @ d.transpose(0, 2, 1)
    j = y @ d.transpose(0, 2, 1)
    return j.min(1) - i.max(1)


def potential(x, t, ij, gap):
    corners = x[t]
    lo = corners.min(1)
    hi = corners.max(1)
    i, j = ij.T
    active = ((lo[i] - gap <= hi[j]) & (lo[j] - gap <= hi[i])).all(1)
    return ij[active]


def build_guard(x, faces, reference, vertices):
    touched = np.isin(faces, vertices).any(1)
    q = faces[touched]
    a, b, c, d = q.T
    n = np.cross(x[c] - x[a], x[d] - x[b])
    r = reference[touched]
    size = np.linalg.norm(n, axis=1)
    prior = (n * r).sum(1)
    ratio = np.clip(0.7 * prior / size.clip(1.0e-12), 0.12, 0.23)
    return q, r, ratio, np.maximum(0.32 * prior, 0.12 * size)


def project(x, guard, iterations):
    q, r, ratio, bound = guard
    a, b, c, d = q.T
    for _ in range(iterations):
        u = x[c] - x[a]
        v = x[d] - x[b]
        n = np.cross(u, v)
        mag = np.linalg.norm(n, axis=1).clip(1.0e-14)
        value = (n * r).sum(1)
        loss = np.maximum(bound, ratio * mag) - value
        sel = loss > 1.0e-11
        if not sel.any():
            return
        direction = (
            r[sel]
            - n[sel] * (np.where(bound > ratio * mag, 0.0, ratio / mag)[sel, None])
        )
        du = np.cross(v[sel], direction)
        dv = np.cross(direction, u[sel])
        jac = np.stack([-du, -dv, du, dv], 1)
        qs = q[sel]
        jac[qs[:, 3] == qs[:, 0], 0] += jac[qs[:, 3] == qs[:, 0], 3]
        jac[qs[:, 3] == qs[:, 0], 3] = 0
        coeff = 1.07 * loss[sel] / np.sum(jac**2, axis=(1, 2)).clip(1.0e-16)
        np.add.at(x, qs, coeff[:, None, None] * jac)


def collisions(x, t, ij):
    near = potential(x, t, ij, 0.0)
    if not len(near):
        return near
    u, w = t[near].transpose(1, 0, 2)
    n = axes(x[u], x[w])
    gap = projected(np.concatenate([n, -n], 1), x[u], x[w])
    return near[gap.max(1) < 0.0]


def solve(x, t, ij, guide, faces, ref, limit=48, gap=0.0004):
    x = x.copy()
    candidates = potential(x, t, ij, 0.046)
    guard = build_guard(x, faces, ref, np.unique(t[candidates]))
    for step in range(limit):
        near = potential(x, t, candidates, gap)
        if not len(near):
            break
        u, w = t[near].transpose(1, 0, 2)
        left, right = x[u], x[w]
        normal = axes(left, right)
        normal = np.concatenate([normal, -normal], 1)
        diff = projected(normal, left, right)
        active = diff.max(1) < gap * 0.95
        if not active.any():
            break
        u, w, normal, diff = [a[active] for a in (u, w, normal, diff)]
        wanted = projected(normal, guide[u], guide[w])
        # Demand an axis consistent with the motion back toward the open
        # configuration when available, then prefer minimum translation.
        score = diff + 0.8 * wanted.clip(-0.035, 0.005)
        score[np.linalg.norm(normal, axis=2) < 0.95] = -10.0
        j = score.argmax(1)
        d = normal[np.arange(len(u)), j]
        # All nine vertex combinations must lie on opposite sides.
        idx1 = np.repeat(u, 3, axis=1)
        idx2 = np.tile(w, (1, 3))
        dist = np.sum((x[idx2] - x[idx1]) * d[:, None], 2)
        i, k = np.where(dist < gap)
        a = idx1[i, k]
        b = idx2[i, k]
        motion = 0.53 * (gap - dist[i, k, None]) * d[i]
        delta = np.zeros_like(x)
        np.add.at(delta, a, -motion)
        np.add.at(delta, b, motion)
        weight = np.bincount(np.r_[a, b], minlength=len(x)).clip(1)
        x += delta / weight[:, None]
        project(x, guard, 2)
    project(x, guard, 24)
    return x


# The artist's closed commissures fold back on themselves. Use the unfolded
# JawOpen shape to define the frame of these quads across all keys.
CORNERS = [1417, 1419, 1424, 1681, 2019, 2206, 2208, 2213, 2469, 2807]
GUMS = [531, 535, 1172, 1176]
NECK = [1943, 2731]


def bind_frame(ref):
    r = ref.copy()
    r[:, CORNERS] = ref[3, CORNERS]
    r[4:6, GUMS] = ref[0, GUMS]
    r[3, NECK] = ref[0, NECK]
    return r


def unfold(x, f, rest):
    vertices = np.unique(f[CORNERS])
    dist = rest[0, :, None] - rest[0, vertices]
    w = np.exp(
        -0.5 * np.min(np.sum((dist / [0.021, 0.022, 0.022]) ** 2, axis=-1), axis=1)
    )
    w[w < 0.01] = 0.0
    motion = x[3] - x[0]
    for sign in (-1, 1):
        local = vertices[rest[0, vertices, 0] * sign > 0]
        u = (motion - motion[local].mean(0)) * w[:, None]
        u[rest[0, :, 0] * sign <= 0] = 0.0
        x[[0, 1, 2, 4, 5, 6, 7, 8, 9, 10, 11]] += u
    # Lower gum tissue follows its resting dental bed during a smile.
    inside = np.unique(f[GUMS])
    x[4:6, inside] = x[0, inside]
    # Preserve the posterior neck fold's local coordinates as the jaw opens.
    neck = np.unique(f[NECK])
    x[3, neck] = x[0, neck] + (x[3, neck] - x[0, neck]).mean(0)


def refine_skin(states, model, limit=48):
    f = model["skin_faces"]
    ref = bind_frame(model["skin_ref"])
    t = model["skin_tri"]
    ij = model["skin_candidate"]
    owner = model["skin_owner"]
    zones = model["skin_regions"][owner[ij]]
    edge = model["skin_edge"]
    result = states.copy()
    offset = lining(result, model)
    x = result[:, :2924].astype(np.float64)
    ear = (zones == "skin").all(1) & (
        np.abs(model["skin_rest"][0, t[ij[:, 0]], 0].mean(1)) > 0.22
    )
    eyelid = (zones == "lid").any(1)
    cheek = (zones == "skin").all(1) & ~ear
    mouth = ~(ear | eyelid | cheek)
    original = x.copy()
    unfold(x, f, model["skin_rest"])
    options = []
    for steps in (7, 5, 10, 15):
        target = solve(x[0], t, ij[ear], fair(x[0], edge, steps), f, ref[0], limit)
        n = len(collisions(target, t, ij[ear]))
        options.append((n, target - x[0]))
        if not n:
            break
    x += min(options, key=lambda p: p[0])[1]
    for k in (1, 2, 6, 7, 8, 9):
        if k < 3 or len(collisions(x[k], t, ij[eyelid])):
            x[k] = solve(x[k], t, ij[eyelid], x[0], f, ref[k], limit)
    x[3] = solve(x[3], t, ij[cheek], x[0], f, ref[3], limit)
    base = x[0].copy()
    x[0] = solve(x[0], t, ij[mouth], x[3], f, ref[0], limit)
    x[[1, 2, 6, 7, 8, 9, 10, 11]] += x[0] - base
    for k in (4, 5):
        x[k] = solve(x[k], t, ij[mouth], x[3], f, ref[k], limit)
    x[3] = solve(x[3], t, ij[mouth], fair(x[3], edge, 3), f, ref[3], limit)
    for k in (4, 5):
        for amount in (0.5, 0.75, 0.25, 1.0):
            z = x[0] + (x[k] - x[0]) * amount
            hit = collisions(z, t, ij[mouth])
            if not len(hit):
                continue
            # Preserve movement elsewhere. Interior tissue that passes through
            # the stationary dental bed follows the neutral pose locally.
            vs = np.unique(t[hit])
            gum = vs[
                (np.abs(model["skin_rest"][0, vs, 0]) > 0.085)
                & (model["skin_rest"][0, vs, 1] > -0.28)
            ]
            if len(gum):
                g = build_guard(x[k], f, ref[k], gum)
                x[k, gum] = 0.5 * (x[0, gum] + x[k, gum])
                project(x[k], g, 20)
    # A smile should not drag the posterior oral bed through the jaw when
    # both controls are driven. Preserve the outer lip's full motion.
    inside = np.unique(f[:1300][model["skin_regions"][:1300] == "lining"])
    xyz = model["skin_rest"][0, inside]
    w = np.clip((-xyz[:, 1] - 0.1) / 0.12, 0.0, 1.0) * np.clip(
        (xyz[:, 2] + 0.19) / 0.035, 0.0, 1.0
    )
    for k in (4, 5):
        g = build_guard(x[k], f, ref[k], inside)
        x[k, inside] = x[0, inside] + (x[k, inside] - x[0, inside]) * w[:, None]
        project(x[k], g, 30)
    result[:, :2924] = x
    return result, offset, float(np.linalg.norm(x - original, axis=2).max())


def correct(states, parts, faces, reference, model):
    from .ring_policy import SOURCE

    if model["skin_source"].item() != SOURCE or not np.array_equal(
        model["skin_faces"], global_faces(parts, faces)[:2908]
    ):
        raise ValueError("Skin atlas does not match control topology")
    result, opening, motion = refine_skin(states, model)
    ref = reference.copy()
    ref[:, :2908] = bind_frame(ref[:, :2908])
    ids = global_faces(parts, faces)
    dot = margins(result, ids, ref)
    if not np.isfinite(dot).all() or dot.min() <= 0.02 or np.abs(result).max() > 1.005:
        raise ValueError(
            f"Invalid corrected orientation at {np.unravel_index(dot.argmin(), dot.shape)}: {dot.min()}"
        )
    return result, {
        "min_normal_dot": float(dot.min()),
        "orientation_outliers_by_control": (dot <= 0).sum(1).tolist(),
        "tissue": {
            "mouth_wall_shift": opening,
            "motion": motion,
            "orientation_jaw_reference": CORNERS,
            "orientation_rest_reference": GUMS + NECK,
            "max_control_change": float(np.linalg.norm(states - result, axis=2).max()),
        },
    }


def package():
    from .portable import HEAD, PORTRAIT, weights
    from .transfer import BASE, read_model

    out = BASE / "tissue"
    with np.load(out / "atlas.npz", allow_pickle=False) as z:
        atlas = dict(z)
    ck = weights(HEAD, PORTRAIT)
    atlas["skin_ref"] = ck["reference"][:, :2908]
    with np.load(BASE / "vincent/topology.npz", allow_pickle=False) as z:
        atlas["skin_faces"] = global_faces(ck["topology"]["meta"]["parts"], z["faces"])[
            :2908
        ]
    for fold in ("six", "without_inspector", "without_sam"):
        dest = out / fold
        dest.mkdir(exist_ok=True)
        prior = read_model(BASE / "envelope/relief" / fold / "anatomy.npz", HEAD)
        np.savez(dest / "anatomy.npz", **prior, **atlas)


if __name__ == "__main__":
    package()
