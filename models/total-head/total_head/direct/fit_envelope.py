"""Train horizontal cross-section support predictors on reviewed production captures."""

import json

import numpy as np

from .envelope import ANGLES, HEIGHTS, support
from .portable import HEAD
from .transfer import BASE, GROUPS, fit, read, read_model, slots

OUT = BASE / "envelope"


def targets():
    from .data import validate_sources
    from .diverse import Reference

    meta = {name: read(BASE / name / "source.json") for name in GROUPS}
    validate_sources(list(meta.values()))
    with np.load(BASE / "transfer_shape/train.npz", allow_pickle=False) as z:
        allowed = set(z["settings"][z["groups"] == 0].tolist())
    if len(allowed) != 26 or min(allowed) < 0 or max(allowed) >= 72:
        raise ValueError("Unreviewed fold")

    def native(name, v):
        p = slots(v, meta[name]["parts"])
        if name == "gabby_mid":
            return support(np.concatenate([p["Skin"], p["Nose"]]))
        return support(p["Skin"])

    for i in sorted(allowed):
        with np.load(
            BASE / "vincent/controls" / f"rig_{i:03d}.npz", allow_pickle=False
        ) as z:
            s = native("vincent", z["vertices"][0])
        for _ in range(3):
            yield "vincent", i, s, meta["vincent"]["source_sha256"]
    for i in range(192):
        with np.load(
            BASE / "identity_clean" / f"frame_{i:04d}.npz", allow_pickle=False
        ) as z:
            yield (
                "gabby_mid",
                i // 2,
                native("gabby_mid", z["vertices"][0]),
                meta["gabby_mid"]["source_sha256"],
            )
    for name in ("einar_groom", "komachi"):
        with np.load(BASE / name / "pack.npz", allow_pickle=False) as z:
            s = native(name, z["vertices"][0])
        for _ in meta[name]["train"]:
            yield name, 0, s, meta[name]["source_sha256"]
    for name in ("inspector", "sam"):
        folder = BASE / "diverse" / name
        info = read(folder / "native.json")
        if Reference(name).meta["source_sha256"] != info["source_sha256"]:
            raise ValueError("Changed reference")
        with np.load(folder / "native.npz", allow_pickle=False) as z:
            s = support(z["v"][: info["parts"][0][2]])
        for _ in info["angles"]:
            yield name, 0, s, info["source_sha256"]


def depth_rows(rows):
    from collections import Counter

    from .depth_signal import OUT as cache
    from .depth_signal import WEIGHTS
    from .envelope import depth_features

    index = Counter()
    features = []
    for name, setting, _, _ in rows:
        j = 3 * setting + index[name] % 3 if name == "vincent" else index[name]
        index[name] += 1
        with np.load(cache / f"{name}_{j}.npz", allow_pickle=False) as z:
            if z["encoder"].item() != WEIGHTS:
                raise ValueError("Incompatible relative depth")
            features.append(depth_features(z["depth"]))
    return np.array(features)


def train(with_depth=False):
    data = list(targets())
    for fold in ("without_sam", "without_inspector", "six"):
        model = read_model(BASE / "dental" / fold / "anatomy.npz", HEAD)
        credits = json.loads(model["credits"].item())
        with np.load(BASE / "diverse" / fold / "train.npz", allow_pickle=False) as z:
            features = z["x"]
            groups = z["groups"]
            settings = z["settings"]
        with np.load(BASE / "landmarks" / fold / "fit.npz", allow_pickle=False) as z:
            names = z["ids"]
            aux = (z["screen"] - model["land_mean"]) / model["land_scale"]
        rows = [r for r in data if fold != "without_" + r[0]]
        if len(rows) != len(features) or len(features) != (
            296 if fold == "six" else 289
        ):
            raise ValueError("Unexpected inventory")
        for idx, (name, setting, _, sha) in enumerate(rows):
            if (
                name != names[idx]
                or settings[idx] != setting
                or credits[groups[idx]]["source_sha256"] != sha
            ):
                raise ValueError(("Source mismatch", fold, name, idx))
        x = np.column_stack([features, aux.clip(-3.0, 3.0)])
        if with_depth:
            # Normalize with statistics of this training fold only.
            from .depth_signal import REVISION, WEIGHTS

            d = depth_rows(rows)
            mu = d.mean(0)
            scale = np.sqrt(d.var(0) + 0.015) * 3.0
            x = np.column_stack([x, ((d - mu) / scale).clip(-3, 3)])
            model.update(
                depth_mean=mu,
                depth_scale=scale,
                depth_encoder=WEIGHTS,
                depth_revision=REVISION,
            )
        y = np.stack([r[2] for r in rows]).reshape(len(rows), -1)
        # Only complete skulls supervise posterior directions. Upper side
        # support on open scalps can also truncate at the authored hair seam.
        complete = ~np.isin(names, ["inspector", "komachi"])
        rear = (
            (ANGLES[None, :] > np.pi / 2)
            | ((HEIGHTS[:, None] > 0.48) & (ANGLES[None, :] >= np.pi / 2))
        ).ravel()
        mat = np.empty((x.shape[1], y.shape[1]), np.float32)
        bias = np.empty(y.shape[1], np.float32)
        for mask, cols in ((complete, rear), (np.ones(len(x), bool), ~rear)):
            w = np.bincount(groups[mask])[groups[mask]].astype(np.float64) ** (-0.85)
            mat[:, cols], bias[cols] = fit(x[mask], y[mask][:, cols], w, 1.0)
        out = (OUT / "relief" if with_depth else OUT) / fold
        out.mkdir(exist_ok=True, parents=True)
        np.savez(out / "anatomy.npz", **model, support_matrix=mat, support_bias=bias)
        pred = x @ mat + bias
        valid = complete[:, None] | (~rear)[None, :]
        np.savez(
            out / "fit.npz",
            target=y,
            valid=valid,
            groups=groups,
            names=names,
            output=pred,
        )
        print(fold, len(x), np.abs(pred - y)[valid].mean(), flush=True)


if __name__ == "__main__":
    import sys

    train("--depth" in sys.argv)
