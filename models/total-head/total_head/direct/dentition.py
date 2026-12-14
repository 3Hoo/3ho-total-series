"""Pairwise tooth separation and attachment-aware corrections for the Vincent driver."""

import numpy as np

# Arch order of connected components in the verified Vincent v1 production mesh.
ORDER = np.array([9, 10, 11, 12, 8, 13, 14, 15, 7, 6, 5, 0, 4, 3, 2, 1])
GAP = 0.00045


def adjacent(row, softness=0.55):
    """Use the same in-plane normal at every key to preserve convex blends."""
    left, right = ORDER[:-1], ORDER[1:]
    centers = row[0, :, :, :2].mean(1)
    delta = centers[right] - centers[left]
    angle = np.arctan2(delta[:, 1], delta[:, 0])[:, None] + np.linspace(-0.73, 0.73, 33)
    axes = np.stack([np.cos(angle), np.sin(angle)], 2)
    a = np.einsum("pkvc,kdc->pkvd", row[:, left, :, :2], axes)
    b = np.einsum("pkvc,kdc->pkvd", row[:, right, :, :2], axes)
    require = (a.max(2) - b.min(2)).max(0)
    axis = axes[np.arange(len(left)), require.argmin(1)]
    before = float(require.min(1).max())
    for _ in range(20):
        a = np.einsum("pkvc,kc->pkv", row[:, left, :, :2], axis)
        b = np.einsum("pkvc,kc->pkv", row[:, right, :, :2], axis)
        overlap = a.max(2) - b.min(2)
        if overlap.max() <= -GAP * 0.99:
            break
        # Determine common support offsets for a rest arch and all expressions.
        shift = (overlap + GAP).clip(0.0) * 0.5
        for cols, sign, coord in ((left, -1.0, a), (right, 1.0, b)):
            span = np.ptp(coord, axis=2)
            width = np.maximum(softness * span, shift * 1.8)
            u = (
                1.0
                - (sign * coord - (sign * coord).min(2, keepdims=True))
                / width[:, :, None].clip(1.0e-7)
            ).clip(0.0, 1.0)
            row[:, cols, :, :2] += (
                axis[None, :, None, :]
                * (sign * shift[:, :, None] * u**2 * (3 - 2 * u))[:, :, :, None]
            )
    return before, axis


def side_gap(row, adjacent_axis):
    """Check all 120 pairs, including non-neighbors, with a shared axis per pair."""
    a, b = np.triu_indices(16, k=1)
    xy = row[:, :, :, :2]
    center = xy[0].mean(1)
    d = center[b] - center[a]
    angle = np.arctan2(d[:, 1], d[:, 0])[:, None] + np.linspace(-0.73, 0.73, 33)
    axes = np.stack([np.cos(angle), np.sin(angle)], 2)
    # Skip pairs certified by a common Cartesian separating direction.
    lo = xy.min(2)
    hi = xy.max(2)
    gap = np.maximum((lo[:, b] - hi[:, a]).min(0), (lo[:, a] - hi[:, b]).min(0)).max(1)
    need = gap < GAP
    if np.any(need):
        u = np.einsum("pkvc,kdc->pkvd", xy[:, a[need]], axes[need])
        w = np.einsum("pkvc,kdc->pkvd", xy[:, b[need]], axes[need])
        gap[need] = (w.min(2) - u.max(2)).min(0).max(1)
    # Reuse the actual construction axes, not a rounded direction from the
    # displaced centers. A tiny angular discrepancy can exceed the gap.
    where = np.full((16, 16), -1, dtype=int)
    where[a, b] = np.arange(len(a))
    where[b, a] = where[a, b]
    left, right = ORDER[:-1], ORDER[1:]
    values = np.einsum("pkvc,kc->pkv", row[:, right, :, :2], adjacent_axis).min(
        2
    ) - np.einsum("pkvc,kc->pkv", row[:, left, :, :2], adjacent_axis).max(2)
    gap[where[left, right]] = values.min(0)
    return float(gap.min())


