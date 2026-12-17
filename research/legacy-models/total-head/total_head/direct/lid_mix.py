"""Bilinear eyelid correctives. Shared by connected, split and numerical playback."""

import numpy as np


def masks(meta, faces, lid):
    if "tissue" not in meta:
        return None
    if meta["poses"][1:3] != ["Blink_L", "Blink_R"]:
        raise ValueError("Unexpected blink channels")
    _, n, m = meta["parts"][0]
    w = (lid[:n, :4].reshape(n, 2, 2).max(2) > 0.08).astype(np.float32)
    q = faces[:m]
    q = q[(q >= 0).all(1)]
    for strength in (1.0, 1.0, 0.66, 0.33):
        np.maximum.at(w, q, strength * w[q].max(1)[:, None])
    # At the nasal bridge, both eyes can influence the same vertex.
    return w / np.maximum(1.0, w.sum(1, keepdims=True))


def evaluate(states, controls, mask):
    controls = np.asarray(controls)
    pose = states[0] + np.einsum("k,kvc->vc", controls, states[1:] - states[0])
    if mask is not None:
        n = len(mask)
        delta = np.einsum("k,kvc->vc", controls[2:], states[3:, :n] - states[0, :n])
        pose[:n] -= (mask @ controls[:2])[:, None] * delta
    return pose


def install(obj, scene, meta, states, mask):
    """Generate pure multiplication drivers. No imports or callbacks in the .blend."""
    if mask is None:
        return
    poses = meta["poses"]
    for side in range(2):
        for k in range(3, len(poses)):
            delta = mask[:, side, None] * (states[0] - states[k])
            if not np.any(delta):
                continue
            key = obj.shape_key_add(
                name=f"Correct_{poses[side + 1]}_{poses[k]}", from_mix=False
            )
            key.data.foreach_set(
                "co", np.ascontiguousarray(states[0] + delta, dtype=np.float32).ravel()
            )
            driver = key.driver_add("value").driver
            driver.type = "SCRIPTED"
            for name, channel in zip(
                ("blink", "control"), (poses[side + 1], poses[k]), strict=True
            ):
                var = driver.variables.new()
                var.name = name
                var.type = "SINGLE_PROP"
                var.targets[0].id_type = "SCENE"
                var.targets[0].id = scene
                var.targets[0].data_path = f'["{channel}"]'
            driver.expression = "blink * control"


def compound(seed, count):
    rng = np.random.default_rng(seed)
    for i in range(count):
        c = rng.uniform(0.0, 1.0, 11)
        c[5:9] = 0.0
        c[5 + i % 2] = rng.uniform(0.0, 0.75)
        c[7 + (i // 2) % 2] = rng.uniform(0.0, 0.75)
        if i % 4 == 0:
            c[:2] = 1.0
        yield c
