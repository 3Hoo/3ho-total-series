"""Train robust log projection scale corrections separately for each admitted fold."""

import json

import numpy as np

from .framing import features, scales
from .portable import HEAD
from .transfer import BASE, read_model

OUT = BASE / "framing"


def fit(screen, ground, groups):
    X = features(screen)
    usable = (
        (screen[:, 0] > 0.55)
        & (screen[:, 1] > 1.5)
        & (screen[:, 5] < 4)
        & (ground > 0).all(1)
    )
    x = X[usable]
    y = np.log(ground[usable] / screen[usable, :2])
    w = 1.0 / np.bincount(groups[usable])[groups[usable]]
    w /= w.sum()
    theta = np.zeros((3, 2))
    for j in range(2):
        keep = w.copy()
        for _ in range(20):
            a = x.T * keep
            theta[:, j] = np.linalg.solve(
                a @ x + np.diag([1e-8, 0.04, 0.05]), a @ y[:, j]
            )
            residual = (x @ theta[:, j] - y[:, j]) / 0.12
            keep = w / np.sqrt(1 + residual**2)
    return theta, usable


def train():
    for fold in ("without_inspector", "without_sam", "six"):
        model = read_model(BASE / "tissue" / fold / "anatomy.npz", HEAD)
        credits = json.loads(model["credits"].item())
        with np.load(BASE / "landmarks" / fold / "fit.npz", allow_pickle=False) as z:
            a = z["screen"]
            t = z["target"].reshape(-1, 8, 3)
            g = z["groups"]
            ids = z["ids"]
        with np.load(BASE / "diverse" / fold / "train.npz", allow_pickle=False) as z:
            if not np.array_equal(z["groups"], g) or credits != json.loads(
                z["credits"].item()
            ):
                raise ValueError("Incompatible training data")
        if len(t) != (296 if fold == "six" else 289) or any(
            "without_" + name == fold for name in ids
        ):
            raise ValueError("Invalid partition")
        ground = np.stack(
            [t[:, 0, 0] - t[:, 1, 0], t[:, :2, 2].mean(1) - t[:, 5, 2]], axis=1
        )
        model["framing_matrix"], use = fit(a, ground, g)
        d = OUT / fold
        d.mkdir(exist_ok=True, parents=True)
        np.savez(d / "anatomy.npz", **model)
        pred = scales(a, model) * a[:, :2]
        summary = {
            "eligible": int(use.sum()),
            "n": len(t),
            "train_mae": np.abs(pred - ground)[use].mean(0).tolist(),
            "matrix": model["framing_matrix"].tolist(),
            "training_sources": [c["source_sha256"] for c in credits],
        }
        (d / "training.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
        print(fold, summary)


if __name__ == "__main__":
    train()