def opponents(u, l):
    """Find one separating normal per opposing pair. Local planes follow the curved bite."""
    # Certify distant pairs without moving the teeth.
    ulo, uhi = u[:, :, :, :2].min(2), u[:, :, :, :2].max(2)
    llo, lhi = l[:, :, :, :2].min(2), l[:, :, :, :2].max(2)
    gap = np.maximum(
        (ulo[:, :, None] - lhi[:, None]).min(0), (llo[:, None] - uhi[:, :, None]).min(0)
    ).max(2)
    a, b = np.nonzero(gap < GAP)
    slope = np.linspace(-0.85, 0.85, 9)
    grid = np.stack(np.meshgrid(slope, slope, indexing="xy"), -1).reshape(-1, 2)
    axes = np.column_stack([grid, np.ones(len(grid))])
    lower = (l @ axes.T).max(2)
    upper = (u @ axes.T).min(2)
    conflict = lower[:, b] - upper[:, a]
    ranking = (conflict + GAP).max(0) + 0.0001 * (grid**2).sum(1)
    j = ranking.argmin(1)
    selected = conflict[:, np.arange(len(a)), j]
    return a, b, selected, axes[j]


def enforce(u, l, fraction=0.15, softness=0.55):
    before = []
    side = float("inf")
    for row in (u, l):
        amount, axis = adjacent(row, softness)
        before.append(amount)
        side = min(side, side_gap(row, axis))
    if side < 0.0001:
        raise ValueError(f"Adjacent contact {side}")
    a, b, conflict, normals = opponents(u, l)
    needed = (conflict + GAP).clip(0.0)
    move = []
    heights = {s: np.ptp(row[:, :, :, 2], axis=2) for s, row in [(1.0, u), (-1.0, l)]}
    for row, ids, sign in [(u, a, 1.0), (l, b, -1.0)]:
        # Nonuniform vertical compression is bounded, leaving the remainder as translation.
        depth = sign * row[:, :, :, 2]
        span = np.ptp(depth, axis=2)
        height = span[:, ids]
        opp = heights[-sign][:, b if sign > 0 else a]
        share = (height / (height + opp)).clip(0.33, 0.67)
        delta = np.zeros_like(span)
        np.maximum.at(delta.T, ids, (needed * share).T)
        fixed = (depth.max(2, keepdims=True) - depth) / span[:, :, None].clip(1.0e-6)
        comp = np.minimum(delta, span * fraction)
        # Preserve each pair's support constraint, even if its normal is oblique.
        proj = np.einsum("pkvc,kc->pkv", row[:, ids], sign * normals)
        target = proj.min(2) + needed * share
        change = comp[:, :, None] * fixed
        rest = (target - (proj + change[:, ids]).min(2)).clip(0.0)
        translate = np.zeros_like(span)
        np.maximum.at(translate.T, ids, rest.T)
        row[:, :, :, 2] += sign * (change + translate[:, :, None])
        move.append(float((translate + comp).max()))
    margin = (
        np.einsum("pkvc,kc->pkv", u[:, a], normals).min(2)
        - np.einsum("pkvc,kc->pkv", l[:, b], normals).max(2)
    ) / np.linalg.norm(normals, axis=1)
    if margin.min() < 1.0e-4:
        raise ValueError("Pairwise bite not separated")
    return {
        "method": "pairwise",
        "max_displacement": max(move),
        "min_margin_before": float(-conflict.max()),
        "min_margin_after": float(margin.min()),
        "adjacent_overlap_before": max(before),
        "adjacent_gap_after": side,
        "narrow_pairs": len(a),
    }


def rows(states):
    if states.shape != (12, 5596, 3):
        raise ValueError("Unexpected oral driver")
    return [states[:, i : i + 656].reshape(12, 16, 41, 3) for i in (2996, 3652)]


