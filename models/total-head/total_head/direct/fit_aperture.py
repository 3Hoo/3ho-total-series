"""Train the image-to-aperture regressor from production skin and ocular layers."""

import json
from functools import lru_cache

import numpy as np

from .aperture import OUT, moments
from .eye_targets import mask, native
from .fit_fiducials import dynamic
from .transfer import BASE, fit, pool, read


@lru_cache(maxsize=160)
def labels(name, setting):
    return moments(mask(*native(name, setting)))[2:]


def capture(i):
    root = BASE / "identity_clean"
    if (
        read(root / "capture.json")["source"]
        != read(BASE / "gabby_mid/source.json")["source_sha256"]
    ):
        raise ValueError("Gabby mismatch")
    with np.load(root / f"frame_{i:04d}.npz") as z:
        return pool(dynamic(root, i)), labels("gabby_mid", i // 2), z["settings"]


def train(fold, rows, dev):
    with np.load(BASE / "diverse" / fold / "train.npz") as z:
        x, g, settings, credits = (z[k] for k in ("x", "groups", "settings", "credits"))
    with np.load(BASE / "landmarks" / fold / "fit.npz") as z:
        names = z["ids"]
        if not np.array_equal(g, z["groups"]):
            raise ValueError("Mismatched fold")
    sources = json.loads(credits.item())
    items = [r for r in rows if fold != "without_" + r[0]]
    if len(items) != len(x) or len(items) != (296 if fold == "six" else 289):
        raise ValueError("Unmatched images")
    targets = []
    for j, (name, setting, _, sha) in enumerate(items):
        if (
            settings[j] != setting
            or names[j] != name
            or sources[g[j]]["source_sha256"] != sha
        ):
            raise ValueError("Label mismatch")
        targets.append(labels(name, setting))
    y = np.stack(targets)
    xd, yd = dev
    trials = []
    for reg in [0.003, 0.03, 0.3, 3.0, 30.0]:
        mat, b = fit(x, y, np.bincount(g)[g].astype(float) ** (-0.72), reg)
        d = (xd @ mat + b).clip(y.min(0), y.max(0)) - yd
        trials.append((float(abs(d).mean()), reg, mat, b))
    _, reg, mat, b = min(trials, key=lambda t: t[0])
    folder = OUT / fold
    folder.mkdir(parents=True, exist_ok=True)
    mean = y[names == "gabby_mid"].mean(0)
    np.savez_compressed(
        folder / "model.npz",
        matrix=mat,
        bias=b,
        low=y.min(0),
        high=y.max(0),
        credits=credits,
    )
    log = {
        "images": len(x),
        "settings": len(set(zip(names.tolist(), settings.tolist(), strict=True))),
        "validation": [[p, v] for v, p, *_ in trials],
        "selected": reg,
        "mean_dev": float(abs(mean - yd).mean()),
        "gabby_mean": mean.tolist(),
        "credits": sources,
    }
    (folder / "training.json").write_text(json.dumps(log, indent=2), encoding="utf8")
    print(fold, log["validation"], log["mean_dev"], flush=True)
    for k in np.unique(names):
        print(
            k, y[names == k].mean(0).round(3), y[names == k].std(0).round(3), flush=True
        )
    np.savez(folder / "observations.npz", labels=y, names=names, settings=settings)


def run():
    from .fit_envelope import targets as approved

    rows = list(approved())
    dev = [capture(i) for i in range(192, 224)]
    x, y, s = [np.stack(a) for a in zip(*dev, strict=True)]
    if len(np.unique(s, axis=0)) != 16 or not np.array_equal(s[::2], s[1::2]):
        raise ValueError("Validation settings")
    for fold in ("six", "without_inspector"):
        train(fold, rows, (x, y))


if __name__ == "__main__":
    run()
