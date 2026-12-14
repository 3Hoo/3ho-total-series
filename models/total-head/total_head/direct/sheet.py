"""Image-driven metric fitting of the layered anime face, including the entire rig."""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.special import softmax

from .evidence import measure, source_mix
from .fiducials import screen_features
from .framing import scales
from .mesh_io import export, global_faces
from .portable import DINO, ENCODER, encode, weights
from .transfer import BASE, pool, slots

OUT = BASE / "anime_rig"


def points(v, parts):
    p = slots(v, parts)
    skin = p["Skin"]
    return np.array(
        [
            *(p[k].mean(0) for k in ("Eye.L", "Eye.R", "Brow.L", "Brow.R")),
            skin[1140],
            skin[1177],
            skin[1492],
            skin[865],
        ]
    )


def candidates(prediction, screen, metric, actions):
    """Mix paired 3D predictions and foreshortening-corrected visible measurements."""
    mesh = np.broadcast_to(
        prediction[:, None], (len(prediction), len(actions), 8, 3)
    ).copy()
    w, g, h = actions.T
    measured = screen[:, :2] * metric
    half = measured[:, 0, None] * 0.5
    eye = prediction[:, 0]
    lips = prediction[:, 5]
    position = eye[:, 0, None] + w * (half - eye[:, 0, None])
    mesh[:, :, 0, 0] = position
    mesh[:, :, 1, 0] = -position
    # The anchored orbital depth estimate is only an alternative policy action.
    depth = prediction[:, 2, 1] + 0.09
    mesh[:, :, :2, 1] += ((depth - eye[:, 1])[:, None] * g)[..., None]
    amount = (measured[:, 1] - eye[:, 2] + lips[:, 2])[:, None] * h
    mesh[:, :, :2, 2] += 0.6 * amount[..., None]
    mesh[:, :, 5:, 2] -= 0.4 * amount[..., None]
    return mesh


def descriptor(prediction, screen, metric):
    eye = prediction[:, 0]
    d = screen[:, :2] * metric
    return np.column_stack(
        [
            np.ones(len(eye)),
            screen[:, 5] / 3,
            screen[:, 6],
            eye[:, 0] * 3,
            eye[:, 1],
            (d[:, 0] * 0.5 - eye[:, 0]) * 6,
            (d[:, 1] - eye[:, 2] + prediction[:, 5, 2]) * 5,
            screen[:, 0] / 6,
        ]
    ).clip(-3, 3)


def propose(patch, model, stage="policy"):
    feature = pool(patch)
    mix = source_mix(feature, model["source_centers"], model["source_margin"].item())
    marks, conf, widths = measure(
        patch, model["old_w"] + mix * (model["w"] - model["old_w"])
    )
    # At oblique angles the two heat maps may select the same visible eye.
    # Retain their height, using the visible brow pair as a horizontal cue.
    recovered = False
    if (
        marks[0, 0] - marks[1, 0] < 0.55
        and marks[2, 0] - marks[3, 0] > 1.5
        and min(conf[2:4]) > 0.14
    ):
        marks[:2, 0] = marks[2:4, 0]
        recovered = True
    obs = screen_features(marks)
    if obs[0] < 0.55 or obs[1] < 1.5 or conf[[0, 1, 4]].min() < 0.10:
        raise ValueError("Unreliable eye or lip evidence; use a clearer frontal image")
    feature = np.r_[
        feature, ((obs - model["land_mean"]) / model["land_scale"]).clip(-3, 3)
    ]
    result = feature @ model["matrix"] + model["bias"]
    p = result[:24].reshape(1, 8, 3)
    scale = scales(obs[None], model)
    features = descriptor(p, obs[None], scale)
    probs = softmax(features @ model[stage], axis=1)[0]
    index = int(probs.argmax())
    targets = candidates(p, obs[None], scale, model["actions"])[0, index]
    rows = np.arange(24) + 0.5
    observed = float(np.interp(marks[:2, 1].mean(), rows, widths) * scale[0, 1] * 0.5)
    breadth = float(0.55 * result[-1] + 0.45 * observed)
    return (
        targets,
        breadth,
        {
            "policy_action": index,
            "brow_recovery": recovered,
            "policy_confidence": float(probs[index]),
            "screen_marks": marks.tolist(),
            "predicted_width": breadth,
            "landmarks": targets.tolist(),
        },
    )


