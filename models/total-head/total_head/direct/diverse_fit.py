"""Fit paired head proportions and landmark heat maps with isolated artist folds."""

import hashlib
import json

import cv2
import numpy as np

from .diverse import ANGLES, OUT, SOURCES, Reference
from .evidence import CHANNELS, XY, features, observations
from .portable import ENCODER
from .transfer import BASE, GRID, GROUPS, RUN, fit, pack_weights, pool, read, section

ORIGINAL = "b14e1b8ba77e1a713765cd7348d57003c8c2e284f672a925ec2eff3d4cc52656"


def targets(skin, tri, marks, angle, zoom):
    c, s = np.cos(np.deg2rad(angle)), np.sin(np.deg2rad(angle))

    def project(p):
        x, y, z = p.T
        return np.stack([c * x + s * y, -z], axis=1) * 24 / zoom + 12

    label = np.zeros((144, 144), np.uint8)
    screen = np.rint(project(skin) * 6).astype(np.int32)
    for t in screen[tri]:
        cv2.fillConvexPoly(label, t, 255)
    mask = (
        cv2.resize(label, (24, 24), interpolation=cv2.INTER_AREA).astype(np.float32)
        / 255
    )
    keys = project(marks)
    d = ((XY[:, :, None] - keys) ** 2).sum(-1)
    heat = np.exp(-0.5 * d / np.square([0.85, 0.85, 0.78, 0.78, 0.91]))
    return np.dstack((mask, heat)).reshape(576, 6), keys


def samples(name):
    folder = OUT / name
    native = read(folder / "native.json")
    credit = Reference(name).meta
    if any(native[k] != v for k, v in credit.items()) or native["angles"] != list(
        ANGLES
    ):
        raise ValueError("Review mismatch")
    credit.update(
        split="train",
        production_review="Native bind assembly, eyes, brows, profile and hair overlap reviewed at 0/40/80/145 degrees. Proportions and screen landmarks only.",
        training_rights_evidence="Embedded attribution and public Sketchfab CC BY 4.0 download matched, no NoAI tag.",
        complete_scalp=native["complete_scalp"],
    )
    with np.load(folder / "native.npz", allow_pickle=False) as z:
        counts = [p[2] for p in native["parts"][:3]]
        n = sum(counts)
        parts = [
            [k, i, 0] for k, i in zip(("Skin", "Eye.L", "Eye.R"), counts, strict=True)
        ]
        parts.append(["Mouth", len(z["lips"]), 0])
        v = np.concatenate([z["v"][:n], z["lips"]])
        shape = section(v, parts)
        skin, tri, marks = v[: counts[0]], z["f"][: native["parts"][0][3]], z["marks"]
        eyes = v[counts[0] : n]
    for i, angle in enumerate(ANGLES):
        stem = f"frame_{i:04d}"
        digest = hashlib.sha256((folder / (stem + ".png")).read_bytes()).hexdigest()
        with (
            np.load(folder / (stem + ".npz"), allow_pickle=False) as r,
            np.load(folder / "patches" / (stem + ".npz"), allow_pickle=False) as p,
        ):
            if not (
                r["sha"].item() == p["sha"].item() == digest
                and p["encoder"].item() == ENCODER
                and r["source"].item() == credit["source_sha256"]
                and r["yaw"].item() == angle
                and np.isclose(float(r["zoom"]), 2.56)
            ):
                raise ValueError("Observation mismatch")
            y, keys = targets(skin, tri, marks, angle, float(r["zoom"]))
            yield p["patches"], shape, y, keys, skin, eyes, credit


def moments(pairs, weight):
    size = len(CHANNELS) + 3
    gram = np.zeros((size, size), np.float64)
    rhs = np.zeros((size, 6), np.float64)
    for patch, y in pairs:
        a = features(patch)
        gram += weight * (a.T @ a)
        rhs += weight * (a.T @ y)
    return gram, rhs


def train():
    if hashlib.sha256((RUN / "train.npz").read_bytes()).hexdigest() != ORIGINAL:
        raise ValueError("Original train split not pinned")
    with np.load(RUN / "train.npz", allow_pickle=False) as z:
        x, y, g, settings = [z[k] for k in ("x", "y", "groups", "settings")]
        credits = json.loads(z["credits"].item())
    stats = []
    for name, credit, w in zip(GROUPS, credits, [1.0, 0.55, 2.0, 2.0], strict=True):
        if (
            read(BASE / name / "source.json")["source_sha256"]
            != credit["source_sha256"]
        ):
            raise ValueError("Unmatched reference")
        print(name, flush=True)
        stats.append(moments(observations(name), w))
    extra = {}
    for name in SOURCES:
        rows = list(samples(name))
        extra[name] = (
            np.stack([pool(r[0]) for r in rows]),
            np.stack([r[1] for r in rows]),
            rows[0][-1],
            moments(((r[0], r[2]) for r in rows), 2.0),
        )
    for held in [*SOURCES, None]:
        out = OUT / ("without_" + held) if held else OUT / "six"
        out.mkdir(exist_ok=True)
        added = [v for k, v in extra.items() if k != held]
        X = np.concatenate([x, *[v[0] for v in added]])
        Y = np.concatenate([y, *[v[1] for v in added]])
        G = np.concatenate(
            [g, *[np.full(len(v[0]), 4 + i) for i, v in enumerate(added)]]
        )
        C = credits + [v[2] for v in added]
        S = np.r_[settings, np.zeros(len(G) - len(settings), dtype=int)]
        np.savez(
            out / "train.npz", x=X, y=Y, groups=G, settings=S, credits=json.dumps(C)
        )
        w = np.bincount(G)[G].astype(np.float64) ** (-0.7)
        ridge = 0.18
        mat, bias = fit(X, Y, w, ridge)
        complete = np.array(
            [True, True, True, False] + [v[2]["complete_scalp"] for v in added]
        )[G]
        t = 3 + len(GRID)
        mat[:, t:], bias[t:] = fit(X[complete], Y[complete, t:], w[complete], ridge)
        np.savez(
            out / "shape.npz", matrix=mat, bias=bias, credits=json.dumps(C), ridge=ridge
        )
        blocks = stats + [v[3] for v in added]
        gram, rhs = (sum(vals) for vals in zip(*blocks, strict=True))
        dense = np.linalg.solve(gram + 1200 * np.eye(len(gram)), rhs).astype(np.float32)
        np.savez(out / "evidence.npz", w=dense, channels=CHANNELS)
        pack_weights(out)
        print(out.name, np.bincount(G), flush=True)


if __name__ == "__main__":
    train()
