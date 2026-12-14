"""Held-out targets for visible eye shape. No training entry point uses this module."""

import json

import numpy as np

from .aperture import OUT, moments
from .eye_targets import mask, native, parts, tri
from .transfer import BASE, read


def reference(key):
    if key.startswith("gabby_"):
        return native("gabby_mid", int(key[6:]) // 2)
    if key.startswith("inspector_"):
        return native("inspector", 0)
    if key.startswith("source_"):
        return native("komachi", 0)
    if not key.startswith("amarillo_"):
        raise ValueError(key)
    from .audit_sheet import OTHER, external

    next(external())
    with np.load(OTHER / "target.npz") as z:
        q = z["vertices"]
        v = (q - 0.5 * (q.max(0) + q.min(0))) * 2 / np.ptp(q, axis=0).max()
        return v, {
            k: tri(z["faces"][z["role"] == i])
            for i, k in enumerate(("Skin", "Eye", "Iris", "Brow", "Lash"))
        }


def describe(a):
    from scipy.ndimage import map_coordinates

    cur = moments(a)
    n = len(a)
    # Uniform scale by centre spacing and vertical translation only.
    # The output grid retains each eye's aspect and the tilt of both margins.
    x0, z0 = cur[:2]
    q = np.arange(256) / 256.0 - 0.5
    u, z = np.meshgrid(1 + q * 3.6, q * 3.6)
    aligned = []
    for sign in (-1, 1):
        pixels = np.array(
            [(1.0 - z0 - z * x0) * n / 2 - 0.5, (1.0 + sign * u * x0) * n / 2 - 0.5]
        )
        aligned.append(map_coordinates(a.astype(np.uint8), pixels, order=0) > 0)
    return cur, np.stack(aligned)


def score(shapes, ref):
    measure, active = shapes
    goal, orig = ref
    diff = abs(measure[2:] - goal[2:])
    return [
        *diff.tolist(),
        float(diff.mean()),
        float((active & orig).sum() / (active | orig).sum()),
        float(abs(measure[3] / measure[2] - goal[3] / goal[2])),
    ]


def run():
    from .fit_aperture import capture

    x, y, s = [
        np.stack(a) for a in zip(*(capture(i) for i in range(224, 256)), strict=True)
    ]
    if len(np.unique(s, axis=0)) != 16 or not np.array_equal(s[::2], s[1::2]):
        raise ValueError("Test split")
    with np.load(OUT / "six/model.npz") as z:
        guess = (x @ z["matrix"] + z["bias"]).clip(z["low"], z["high"])
    mean = read(OUT / "six/training.json")["gabby_mean"]
    test = {
        k: float(abs(y - a).mean())
        for k, a in [
            ("model", guess),
            ("mean", mean),
            ("permuted", np.roll(guess, 2, axis=0)),
        ]
    }
    print(test, flush=True)
    evaluate(OUT, BASE / "profile_fit", {"gabby_test": test})


def evaluate(output, baseline, extras=None):
    rows = {}
    for key, d in read(output / "audit.json").items():
        if "error" in d:
            continue
        ref = describe(mask(*reference(key), res=960))
        row = {"reference": ref[0].tolist()}
        for name, root in [("before", baseline), ("after", output)]:
            with np.load(root / "validation" / (key + ".npz")) as z:
                m = json.loads(z["meta"].item())
                args = parts(z["vertices"][0], z["faces"], m["parts"])
                visible = mask(*args, res=960)
                if name == "after":
                    row["model"] = m["aperture"]
                    row["raster_disagreement"] = int(
                        np.count_nonzero(
                            mask(*args, res=512) != mask(*args, res=512, portable=True)
                        )
                    )
                if output.name == "canthus":
                    bare = mask(*args, res=960, lashes=False)
                    row[name + "_lash_occlusion"] = float(
                        (bare & ~visible).sum() / bare.sum()
                    )
                obs = describe(visible)
                row[name] = obs[0].tolist()
                row[name + "_metrics"] = score(obs, ref)
        rows[key] = row
    summary = {}
    for group in ("gabby", "inspector", "amarillo", "source"):
        sel = [v for k, v in rows.items() if k.startswith(group + "_")]
        before, after = [
            np.array([r[name + "_metrics"] for r in sel])
            for name in ("before", "after")
        ]
        summary[group] = {
            "count": len(sel),
            "before": before.mean(0).tolist(),
            "after": after.mean(0).tolist(),
            "better_iou": int((after[:, 4] > before[:, 4]).sum()),
            "better_error": int((after[:, 3] < before[:, 3]).sum()),
        }
        print(
            group,
            len(sel),
            before.mean(0).round(4),
            after.mean(0).round(4),
            summary[group]["better_iou"],
        )
    report = {
        "fields": ["width", "height", "slope", "mae", "iou", "aspect"],
        "summary": summary,
        "cases": rows,
        **(extras or {}),
    }
    (output / "metrics.json").write_text(json.dumps(report, indent=2), encoding="utf8")


if __name__ == "__main__":
    run()
