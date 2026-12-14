"""Keep all other image-dependent stages and replace only the new proportions."""

import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .contour import OUT, build
from .contour_metrics import output
from .cranial_audit import heldout
from .transfer import BASE, read


def run():
    with np.load(BASE / "anime_rig/six/model.npz") as z:
        model = dict(z)
    data = {}
    for k in ("completion", "policy"):
        with np.load(BASE / "cranial" / (k + ".npz")) as z:
            data.update(dict(z))
    with np.load(OUT / "six/model.npz") as z:
        net = dict(z)
    net["matrix"] = np.zeros_like(net["matrix"])
    net["bias"] = np.asarray(
        read(OUT / "six/training.json")["gabby_mean"], dtype=np.float32
    )
    cases = read(OUT / "metrics.json")["cases"]

    def one(item):
        key, x, _ = item
        try:
            m, b, f, _ = build(x, model, data, net)
        except ValueError as e:
            return key, {"error": str(e)}
        coords = output(m, b, f)[0]
        err = abs(coords - cases[key]["reference"])
        return key, {
            "mean": [
                float(err[:47].mean()),
                float(err[:18].mean()),
                float(err[18:47].mean()),
                *err[-3:].tolist(),
            ],
            "predicted": cases[key]["contour_errors"],
        }

    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = dict(pool.map(one, heldout()))
    valid = [d for d in rows.values() if "error" not in d]
    summary = {
        k: np.mean([r[k] for r in valid], axis=0).tolist()
        for k in ["mean", "predicted"]
    }
    summary.update(
        count=len(valid), improved=sum(r["predicted"][0] < r["mean"][0] for r in valid)
    )
    print(summary)
    (OUT / "ablation.json").write_text(
        json.dumps({"summary": summary, "cases": rows}, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    run()
