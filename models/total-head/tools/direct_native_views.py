"""Sample real Gabby rig settings, never bake or modify the original .blend."""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

root = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(root.parent / "rig-graph-head/runs/sheet-eye-intake"))
import gabby_intake as src

scene, cam, center = src.setup()
src.freeze_resolution()
rig = bpy.data.objects["RIG-gabby"]
out = root / "runs/direct/native_views"
out.mkdir(exist_ok=True, parents=True)
scene.render.resolution_x = scene.render.resolution_y = 336
scene.cycles.samples = 5
scene.render.threads = 8
scene.render.use_persistent_data = True
for side in "LR":
    obj = bpy.data.objects["CUR-eyelash." + side]
    for mod in obj.modifiers:
        if mod.type == "SUBSURF":
            mod.show_viewport = False

mid = root / "runs/direct/gabby_mid"
meta = json.loads((mid / "source.json").read_text())
with np.load(mid / "native.npz", allow_pickle=False) as z:
    base = z["vertices"][0]
    faces = z["faces"]
    ids = {k: np.arange(*v) for k, v in zip(z["names"], z["ranges"], strict=True)}
brows = ids["GEO-Eyebrows"]
order = np.concatenate(
    [
        ids["GEO-Head"],
        ids["GEO-Nose"],
        brows[base[brows, 0] > 0],
        brows[base[brows, 0] < 0],
        ids["GEO-Freckles"],
        ids["CUR-eye_white.L"],
        ids["CUR-eye_white.R"],
        ids["CUR-eyelash.L"],
        ids["CUR-eyelash.R"],
        ids["CUR-mouth"],
    ]
)
with np.load(mid / "pack.npz", allow_pickle=False) as z:
    expected = z["vertices"][0]
center3 = np.asarray(meta["center"], np.float32)
scale = np.float32(meta["scale"])
if not np.allclose((base[order] - center3) / scale, expected, atol=2e-6):
    raise ValueError("Native ordering does not match joint decoder")


def sample(u, control=0):
    spacing, eye_z, brow_l, brow_r, mouth_z, mouth_x, mouth_height, eye_height = u
    for name in ("ROOT-Mouth", "ROOT-Eye.L", "ROOT-Eye.R"):
        rig.pose.bones[name].location = (0, 0, 0)
    offsets = src.NEUTRAL.copy()
    if control == 5:
        mouth_height = 1.25
    if control in (6, 7):
        offsets["Hook_Mouth." + "LR"[control - 6]] = 0.0, 0.0, 0.004
    src.set_pose(rig, offsets, src.NEUTRAL_SCALES)
    for side, dx, dz in (("L", spacing, brow_l), ("R", -spacing, brow_r)):
        src.set_world_offset(rig, "ROOT-Eye." + side, (dx, 0, eye_z))
        raise_brow = 0.018 if control == (3 if side == "L" else 4) else 0.0
        src.set_world_offset(
            rig, "Eyebrow_Master." + side, (dx, 0, eye_z + dz + raise_brow)
        )
        rig.pose.bones["ROOT-Eye." + side].scale.y = eye_height
    src.set_world_offset(rig, "ROOT-Mouth", (mouth_x, 0, mouth_z))
    rig.pose.bones["ROOT-Mouth"].scale.y = mouth_height
    bpy.context.view_layer.update()
    if control in (1, 2):
        src.use_eye_hooks(rig, "LR"[control - 1])
    v, f, *_ = src.pack_neutral(src.snapshot())
    if (
        not np.array_equal(f, faces)
        or v.shape != base.shape
        or not np.isfinite(v).all()
    ):
        return None
    return (v[order] - center3) / scale


def run(count):
    accepted = 0
    for seed in range(count * 10):
        rng = np.random.default_rng(seed + 1729)
        u = rng.uniform(
            [-0.014, -0.014, -0.008, -0.008, -0.017, -0.009, 0.18, 0.64],
            [0.016, 0.016, 0.018, 0.018, 0.017, 0.009, 0.37, 1.06],
        )
        v = sample(u)
        if v is None:
            continue
        name = f"frame_{accepted:04d}"
        a = float(rng.uniform(-22, 22)) if accepted % 4 else 0.0
        dest = out / (name + ".png")
        packet = out / (name + ".npz")
        if not (packet.exists() and dest.exists()):
            src.picture(scene, cam, center, a, dest)
            np.savez_compressed(packet, vertices=v, settings=u, yaw=a, seed=seed)
        else:
            with np.load(packet, allow_pickle=False) as z:
                if not np.array_equal(z["settings"], u) or not np.allclose(
                    z["vertices"], v, atol=1e-5
                ):
                    raise ValueError("Stale capture")
        print("CAPTURE", accepted, seed, np.abs(v - expected).max(), flush=True)
        accepted += 1
        if accepted == count:
            return
    raise ValueError(f"Only {accepted} stable samples")


