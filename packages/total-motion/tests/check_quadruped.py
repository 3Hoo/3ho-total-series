"""Recheck the Labrador experiment against the source GLB independently of Blender."""

import json
from pathlib import Path

import numpy as np
from total_core import evaluate_poses, load_glb_motion

SOURCE = "730b08f874cac9703312a170268041507d1af570407efe570833070cb3d4f1d9"
FEET = ("frontToe.L", "frontToe.R", "rearToe.L", "rearToe.R")


def _stride(points, names):
    hips = points[:, names.index("hips")]
    axis = points[:, names.index("chest")] - hips
    size = np.linalg.norm(axis, axis=1, keepdims=True)
    if not np.isfinite(points).all() or np.any(size < 1e-6):
        raise ValueError("invalid skeleton")
    feet = points[:, [names.index(n) for n in FEET]]
    return np.einsum("fji,fi->fj", feet - hips[:, None], axis / size)


def _metrics(reference, result):
    centered = result - result.mean(axis=0)
    target = reference - reference.mean(axis=0)
    amp = np.linalg.norm(centered, axis=0)
    baseline = np.linalg.norm(target, axis=0)
    if np.any(np.minimum(amp, baseline) < 1e-6):
        raise ValueError("static foot")
    corr = (target * centered).sum(axis=0) / (amp * baseline)
    return {"correlation": corr.tolist(), "relative_amplitude": (amp / baseline).tolist()}


def _world(motion):
    world, _ = evaluate_poses(motion.parents, motion.translation_m, motion.rotation_xyzw)
    return world[..., :3] - world[:, :1, :3]


def check(directory):
    base = Path(directory)
    src = load_glb_motion(base / "dog.glb", animation_index=4, rate_hz=30, expected_sha256=SOURCE)
    if (src.animation_name != "walk" or src.parents[0] != -1 or len(src.names) != 30
            or len(src.time_s) != 21 or not np.allclose(src.time_s, np.arange(21) / 30)):
        raise ValueError("wrong source walk")
    run = load_glb_motion(base / "dog.glb", animation_index=2, rate_hz=120, expected_sha256=SOURCE)
    if (run.animation_name != "run" or run.names != src.names or run.parents != src.parents
            or len(run.time_s) != 46 or not np.allclose(run.time_s, np.arange(46) / 120)):
        raise ValueError("wrong source run")
    walk = _world(src)[np.arange(61) % 20]
    gallop = _world(run)[np.arange(91) * 4 % 45]
    feet = [src.names.index(n) for n in FEET]

    def evaluate(path, reference):
        motion = load_glb_motion(path)
        elapsed = motion.time_s - motion.time_s[0]
        if (motion.names != src.names or motion.parents != src.parents or len(elapsed) != len(reference)
                or not np.allclose(elapsed, np.arange(len(reference)) / 30, atol=4e-5, rtol=0)):
            raise ValueError("skeleton or relative sampling times differ")
        points = _world(motion)
        mm = 1000 * np.linalg.norm(points - reference, axis=2)
        return {"sha256": motion.sha256, "start_s": float(motion.time_s[0]),
                "mean_mm": float(mm[:, 1:].mean()), "feet_mean_mm": float(mm[:, feet].mean()),
                **_metrics(_stride(reference, src.names), _stride(points, src.names))}

    report = {"source": src.sha256, "foot_order": FEET}
    for view, stock, fitted, reference in (
        ("oblique", "direct", "pose", walk),
        ("side", "side_raw", "altpose", walk),
        ("run", "run_raw", "runpose", gallop),
    ):
        folder = base / stock
        order = [line.split()[1] for line in (folder / "motion.bvh").read_text().splitlines()
                 if line.strip().startswith(("ROOT ", "JOINT "))]
        if tuple(order) != src.names:
            raise ValueError("BVH joint order mismatch")
        prediction, = (folder / "pred").rglob("*_pose_pred.npy")
        positions = np.load(prediction, allow_pickle=False)
        if positions.shape != (len(reference), 150, 3):
            raise ValueError("expected padded custom rig positions")
        report[view] = {
            "position_correlation": _metrics(_stride(reference, src.names),
                                             _stride(positions[:, :30], src.names))["correlation"],
            "stock": evaluate(folder / "animated.glb", reference),
            "position_fit": evaluate(base / fitted / "animated.glb", reference),
        }
    for view, ablation in (("oblique", "matched"), ("side", "matchedside")):
        report[view]["changed_conditioning"] = evaluate(base / ablation / "animated.glb", walk)
    report["known_rotation_stock"] = evaluate(base / "oracledirect/animated.glb", walk)
    report["known_rotation_unmodified_orientation"] = evaluate(base / "oracledirect/known.glb", walk)
    return report


if __name__ == "__main__":
    import sys

    print(json.dumps(check(sys.argv[1]), indent=2, allow_nan=False))
