"""Whole-artist holdouts plus a paired rerun of the production calibration panel."""

import argparse
import json

import numpy as np

from .adaptive import refine
from .audit_rings import summary, test
from .cross_eval import distance, eye_error
from .diverse_fit import OUT, SOURCES, samples
from .mesh_io import export, validate_prediction
from .portable import HEAD, PORTRAIT, decode, topology, weights
from .transfer import BASE, RUN, apply_transfer, read, read_model

POLICY = BASE / "ring_policy/local.json"


def framed(folder):
    result = folder / "framed"
    result.mkdir(exist_ok=True)
    model = read_model(folder / "anatomy.npz", HEAD)
    np.savez(result / "anatomy.npz", **model, framed=True)
    return result


def routed(folder):
    result = folder / "routed"
    result.mkdir(exist_ok=True)
    base = read_model(RUN / "anatomy.npz", HEAD)
    new = read_model(folder / "anatomy.npz", HEAD)
    with np.load(folder / "train.npz", allow_pickle=False) as z:
        x, g = z["x"], z["groups"]
        centroids = np.stack([x[g == i].mean(0) for i in np.unique(g)])
        centroids /= np.linalg.norm(centroids, axis=1, keepdims=True)
    # Half the separation from each new training centroid to its nearest
    # previous family. Neither the held person nor the calibration panel is used.
    margin = 0.5 * np.median(1.0 - (centroids[4:] @ centroids[:4].T).max(1))
    if not np.isfinite(margin) or margin <= 0:
        raise ValueError("Duplicate source")
    for k in ("center", "lower", "upper"):
        new[k] = base[k]
    np.savez(
        result / "anatomy.npz",
        **new,
        source_centers=centroids,
        source_margin=margin,
        old_matrix=base["matrix"],
        old_bias=base["bias"],
        old_w=base["w"],
    )
    return result


def evaluate():
    ck = weights(HEAD, PORTRAIT)
    policy = read(POLICY)
    f, labels = topology(ck)
    rows = []
    for name in SOURCES:
        for mode, folder in [
            ("original", RUN),
            ("expanded", OUT / ("without_" + name)),
            ("framed", framed(OUT / ("without_" + name))),
            ("routed", routed(OUT / ("without_" + name))),
        ]:
            model = read_model(folder / "anatomy.npz", HEAD)
            for i, (patch, _, _, screen, skin, eyes, credit) in enumerate(
                samples(name)
            ):
                if any(
                    c["source_sha256"] == credit["source_sha256"]
                    or c["family"] == credit["family"]
                    for c in json.loads(model["credits"].item())
                ):
                    raise ValueError("Holdout leakage")
                state, _ = decode(patch, ck)
                meta = ck["topology"]["meta"].copy()
                n = meta["parts"][0][1]
                mean = ck["model"]["mean"].reshape(state.shape)
                values, report = apply_transfer(
                    state, mean, meta["parts"], f, ck["reference"], patch, model, policy
                )
                meta.update(report)
                meta.update(
                    center=[0.0, 0.0, 0.0],
                    scale=1.0,
                    _uv=ck["topology"]["uv"],
                    globe_step=ck["step"],
                    manual_pose="Neutral",
                    input_credit=credit["credit"],
                    input_source=credit["source_url"],
                    input_license=credit["license"],
                )
                meta["changes"] += " Out-of-family prediction, no appearance transfer."
                final, v, top, w = refine(meta, values, f, labels, policy)
                if not validate_prediction(final, v[0], top, w, 0, v)[3]:
                    raise ValueError("Invalid head")
                if mode != "original" and i == 0:
                    export(folder / "unseen", final, v[0], top, w, 0, v)
                keys = np.asarray(report["screen_anchors_24"])
                row = {
                    "name": name,
                    "view": i,
                    "mode": mode,
                    "screen_error": float(
                        np.linalg.norm(screen - keys, axis=1).mean() / 24
                    ),
                    "eye_center": eye_error(v[0], final["parts"], eyes),
                    "donor_p95": distance(v[0, :n], mean[0, :n]),
                    "loops_added_faces": final["ring_policy"]["added"],
                }
                if credit["complete_scalp"]:
                    row["identity_p95"] = distance(v[0, :n], skin)
                rows.append(row)
    (OUT / "holdout.json").write_text(json.dumps(rows, indent=2), encoding="utf8")
    for k in SOURCES:
        for mode in ("original", "expanded", "framed", "routed"):
            print(
                k,
                mode,
                stats([r for r in rows if r["name"] == k and r["mode"] == mode]),
            )


def stats(rows):
    metrics = {
        k: float(np.mean([r[k] for r in rows]))
        for k in ("screen_error", "identity_p95", "eye_center", "donor_p95")
        if k in rows[0]
    }
    if "identity_p95" in metrics:
        metrics["closer_to_donor"] = sum(
            r["donor_p95"] < r["identity_p95"] for r in rows
        )
    return metrics


def panel(recompute, out):
    if recompute:
        rows = test(read(POLICY), True, out / "anatomy.npz", out)
        (out / "audit.json").write_text(
            json.dumps({"rows": rows, "summary": summary(rows)}, indent=2),
            encoding="utf8",
        )
    before = read(BASE / "local_eval/local.json")["rows"]
    after = read(out / "audit.json")["rows"]
    if len(before) != 51 or [r["name"] for r in before] != [r["name"] for r in after]:
        raise ValueError("Unpaired evaluation")
    for rows in (before, after):
        print("panel", stats([r for r in rows if r["fold"] == "calibration"]))
    print(
        "native topology changes",
        sum(
            a["digest"] != b["digest"]
            for a, b in zip(before, after, strict=True)
            if a["fold"] == "native"
        ),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--panel", action="store_true")
    args = p.parse_args()
    evaluate()
    panel(args.panel, OUT / "six")
    panel(args.panel, framed(OUT / "six") if args.panel else OUT / "six/framed")

    panel(args.panel, routed(OUT / "six") if args.panel else OUT / "six/routed")
