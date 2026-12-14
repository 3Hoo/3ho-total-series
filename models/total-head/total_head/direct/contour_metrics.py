"""Compare final meshes on horizontal plane cuts and the original artist meshes."""

import json

import numpy as np

from .contour import CUT, OUT, proportions
from .transfer import BASE, read, slots


def profile(x, f, eye, name):
    p = proportions(x, eye, name)
    half = np.max(abs(x[x[:, 1] > 0.06, 0]))
    chin = x[x[:, 1] < CUT[name], 2].min()
    tri = f[:, :3]
    if f.shape[1] == 4:
        tri = np.vstack([tri, f[f[:, 3] >= 0][:, [0, 2, 3]]])
    first = tri.ravel()
    second = np.roll(tri, 1, axis=1).ravel()
    a, b = x[first], x[second]
    # Project the front half only so the ear does not substitute for the cheek.
    widths = []
    for t in np.linspace(0.035, 1.25, 47):
        h = chin + t * (eye - chin)
        crossing = (a[:, 2] <= h) & (b[:, 2] > h) | (a[:, 2] > h) & (b[:, 2] <= h)
        u = a[crossing]
        d = b[crossing] - u
        section = u + (h - u[:, 2, None]) / d[:, 2, None] * d
        front = section[section[:, 1] <= 0, 0]
        if not len(front):
            raise ValueError((name, t))
        widths.append(float((front.max() - front.min()) / (2 * half)))
    return np.r_[widths, p[-3:]], p


def output(m, b, f):
    c = m["cranial"]
    v = slots(b[0] * c["divisor"] + np.array(c["origin"]), m["parts"])
    eye = np.mean([v[k][:, 2].mean() for k in ("Iris.L", "Iris.R")])
    return profile(v["Skin"][:2358], f[:2392], eye, "komachi")


def original(key):
    from .fit_fiducials import target

    if key.startswith("gabby_"):
        i = int(key.split("_")[1])
        with np.load(BASE / "identity_clean" / f"frame_{i:04d}.npz") as z:
            v = z["vertices"][0]
        name = "gabby_mid"
        with np.load(BASE / name / "pack.npz") as z:
            f = z["faces"][:2816]
        eye = target(name, v, read(BASE / name / "source.json")["parts"])[0, 2]
        return profile(v[:2818], f, eye, name)
    if key.startswith("source_"):
        with np.load(BASE / "komachi/pack.npz") as z:
            f = z["faces"][:2392]
            v = z["vertices"][0]
        eye = slots(v, read(BASE / "komachi/source.json")["parts"])["Iris.L"][
            :, 2
        ].mean()
        return profile(v[:2358], f, eye, "komachi")
    if key.startswith("inspector_"):
        folder = BASE / "diverse/inspector"
        _, _, n, nf = read(folder / "native.json")["parts"][0]
        with np.load(folder / "native.npz") as z:
            return profile(
                z["v"][:n], z["f"][:nf], z["marks"][:2, 2].mean(), "inspector"
            )
    if not key.startswith("amarillo_"):
        raise ValueError(key)
    from .audit_sheet import OTHER

    with np.load(OTHER / "target.npz") as z:
        q = z["vertices"]
        q = (q - 0.5 * (q.max(0) + q.min(0))) * 2 / np.ptp(q, axis=0).max()
        role = z["role"]
        iris = np.unique(z["faces"][role == 2])
        eye = q[iris[iris >= 0], 2].mean()
        f = z["faces"][role == 0]
        ids = np.unique(f[f >= 0])
        return profile(
            q[ids], np.where(f >= 0, np.searchsorted(ids, f), -1), eye, "amarillo"
        )


def test_prediction():
    from .fit_contour import gabby

    samples = [gabby(i) for i in range(224, 256)]
    x, y, settings = [np.stack([r[i] for r in samples]) for i in range(3)]
    if len(np.unique(settings, axis=0)) != 16 or not np.array_equal(
        settings[::2], settings[1::2]
    ):
        raise ValueError("Evaluation split")
    with np.load(OUT / "six/model.npz") as z:
        pred = (x @ z["matrix"] + z["bias"]).clip(z["low"], z["high"])
    mean = np.array(read(OUT / "six/training.json")["gabby_mean"])
    return {
        k: float(abs(v - y).mean())
        for k, v in [
            ("model", pred),
            ("constant", mean),
            ("permuted", np.roll(pred, 2, axis=0)),
        ]
    }


def run(root=OUT, baseline=BASE / "oral", predict_test=test_prediction):
    audit = read(root / "audit.json")
    cases = {}
    for key, status in audit.items():
        if "error" in status:
            continue
        goal, _ = original(key)
        row = {"reference": goal.tolist()}
        for name, src in [("previous", baseline), ("contour", root)]:
            with np.load(src / "validation" / (key + ".npz")) as z:
                m = json.loads(z["meta"].item())
                p, _ = output(m, z["vertices"], z["faces"])
                row[name] = p.tolist()
                err = abs(p - goal)
                row[name + "_errors"] = [
                    float(err[:47].mean()),
                    float(err[:18].mean()),
                    float(err[18:47].mean()),
                    *err[-3:].tolist(),
                ]
        cases[key] = row
    summary = {}
    for group in ["gabby", "inspector", "amarillo", "source"]:
        rows = [r for k, r in cases.items() if k.startswith(group + "_")]
        before, new = [
            np.array([r[name + "_errors"] for r in rows])
            for name in ("previous", "contour")
        ]
        summary[group] = {
            "count": len(rows),
            "improved": int((new[:, 0] < before[:, 0]).sum()),
            "previous": before.mean(0).tolist(),
            "contour": new.mean(0).tolist(),
        }
        print(
            group,
            len(rows),
            summary[group]["improved"],
            before.mean(0).round(4),
            new.mean(0).round(4),
            flush=True,
        )
    metrics = {
        "summary": summary,
        "cases": cases,
        "gabby_test": predict_test(),
        "fields": ["width", "lower18", "upper29", "height", "ear_center", "ear_span"],
    }
    (root / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf8")


if __name__ == "__main__":
    run()
