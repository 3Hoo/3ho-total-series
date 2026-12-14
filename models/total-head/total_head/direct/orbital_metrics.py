"""Held-out frame predictions, output geometry, and a matched constant ablation."""

import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .aperture_metrics import describe, evaluate, mask, parts, reference, score
from .fit_orbital import validation
from .orbital import OUT, refine
from .transfer import BASE, read


def frame(eye, span):
    return eye[0] / span * np.r_[1.0, eye[2:4]]


def run():
    x, y = validation(224)
    with np.load(OUT / "six/model.npz") as z:
        pred = (x @ z["matrix"] + z["bias"]).clip(z["low"], z["high"])
    fixed = np.array(read(OUT / "six/training.json")["gabby_mean"])
    test = {}
    for name, values in (
        ("learned", pred),
        ("mean", fixed),
        ("permuted", np.roll(pred, 2, axis=0)),
    ):
        d = np.abs(values - y)
        test[name] = {"mae": float(d.mean()), "dimensions": d.mean(0).tolist()}
    print(test, flush=True)
    evaluate(OUT, BASE / "canthus", {"test": test})
    data = read(OUT / "metrics.json")

    def one(k):
        v, groups = reference(k)
        skin = v[np.unique(groups["Skin"])]
        goal = frame(
            data["cases"][k]["reference"], abs(skin[skin[:, 1] > 0.06, 0]).max()
        )
        row = {"reference": goal.tolist()}
        for name, p in [("before", BASE / "canthus"), ("after", OUT)]:
            with np.load(p / "validation" / (k + ".npz")) as z:
                a = z["vertices"]
                f = z["faces"]
                l = z["lid"]
                uv = z["uv"]
                m = json.loads(z["meta"].item())
            near = a[0, : len(l)]
            measured = frame(
                data["cases"][k][name], abs(near[near[:, 1] > 0.06, 0]).max()
            )
            row[name] = measured.tolist()
            row[name + "_mae"] = float(abs(measured - goal).mean())
            if name == "before" and k.startswith("gabby_"):
                m["_uv"] = uv
                with np.load(BASE / "aperture/validation" / (k + ".npz")) as z:
                    meta, b, g, _ = refine(m, a, f, l, z["vertices"], fixed)
                obs = describe(mask(*parts(b[0], g, m["parts"]), res=960))
                row["constant_iou"] = score(obs, describe(mask(v, groups, res=960)))[4]
                row["constant_gain"] = meta["orbital"]["gain"]
                row["constant_mae"] = float(
                    abs(frame(obs[0], abs(b[0, : len(l), 0]).max()) - goal).mean()
                )
            if name == "after":
                row["orbital"] = m["orbital"]
        return k, row

    with ThreadPoolExecutor(3) as pool:
        results = dict(pool.map(one, data["cases"]))
    summary = {}
    for group in ("gabby", "inspector", "amarillo", "source", "all"):
        keys = [k for k in results if k.startswith(group + "_") or group == "all"]
        metrics = {}
        for name in ("before", "after"):
            metrics[name + "_mae"] = float(
                np.mean([results[k][name + "_mae"] for k in keys])
            )
            metrics[name + "_iou"] = float(
                np.mean([data["cases"][k][name + "_metrics"][4] for k in keys])
            )
        if group == "gabby":
            for attr in ("constant_mae", "constant_iou"):
                metrics[attr] = float(np.mean([results[k][attr] for k in keys]))
            metrics["better_than_constant"] = sum(
                data["cases"][k]["after_metrics"][4] > results[k]["constant_iou"]
                for k in keys
            )
        summary[group] = metrics
        print(group, metrics, flush=True)
    (OUT / "frames.json").write_text(
        json.dumps({"test": test, "cases": results, "summary": summary}, indent=2),
        encoding="utf8",
    )


if __name__ == "__main__":
    run()
