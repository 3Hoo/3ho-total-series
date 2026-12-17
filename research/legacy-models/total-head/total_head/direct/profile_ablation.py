"""Change only the new section targets. Preserve each existing rig and image confidence."""

import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .contour_metrics import output
from .fit_profile import devrow
from .profile_fit import OUT, correct
from .transfer import BASE, read


def run():
    cases = read(OUT / "metrics.json")["cases"]
    with np.load(OUT / "six/model.npz") as z:
        x = np.stack([devrow(i)[0] for i in range(224, 256)])
        predicted = (x @ z["matrix"] + z["bias"]).clip(z["low"], z["high"])
    mean = np.array(read(OUT / "six/training.json")["gabby_mean"])
    with np.load(BASE / "anime_rig/six/model.npz") as z:
        template = z["controls"][0, :2358]

    def one(k):
        ref = cases[k]["reference"]
        with np.load(OUT / "validation" / (k + ".npz")) as z:
            info = json.loads(z["meta"].item())["profile_fit"]
        with np.load(BASE / "contour/validation" / (k + ".npz")) as z:
            m = json.loads(z["meta"].item())
            a = z["vertices"]
            f = z["faces"]
            l = z["lid"]
        i = int(k.split("_")[1]) - 224
        if not np.allclose(predicted[i], info["profile"], atol=2e-5):
            raise ValueError("Feature drift")
        stats = {"predicted": cases[k]["contour_errors"], "trust": info["trust"]}
        for label, goal in [("mean", mean), ("permuted", predicted[(i - 2) % 32])]:
            try:
                new, b, _, _ = correct(
                    m, a, f, l, goal, info["similarity"], info["trust"], template
                )
            except ValueError as exc:
                stats["error"] = str(exc)
                continue
            d = abs(output(new, b, f)[0] - ref)
            stats[label] = [
                float(d[:47].mean()),
                float(d[:18].mean()),
                float(d[18:47].mean()),
                *d[-3:].tolist(),
            ]
        return k, stats

    with ThreadPoolExecutor(max_workers=2) as pool:
        logs = dict(pool.map(one, [k for k in cases if k.startswith("gabby_")]))
    rows = [r for r in logs.values() if "error" not in r]
    info = {
        k: np.mean([r[k] for r in rows], axis=0).tolist()
        for k in ["predicted", "mean", "permuted"]
    }
    info.update(
        count=len(rows), improved=sum(r["predicted"][0] < r["mean"][0] for r in rows)
    )
    print(info)
    (OUT / "ablation.json").write_text(
        json.dumps({"summary": info, "cases": logs}, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    run()
