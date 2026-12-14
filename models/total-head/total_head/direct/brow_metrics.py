"""Compare eyebrow extent, profile and occupied area with original production meshes."""

import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .aperture_metrics import evaluate, parts, reference
from .audit_envelope import raster
from .brow import OUT, measure, refine
from .fit_brow import labels
from .fit_orbital import validation
from .transfer import BASE, read


def samples(v, t, eye):
    skin = v[np.unique(t["Skin"])]
    span = abs(skin[skin[:, 1] > 0.06, 0]).max()
    row = measure(v, t, eye, span)
    q = np.vstack([tri for name, tri in t.items() if name.split(".")[0] == "Brow"])
    # Skin half-width is 512 pixels, and the eye centre is on row 768.
    p = np.column_stack(
        [512 * (1 + v[:, 0] / span), 768 - 512 * (v[:, 2] - eye) / span, -v[:, 1]]
    )
    if p[q, :2].min() < 0 or p[q, :2].max() >= 1024:
        raise ValueError("Cropped projected brow")
    active = np.isfinite(raster(p.astype(float), q, 1024))
    if not 100 < active.sum() < 150000:
        raise ValueError("Invalid projected coverage")
    return row, active


def score(pair, truth):
    y, p = pair
    target, ref = truth
    d = np.abs(y - target)
    return {
        "mae": float(d.mean()),
        "endpoints": float(d[:, :2].mean()),
        "arc": float(d[:, 2:17].mean()),
        "thickness": float(d[:, 17:].mean()),
        "iou": float((p & ref).sum() / (p | ref).sum()),
        "profile": y.tolist(),
    }


def run():
    x, y = validation(224, labels)
    with np.load(OUT / "six/model.npz") as z:
        estimate = (x @ z["matrix"] + z["bias"]).clip(z["low"], z["high"])
    mean = np.array(read(OUT / "six/training.json")["gabby_mean"])
    test = {
        name: float(abs(p - y).mean())
        for name, p in [
            ("learned", estimate),
            ("mean", mean),
            ("permuted", np.roll(estimate, 2, axis=0)),
        ]
    }
    print(test, flush=True)
    evaluate(OUT, BASE / "sagittal")
    cases = read(OUT / "metrics.json")["cases"]

    def one(key):
        target = samples(*reference(key), cases[key]["reference"][1])
        row = {"reference": target[0].tolist()}
        with np.load(OUT / "validation" / (key + ".npz")) as z:
            info = json.loads(z["meta"].item())["brow"]
            row["detail"] = info
        for name, root in [("before", BASE / "sagittal"), ("after", OUT)]:
            with np.load(root / "validation" / (key + ".npz")) as z:
                m = json.loads(z["meta"].item())
                a, f, l = z["vertices"], z["faces"], z["lid"]
                m["_uv"] = z["uv"]
            eye = cases[key][name][1]
            row[name] = score(samples(*parts(a[0], f, m["parts"]), eye), target)
            if name == "before" and key.startswith(("gabby", "amarillo", "inspector")):
                fixed = key.startswith("gabby")
                reg = mean.reshape(2, 32) if fixed else np.array(info["regression"])
                # Gabby uses the global estimate at full confidence. For unseen
                # families keep the same prior blend but withhold local detections.
                zero = np.zeros((96, 96))
                revised, b, g, _ = refine(m, a, f, l, (reg, zero, zero))
                row["control"] = score(
                    samples(*parts(b[0], g, revised["parts"]), eye), target
                )
        return key, row

    with ThreadPoolExecutor(3) as pool:
        results = dict(pool.map(one, cases))
    summary = {}
    for group in ("gabby", "inspector", "amarillo", "source", "all"):
        rows = [
            r for k, r in results.items() if group == "all" or k.startswith(group + "_")
        ]
        s = {"count": len(rows)}
        for method in ("before", "after", "control"):
            if any(method not in r for r in rows):
                continue
            s[method] = {
                k: float(np.mean([row[method][k] for row in rows]))
                for k in ("mae", "endpoints", "arc", "thickness", "iou")
            }
            if method != "after":
                s["improved_" + method] = sum(
                    row["after"]["iou"] > row[method]["iou"] for row in rows
                )
        summary[group] = s
        print(
            group,
            s["improved_before"],
            s["before"]["iou"],
            s["after"]["iou"],
            s.get("control", {}).get("iou"),
            flush=True,
        )
    (OUT / "brows.json").write_text(
        json.dumps({"summary": summary, "test": test, "cases": results}),
        encoding="utf8",
    )


if __name__ == "__main__":
    run()
