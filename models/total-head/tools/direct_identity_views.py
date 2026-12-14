"""Sample approved Gabby production controls with camera variation and full paired states."""

import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True
import direct_native_views as capture

rig = capture.rig
src = capture.src
scene = capture.scene
src.BLINK_SCALE = 0.012
STABLE = "--stable" in sys.argv
OUT = capture.root / "runs/direct" / ("identity_clean" if STABLE else "identity_views")
OUT.mkdir(exist_ok=True, parents=True)


def setup(params):
    width, height, depth, lower, upper, ear_size, ear_shift, ear_height = params
    for name in ("FK-Head", "STR-Head", "STR-TIP-Head", "Ear.L", "Ear.R"):
        rig.pose.bones[name].scale = (1, 1, 1)
        rig.pose.bones[name].location = (0, 0, 0)
    rig.pose.bones["FK-Head"].scale = (width, height, depth)
    rig.pose.bones["STR-Head"].scale = (lower, 1.0, lower)
    rig.pose.bones["STR-TIP-Head"].scale = (upper, 1.0, upper)
    bpy.context.view_layer.update()
    for side, sign in (("L", 1), ("R", -1)):
        rig.pose.bones["Ear." + side].scale = (ear_size,) * 3
        src.set_world_offset(rig, "Ear." + side, (sign * ear_shift, 0, ear_height))
    bpy.context.view_layer.update()


def surface_test(v):
    with np.load(capture.mid / "pack.npz") as z:
        f = z["faces"][:2816]
        ref = z["vertices"][0]

    def direction(x):
        a, b, c, d = x[f].transpose(1, 0, 2)
        n = np.cross(c - a, d - b)
        return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)

    return float((direction(ref) * direction(v)).sum(-1).min())


def stable_params(index):
    # Reject unsafe ear-root configurations before admitting a training pair.
    for attempt in range(32):
        rng = np.random.default_rng(817992 + index * 73 + attempt)
        w = rng.uniform(0.56, 1.01)
        h = rng.uniform(1.0, 1.38)
        params = np.array(
            [
                w,
                h,
                rng.uniform(0.82, 1.0),
                rng.uniform(0.89, 1.01),
                rng.uniform(0.92, 1.04),
                rng.uniform(0.93, 1.01),
                rng.uniform(-0.002, 0.004),
                rng.uniform(-0.006, 0.006),
            ]
        )
        pose = rng.uniform(
            [-0.011, -0.014, -0.005, -0.005, -0.014, -0.004, 0.19, 0.66],
            [0.011, 0.013, 0.015, 0.015, 0.014, 0.004, 0.32, 0.94],
        )
        setup(params)
        neutral = capture.sample(pose)
        if neutral is not None and surface_test(neutral) > 0.1:
            return params, pose
    raise ValueError(f"No valid ear pose for pair {index}")


def render(i, params, pose, angle, action, background, hair):
    key = f"frame_{i:04}"
    dst = OUT / (key + ".npz")
    if dst.exists() and (OUT / (key + ".png")).exists():
        with np.load(dst, allow_pickle=False) as z:
            if (
                not np.allclose(z["shape"], params)
                or not np.allclose(z["settings"], pose)
                or int(z["action"]) != action
            ):
                raise ValueError("Capture configuration has changed")
        return
    setup(params)
    bpy.data.objects["GEO-Hair"].hide_render = not hair
    if i % 2:
        with np.load(OUT / f"frame_{i - 1:04}.npz") as pair:
            vs, center, scale = pair["vertices"], pair["center"], float(pair["scale"])
    else:
        states = []
        for c in range(8):
            target = capture.sample(pose, c)
            if target is None:
                raise ValueError(f"Changed native ordering: {i}/{c}")
            states.append(target)
        vs = np.stack(states) * capture.scale + capture.center3
        neutral = vs[0]
        center = (neutral.min(0) + neutral.max(0)) / 2
        scale = float(np.abs(vs - center).max())
        vs = (vs - center) / scale
    if not np.isfinite(vs).all() or np.abs(vs[:, :2818] - vs[0, :2818]).max() > 2e-5:
        raise ValueError(f"Pose leakage to static skin: {i}")
    capture.cam.data.ortho_scale = scale * 2.45
    bg = next(node for node in scene.world.node_tree.nodes if node.type == "BACKGROUND")
    bg.inputs["Color"].default_value = (*background, 1.0)
    actual = (
        capture.sample(pose, action) * capture.scale + capture.center3 - center
    ) / scale
    if not np.allclose(actual, vs[action], atol=3e-6):
        raise ValueError("Capture control mismatch")
    src.picture(scene, capture.cam, Vector(center), angle, OUT / (key + ".png"))
    np.savez_compressed(
        dst,
        vertices=vs,
        center=center,
        scale=scale,
        settings=pose,
        shape=params,
        yaw=angle,
        action=action,
        hair=hair,
    )
    print("IDENTITY", i, action, np.ptp(vs[0, :2818], axis=0).round(3), flush=True)


def run(count):
    pair = None
    for i in range(count):
        rng = np.random.default_rng(51437 + i // 2)
        w = rng.uniform(0.73, 1.08)
        params = np.array(
            [
                w,
                rng.uniform(0.95, 1.34),
                w * rng.uniform(0.90, 1.10),
                rng.uniform(0.88, 1.08),
                rng.uniform(0.92, 1.12),
                rng.uniform(0.72, 1.04),
                rng.uniform(-0.012, 0.006),
                rng.uniform(-0.024, 0.024),
            ]
        )
        pose = rng.uniform(
            [-0.012, -0.013, -0.006, -0.006, -0.012, -0.005, 0.18, 0.74],
            [0.012, 0.014, 0.012, 0.012, 0.013, 0.005, 0.34, 1.03],
        )
        angle = 0 if i % 2 == 0 else rng.choice([-1, 1]) * rng.uniform(14, 38)
        action = 0 if i % 2 == 0 else (1, 2, 5, 6, 7)[(i // 2) % 5]
        hair = i % 5 in (0, 3) and i >= 4
        if STABLE:
            if not i % 2:
                pair = stable_params(i // 2)
            params, pose = pair
            rng = np.random.default_rng(84411 + i)
            hair = rng.uniform() < 0.55
            angle = (
                rng.uniform(-5, 5)
                if i % 2 == 0
                else rng.choice([-1, 1]) * rng.uniform(12, 35)
            )
            if (i // 2) % 4 == 0:
                action = 0 if i % 2 else (1, 2, 5, 6, 7)[(i // 2) % 5]
        render(
            i,
            params,
            pose,
            float(angle),
            int(action),
            rng.uniform(0.05, 0.65, 3),
            hair,
        )
    record = {
        "source": capture.meta["source_sha256"],
        "license": capture.meta["license"],
        "credit": capture.meta["credit"],
        "source_url": capture.meta["source_url"],
        "parts": capture.meta["parts"],
        "count": count,
        "changes": "Head and ear production rig scales, native facial activation and camera sampling, normalized per setting. No independent characters.",
    }
    (OUT / "capture.json").write_text(json.dumps(record, indent=2), encoding="utf8")


if __name__ == "__main__":
    run(int(sys.argv[-1]))
