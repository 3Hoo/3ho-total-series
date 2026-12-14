"""Compare image-conditional head assemblies on the reserved production calibration family."""

import argparse
import hashlib
import json

import numpy as np
from scipy.spatial import cKDTree

from .mesh_io import export, global_faces, validate_prediction
from .transfer import (
    BASE,
    RUN,
    adaptation,
    constrained,
    margins,
    read,
    read_model,
    slots,
)

CACHE = BASE / "cross_eval"
CHECKPOINT = BASE / "portrait_v2/best.pt"
ORDER = [
    (k, v)
    for k in ("ellie", "jay", "phil", "rex", "victoria")
    for v in ("front", "left", "right")
]


def cache():
    import torch

    from .audit_identity import calibration_inputs
    from .globe import restore
    from .patches import DINO_SHA256

    torch.set_num_threads(2)
    CACHE.mkdir(exist_ok=True)
    with torch.inference_mode():
        inputs, tokens = calibration_inputs(
            [read(BASE / "vincent/source.json")], "cpu", batch_size=1
        )
        if [(r[0], r[1]) for r in inputs] != ORDER:
            raise ValueError("Unexpected inventory")
        for (name, view, image, _, credit, url), x in zip(inputs, tokens, strict=True):
            np.savez(
                CACHE / (name + "_" + view + ".npz"),
                patches=x.half().numpy(),
                credit=credit,
                source_url=url,
                sha=hashlib.sha256(image.read_bytes()).hexdigest(),
                split="calibration",
                encoder=DINO_SHA256,
            )
        net, ck, top, reg = restore(CHECKPOINT, "cpu")
        code, pose, _ = net(tokens.half())
        states = net.decode(code)
        np.savez(
            CACHE / "original.npz",
            vertices=states.numpy(),
            labels=pose.argmax(1).numpy(),
            faces=top,
            regions=reg,
            ref=ck["reference"].numpy(),
            mean=net.mean.numpy(),
            uv=ck["topology"]["uv"].numpy(),
            split="calibration",
        )


def cases():
    inventory = read(BASE.parent / "evaluator_alignment_v1/split_snapshot.json")
    for name, view in ORDER:
        path = BASE.parents[2] / "rig-graph-head/data/paired-native-v1" / (name + "-v1")
        info = read(path / "case.json")
        if (
            info["family"] != "studio-sprite-fright"
            or info["license"] != "CC-BY-4.0"
            or inventory["paired_native_inventory"][name + "-v1"]["source_sha256"]
            != info["source_sha256"]
        ):
            raise ValueError("Unverified calibration family")
        with np.load(CACHE / f"{name}_{view}.npz", allow_pickle=False) as z:
            if (
                z["split"].item() != "calibration"
                or z["sha"].item()
                != hashlib.sha256((path / f"view-{view}.png").read_bytes()).hexdigest()
            ):
                raise ValueError("Calibration pixel mismatch")
            patches = z["patches"]
        with np.load(path / "target.npz", allow_pickle=False) as z:
            v = z["vertices"]
            v = (v - (v.max(0) + v.min(0)) / 2) * 2 / np.ptp(v, axis=0).max()

            def region(r, v=v, z=z):
                idx = np.unique(z["faces"][z["role"] == r])
                return v[idx[idx >= 0]]

            skin, eyes = region(0), region(1)
        yield name, view, patches, skin, eyes, info


def distance(a, b):
    return float(
        max(np.quantile(cKDTree(u).query(v)[0], 0.95) for u, v in ((a, b), (b, a))) / 2
    )


def eye_centers(points):
    return np.stack([points[points[:, 0] * side > 0].mean(0) for side in (1, -1)])


def eye_error(p, parts, gt):
    x = slots(p, parts)
    eyes = np.stack([x[k].mean(0) for k in ("Eye.L", "Eye.R")])
    return float(np.linalg.norm(eyes - eye_centers(gt), axis=1).mean() / 2)


def run(save):
    meta = read(BASE / "vincent/source.json")
    parts = meta["parts"]
    n = parts[0][1]
    model = read_model(RUN / "anatomy.npz", CHECKPOINT)
    with np.load(CACHE / "original.npz", allow_pickle=False) as z:
        if z["split"].item() != "calibration":
            raise ValueError("Wrong fold")
        raw, labels, top, regions, reference, uv = (
            z[k] for k in ("vertices", "labels", "faces", "regions", "ref", "uv")
        )
        mean = z["mean"].reshape(raw.shape[1:])
    with np.load(BASE / "vincent/topology.npz", allow_pickle=False) as z:
        if not np.array_equal(z["faces"], top) or not np.array_equal(z["uv"], uv):
            raise ValueError("Invalid connectivity")
    indices = global_faces(parts, top)
    rows = []
    items = list(cases())
    for i, (name, view, patch, gt, eyes, info) in enumerate(items):
        target, alpha, detail = adaptation(patch, model)
        pose = int(labels[i])
        v, decision = constrained(raw[i], mean, parts, top, reference, target, alpha)
        j = (i + 3) % len(raw)
        swapped, weight, _ = adaptation(items[j][2], model)
        other, _ = constrained(raw[j], mean, parts, top, reference, swapped, weight)
        layout = dict(
            meta,
            **decision,
            **detail,
            center=[0.0, 0.0, 0.0],
            scale=1.0,
            globe_step=900,
            training_credits=json.loads(model["credits"].item()),
            _uv=uv,
        )
        layout["changes"] += (
            " Network prediction with cross-rig anatomical transfer. Original Vincent UV where available. Calibration use, no appearance prediction."
        )
        layout["input_credit"] = info["credit"]
        layout["input_source"] = info["source_url"]
        layout["input_license"] = info["license"]
        layout["predicted_pose"] = meta["poses"][pose]
        passed = validate_prediction(layout, v[pose], top, regions, pose, v)[3]
        row = dict(
            case=name,
            view=view,
            **detail,
            **decision,
            export=bool(passed),
            prior=distance(mean[0, :n], gt),
            original=distance(raw[i, 0, :n], gt),
            original_bad_normals=int((margins(raw[i], indices, reference) <= 0).sum()),
            prediction=distance(v[0, :n], gt),
            donor=distance(v[0, :n], mean[0, :n]),
            shuffled=distance(other[0, :n], gt),
            original_eye=eye_error(raw[i, 0], parts, eyes),
            prediction_eye=eye_error(v[0], parts, eyes),
            credit=info["credit"],
            source=info["source_url"],
            pose=layout["predicted_pose"],
        )
        if save and view == "front" and passed:
            export(RUN / name, layout, v[pose], top, regions, pose, v)
        rows.append(row)
    stats = {
        k: float(np.mean([r[k] for r in rows]))
        for k in (
            "prior",
            "original",
            "prediction",
            "donor",
            "shuffled",
            "original_eye",
            "prediction_eye",
        )
    }
    stats.update(
        count=len(rows),
        export=sum(r["export"] for r in rows),
        beats_original=sum(r["prediction"] < r["original"] for r in rows),
        closer_to_donor=sum(r["donor"] < r["prediction"] for r in rows),
        beats_swap=sum(r["prediction"] < r["shuffled"] for r in rows),
    )
    print(stats)
    (RUN / "calibration.json").write_text(
        json.dumps({"summary": stats, "rows": rows}, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--cache", action="store_true")
    p.add_argument("--export", action="store_true")
    args = p.parse_args()
    if args.cache:
        cache()
    run(args.export)
