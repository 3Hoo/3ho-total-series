"""Full indexed reconstruction audit. No registration, averaging away missing slots or ICP."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch

from .infer import load, normals, partition, predict, topology_stats


def audit(meta, pred, truth, faces, lids):
    v, f, lid, pose, _controls = pred
    err = np.linalg.norm(v - truth, axis=-1)
    report = {
        "pose": meta["poses"][pose],
        "max_distance": float(err.max()),
        "parts": {},
    }
    if lids is not None:
        report["lid_max_error"] = float(np.abs(lid - lids).max())
    report["wrong_faces"] = int((f != faces).any(1).sum())
    if report["wrong_faces"]:
        return report
    for name, x, t, start in partition(meta, v, f):
        d = err[start : start + len(x)]
        row = {"p95": float(np.quantile(d, 0.95)), "maximum": float(d.max())}
        if len(t):
            orig = normals(truth[start : start + len(x)], t)
            dot = (orig * normals(x, t)).sum(-1)
            row.update(topology_stats(x, t), reversed=int((dot <= 0).sum()))
        report["parts"][name] = row
    return report


@torch.inference_mode()
def policy_metrics(model, layout, x, faces):
    """Exact expected per-row rewards at training temperature, no Monte Carlo noise."""
    from .joint import indices
    from .model import digits

    _, fi = indices(model.parts, layout["parts"])
    _, code = model.encode(torch.from_numpy(x)[None])
    probs = (model.topology(code, fi)[0] / 2).softmax(-1)
    truth = torch.as_tensor(faces)
    p = probs.gather(-1, digits(truth, model.radix)[..., None]).squeeze(-1).prod(-1)
    nxt = p.roll(-1, -1)
    nxt[:, 2] = torch.where(truth[:, 3] < 0, p[:, 0], nxt[:, 2])
    credit = (p * nxt * (truth >= 0)).sum(-1) / (truth >= 0).sum(-1) + p.prod(-1)
    sizes = {name: [v, f] for name, v, f in layout["parts"]}
    counts = torch.tensor([sizes.get(s, [0, 0]) for s, _, _ in model.parts])
    prob = (model.count_logits(code)[0] / 2).softmax(-1)
    correct = (
        prob.gather(-1, digits(counts - 1, 256)[..., None])
        .reshape(len(counts), 4)
        .prod(-1)
    )
    return {
        "expected_face_reward": float(credit.mean()),
        "expected_size_reward": float(correct.mean()),
    }


def evaluate(checkpoint, data):
    model, meta = load(checkpoint, "cpu")
    ck = torch.load(checkpoint, map_location="cpu", weights_only=True)
    fingerprint = hashlib.sha256((data / "pack.npz").read_bytes()).hexdigest()
    joint = None
    if "sources" in meta:
        joint = meta
        idx = ck["config"][0].index(fingerprint)
        meta = joint["sources"][idx]
    elif fingerprint != ck["config"][0]:
        raise ValueError("Training pack changed")
    results = {}
    with np.load(data / "pack.npz", allow_pickle=False) as z:
        for name, x, y in zip(
            meta["train"] + meta["view_dev"], z["images"], z["labels"], strict=True
        ):
            if joint:
                from .decode import decode

                layout, pred = decode(model, joint, torch.from_numpy(x))
                if layout["parts"] != meta["parts"]:
                    raise ValueError(f"Incorrect part counts on {name}")
            else:
                pred = predict(model, torch.from_numpy(x))
            record = audit(meta, pred, z["vertices"][y], z["faces"], z.get("lid"))
            if joint and "uv" in z:
                original = z["uv"]
                predicted = layout["_uv"]
                record["uv_max_error"] = float(np.abs(original - predicted).max())

                def signed(t):
                    a, b, c, d = t.transpose(1, 0, 2)
                    u, w = c - a, d - b
                    return u[:, 0] * w[:, 1] - w[:, 0] * u[:, 1]

                a = signed(original)
                b = signed(predicted)
                record["uv_reversed"] = int((a * b < 0).sum())
                record["uv_collapsed"] = int((np.abs(b) < 1e-12).sum())
            if joint and name in meta["view_dev"]:
                record.update(policy_metrics(model, layout, x, z["faces"]))
                if "radius" in z:
                    record["radius_max_error"] = float(
                        np.abs(layout["_radius"] - z["radius"]).max()
                    )
            record["pose_correct"] = pred[3] == int(y)
            record["split"] = "view_dev" if name in meta["view_dev"] else "train"
            results[name] = record
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("run", type=Path)
    p.add_argument("data", type=Path)
    args = p.parse_args()
    results = {}
    for stage in ("sft", "latest"):
        rows = evaluate(args.run / (stage + ".pt"), args.data)
        results[stage] = rows
        for name, row in rows.items():
            print(
                stage,
                name,
                {
                    "wrong_faces": row["wrong_faces"],
                    "pose_ok": row["pose_correct"],
                    "reversed": sum(
                        r.get("reversed", 0) for r in row["parts"].values()
                    ),
                    "max": row["max_distance"],
                    "lid": row.get("lid_max_error"),
                },
            )
    (args.run / ("audit_" + args.data.name + ".json")).write_text(
        json.dumps(results, indent=2), encoding="utf8"
    )
