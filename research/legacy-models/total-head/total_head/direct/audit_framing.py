"""Compare identical source images before and after fitting camera-aware proportions."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .adaptive import refine
from .audit_envelope import depth_for, inputs, scores, support
from .cross_eval import distance, eye_centers
from .fit_framing import OUT
from .mesh_io import export, validate_prediction
from .portable import HEAD, PORTRAIT, decode, topology, weights
from .transfer import BASE, apply_transfer, read, read_model, slots

PRE = BASE / "tissue"


def measure(v, m, f, labels, complete, mean):
    skin, eyes, pix, land, _ = labels
    out = scores(v, m["parts"], f, skin, eyes, support(skin), pix, land, complete)
    eye = eye_centers(eyes)
    p = slots(v, m["parts"])
    pred = np.stack([p[k].mean(0) for k in ("Eye.L", "Eye.R")])
    for i, k in enumerate(("spacing", "depth", "height")):
        out[k] = float(abs(eye[:, i] - pred[:, i]).mean() / 2)
    out["gap"] = float(abs(np.diff(eye[:, 0]) - np.diff(pred[:, 0])).item() / 2)
    out["donor"] = distance(v[:2924], mean[0, :2924])
    return out


def run(full=False):
    ck = weights(HEAD, PORTRAIT)
    ref = ck["reference"]
    f, lid = topology(ck)
    mean = ck["model"]["mean"].reshape(12, -1, 3)
    policy = read(BASE / "ring_policy/local.json")
    models = {
        fold: read_model(OUT / fold / "anatomy.npz", HEAD)
        for fold in ("six", "without_sam", "without_inspector")
    }
    root = OUT / "validation"
    root.mkdir(exist_ok=True)
    rows = {}

    def evaluate(case):
        key, name, fold, x, labels, save = case
        m = ck["topology"]["meta"].copy()
        with np.load(PRE / "validation" / (key + ".npz")) as z:
            prior = json.loads(z["meta"].item())
            old = z["vertices"]
            g = z["faces"]
        model = models[fold]
        if json.loads(model["credits"].item()) != prior["training_credits"]:
            raise ValueError("Invalid fold")
        raw, pose = decode(x, ck)
        v, info = apply_transfer(
            raw, mean, m["parts"], f, ref, x, model, policy, depth_for(key, model)
        )
        m["predicted_pose"] = m["poses"][pose]
        m.update(info)
        m.update(
            center=[0.0, 0.0, 0.0],
            scale=1.0,
            _uv=ck["topology"]["uv"],
            globe_step=ck["step"],
        )
        m["changes"] += (
            " Learned cross-rig envelope and metric projection scales, tooth assembly and pose-aware tissue correction."
        )
        if labels:
            credit = labels[-1]
            if any(
                c["source_sha256"] == credit["source_sha256"]
                for c in prior["training_credits"]
            ):
                raise ValueError("Training overlap")
            m.update(
                input_credit=credit["credit"],
                input_source=credit["source_url"],
                input_license=credit["license"],
                manual_pose="Neutral",
            )
        meta, a, t, w = refine(m, v, f, lid, policy, 0)
        if not validate_prediction(meta, a[0], t, w, 0, a)[3]:
            raise ValueError(key)
        row = {"key": key, "fold": fold, "identity": name, "rate": info["framing_rate"]}
        if labels:
            for stage, b, o, tri in (("before", old, prior, g), ("after", a, meta, t)):
                row[stage] = measure(b[0], o, tri, labels, name != "inspector", mean)
            print(
                key,
                round(row["rate"], 3),
                [round(row[k]["eye"], 4) for k in ("before", "after")],
                flush=True,
            )
        elif not np.array_equal(a, old) or not np.array_equal(t, g):
            raise ValueError("Changed native controls: " + key)
        if full and save:
            path = OUT / fold / (key if fold == "six" else "unseen")
            export(path, meta, a[0], t, w, 0, a)
        if full:
            saved = {
                k: meta[k]
                for k in (
                    "parts",
                    "poses",
                    "ring_policy",
                    "tissue",
                    "framing_rate",
                    "training_credits",
                    "separation",
                )
            }
            np.savez(
                root / (key + ".npz"),
                vertices=a,
                faces=t,
                lid=w,
                meta=json.dumps(saved),
            )
        return row

    with ThreadPoolExecutor(max_workers=4) as workers:
        for row in workers.map(
            evaluate, (case for case in inputs(ck) if full or case[4])
        ):
            rows[row["key"]] = row
            print("done", row["key"], flush=True)
    if len(rows) != (65 if full else 29):
        raise ValueError("Unexpected inventory")
    summary = {}
    for fold in models:
        subset = [r for r in rows.values() if r["fold"] == fold and "before" in r]
        summary[fold] = {}
        for stage in ("before", "after"):
            vals = {
                k: float(np.mean([r[stage][k] for r in subset]))
                for k in subset[0][stage]
            }
            if "p95" in vals:
                vals["closer_to_donor"] = sum(
                    r[stage]["p95"] > r[stage]["donor"] for r in subset
                )
            summary[fold][stage] = vals
            print(fold, stage, {k: round(v, 5) for k, v in vals.items()})
    (OUT / ("audit.json" if full else "trial.json")).write_text(
        json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    run("--full" in sys.argv)