def control_views(count):
    target = out / "controls"
    target.mkdir(exist_ok=True)
    for i in range(count):
        key = f"frame_{i:04d}"
        with np.load(out / (key + ".npz"), allow_pickle=False) as z:
            u = z["settings"]
            a = float(z["yaw"])
            neutral = z["vertices"]
        file = target / (key + ".npz")
        if file.exists():
            continue
        states = [neutral]
        action = 1 + i % 2
        for channel in range(1, 5):
            v = sample(u, channel)
            if v is None:
                raise ValueError(f"Unstable native ordering {i} {channel}")
            states.append(v)
            if channel == action:
                src.picture(scene, cam, center, a, target / (key + ".png"))
        np.savez_compressed(file, vertices=np.stack(states), action=action, settings=u)
        print("CONTROLS", i, flush=True)


def inspect_mouth():
    with np.load(out / "frame_0000.npz") as z:
        for action in range(5, 8):
            v = sample(z["settings"], action)
            x, t, _ = src.snapshot()["CUR-mouth"]
            print(
                "NATIVE",
                action,
                v is not None,
                len(x),
                len(t),
                np.ptp(x, axis=0),
                np.round(x[x[:, 0].argmax()], 4),
                np.round(x[x[:, 0].argmin()], 4),
            )


def facial_views(count):
    target = out / "facial"
    target.mkdir(exist_ok=True)
    src.BLINK_SCALE = 0.012
    for i in range(count):
        key = f"frame_{i:04d}"
        file = target / (key + ".npz")
        if file.exists():
            continue
        with np.load(out / (key + ".npz"), allow_pickle=False) as z:
            u = z["settings"]
            a = float(z["yaw"])
        with np.load(out / "controls" / (key + ".npz"), allow_pickle=False) as z:
            states = list(z["vertices"])
        action = 5 + i % 3
        for channel in (1, 2, 5, 6, 7):
            v = sample(u, channel)
            if v is None:
                raise ValueError(f"Unstable facial correspondence {i} {channel}")
            if channel < 3:
                states[channel] = v
            else:
                states.append(v)
            if channel == action:
                src.picture(scene, cam, center, a, target / (key + ".png"))
        np.savez_compressed(file, vertices=np.stack(states), action=action, settings=u)
        print("FACIAL", i, flush=True)


def closure_views(count):
    target = out / "closed"
    target.mkdir(exist_ok=True)
    src.BLINK_SCALE = 0.012
    for i in range(count):
        key = f"frame_{i:04d}"
        packet = target / (key + ".npz")
        if packet.exists():
            continue
        with np.load(out / (key + ".npz"), allow_pickle=False) as z:
            u = z["settings"]
            a = float(z["yaw"])
        action = 1 + i % 2
        v = sample(u, action)
        if v is None:
            raise ValueError(f"Unstable closure {i}")
        src.picture(scene, cam, center, a, target / (key + ".png"))
        np.savez_compressed(packet, vertices=v, action=action, settings=u)
        print("CLOSED", i, flush=True)


def fresh_views(count):
    target = out / "fresh"
    src.BLINK_SCALE = 0.012
    for d in [target, target / "closed", target / "facial"]:
        d.mkdir(exist_ok=True)
    for i in range(count):
        seed = 349507 + i
        rng = np.random.default_rng(seed)
        u = rng.uniform(
            [-0.014, -0.014, -0.008, -0.008, -0.017, -0.009, 0.18, 0.64],
            [0.016, 0.016, 0.018, 0.018, 0.017, 0.009, 0.37, 1.06],
        )
        angle = float(rng.uniform(-22, 22)) if i % 4 else 0.0
        key = f"frame_{i:04d}"
        states = []
        for channel in range(8):
            state = sample(u, channel)
            if state is None:
                raise ValueError(f"Topology mismatch on reserved control {i} {channel}")
            states.append(state)
            dest = {
                0: target,
                1 + i % 2: target / "closed",
                5 + i % 3: target / "facial",
            }.get(channel)
            if dest:
                src.picture(scene, cam, center, angle, dest / (key + ".png"))
        np.savez_compressed(
            target / "facial" / (key + ".npz"),
            vertices=np.stack(states),
            action=5 + i % 3,
            settings=u,
            yaw=angle,
            seed=seed,
        )
        print("FRESH", i, flush=True)


if __name__ != "__main__":
    pass
elif "--fresh" in sys.argv:
    fresh_views(int(sys.argv[-1]))
elif "--closed" in sys.argv:
    closure_views(int(sys.argv[-1]))
elif "--facial" in sys.argv:
    facial_views(int(sys.argv[-1]))
elif "--inspect" in sys.argv:
    inspect_mouth()
elif "--controls" in sys.argv:
    control_views(int(sys.argv[-1]))
else:
    run(int(sys.argv[-1]))
