"""Train only on complete permitted training folds. No calibration labels are read."""

import hashlib
import json

import numpy as np

from .diverse_fit import OUT, SOURCES, samples
from .evidence import anatomy
from .fiducials import anchors, screen_features
from .portable import ENCODER, HEAD
from .transfer import BASE, GROUPS, RUN, fit, pool, read, read_model, slots

LAND = BASE / "landmarks"


def symmetrical(rows):
    a = np.asarray(rows, np.float64).copy()
    for i in (0, 2, 6):
        x = 0.5 * (a[i, 0] - a[i + 1, 0])
        a[i : i + 2, 0] = [x, -x]
        a[i : i + 2, 1:] = a[i : i + 2, 1:].mean(0)
    a[4:6, 0] = 0.0
    if np.any(a[[0, 2, 6], 0] <= 0) or a[0, 2] <= a[5, 2]:
        raise ValueError("Landmark order")
    return a


def target(name, v, parts):
    if name == "vincent":
        return symmetrical(anchors(v, parts))
    p = slots(v, parts)
    s = p["Skin"]
    if name == "gabby_mid":
        nose = p["Nose"][p["Nose"][:, 1].argmin()]
        mouth = p["Mouth"].mean(0)
        left = p["Mouth"][p["Mouth"][:, 0].argmax()]
    elif name == "einar_groom":
        nose = s[33]
        mouth = s[[30, 31]].mean(0)
        left = s[2143]
    elif name == "komachi":
        nose = s[1140]
        mouth = s[1177]
        left = s[1492]
    else:
        raise ValueError("Unknown family")
    a = [p[k].mean(0) for k in ("Eye.L", "Eye.R", "Brow.L", "Brow.R")]
    return symmetrical([*a, nose, mouth, left, left * [-1, 1, 1]])


def dynamic(folder, i):
    stem = f"frame_{i:04d}"
    with np.load(folder / "patches" / (stem + ".npz"), allow_pickle=False) as z:
        if (
            z["encoder"].item() != ENCODER
            or z["sha"].item()
            != hashlib.sha256((folder / (stem + ".png")).read_bytes()).hexdigest()
        ):
            raise ValueError("Image digest mismatch")
        return z["patches"]


def examples(name):
    if name in SOURCES:
        folder = OUT / name
        with np.load(folder / "native.npz", allow_pickle=False) as z:
            s = z["v"]
            nose, mouth, left = (
                (s[550], s[[643, 646]].mean(0), s[713])
                if name == "inspector"
                else (s[903], z["marks"][4], s[1108])
            )
            y = symmetrical([*z["marks"][:4], nose, mouth, left, left * [-1, 1, 1]])
        for x, *_ in samples(name):
            yield x, y
        return
    folder = BASE / name
    meta = read(folder / "source.json")
    if name not in GROUPS or meta.get("split", "train") != "train" or not meta["train"]:
        raise ValueError("Non-training family")
    if name == "vincent":
        with np.load(RUN / "train.npz", allow_pickle=False) as z:
            ids = np.unique(z["settings"][z["groups"] == 0])
        if max(ids) >= 72 or min(ids) < 0:
            raise ValueError("Vincent fold")
        for i in ids:
            with np.load(
                folder / "controls" / f"rig_{i:03d}.npz", allow_pickle=False
            ) as z:
                y = target(name, z["vertices"][0], meta["parts"])
            for j in range(3):
                yield dynamic(folder, 3 * i + j), y
    elif name == "gabby_mid":
        folder = BASE / "identity_clean"
        for i in range(192):
            with np.load(folder / f"frame_{i:04d}.npz", allow_pickle=False) as z:
                yield dynamic(folder, i), target(name, z["vertices"][0], meta["parts"])
    else:
        with np.load(folder / "pack.npz", allow_pickle=False) as z:
            y = target(name, z["vertices"][0], meta["parts"])
        with np.load(
            BASE / "identity_observations" / (name + ".npz"), allow_pickle=False
        ) as z:
            if z["names"].tolist() != meta["train"] or z["encoder"].item() != ENCODER:
                raise ValueError("Unreviewed image")
            for x in z["patches"]:
                yield x, y


def train():
    from .data import validate_sources

    validate_sources([read(BASE / name / "source.json") for name in GROUPS])
    folds = ["without_inspector", "without_sam", "six"]
    data = {}
    for fold in folds:
        source = OUT / fold
        model = read_model(source / "routed/anatomy.npz", HEAD)
        with np.load(source / "train.npz", allow_pickle=False) as z:
            data[fold] = (model, z["x"], z["groups"], [], [], [])
    for name in (*GROUPS, *SOURCES):
        family = read(
            (BASE if name in GROUPS else OUT)
            / name
            / ("source.json" if name in GROUPS else "native.json")
        )
        print(name, flush=True)
        for patch, y in examples(name):
            x = pool(patch)
            for fold, (model, X, G, screen, labels, ids) in data.items():
                if fold == "without_" + name:
                    continue
                i = len(labels)
                credit = json.loads(model["credits"].item())[G[i]]
                if family["source_sha256"] != credit[
                    "source_sha256"
                ] or not np.allclose(x, X[i], atol=1e-6):
                    raise ValueError((name, fold, i, "unpaired"))
                _, marks, _ = anatomy(patch, model)
                screen.append(screen_features(marks))
                labels.append(y.flatten())
                ids.append(name)
    for fold, (model, X, G, screen, labels, ids) in data.items():
        if len(ids) != len(X):
            raise ValueError("Incomplete training")
        weights = np.bincount(G)[G].astype(np.float64) ** (-0.85)
        w = weights / weights.sum()
        a = np.stack(screen)
        mu = w @ a
        scale = np.sqrt(w @ ((a - mu) ** 2) + 0.09)
        x = np.column_stack([X, ((a - mu) / scale).clip(-3, 3)])
        y = np.stack(labels)
        mat, bias = fit(x, y, weights, 1.0)
        dest = LAND / fold
        dest.mkdir(exist_ok=True, parents=True)
        np.savez(
            dest / "anatomy.npz",
            **model,
            land_matrix=mat,
            land_bias=bias,
            land_mean=mu,
            land_scale=scale,
        )
        np.savez(
            dest / "fit.npz",
            target=y,
            screen=a,
            groups=G,
            ids=ids,
            output=x @ mat + bias,
        )
        print(fold, len(X), np.abs(x @ mat + bias - y).mean(), flush=True)


if __name__ == "__main__":
    train()
