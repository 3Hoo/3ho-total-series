"""Learn shape proportions from approved paired captures, splitting by rig setting."""

import json

import numpy as np

from .contour import OUT, proportions
from .fit_fiducials import target
from .transfer import BASE, fit, pool, read


def gabby(i):
    from .fit_fiducials import dynamic

    p = BASE / "identity_clean"
    if (
        read(p / "capture.json")["source"]
        != read(BASE / "gabby_mid/source.json")["source_sha256"]
    ):
        raise ValueError("Gabby mismatch")
    with np.load(p / f"frame_{i:04d}.npz") as z:
        v = z["vertices"][0]
        eye = target("gabby_mid", v, read(BASE / "gabby_mid/source.json")["parts"])[
            0, 2
        ]
        return (
            pool(dynamic(p, i)),
            proportions(v[:2818], eye, "gabby_mid"),
            z["settings"],
        )


def surface(key, setting):
    if key in ("sam", "inspector"):
        p = BASE / "diverse" / key
        with np.load(p / "native.npz") as z:
            return z["v"][: read(p / "native.json")["parts"][0][2]]
    p = BASE / key
    count = read(p / "source.json")["parts"][0][1]
    src = p / "pack.npz"
    if key == "gabby_mid":
        src = BASE / "identity_clean" / f"frame_{2 * setting:04d}.npz"
    if key == "vincent":
        src = p / "controls" / f"rig_{setting:03d}.npz"
    with np.load(src) as z:
        return z["vertices"][0, :count]


def train(fold, rows, dev):
    with np.load(BASE / "diverse" / fold / "train.npz") as z:
        x, g, settings = z["x"], z["groups"], z["settings"]
        credits = json.loads(z["credits"].item())
    with np.load(BASE / "landmarks" / fold / "fit.npz") as z:
        eyes = z["target"].reshape(-1, 8, 3)[:, 0, 2]
        ids = z["ids"]
        if not np.array_equal(g, z["groups"]):
            raise ValueError("Different fold")
    labels = []
    cache = {}
    used = [r for r in rows if fold != "without_" + r[0]]
    if len(used) != len(x) or len(x) != (296 if fold == "six" else 289):
        raise ValueError("Invalid inventory")
    for i, (name, setting, _, digest) in enumerate(used):
        if (
            ids[i] != name
            or settings[i] != setting
            or credits[g[i]]["source_sha256"] != digest
        ):
            raise ValueError("Unmatched row")
        if (name, setting) not in cache:
            cache[name, setting] = surface(name, setting)
        labels.append(proportions(cache[name, setting], eyes[i], name))
    y = np.stack(labels)
    features, truth = dev
    # Tune with novel Gabby settings only. No geometry or image from the test set is read.
    options = []
    for penalty in (0.003, 0.03, 0.3, 3.0, 30.0):
        matrix, bias = fit(x, y, np.bincount(g)[g].astype(float) ** (-0.72), penalty)
        prediction = (features @ matrix + bias).clip(y.min(0), y.max(0))
        loss = float(abs(prediction - truth).mean())
        options.append((loss, penalty, matrix, bias))
    _, penalty, matrix, bias = min(options, key=lambda d: d[0])
    folder = OUT / fold
    folder.mkdir(exist_ok=True, parents=True)
    np.savez_compressed(
        folder / "model.npz",
        matrix=matrix,
        bias=bias,
        low=y.min(0),
        high=y.max(0),
        credits=json.dumps(credits),
    )
    log = {
        "training_views": len(x),
        "rig_settings": len(cache),
        "training_credits": credits,
        "dev": [[p, l] for l, p, *_ in options],
        "penalty": penalty,
        "dev_constant": float(abs(y[ids == "gabby_mid"].mean(0) - truth).mean()),
        "gabby_mean": y[ids == "gabby_mid"].mean(0).tolist(),
    }
    (folder / "training.json").write_text(json.dumps(log, indent=2), encoding="utf8")
    print(fold, log["dev"], log["dev_constant"], flush=True)
    if fold == "six":
        for name in np.unique(ids):
            print(name, y[ids == name].mean(0).round(3))


def run():
    from .fit_envelope import targets

    rows = list(targets())
    validation = [gabby(i) for i in range(192, 224)]
    settings = np.stack([r[2] for r in validation])
    if (
        not np.array_equal(settings[::2], settings[1::2])
        or len(np.unique(settings, axis=0)) != 16
    ):
        raise ValueError("Invalid split")
    dev = [np.stack([r[i] for r in validation]) for i in [0, 1]]
    for fold in ["six", "without_inspector"]:
        train(fold, rows, dev)


if __name__ == "__main__":
    run()
