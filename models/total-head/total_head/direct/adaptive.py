"""Materialize closed quad-strip choices on every control of a decoded head."""

import json
from pathlib import Path

import numpy as np

from .mesh_io import validate_prediction
from .ring_policy import SOURCE, fingerprint, select, split_plan

WEIGHTS = Path(__file__).resolve().parents[2] / "runs/direct/ring_policy/best.json"


def topology(faces, n):
    mask = faces[:, 3] >= 0
    directed = np.concatenate(
        [
            faces[:, :2],
            faces[:, 1:3],
            faces[mask, 2:],
            faces[mask][:, [3, 0]],
            faces[~mask][:, [2, 0]],
        ]
    )
    unique, multiplicity = np.unique(
        np.sort(directed, axis=1), axis=0, return_counts=True
    )
    if multiplicity.max() > 2 or len(np.unique(directed, axis=0)) != len(directed):
        raise ValueError("Invalid incidence or winding")
    return (
        unique[multiplicity == 1],
        np.bincount(unique.ravel(), minlength=n),
        n - len(unique) + len(faces),
    )


def check_incidence(source, refined, n, added):
    a, x, e = topology(source, n)
    b, y, f = topology(refined, n + added)
    if (
        e != f
        or not np.array_equal(a, b)
        or not np.array_equal(x, y[:n])
        or not (y[n:] == 4).all()
    ):
        raise ValueError(
            "Strip changed boundary, original valence or Euler characteristic"
        )
    return {"boundary_edges": len(a), "euler": int(e), "new_regular_vertices": added}


def signed_area(uv):
    x, y = uv.astype(np.float64).transpose(2, 0, 1)
    return 0.5 * (x * np.roll(y, -1, axis=1) - y * np.roll(x, -1, axis=1)).sum(1)


def check_orientation(v, old, left, right):
    def direction(q):
        a, b, c, d = [v[:, idx] for idx in q.T]
        normal = np.cross(c - a, d - b)
        scale = np.linalg.norm(normal, axis=-1, keepdims=True)
        if (scale < 1.0e-12).any():
            raise ValueError("Collapsed edit")
        return normal / scale

    original = direction(old)
    minimum = min(
        float((direction(child) * original).sum(-1).min()) for child in (left, right)
    )
    if not minimum > 0:
        raise ValueError("Reversed child faces")
    return minimum


def refine(meta, controls, faces, regions, policy, pose=0):
    if (
        meta.get("source_sha256") != SOURCE
        or policy.get("source") != SOURCE
        or "ring_policy" in meta
        or len(controls) != 12
        or regions is None
    ):
        raise ValueError("Expected an unmodified Vincent globe prediction")
    _, n, m = meta["parts"][0]
    uv = meta["_uv"]
    if not validate_prediction(meta, controls[pose], faces, regions, pose, controls)[3]:
        raise ValueError("Input assembly outside mesh budget")
    if uv.shape != (*faces.shape, 2) or not np.isfinite(uv).all():
        raise ValueError("Missing UV data")
    # Use Python scalars during planning, including double precision UV areas.
    flat = faces.ravel().tolist()
    corners = uv.ravel().tolist()
    used, groups = select(
        policy, controls.ravel().tolist(), flat, corners, meta["parts"]
    )
    edges, children = split_plan(flat, corners, m, used, n)
    added = len(edges)
    plan = {
        "step": policy["step"],
        "selections": groups,
        "added": added,
        "parents": [k for k, *_ in children],
        "edge_ids": edges,
        "base_digest": policy["faces"],
    }
    result = meta.copy()
    result["ring_policy"] = plan
    if "separation" in meta:
        result["changes"] += " Shared clearance for eye pairs and tooth rows."
    if not added:
        return result, controls, faces, regions
    orig = np.array(plan["parents"])
    ids = np.asarray(edges)
    # Skin is first. Never change local indices of another part.
    new = np.concatenate(
        [controls[:, :n], controls[:, ids].mean(2), controls[:, n:]], axis=1
    )
    weights = np.concatenate([regions, regions[ids].mean(1)])
    f = np.insert(faces, m, np.asarray([r for _, _, r, _, _ in children]), axis=0)
    f[orig] = [l for _, l, _, _, _ in children]
    mapped = np.insert(uv, m, np.asarray([r for _, _, _, _, r in children]), axis=0)
    mapped[orig] = [l for _, _, _, l, _ in children]
    old = signed_area(uv[orig])
    a, b = signed_area(mapped[orig]), signed_area(mapped[m : m + added])
    delta = np.abs(a + b - old)
    if (old * a <= 0).any() or (old * b <= 0).any() or delta.max() > 1.0e-7:
        raise ValueError("UV orientation or area drift")
    plan["uv_max_area_error"] = float(delta.max())
    plan["min_child_dot"] = check_orientation(
        new, faces[orig], f[orig], f[m : m + added]
    )
    plan.update(check_incidence(faces[:m], f[: m + added], n, added))
    plan["digest"] = fingerprint(f.ravel().tolist())
    result["parts"] = [["Skin", n + added, m + added], *meta["parts"][1:]]
    result["_uv"] = mapped
    result["changes"] += (
        " Conditional closed quad loops interpolated across all keys, regions and per-face UV charts."
    )
    if not validate_prediction(result, new[pose], f, weights, pose, new)[3]:
        raise ValueError("Edited mesh exceeds budget")
    return result, new, f, weights


def decode_export(path, meta, controls, faces, regions, pose, weights):
    from .mesh_io import export

    if weights is not None:
        policy = json.loads(weights.read_text(encoding="utf8"))
        meta, controls, faces, regions = refine(
            meta, controls, faces, regions, policy, pose
        )
    export(path, meta, controls[pose], faces, regions, pose, controls)
