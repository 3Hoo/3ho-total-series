"""Paired policy evaluation on held-out settings and independent production identities."""

import argparse
import json
from collections import Counter

import numpy as np

from .adaptive import WEIGHTS, refine
from .cross_eval import CHECKPOINT, cases, distance, eye_error
from .mesh_io import export, validate_prediction
from .portable import HEAD, PORTRAIT, decode, topology, weights
from .ring_policy import fingerprint
from .transfer import BASE, RUN, apply_transfer, read, read_model

OUT = BASE / "ring_eval"


def samples(head):
    for name, view, x, skin, eyes, info in cases():
        yield f"{name}_{view}", name, "calibration", x, (info,skin,eyes)
    for index in range(252, 288):
        stem = f"frame_{index:04d}"
        with np.load(
            BASE / "vincent/patches" / (stem + ".npz"), allow_pickle=False
        ) as z:
            yield stem, str(index // 3), "native", z["patches"], None


def energy(v, f):
    a, b, c, d = (v[:, ids] for ids in f.T)

    def dist(x):
        return np.linalg.norm(x, axis=-1)

    return np.log((dist(a - b) + dist(c - d)) / (dist(b - c) + dist(d - a))) ** 2


def compare(old, new, f, g, m, plan):
    # Report both raw and parent-weighted distortion. Equal child weights avoid
    # improving a metric just by giving more mass to small, nearly square faces.
    before = energy(old, f[:m][f[:m, 3] >= 0])
    after = energy(new, g[: m + plan["added"]][g[: m + plan["added"], 3] >= 0])
    delta = 0.0
    if plan["added"]:
        roots = np.array(plan["parents"])
        a = energy(old, f[roots])
        b = 0.5 * (energy(new, g[roots]) + energy(new, g[m : m + len(roots)]))
        delta = float((a - b).mean(0).sum() / before.shape[1])
    return {
        "before": float(before.mean()),
        "after_raw": float(after.mean()),
        "after": float(before.mean() - delta),
    }


def test(policy, save, anatomy=RUN / "anatomy.npz", output=None, record=None):
    ck = weights(HEAD, PORTRAIT)
    source = ck["topology"]["meta"]
    model = read_model(anatomy, CHECKPOINT)
    f, regions = topology(ck)
    rows = []
    for name, identity, fold, x, info in samples(ck):
        state, pose = decode(x, ck)
        meta = source.copy()
        values, detail = apply_transfer(
            state,
            ck["model"]["mean"].reshape(state.shape),
            meta["parts"],
            f,
            ck["reference"],
            x,
            model,
            policy,
        )
        meta.update(detail)
        meta.update(
            center=[0.0, 0.0, 0.0],
            scale=1.0,
            _uv=ck["topology"]["uv"],
            globe_step=ck["step"],
            predicted_pose=meta["poses"][pose],
        )
        meta["changes"] += (
            " Cross-rig image prediction. Authored Vincent UV and learned control states. Neutral review."
        )
        if info is not None:
            info, skin, eyes = info
            meta.update(
                input_credit=info["credit"],
                input_source=info["source_url"],
                input_license=info["license"],
            )
        edited, v, top, w = refine(meta, values, f, regions, policy)
        plan = edited["ring_policy"]
        count = plan["added"]
        _, n, m = meta["parts"][0]
        for a, b in ((values, v), (f, top), (regions, w), (meta["_uv"], edited["_uv"])):
            if a.ndim == 3 and a.shape[0] == 12:
                np.testing.assert_array_equal(
                    a, np.concatenate((b[:, :n], b[:, n + count :]), axis=1)
                )
            elif a is regions:
                np.testing.assert_array_equal(a, b[:n])
            else:
                intact = np.ones(len(a), bool)
                intact[plan["parents"]] = False
                np.testing.assert_array_equal(
                    a[intact], np.concatenate((b[:m], b[m + count :]))[intact]
                )
        if not validate_prediction(edited, v[pose], top, w, pose, v)[3]:
            raise ValueError(name)
        if record is not None:
            record(name,edited,v,top,w)
        selected = sorted(k for g in plan["selections"] for k in g["loops"])
        row = {
            "name": name,
            "identity": identity,
            "fold": fold,
            "added": count,
            "loops": selected,
            "digest": fingerprint(top.ravel().tolist()),
            "predicted_pose": meta["predicted_pose"],
            "min_dot": plan.get("min_child_dot"),
            "uv_delta": plan.get("uv_max_area_error"),
            **compare(values, v, f, top, m, plan),
        }
        if "orbit_adjustment" in detail:
            row["orbit_adjustment"] = detail["orbit_adjustment"]
        if "separation" in detail:
            row["separation"] = detail["separation"]
        if info:
            # Keep the vertex sampling fixed so an extra loop cannot improve this distance by itself.
            pred=v[0,:n]
            ref=ck["model"]["mean"].reshape(state.shape)[0,:n]
            row.update(identity_p95=distance(pred,skin),donor_p95=distance(pred,ref),
                       eye_center=eye_error(v[0],edited["parts"],eyes))
        rows.append(row)
        if save and (
            name.endswith("_front")
            or name in ("frame_0255", "frame_0279", "frame_0268")
        ):
            activation = 0 if info else pose
            if info:
                edited["manual_pose"] = "Neutral"
            folder = (output or OUT) / name
            export(folder, edited, v[activation], top, w, activation, v)
            np.savez_compressed(
                folder / "parent.npz",
                control_vertices=values,
                faces_local=f,
                lid=regions,
                uv=meta["_uv"],
            )
    return rows


def summary(rows):
    result = {}
    for fold in ("native", "calibration"):
        items = [r for r in rows if r["fold"] == fold]
        subjects = {r["identity"] for r in items}
        distinct = {
            k: len({r["digest"] for r in items if r["identity"] == k})
            for k in sorted(subjects)
        }
        result[fold] = {
            "count": len(items),
            "unique_topologies": len({r["digest"] for r in items}),
            "unchanged": sum(r["added"] == 0 for r in items),
            "consistent": sum(k == 1 for k in distinct.values()),
            "per_identity": distinct,
            "loops": dict(Counter(i for row in items for i in row["loops"])),
            **{
                k: float(np.mean([r[k] for r in items]))
                for k in ("added", "before", "after", "after_raw")
            },
            "min_dot": min((r["min_dot"] for r in items if r["added"]), default=None),
            "max_uv_delta": max(
                (r["uv_delta"] for r in items if r["added"]), default=None
            ),
        }
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    flags = p.add_mutually_exclusive_group()
    flags.add_argument("--sft", action="store_true")
    for name in ("assembly", "separate", "local", "crown"):
        flags.add_argument("--" + name, action="store_true")
    args = p.parse_args()
    mode = next((key for key, enabled in vars(args).items() if enabled), "best")
    if mode == "separate":
        mode = "separated"
    if mode not in ("best", "sft"):
        OUT = BASE / (mode + "_eval")
    OUT.mkdir(exist_ok=True, parents=True)
    path = WEIGHTS.with_name(mode + ".json")
    rows = test(read(path), not args.sft)
    report = summary(rows)
    print(report)
    (OUT / (path.stem + ".json")).write_text(
        json.dumps({"summary": report, "rows": rows}, indent=2), encoding="utf8"
    )
