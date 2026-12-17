"""Surface coverage and visible depth of reconstructed heads against licensed native targets."""

import json

import numpy as np

from .audit_envelope import projection
from .audit_sheet import OTHER
from .cranial import BASE, OUT
from .transfer import read


def compare(x, f, reference, rf):
    result = {}
    for axis, (left, right) in enumerate(
        zip(projection(x, f), projection(reference, rf), strict=True)
    ):
        a, b = np.isfinite(left), np.isfinite(right)
        result[("front", "profile")[axis]] = float((a & b).sum() / (a | b).sum())
    left = projection(x * [1.0, -1.0, 1.0], f)[0]
    right = projection(reference * [1.0, -1.0, 1.0], rf)[0]
    region = np.isfinite(right) & (right > 0)
    both = region & np.isfinite(left) & (left > 0)
    result["rear_coverage"] = float(both.sum() / region.sum())
    result["rear_mae"] = float(np.abs(left[both] - right[both]).mean() / 2)
    return result


def run():
    with np.load(BASE / "gabby_mid/pack.npz") as z:
        gabby = z["faces"][:2816]
    info = read(OTHER / "case.json")
    if (
        info["source_sha256"]
        != "f2e6cf2ccc7799bb614a0b6ef982a2b9bbd446884c358796d5ba5eba5f2c22ad"
        or info["qualification"] != "reviewed and accepted"
    ):
        raise ValueError("Wrong external target")
    with np.load(OTHER / "target.npz") as z:
        v = z["vertices"]
        external = (v - (v.min(0) + v.max(0)) / 2) * 2 / np.ptp(v, axis=0).max()
        original = z["faces"][z["role"] == 0]
    results = {}
    for key, row in read(OUT / "audit.json").items():
        name = key.split("_")[0]
        if "error" in row or name not in ("amarillo", "gabby"):
            continue
        if name == "gabby":
            i = int(key.split("_")[1])
            if not 224 <= i < 256:
                raise ValueError("Not a reserved rig setting")
            with np.load(BASE / "identity_clean" / f"frame_{i:04d}.npz") as z:
                y = z["vertices"][0, :2818]
                rf = gabby
        else:
            y, rf = external, original
        with np.load(OUT / "validation" / (key + ".npz")) as z:
            m = json.loads(z["meta"].item())
            a = z["vertices"][0]
            f = z["faces"]
            _, n, t = m["parts"][0]
        results[key] = {
            "completed": compare(a[:n], f[:t], y, rf),
            "without_patch": compare(a[:2358], f[:2392], y, rf),
        }
    summary = {}
    for name in ("gabby", "amarillo"):
        selected = [r for k, r in results.items() if k.startswith(name + "_")]
        summary[name] = {
            k: {
                metric: float(np.mean([r[k][metric] for r in selected]))
                for metric in selected[0][k]
            }
            for k in selected[0]
        }
    print(summary)
    (OUT / "metrics.json").write_text(
        json.dumps({"summary": summary, "rows": results}, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    run()
