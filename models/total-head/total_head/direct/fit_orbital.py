"""Learn eye spacing, width and height in head coordinates from licensed paired views."""

import json
from functools import lru_cache

import numpy as np

from .aperture import moments
from .eye_targets import mask, native
from .fit_fiducials import dynamic
from .transfer import BASE, fit, pool, read

OUT = BASE / "orbital"


@lru_cache(maxsize=170)
def target(name, setting):
    v, layers = native(name, setting)
    skin = v[np.unique(layers["Skin"])]
    span = np.max(
        abs(
            skin[
                (skin[:, 1] > 0.06)
                & ((skin[:, 2] > -0.05) if name == "einar_groom" else True),
                0,
            ]
        )
    )
    eye = moments(mask(v, layers, res=960))
    if not np.isfinite(span) or span <= 0:
        raise ValueError("Invalid head span")
    return eye[0] / span * np.r_[1.0, eye[2:4]]


def validation(start, labels=target):
    p = BASE / "identity_clean"
    if (
        read(p / "capture.json")["source"]
        != read(BASE / "gabby_mid/source.json")["source_sha256"]
    ):
        raise ValueError("Unexpected rig")
    x = []
    y = []
    s = []
    for i in range(start, start + 32):
        with np.load(p / f"frame_{i:04d}.npz") as z:
            s.append(z["settings"])
        x.append(pool(dynamic(p, i)))
        y.append(labels("gabby_mid", i // 2))
    if len(np.unique(s, axis=0)) != 16 or not np.array_equal(s[::2], s[1::2]):
        raise ValueError("Rig split")
    return np.stack(x), np.stack(y)


def train(
    fold,
    rows,
    dev,
    *,
    output=OUT,
    measure=target,
    fields=("eye_spacing", "width", "height"),
):
    with np.load(BASE / "diverse" / fold / "train.npz") as z:
        x, g, settings, credits = (z[k] for k in ("x", "groups", "settings", "credits"))
    with np.load(BASE / "landmarks" / fold / "fit.npz") as z:
        names = z["ids"]
        if not np.array_equal(g, z["groups"]):
            raise ValueError("Mismatched groups")
    sources = json.loads(credits.item())
    items = [r for r in rows if fold != "without_" + r[0]]
    if len(items) != len(x) or len(x) != (296 if fold == "six" else 289):
        raise ValueError("Unmatched images")
    labels = []
    for j, (name, setting, _, sha) in enumerate(items):
        if (
            settings[j] != setting
            or names[j] != name
            or sources[g[j]]["source_sha256"] != sha
            or (name == "gabby_mid" and not 0 <= setting < 96)
        ):
            raise ValueError("Mismatched training label")
        labels.append(measure(name, setting))
    y = np.stack(labels)
    xd, yd = dev
    trials = []
    for ridge in (0.003, 0.03, 0.3, 3.0, 30.0):
        mat, b = fit(x, y, np.bincount(g)[g].astype(float) ** (-0.72), ridge)
        diff = (xd @ mat + b).clip(y.min(0), y.max(0)) - yd
        trials.append((float(abs(diff).mean()), ridge, mat, b))
    _, reg, mat, b = min(trials, key=lambda t: t[0])
    folder = output / fold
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
    report = {
        "fields": list(fields),
        "images": len(x),
        "validation": [[p, v] for v, p, *_ in trials],
        "selected": reg,
        "dev_constant": float(abs(mean - yd).mean()),
        "gabby_mean": mean.tolist(),
        "credits": sources,
    }
    (folder / "training.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print(fold, report["validation"], report["dev_constant"], flush=True)


def run():
    from .fit_envelope import targets

    rows = list(targets())
    dev = validation(192)
    for fold in ("six", "without_inspector"):
        train(fold, rows, dev)


if __name__ == "__main__":
    run()
