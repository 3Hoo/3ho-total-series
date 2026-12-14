"""Locked evaluation. No training module reads the evaluation images or labels."""

import hashlib
import json
import sys

import numpy as np

from .mesh_io import validate_prediction
from .sheet import (
    BASE,
    DINO,
    ENCODER,
    OUT,
    encode,
    export,
    generate,
    points,
    slots,
    weights,
)
from .transfer import read

OTHER = (
    BASE.parents[2]
    / "rig-graph-head/data/paired-native-film-anime/amarillo-blender-chan"
)


def external():
    info = read(OTHER / "case.json")
    if (
        info["source_sha256"]
        != "f2e6cf2ccc7799bb614a0b6ef982a2b9bbd446884c358796d5ba5eba5f2c22ad"
        or info["license"] != "CC0-1.0"
        or info["qualification"] != "reviewed and accepted"
    ):
        raise ValueError("Unexpected external release")
    for view in ("front", "left", "right"):
        yield "amarillo_" + view, OTHER / ("view-" + view + ".png"), info
    for i in (-64, 64):
        p = BASE / "komachi"
        yield "komachi_" + str(i), p / f"view_{i}.png", read(p / "source.json")


def cache():
    root = OUT / "evaluation_only"
    root.mkdir(exist_ok=True)
    net = weights(DINO, ENCODER)
    for k, path, _ in external():
        np.savez(
            root / (k + ".npz"),
            patches=encode(path, net),
            encoder=ENCODER,
            sha=hashlib.sha256(path.read_bytes()).hexdigest(),
            split="evaluation",
        )


def examples():
    from .diverse_fit import samples

    for i, (patch, *_, credit) in enumerate(samples("inspector")):
        yield f"inspector_{i}", patch, credit
    p = BASE / "komachi"
    src = read(p / "source.json")
    with np.load(BASE / "identity_observations/komachi.npz", allow_pickle=False) as z:
        if (
            z["names"].tolist() != src["train"]
            or z["encoder"].item() != ENCODER
            or z["sha"].item()
            != hashlib.sha256((p / "pack.npz").read_bytes()).hexdigest()
        ):
            raise ValueError("Unexpected paired source")
        for name, x in zip(src["train"], z["patches"], strict=True):
            yield "source_" + name[5:-4], x, src
    for k, path, credit in external():
        with np.load(OUT / "evaluation_only" / (k + ".npz"), allow_pickle=False) as z:
            if (
                z["sha"].item() != hashlib.sha256(path.read_bytes()).hexdigest()
                or z["encoder"].item() != ENCODER
                or z["split"].item() != "evaluation"
            ):
                raise ValueError("Evaluation feature mismatch")
            yield k, z["patches"], credit


def evaluate():
    from .fiducials import anchors
    from .fit_fiducials import examples as marks

    truth = {name: next(marks(name))[1] for name in ("inspector", "komachi")}
    with np.load(OTHER / "target.npz", allow_pickle=False) as z:
        v = z["vertices"]
        v = (v - (v.min(0) + v.max(0)) / 2) * 2 / np.ptp(v, axis=0).max()
        targets = []
        for role in (2, 3):
            ids = np.unique(z["faces"][z["role"] == role])
            q = v[ids[ids >= 0]]
            targets.extend(q[q[:, 0] * sign > 0].mean(0) for sign in (1, -1))
        truth["amarillo"] = np.array(targets)
    validation = OUT / "validation"
    validation.mkdir(exist_ok=True)
    models = {}
    for name in ("six", "without_inspector"):
        with np.load(OUT / name / "model.npz", allow_pickle=False) as z:
            models[name] = dict(z)
    rows = []
    for key, x, credit in examples():
        group = key.split("_")[0]
        subset = "without_inspector" if group == "inspector" else "six"
        target = truth["komachi" if group == "source" else group]
        model = models[subset]
        if group in ("inspector", "amarillo") and any(
            c["source_sha256"] == credit["source_sha256"]
            for c in json.loads(model["credits"].item())
        ):
            raise ValueError("Leakage")
        row = {"key": key, "fold": subset, "group": group}

        def metric(pts, target=target):
            e = np.linalg.norm(pts[: len(target)] - target, axis=1) * 0.5
            return {
                "mean": float(e.mean()),
                "eyes": float(e[:2].mean()),
                "brows": float(e[2:4].mean()),
            }

        if group == "inspector":
            with np.load(BASE / "framing/validation" / (key + ".npz")) as z:
                prior = json.loads(z["meta"].item())
                a = z["vertices"][0]
                raw = np.vstack([a[:2924], a[prior["parts"][0][1] :]])
                row["globe"] = metric(
                    anchors(raw, read(BASE / "vincent/source.json")["parts"])
                )

        def assess(b, m, group=group):
            pts = points(b, m["parts"])
            if group == "amarillo":
                mapping = slots(b, m["parts"])
                pts[:2] = [mapping["Iris." + side].mean(0) for side in ("L", "R")]
            return metric(pts)

        row["fixed"] = assess(model["controls"][0], json.loads(model["meta"].item()))
        for stage in ("supervised", "policy"):
            try:
                m, b, f, l = generate(x, model, stage)
            except ValueError as exc:
                row["error"] = str(exc)
                break
            row[stage] = assess(b[0], m)
            row[stage]["action"] = m["sheet_fit"]["policy_action"]
        if "error" not in row:
            row.update(
                {k: m["sheet_fit"][k] for k in ("brow_recovery", "gain", "min_dot")}
            )
            if not validate_prediction(m, b[0], f, l, 0, b)[3]:
                raise ValueError(key)
            np.savez(validation / (key + ".npz"), vertices=b, faces=f)
            if key in ("source_0", "inspector_0", "amarillo_front"):
                dest = (
                    OUT
                    / {
                        "source_0": "komachi",
                        "inspector_0": "inspector",
                        "amarillo_front": "amarillo",
                    }[key]
                )
                m.update(
                    input_credit=credit["credit"],
                    input_source=credit["source_url"],
                    input_license=credit["license"],
                )
                export(dest, m, b[0], f, l, 0, b)
        print(key, row.get("error", row.get("policy")), flush=True)
        rows.append(row)
    summary = {}
    for group in ("inspector", "source", "komachi", "amarillo"):
        data = [r for r in rows if r["group"] == group]
        valid = [r for r in data if "error" not in r]
        s = {"attempts": len(data), "accepted": len(valid)}
        for k in ("fixed", "globe", "supervised", "policy"):
            if valid and k in valid[0]:
                s[k] = {
                    j: float(np.mean([r[k][j] for r in valid]))
                    for j in ("eyes", "brows", "mean")
                }
        summary[group] = s
        print(group, s)
    (OUT / "audit.json").write_text(
        json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    if "--cache" in sys.argv:
        cache()
    evaluate()
