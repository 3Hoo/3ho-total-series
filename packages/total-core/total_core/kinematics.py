"""Rigid local-to-world evaluation and independent limb constraints in metres."""

import numpy as np


def evaluate_poses(parents, translation_m, rotation_xyzw, *, chains=(), goals=None):
    from ._glb import evaluate

    t = np.asarray(translation_m, dtype=np.float64)
    q = np.asarray(rotation_xyzw, dtype=np.float64)
    if t.ndim != 3 or t.shape[1:] != (len(parents), 3) or q.shape != (*t.shape[:2], 4):
        raise ValueError("expected frame × joint × 3/4 local transforms")
    targets = b""
    if len(chains) or goals is not None:
        values = np.asarray(goals, dtype=np.float64)
        if values.shape != (len(t), len(chains), 6):
            raise ValueError("expected frame × chain × 6 targets and poles")
        targets = values.tobytes()
    if any(isinstance(i, (bool, np.bool_)) for i in parents) or any(
        isinstance(i, (bool, np.bool_)) for chain in chains for i in chain
    ):
        raise ValueError("expected integer joint indices")
    poses = np.concatenate((t, q), axis=2)
    try:
        world, solved = evaluate(parents, poses.tobytes(), chains, targets)
    except (TypeError, OverflowError) as exc:
        raise ValueError("invalid joint indices") from exc
    return (
        np.frombuffer(world, dtype=np.float64).reshape(poses.shape),
        np.frombuffer(solved, dtype=np.float64).reshape(q.shape) if solved else None,
    )
