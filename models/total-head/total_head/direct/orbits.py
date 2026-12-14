"""Fit the neutral iris aspect from the admitted rig fold, then constrain local deformation."""

import json
from pathlib import Path

import numpy as np

from .mesh_io import global_faces
from .ring_policy import SOURCE, fingerprint

DIRECT = Path(__file__).resolve().parents[2] / "runs/direct"


def ratio(points):
    span = np.ptp(points, axis=-2)
    if np.any(span[..., 2] < 1.0e-6):
        raise ValueError("Collapsed cornea")
    return span[..., 0] / span[..., 2]


def fit(root, policy):
    folder = DIRECT / "vincent"
    meta = json.loads((folder / "source.json").read_text(encoding="utf8"))
    if (
        policy["source"] != SOURCE
        or meta["source_sha256"] != SOURCE
        or max(policy["train"]) >= 72
    ):
        raise ValueError("Wrong source")
    with np.load(folder / "topology.npz", allow_pickle=False) as z:
        f = z["faces"]
        if fingerprint(f.ravel().tolist()) != policy["faces"]:
            raise ValueError("Unexpected connectivity")
        material = z["material"]
    regions = []
    i = j = 0
    for name, n, m in meta["parts"]:
        if name in {"Cornea.L", "Cornea.R"}:
            corners = f[j : j + m][material[j : j + m] > 0]
            ids = np.unique(corners[corners >= 0]) + i
            if len(ids) != 81:
                raise ValueError(name)
            regions.append(ids.tolist())
        i += n
        j += m
    rows = []
    for k in policy["train"]:
        with np.load(folder / "controls" / f"rig_{k:03d}.npz") as z:
            rows.append(ratio(z["vertices"][0][regions]))
    target = float(np.exp(np.median(np.log(np.stack(rows)))))
    # Prefer confident actions, retaining at least 95% of attainable validation reward.
    from .ring_policy import probability

    dev = []
    for j in range(72, 84):
        data = json.loads((root / f"rig_{j:03d}.json").read_text(encoding="utf8"))
        if data["header"]["faces"] != policy["faces"]:
            raise ValueError("Incompatible reward table")
        dev.extend(
            (probability(policy["weights"], r["x"]), r["reward"])
            for r in data["rows"]
            if r["valid"] and r["deviation"] <= policy["max_deviation"]
        )
    optimum = sum(max(0.0, gain) for _, gain in dev)
    options = []
    for tick in range(10, 20):
        retained = [gain for score, gain in dev if score > tick / 20]
        if retained and min(retained) > 0 and sum(retained) >= 0.95 * optimum:
            options.append((tick / 20, sum(retained) / optimum))
    if not options:
        raise ValueError("No reliable edit threshold")
    threshold, retention = max(options)
    result = {
        **policy,
        "iris_indices": regions,
        "reference_ratio": target,
        "threshold": threshold,
        "reward_fraction": retention,
    }
    (root / "assembly.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    result["clearance"] = True
    (root / "separated.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    result["bite"] = "local"
    (root / "local.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    result["bite"] = "crown"
    (root / "crown.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    print("Neutral iris aspect", target)
    return result


def warp(states, indices, target, strength):
    change = np.zeros_like(states)
    # Apply an area-preserving scaling at each centre. The falloff is shared
    # by the cornea, eyeball, lids and adjacent skin across the full control set.
    for ids in indices:
        cloud = states[0, ids]
        centre = cloud.mean(0)
        extent = np.ptp(cloud, axis=0)
        width, height = extent[0], extent[2]
        offset = states - centre
        weight = np.exp(
            -0.5
            * np.sum(
                (offset / np.array([width * 0.86, width * 1.25, height * 0.95])) ** 2,
                -1,
            )
        )
        amount = 0.5 * np.log(target / ratio(cloud)).clip(-0.6, 0.6) * strength
        change[:, :, 0] += weight * offset[:, :, 0] * np.expm1(amount)
        change[:, :, 2] += weight * offset[:, :, 2] * np.expm1(-amount)
    return states + change


def constrain(values, parts, faces, reference, policy, alpha):
    from .transfer import margins

    idx = global_faces(parts, faces)
    regions = policy["iris_indices"]
    target = policy["reference_ratio"]
    result = values
    previous = ratio(values[:, regions])
    step = 0.0
    if alpha > 0.0:
        for strength in (1.0, 0.75, 0.5, 0.25):
            attempt = warp(values, regions, target, alpha * strength)
            a = ratio(attempt[:, regions])
            if np.max(np.abs(attempt)) > 1.005:
                continue
            if (
                np.abs(np.log(a[0] / target)).mean()
                > np.abs(np.log(previous[0] / target)).mean()
            ):
                continue
            if margins(attempt, idx, reference).min() > 0.02:
                step = strength
                result = attempt
                break
    dot = margins(result, idx, reference)
    if np.any(dot <= 0) or not np.isfinite(dot).all():
        raise ValueError("Unsupported native eye pose")
    final = ratio(result[:, regions])
    return result, {
        "min_normal_dot": float(dot.min()),
        "orientation_outliers_by_control": (dot <= 0).sum(-1).tolist(),
        "orbit_adjustment": {
            "amount": step * alpha,
            "target": target,
            "before": previous.tolist(),
            "after": final.tolist(),
        },
    }


if __name__ == "__main__":
    root = DIRECT / "ring_policy"
    fit(root, json.loads((root / "best.json").read_text()))
