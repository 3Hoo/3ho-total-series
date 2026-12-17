"""Recompute side contours on interleaved heights and compare to a fixed profile fit."""

import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .aperture_metrics import evaluate as eyes
from .aperture_metrics import parts, reference
from .contour import CUT
from .fit_orbital import validation
from .fit_sagittal import labels
from .sagittal import BASE, OUT, centered, refine, sections
from .transfer import read

HEIGHTS = np.linspace(0.048, 1.207, 73)
YAW = np.array([90.0, 75.0, 60.0, 45.0])


def measure(v, t, chin, eye):
    return centered(sections(v, t, chin, eye, HEIGHTS, 90.0 - YAW))


def score(q, y):
    delta = np.abs(q - y)
    return {
        "mae": float(delta.mean()),
        "views": delta.mean(0).tolist(),
        "bands": [
            float(delta[mask, 0].mean())
            for mask in (
                HEIGHTS < 0.25,
                (HEIGHTS >= 0.25) & (HEIGHTS < 0.54),
                (HEIGHTS >= 0.54) & (HEIGHTS < 1.0),
                HEIGHTS >= 1.0,
            )
        ],
    }


def run():
    x, y = validation(224, labels)
    with np.load(OUT / "six/model.npz") as z:
        raw = (x @ z["matrix"] + z["bias"]).clip(z["low"], z["high"])
    yhat = raw.reshape(32, -1, 3)
    yhat = (yhat - yhat[:, :, :1].mean(1, keepdims=True)).reshape(raw.shape)
    mean = np.array(read(OUT / "six/training.json")["gabby_mean"])
    test = {
        k: float(np.abs(y - a).mean())
        for k, a in [
            ("learned", yhat),
            ("fixed", mean),
            ("permuted", np.roll(yhat, 2, axis=0)),
        ]
    }
    print(test, flush=True)
    eyes(OUT, BASE / "orbital")
    rows = read(OUT / "metrics.json")["cases"]

    def one(k):
        source = {
            "gabby": "gabby_mid",
            "source": "komachi",
            "inspector": "inspector",
            "amarillo": "amarillo",
        }[k.split("_")[0]]
        v, t = reference(k)
        skin = v[t["Skin"].ravel()]
        target = measure(
            v, t, skin[skin[:, 1] < CUT[source], 2].min(), rows[k]["reference"][1]
        )
        row = {"reference": target.tolist()}
        for name, path in [("before", BASE / "orbital"), ("after", OUT)]:
            with np.load(path / "validation" / (k + ".npz")) as z:
                a, f, l = z["vertices"], z["faces"], z["lid"]
                m = json.loads(z["meta"].item())
                uv = z["uv"]
            chin = a[0, :2358, 2].min()
            eye = rows[k][name][1]
            q = measure(*parts(a[0], f, m["parts"]), chin, eye)
            row[name] = q.tolist()
            row[name + "_metrics"] = score(q, target)
            if name == "before" and source == "gabby_mid":
                m["_uv"] = uv
                meta, b, _, _ = refine(m, a, f, l, mean.reshape(-1, 3))
                fixed = measure(*parts(b[0], f, m["parts"]), chin, eye)
                row["fixed_metrics"] = score(fixed, target)
                row["fixed_gain"] = meta["sagittal"]["gain"]
            if name == "after":
                row["fit"] = m["sagittal"]
        return k, row

    with ThreadPoolExecutor(3) as pool:
        cases = dict(pool.map(one, rows))
    report = {}
    for tag in ("gabby", "amarillo", "source", "inspector", "all"):
        sel = [d for k, d in cases.items() if tag == "all" or k.startswith(tag + "_")]
        r = {"count": len(sel)}
        for stage in (
            ["before", "after", "fixed"] if tag == "gabby" else ["before", "after"]
        ):
            r[stage] = {
                attr: np.mean(
                    [s[stage + "_metrics"][attr] for s in sel], axis=0
                ).tolist()
                for attr in ["mae", "views", "bands"]
            }
            if stage != "after":
                r["better_" + stage] = sum(
                    s["after_metrics"]["mae"] < s[stage + "_metrics"]["mae"]
                    for s in sel
                )
        report[tag] = r
        print(
            tag,
            len(sel),
            r["better_before"],
            r["before"]["mae"],
            r["after"]["mae"],
            flush=True,
        )
    (OUT / "depth.json").write_text(
        json.dumps(
            {
                "test": test,
                "heights": HEIGHTS.tolist(),
                "yaw": YAW.tolist(),
                "summary": report,
                "cases": cases,
            }
        ),
        encoding="utf8",
    )


if __name__ == "__main__":
    run()
