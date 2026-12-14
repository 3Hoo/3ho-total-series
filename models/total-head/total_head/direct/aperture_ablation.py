"""Compare the actual measured outlines when changing only the aperture prediction."""

import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .aperture import OUT, correct
from .aperture_metrics import describe, reference, score
from .eye_targets import mask, parts
from .transfer import BASE, read


def run():
    cases = read(OUT / "metrics.json")["cases"]
    mean = np.array(read(OUT / "six/training.json")["gabby_mean"])

    def one(key):
        # Compare the global regressor on unseen families and a fixed
        # training mean within Gabby. All other conditioning is identical.
        record = cases[key]
        net = record["model"]
        choice = mean if key.startswith("gabby_") else np.array(net["regression"])
        with np.load(BASE / "profile_fit/validation" / (key + ".npz")) as z:
            m = json.loads(z["meta"].item())
            b = z["vertices"]
            f = z["faces"]
            l = z["lid"]
        try:
            m, a, _, _ = correct(m, b, f, l, np.array(net["starting"]), choice)
        except ValueError as e:
            return key, {"error": str(e)}
        ref = describe(mask(*reference(key), res=960))
        result = describe(mask(*parts(a[0], f, m["parts"]), res=960))
        return key, {
            "control": score(result, ref),
            "model": record["after_metrics"],
            "strength": m["aperture"]["strength"],
        }

    with ThreadPoolExecutor(max_workers=2) as pool:
        records = dict(pool.map(one, [k for k in cases if not k.startswith("source_")]))
    summary = {}
    for group in ("gabby", "inspector", "amarillo"):
        rows = [
            r
            for k, r in records.items()
            if k.startswith(group + "_") and "error" not in r
        ]
        summary[group] = {
            k: np.mean([a[k] for a in rows], axis=0).tolist()
            for k in ("control", "model")
        }
        summary[group].update(
            count=len(rows), better=sum(a["model"][4] > a["control"][4] for a in rows)
        )
        print(group, summary[group], flush=True)
    (OUT / "ablation.json").write_text(
        json.dumps({"summary": summary, "cases": records}, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    run()