def bind(v, faces, lining, tongue):
    def cdist(a, b):
        return np.linalg.norm(a[:, None] - b[None], axis=-1)

    arches = np.concatenate(rows(v), axis=1)
    t = faces[2976:3552]
    e, c = np.unique(
        np.sort(np.column_stack([t.ravel(), np.roll(t, 1, axis=1).ravel()]), 1),
        axis=0,
        return_counts=True,
    )
    # Root boundaries are not always the first eight indices of a tooth.
    root = np.unique(e[c == 1]).reshape(16, 8) % 41
    root = np.tile(root, (2, 1))
    ids = np.setdiff1d(np.unique(faces[lining]), np.unique(faces[tongue]))
    ids = ids[ids >= 0]
    d = 0
    for i in (0, 3, 4, 5):
        pts = arches[i][np.arange(32)[:, None], root]
        distance = cdist(v[i, ids], pts.reshape(-1, 3)).reshape(len(ids), 32, 8).min(2)
        d += distance**2 / 4
    sigma = 0.030
    weight = np.exp(-0.5 * d / (sigma**2))
    # Spread motion through the lining but pin the border shared with the lips.
    fade = np.exp(-0.5 * d.min(1) / (0.046**2))
    outside = np.ones(2908, bool)
    outside[lining] = False
    fade[np.isin(ids, np.unique(faces[:2908][outside]))] = 0.0
    weight = weight / weight.sum(1, keepdims=True).clip(1.0e-12) * fade[:, None]
    keep = weight.sum(1) > 0.002
    lingual = np.unique(faces[tongue])
    lingual = lingual[lingual >= 0]
    t = v[0, lingual]
    activation = np.exp(-0.5 * ((t[:, 1] - t[:, 1].min()) / 0.075) ** 2)
    return {
        "gum_ids": ids[keep],
        "gum_weights": weight[keep].astype(np.float32),
        "tongue_ids": lingual,
        "tongue_falloff": activation,
        "root_ids": root,
    }


def action(states, model, params):
    fraction, softness, mount = params
    out = states.copy()
    upper, lower = rows(out)
    stats = enforce(upper, lower, fraction, softness)
    tr = np.concatenate(rows(out), axis=1) - np.concatenate(rows(states), axis=1)
    root = tr[:, np.arange(32)[:, None], model["root_ids"], 2].mean(-1)
    move = (root @ model["gum_weights"].T) * mount
    out[:, model["gum_ids"], 2] += move
    # Retract the artistic tongue tip relative to the actual lower incisors.
    ids = model["tongue_ids"]
    tip = out[:, ids, 1].min(1)
    incisor = lower[..., 1][:, [7, 15]]
    amount = (incisor.max((1, 2)) - tip + 0.0015).clip(0, 0.035)
    out[:, ids, 1] += amount[:, None] * model["tongue_falloff"]
    stats.update(
        gum_motion=float(np.abs(move).max()),
        tongue_motion=float(amount.max()),
        parameters=list(map(float, params)),
    )
    return out, stats


def features(v):
    u, l = rows(v)
    both = np.concatenate([u, l], 1)
    width = np.ptp(both[0, :, :, 0])
    depth = np.ptp(both[0, :, :, 1])
    height = np.ptp(both[0, :, :, 2])
    span = np.ptp(both[0], axis=1)
    z = u[0, :, :, 2].min(1) - l[0, :, :, 2].max(1)
    return np.array(
        [
            width,
            depth,
            height,
            width / depth,
            span[:, 2].mean(),
            z.mean(),
            z.min(),
            z.std(),
            np.ptp(u[0, :, :, 2].min(1)),
            np.ptp(l[0, :, :, 2].max(1)),
            np.linalg.norm(l[3] - l[0], axis=2).mean(),
            np.ptp(u[0, [7, 15], :, 0]),
        ]
    )


