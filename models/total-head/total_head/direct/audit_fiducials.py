"""Compare the same unseen artist views before and after landmark supervision."""

import json

import numpy as np

from .adaptive import refine
from .audit_rings import summary, test
from .cross_eval import distance, eye_error
from .diverse_eval import POLICY, stats
from .diverse_fit import OUT, SOURCES, samples
from .fiducials import anchors
from .fit_fiducials import LAND, examples
from .mesh_io import export, validate_prediction
from .portable import HEAD, PORTRAIT, decode, topology, weights
from .transfer import apply_transfer, read, read_model


def record(name, m, v, f, w):
    out = LAND / "validation"
    out.mkdir(exist_ok=True)
    meta = {
        k: m[k]
        for k in (
            "parts",
            "poses",
            "ring_policy",
            "separation",
            "training_credits",
            "input_credit",
            "input_source",
        )
        if k in m
    }
    np.savez(out / (name + ".npz"), meta=json.dumps(meta), vertices=v, faces=f, lid=w)


def compare():
    head = weights(HEAD, PORTRAIT)
    policy = read(POLICY)
    f, lid = topology(head)
    results = []
    for name in SOURCES:
        fold = "without_" + name
        dst = LAND / fold
        y = next(examples(name))[1]
        source = OUT.parent / "landmarks" / fold
        with np.load(source / "fit.npz", allow_pickle=False) as z:
            if name in z["ids"].tolist():
                raise ValueError("Seen identity")
        before = (
            OUT.parent / "landmarks/oral" / fold
            if LAND.name == "dental"
            else OUT / fold / "routed"
        )
        for variant, path in [("before", before), ("after", dst)]:
            model = read_model(path / "anatomy.npz", HEAD)
            for i, (x, _, _, _, skin, eye, credit) in enumerate(samples(name)):
                if any(
                    c["source_sha256"] == credit["source_sha256"]
                    for c in json.loads(model["credits"].item())
                ):
                    raise ValueError("Unseen artist in weights")
                meta = head["topology"]["meta"].copy()
                state, _ = decode(x, head)
                mean = head["model"]["mean"].reshape(state.shape)
                raw, detail = apply_transfer(
                    state, mean, meta["parts"], f, head["reference"], x, model, policy
                )
                meta.update(detail)
                meta.update(
                    center=[0.0, 0.0, 0.0],
                    scale=1.0,
                    _uv=head["topology"]["uv"],
                    globe_step=head["step"],
                    manual_pose="Neutral",
                    input_credit=credit["credit"],
                    input_source=credit["source_url"],
                    input_license=credit["license"],
                )
                meta["changes"] += (
                    " Out-of-family portrait. Landmark supervision trial, no appearance transfer."
                )
                edited, v, t, regions = refine(meta, raw, f, lid, policy)
                if not validate_prediction(edited, v[0], t, regions, 0, v)[3]:
                    raise ValueError("Over budget")
                if variant == "after" and LAND.name == "dental":
                    record(f"{name}_{i}", edited, v, t, regions)
                if i == 0 and variant == "after":
                    folder = path / "unseen"
                    export(folder, edited, v[0], t, regions, 0, v)
                    np.savez_compressed(
                        folder / "parent.npz",
                        control_vertices=raw,
                        faces_local=f,
                        lid=lid,
                        uv=meta["_uv"],
                    )
                a = anchors(raw[0], meta["parts"])
                err = np.linalg.norm(a - y, axis=1) * 0.5
                n = meta["parts"][0][1]
                row = {
                    "case": name,
                    "view": i,
                    "mode": variant,
                    "eye_center": eye_error(v[0], edited["parts"], eye),
                    "landmarks": float(err.mean()),
                    "brows": float(err[2:4].mean()),
                    "nose": float(err[4]),
                    "mouth": float(err[5]),
                    "corners": float(err[6:].mean()),
                    "update": detail.get("landmark_update", 0.0),
                    "min_dot": detail["min_normal_dot"],
                    "shape": a.tolist(),
                    "target": y.tolist(),
                }
                if credit["complete_scalp"]:
                    row["identity_p95"] = distance(raw[0, :n], skin)
                results.append(row)
            print(
                name,
                variant,
                {
                    k: round(float(np.mean([r[k] for r in results[-7:]])), 4)
                    for k in row
                    if k not in ("case", "mode", "view", "shape", "target")
                },
                flush=True,
            )
    (LAND / "held.json").write_text(json.dumps(results, indent=2), encoding="utf8")


def panel():
    dst = LAND / "six"
    rows = test(
        read(POLICY),
        True,
        dst / "anatomy.npz",
        dst,
        record if LAND.name == "dental" else None,
    )
    prior = (
        OUT.parent / "landmarks/oral/six/audit.json"
        if LAND.name == "dental"
        else OUT / "six/routed/audit.json"
    )
    previous = read(prior)["rows"]
    if [r["name"] for r in rows] != [r["name"] for r in previous]:
        raise ValueError("Unpaired comparison")
    report = {"summary": summary(rows), "rows": rows}
    for key, data in [("before", previous), ("after", rows)]:
        report[key] = stats([r for r in data if r["fold"] == "calibration"])
        print(key, report[key], flush=True)
    (dst / "audit.json").write_text(json.dumps(report, indent=2), encoding="utf8")


if __name__ == "__main__":
    import sys

    if "--lips" in sys.argv or "--oral" in sys.argv:
        from .lip_contact import lip_triangles

        with np.load(LAND.parent / "vincent/topology.npz", allow_pickle=False) as z:
            upper, lower = lip_triangles(z["faces"], z["lid"], "--oral" in sys.argv)
        LAND = LAND / ("oral" if "--oral" in sys.argv else "lips")
        for fold in ("six", "without_sam", "without_inspector"):
            out = LAND / fold
            out.mkdir(parents=True, exist_ok=True)
            with np.load(LAND.parent / fold / "anatomy.npz", allow_pickle=False) as z:
                np.savez(out / "anatomy.npz", **z, lip_upper=upper, lip_lower=lower)
    if "--dental" in sys.argv:
        LAND = OUT.parent / "dental"
    compare()
    panel()
