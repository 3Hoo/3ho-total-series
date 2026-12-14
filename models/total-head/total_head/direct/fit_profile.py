"""Regress exact edge cuts from the same checked training pairs as the contour model."""

import json
from functools import lru_cache

import numpy as np

from .contour import CUT
from .fit_contour import gabby, surface
from .fit_fiducials import target
from .profile_fit import LEVELS, OUT, measure
from .transfer import BASE, fit, read


@lru_cache(maxsize=6)
def topology(name):
    if name in ("sam", "inspector"):
        root = BASE / "diverse" / name
        with np.load(root / "native.npz") as z:
            return z["f"][: read(root / "native.json")["parts"][0][3]]
    root = BASE / name
    with np.load(root / ("topology.npz" if name == "vincent" else "pack.npz")) as z:
        return z["faces"][: read(root / "source.json")["parts"][0][2]]


def labels(name, setting, eye):
    mesh = surface(name, setting)
    return measure(mesh, topology(name), eye, CUT[name], name == "einar_groom")


def devrow(i):
    x, _, setting = gabby(i)
    with np.load(BASE / "identity_clean" / f"frame_{i:04d}.npz") as z:
        v = z["vertices"][0]
        eye = target("gabby_mid", v, read(BASE / "gabby_mid/source.json")["parts"])[
            0, 2
        ]
    return x, labels("gabby_mid", i // 2, eye), setting


def train(fold, rows, validation):
    with np.load(BASE / "diverse" / fold / "train.npz") as z:
        x, g, settings, credits = (z[k] for k in ("x", "groups", "settings", "credits"))
    with np.load(BASE / "landmarks" / fold / "fit.npz") as z:
        eyes = z["target"].reshape(-1, 8, 3)[:, 0, 2]
        names = z["ids"]
        if not np.array_equal(g, z["groups"]):
            raise ValueError("Mismatched fold")
    sources = json.loads(credits.item())
    items = [r for r in rows if fold != "without_" + r[0]]
    if len(items) != len(x) or len(items) != (296 if fold == "six" else 289):
        raise ValueError("Unmatched images")
    lookup = {}
    values = []
    for j, (name, setting, _, sha) in enumerate(items):
        if (
            settings[j] != setting
            or names[j] != name
            or sources[g[j]]["source_sha256"] != sha
        ):
            raise ValueError("Label mismatch")
        if (name, setting) not in lookup:
            lookup[name, setting] = labels(name, setting, eyes[j])
        values.append(lookup[name, setting])
    y = np.stack(values)
    if not np.isfinite(y).all() or y.shape != (len(x), len(LEVELS) + 1):
        raise ValueError("Unexpected cut array")
    xd, yd = validation
    trials = []
    for reg in [0.003, 0.03, 0.3, 3.0]:
        mat, b = fit(x, y, np.bincount(g)[g].astype(float) ** (-0.72), reg)
        d = (xd @ mat + b).clip(y.min(0), y.max(0)) - yd
        trials.append((float(abs(d).mean()), reg, mat, b))
    _, reg, mat, b = min(trials, key=lambda t: t[0])
    folder = OUT / fold
    folder.mkdir(parents=True, exist_ok=True)
    mean = y[names == "gabby_mid"].mean(0)

    # Remove each observation before scoring its own family. Estimate how
    # similar a novel family can look using the remaining centroids.
    def unit(z):
        return z / np.linalg.norm(z, axis=1, keepdims=True).clip(1.0e-9)

    u = unit(x)
    sums = np.stack([u[g == i].sum(0) for i in range(len(sources))])
    centers = unit(sums)
    own = (unit(sums[g] - u) * u).sum(1)
    other = u @ centers.T
    other[np.arange(len(g)), g] = -1.0
    limits = np.array([np.quantile(other.max(1), 0.975), np.quantile(own, 0.1)])
    if limits[0] >= limits[1]:
        raise ValueError("Overlapping calibration bands")
    np.savez_compressed(
        folder / "model.npz",
        matrix=mat,
        bias=b,
        low=y.min(0),
        high=y.max(0),
        credits=credits,
        levels=LEVELS,
        centers=centers,
        limits=limits,
    )
    log = {
        "images": len(x),
        "settings": len(lookup),
        "validation": [[p, v] for v, p, *_ in trials],
        "selected": reg,
        "mean_dev": float(abs(mean - yd).mean()),
        "gabby_mean": mean.tolist(),
        "credits": sources,
    }
    log["trust_limits"] = limits.tolist()
    (folder / "training.json").write_text(json.dumps(log, indent=2), encoding="utf8")
    print(fold, log["validation"], log["mean_dev"], flush=True)
    for k in np.unique(names):
        print(k, y[names == k].mean(0)[::4].round(2), flush=True)


def run():
    from .fit_envelope import targets

    rows = list(targets())
    dev = [devrow(i) for i in range(192, 224)]
    x, y, s = [np.stack(a) for a in zip(*dev, strict=True)]
    if len(np.unique(s, axis=0)) != 16 or not np.array_equal(s[::2], s[1::2]):
        raise ValueError("Validation settings")
    for fold in ("six", "without_inspector"):
        train(fold, rows, (x, y))


if __name__ == "__main__":
    run()
