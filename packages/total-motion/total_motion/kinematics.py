from hashlib import sha256
from pathlib import Path

import numpy as np
from total_core import evaluate_poses

from .clip import _load_clip, _numbers, _publish_candidate
from .provenance import Catalog, fields, label, parse


def _rest_world(data):
    pose = data["rest"]
    world, _ = evaluate_poses(
        data["skeleton"]["parents"], [pose["translation_m"]], [pose["rotation_xyzw"]]
    )
    return world[0]


def _world_dict(world):
    return {"translation_m": world[..., :3].tolist(), "rotation_xyzw": world[..., 3:].tolist()}


def fk(clip: str | Path, *, catalog: str | Path) -> dict:
    data, report = _load_clip(clip, Catalog(catalog))
    world, _ = evaluate_poses(data["skeleton"]["parents"], **data["local"])
    return {
        "schema": "total.motion.world/1",
        "validation": report,
        "skeleton": data["skeleton"],
        "axes": data["axes"],
        "time_s": data["time_s"],
        "rest_world": _world_dict(_rest_world(data)),
        "world": _world_dict(world),
    }


def ik(clip: str | Path, *, targets: str | Path, catalog: str | Path, out: str | Path) -> dict:
    data, report = _load_clip(clip, Catalog(catalog))
    raw = Path(targets).read_bytes()
    plan = parse(raw)
    fields(plan, "schema", "time_s", "limbs")
    limbs = plan["limbs"]
    if plan["schema"] != "total.motion.targets/1" or not isinstance(limbs, list) or not limbs:
        raise ValueError("expected a nonempty limb target set")
    frames = len(data["time_s"])
    times = _numbers(plan["time_s"], (frames,), "time_s")
    if not np.array_equal(times, data["time_s"]):
        raise ValueError("IK timeline must match clip")
    joints = {name: i for i, name in enumerate(data["skeleton"]["names"])}
    chains = []
    goals = []
    for limb in limbs:
        fields(limb, "chain", "target_m", "pole_m")
        chain = limb["chain"]
        if not isinstance(chain, list) or len(chain) != 3 or any(label(n) not in joints for n in chain):
            raise ValueError("expected three existing joints per chain")
        chains.append([joints[n] for n in chain])
        goals.append(np.concatenate([
            _numbers(limb[key], (frames, 3), key) for key in ("target_m", "pole_m")
        ], axis=1))
    goals = np.stack(goals, axis=1)
    world, solved = evaluate_poses(data["skeleton"]["parents"], **data["local"], chains=chains, goals=goals)
    errors = np.linalg.norm(world[:, [c[2] for c in chains], :3] - goals[:, :, :3], axis=2)
    if not np.isfinite(errors).all() or errors.max() > 0.001:
        raise ValueError("IK failed endpoint verification")
    changed = sorted({i for chain in chains for i in chain})
    for local, rotations in zip(data["local"]["rotation_xyzw"], solved, strict=True):
        for joint in changed:
            local[joint] = rotations[joint].tolist()
    data["source"] = {"format": "total.motion.ik", "version": "1"}
    return _publish_candidate(data, out, {
        "schema": "total.motion.ik/1",
        "source_sha256": report["clip_sha256"],
        "source_approval": report,
        "targets_sha256": sha256(raw).hexdigest(),
        "max_error_m": float(errors.max()),
        "limbs": [
            {"chain": limb["chain"], "max_error_m": float(error)}
            for limb, error in zip(limbs, errors.max(axis=0), strict=True)
        ],
    })