def deform(a, parts, target, width, shape=None):
    """Shared monotone coordinate functions preserve the registration of all layers."""
    src = points(a[0], parts)
    half = np.clip(target[0, 0], 0.185, 0.5)
    edge = np.clip(width, half * 1.9, 1.0)
    dx = PchipInterpolator([0, src[0, 0], 0.933], [0, half, edge])
    # Preserve the native open boundaries. The chin need not be the neck cut.
    mouth = np.clip(target[5, 2], -0.725, -0.055)
    eye = np.clip(target[0, 2], mouth + 0.26, 0.42)
    brow = np.clip(target[2, 2], eye + 0.125, 0.69)
    nose = np.clip(target[4, 2], mouth + 0.10, eye - 0.10)
    chin = max(-1.0, mouth - np.clip(0.63 * (eye - mouth), 0.24, 0.37))
    if shape is not None:
        chin = np.clip(
            eye - shape[-3] * edge,
            max(-1.07, chin - 0.098, mouth - 0.427),
            min(chin + 0.07, mouth - 0.23),
        )
    dz = PchipInterpolator(
        [-1.0, src[5, 2], src[4, 2], src[0, 2], src[2, 2], 1.0],
        [chin, mouth, nose, eye, brow, 1.0],
    )
    # Fit a front-depth offset rather than extrapolating through thin layers.
    near = np.array([0, 2, 4, 5])
    shift = (target[near, 1] - src[near, 1]).clip(-0.21, 0.13)
    offset = PchipInterpolator(
        [src[5, 2], src[4, 2], src[0, 2], src[2, 2]], shift[[3, 2, 0, 1]]
    )
    x, y, z = a.transpose(2, 0, 1)
    out = np.empty_like(a)
    out[:, :, 0] = np.sign(x) * dx(abs(x))
    out[:, :, 2] = dz(z.clip(-1, 1)) + np.minimum(z + 1, 0)
    out[:, :, 1] = y + np.clip((0.48 - y) / 0.65, 0, 1) * offset(
        z.clip(src[5, 2], src[2, 2])
    )
    if shape is not None:
        from .contour import reshape

        out = reshape(a, out, parts, eye, edge, shape)
    return out


def triangles(parts, faces):
    q = global_faces(parts, faces)
    return np.vstack([q[:, :3], q[q[:, 3] != q[:, 0]][:, [0, 2, 3]]])


def directions(x, tri):
    a, b, c = tri.T
    n = np.cross(x[..., b, :] - x[..., a, :], x[..., c, :] - x[..., a, :])
    return n / np.linalg.norm(n, axis=-1, keepdims=True).clip(1e-12)


def project_lids(b, tri, reference, lid):
    """Keep the closed rim fixed and project its adjacent triangles against both references."""
    from .tissue import project

    neutral = directions(b[0], tri)
    boundary = np.flatnonzero(lid[:, :4].max(1) > 0)
    selected = np.isin(tri, boundary).any(1)
    near = np.unique(tri[selected])
    selected = np.isin(tri, near).any(1)
    q = tri[selected]
    faces = np.column_stack([q, q[:, 0]])
    a, c, d = q.T
    magnitude = np.linalg.norm(np.cross(b[0, c] - b[0, a], b[0, d] - b[0, a]), axis=1)
    guards = [
        (faces, ref[selected], np.full(len(q), 0.12), 0.03 * magnitude)
        for ref in (reference, neutral)
    ]
    change = 0.0
    for k in (1, 2):
        work = b[k].astype(float)
        for _ in range(32):
            for guard in guards:
                project(work, guard, 1)
                work[boundary] = b[k, boundary]
        change = max(change, float(abs(work - b[k]).max()))
        b[k] = work
    return change


def generate(patch, model, stage="policy", shape=None):
    target, width, report = propose(patch, model, stage)
    m = json.loads(model["meta"].item())
    a = model["controls"]
    f = model["faces"]
    tri = triangles(m["parts"], f)
    ref = directions(a[0], tri)
    goal = deform(a, m["parts"], target, width, shape)
    for gain in (1.0, 0.9, 0.75, 0.55, 0.35, 0.2):
        b = a + gain * (goal - a)
        b = b / max(float(np.abs(b).max()), 1.0)
        change = project_lids(b, tri, ref, model["lid"])
        actual = directions(b, tri)
        dot = np.minimum((actual * ref).sum(-1), (actual * actual[0]).sum(-1))
        if np.isfinite(dot).all() and dot.min() > 0.025:
            report["lid_projection"] = change
            break
    else:
        raise ValueError("No feasible anime control assembly")
    report.update(gain=gain, min_dot=float(dot.min()), stage=stage)
    m["sheet_fit"] = report
    m["training_credits"] = json.loads(model["credits"].item())
    m["changes"] += (
        " Image-conditioned facial landmarks, cross-rig learned proportions and registered layer transport."
    )
    m["_uv"] = model["uv"]
    return m, b, f, model["lid"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("image", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pose", default="Neutral")
    p.add_argument("--anatomy", type=Path, default=OUT / "six/model.npz")
    args = p.parse_args()
    dest = args.out.resolve() / args.image.stem
    if not dest.is_relative_to(BASE.parent.resolve()) or dest.exists():
        raise ValueError("Use a fresh folder below runs")
    with np.load(args.anatomy, allow_pickle=False) as z:
        model = dict(z)
    patch = encode(args.image, weights(DINO, ENCODER))
    m, b, f, l = generate(patch, model)
    pose = m["poses"].index(args.pose)
    export(dest, m, b[pose], f, l, pose, b)
    print(dest, flush=True)


if __name__ == "__main__":
    main()