def wall_clearance(states, faces):
    """Keep the inner lip wall in front of the exposed incisor surfaces."""
    from .lip_contact import constraints

    teeth = faces[2976:3552]
    edges = np.column_stack([teeth.ravel(), np.roll(teeth, 1, axis=1).ravel()])
    keys, count = np.unique(np.sort(edges, axis=1), axis=0, return_counts=True)
    level = np.full(656, 100)
    level[keys[count == 1]] = 0
    i, j = edges.T
    for _ in range(3):
        np.minimum.at(level, i, level[j] + 1)
    distal = teeth[level[teeth].min(1) >= 3]
    crown = np.vstack([distal[:, :3], distal[:, [0, 2, 3]]]) + 2996
    # This 28-face strip is the original internal lip return on the pinned mesh.
    strip = faces[2880:2908]
    wall = np.vstack([strip[:, :3], strip[:, [0, 2, 3]]])
    ids = np.unique(wall)
    step = np.zeros(len(ids))
    minimum = 1.0
    for state in states:
        projected = state[:, [0, 2, 1]]
        for row in (crown, crown + 656):
            index, coef = constraints(projected, row, wall)
            gaps = (projected[index, 2] * coef).sum(1)
            minimum = min(minimum, float(gaps.min(initial=1.0)))
            needed = 0.00045 - gaps
            active = needed > 0
            if not active.any():
                continue
            # Preserve the same displacement through all poses. Every lip
            # vertex of a colliding pair receives its required clearance.
            index = index[active]
            local = index < 2924
            np.maximum.at(
                step,
                np.searchsorted(ids, index[local]),
                np.broadcast_to(needed[active, None], index.shape)[local],
            )
    if step.max() > 0.012:
        raise ValueError("Inner wall outside clearance range")
    # Spread the local adjustment to one-ring neighbors to avoid a crease.
    edges = np.column_stack([strip.ravel(), np.roll(strip, 1, axis=1).ravel()])
    src, dst = np.searchsorted(ids, edges.T)
    np.maximum.at(step, dst, 0.4 * step[src])
    states[:, ids, 1] -= step[None]
    return {"prior_gap": minimum, "max_shift": float(step.max())}


def assemble(v, parts, faces, reference, model):
    import hashlib

    from .mesh_io import global_faces
    from .transfer import margins

    if (
        hashlib.sha256(faces.astype("<i8").tobytes()).hexdigest()
        != "d0660eed32f21457f10db6093fd5bd7eb6a10ac07810a2ea12498c9a200145ec"
    ):
        raise ValueError("Wrong dental topology")
    ids = global_faces(parts, faces)
    x = ((features(v) - model["dental_mean"]) / model["dental_scale"]).clip(-3, 3)
    logits = np.r_[x, 1.0] @ model["dental_weights"]
    for rank, index in enumerate(np.argsort(-logits)):
        params = model["dental_actions"][index]
        try:
            out, report = action(v, model, params)
        except ValueError:
            continue
        # Do not relax the tooth separation. Limit only the soft tissue
        # correction in poses with a narrow orientation margin.
        gum = out[:, model["gum_ids"]].copy()
        start = v[:, model["gum_ids"]]
        for strength in (1.0, 0.75, 0.5, 0.25, 0.125, 0.0625):
            if strength < 1.0:
                out[:, model["gum_ids"]] = start + strength * (gum - start)
            dot = margins(out, ids, reference)
            if (
                np.isfinite(dot).all()
                and dot.min() > 0.02
                and np.abs(out).max() <= 1.005
            ):
                candidate = out.copy()
                try:
                    report["inner_wall"] = wall_clearance(candidate, faces)
                except ValueError:
                    continue
                dot = margins(candidate, ids, reference)
                if (
                    not np.isfinite(dot).all()
                    or dot.min() <= 0.02
                    or np.abs(candidate).max() > 1.005
                ):
                    continue
                out = candidate
                report.update(
                    policy_rank=rank, policy_action=int(index), gum_strength=strength
                )
                report["gum_motion"] *= strength
                return out, report, float(dot.min())
    raise ValueError("No legal pairwise dental action")


def package():
    from .portable import HEAD
    from .transfer import BASE, read_model

    dest = BASE / "dental"
    for fold in ("six", "without_inspector", "without_sam"):
        src = BASE / "landmarks/oral" / fold
        out = dest / fold
        out.mkdir(exist_ok=True)
        model = read_model(src / "anatomy.npz", HEAD)
        with np.load(dest / "policy.npz", allow_pickle=False) as z:
            np.savez(out / "anatomy.npz", **model, **dict(z))


if __name__ == "__main__":
    package()
