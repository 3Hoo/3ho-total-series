"""Live-image shape diagnostics, including matched-route and shuffled controls."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch

from .audit_spatial import FRONT
from .continuous import apply_controls, decode_routed, load_controls
from .data import ROOT, read_json, rgb
from .generalization import SOURCES, distance
from .identity import COUNT, DEV_END, VIEWS, read_views
from .infer import load, validate_prediction
from .orientation import directions, global_faces
from .patches import descriptors, load_dinov2, pixels
from .spatial import MID
from .train import lease


def calibration_inputs(sources, device, batch_size=5):
    inventory = read_json(ROOT / "runs/evaluator_alignment_v1/split_snapshot.json")
    inputs = []
    for key in FRONT:
        name = key + "-v1"
        folder = ROOT.parent / "rig-graph-head/data/paired-native-v1" / name
        info = read_json(folder / "case.json")
        if (
            info["family"] != "studio-sprite-fright"
            or info["license"] != "CC-BY-4.0"
            or inventory["paired_native_inventory"][name]["source_sha256"]
            != info["source_sha256"]
            or any(m["family"] == info["family"] for m in sources)
        ):
            raise ValueError("Reserved evaluation lineage changed")
        with np.load(folder / "target.npz", allow_pickle=False) as z:
            p = z["vertices"]
            p = (p - (p.min(0) + p.max(0)) / 2) / (np.ptp(p, axis=0).max() / 2)
            f = z["faces"][z["role"] == 0]
            skin = p[np.unique(f[f >= 0])]
        for view in ("front", "left", "right"):
            inputs.append(
                (
                    key,
                    view,
                    folder / f"view-{view}.png",
                    skin,
                    info["credit"],
                    info["source_url"],
                )
            )
    enc = load_dinov2(device).requires_grad_(False)
    tokens = torch.cat(
        [
            descriptors(
                enc,
                torch.stack([pixels(r[2]) for r in inputs[j : j + batch_size]]).to(
                    device
                ),
            )
            for j in range(0, len(inputs), batch_size)
        ]
    )
    del enc
    return inputs, tokens


def summary(rows):
    ok = [r for r in rows if "input_distance" in r]
    if not ok:
        return {"count": len(rows), "decode_failed": len(rows)}
    required = (
        "input_distance",
        "training_distance",
        "same_layout_prior",
        "shuffled_distance",
        "width",
        "depth",
        "height",
    )
    result = {k: float(np.mean([r[k] for r in ok])) for k in required}
    result.update(
        count=len(rows),
        decode_failed=len(rows) - len(ok),
        export_pass=sum(r["export"] for r in ok),
        partial_views=sum(r["partial"] for r in ok),
        closer_to_training=sum(
            r["training_distance"] < r["input_distance"] for r in ok
        ),
        beats_prior=sum(r["input_distance"] < r["same_layout_prior"] for r in ok),
        beats_shuffle=sum(r["input_distance"] < r["shuffled_distance"] for r in ok),
        width_std=float(np.std([r["width"] for r in ok])),
        correct_action=sum(r["pose_correct"] for r in ok)
        if "pose_correct" in ok[0]
        else None,
        complete_budget_export=sum(
            r["export"] and r.get("within_budget") and not r["partial"] for r in ok
        ),
    )
    for key in ("width", "depth", "height"):
        actual = np.asarray([r["target_" + key] for r in ok])
        predicted = np.asarray([r[key] for r in ok])
        result[key + "_mae"] = float(np.abs(predicted - actual).mean())
        if min(actual.std(), predicted.std()) > 1e-6:
            result[key + "_corr"] = float(np.corrcoef(actual, predicted)[0, 1])
    for key in ("skin_flips", "all_pose_flips", "moving_mean", "pair_drift"):
        values = [r[key] for r in ok if key in r]
        if values:
            result[key] = float(np.mean(values))
    if "gap_mae" in ok[0]:
        result["gap_mae"] = float(np.mean([r["gap_mae"] for r in ok]))
        result["embedded_sheet_before"] = sum(r["embedded_sheet_before"] for r in ok)
        result["embedded_sheet_after"] = sum(r["embedded_sheet_after"] for r in ok)
    return result


def attributes(layout, result, other, target, donor):
    n = layout["parts"][0][1]
    skin = result[0][:n]
    size = np.ptp(skin, axis=0)
    target_size = np.ptp(target, axis=0)
    report = {
        "layout": layout["id"],
        "partial": bool(layout.get("scope")),
        "input_distance": distance(skin, target),
        "training_distance": distance(skin, donor),
        "same_layout_prior": distance(donor, target),
        "shuffled_distance": distance(other[0][:n], target),
        "width": float(size[0]),
        "depth": float(size[1]),
        "height": float(size[2]),
        "target_width": float(target_size[0]),
        "target_depth": float(target_size[1]),
        "target_height": float(target_size[2]),
        "pose": layout["poses"][result[3]],
    }
    try:
        report["within_budget"] = validate_prediction(layout, *result)[3]
        report["export"] = True
    except ValueError as exc:
        report.update(export=False, rejection=str(exc))
    return report


@torch.no_grad()
def run(args):
    joint, meta = load(args.joint, args.device)
    model, book, ck = load_controls(args.identity, args.joint, args.device)
    src = read_json(MID / "source.json")
    if ck.get("identity") != 1:
        raise ValueError("Identity checkpoint required")
    with np.load(MID / "pack.npz", allow_pickle=False) as z:
        indices = torch.tensor(global_faces(src["parts"], z["faces"]))
        skin_faces = src["parts"][0][2]
        nv = src["parts"][0][1]
    donors = {}
    for name, folder in SOURCES.items():
        with np.load(folder / "pack.npz", allow_pickle=False) as z:
            donors[name] = z["vertices"][
                0, : read_json(folder / "source.json")["parts"][0][1]
            ]

    def infer(image, tokens, swapped, complete, target):
        layout, raw = decode_routed(joint, meta, image, book, ck, complete)
        other = apply_controls(model, ck, swapped, layout.copy(), raw)
        result = apply_controls(model, ck, tokens, layout, raw)
        row = attributes(layout, result, other, target, donors[layout["id"]])
        if "embedded_sheet_vertices_before" in layout:
            row["embedded_sheet_before"] = layout["embedded_sheet_vertices_before"]
        return row, result

    data = args.data or VIEWS.parent / ck.get("capture", VIEWS.name)
    x, v, _, poses, hair = read_views(data, args.device, src)
    stats = {
        "step": ck["step"],
        "shape_updates": ck.get("shape_updates", 0),
        "rl_weight": ck.get("rl_weight"),
        "dataset": data.name,
        "metric": "Same directional max of skin nearest-vertex P95 divided by canonical box longest side, no fit. Count includes rejected predictions.",
    }
    rows = []
    previous = None
    contact_rows = []
    for i in range(DEV_END, COUNT):
        image = rgb(data / f"frame_{i:04}.png").to(args.device)
        # Shift within the same expression. Never use the other view of the same setting.
        group = [j for j in range(DEV_END, COUNT) if poses[j] == poses[i]]
        same_view = [j for j in group if j % 2 == i % 2]
        if len(same_view) > 1:
            group = same_view
        swap = group[(group.index(i) + 1) % len(group)]
        if swap // 2 == i // 2:
            raise ValueError("No independent swap in this fold")
        truth = v[i].cpu()
        row, pred = infer(
            image, x[i : i + 1], x[swap : swap + 1], True, truth[0, :nv].numpy()
        )
        dot = (
            directions(torch.from_numpy(pred[4]), indices) * directions(truth, indices)
        ).sum(-1)
        offset = 0
        row["opposed_normals"] = {}
        for name, _, nf in src["parts"]:
            row["opposed_normals"][name] = int(
                (dot[:, offset : offset + nf] <= 0).sum()
            )
            offset += nf
        if args.contacts:
            if not np.array_equal(global_faces(src["parts"], pred[1]), indices.numpy()):
                raise ValueError("Contact audit expects matching faces")
            contact_rows.append(pred[4])
        if "depth_head" in ck:
            from .layers import ray_depth

            actual = ray_depth(pred[4], pred[1], src["parts"])[2]
            expected = ray_depth(truth.numpy(), pred[1], src["parts"])[2]
            row["gap_mae"] = float(np.abs(actual - expected).mean())
            row["embedded_sheet_after"] = int((actual <= 0).sum())
        row.update(
            index=i,
            swap_index=swap,
            hair=hair[i],
            pose_correct=pred[3] == int(poses[i]),
            skin_flips=int((dot[0, :skin_faces] <= 0).sum()),
            all_pose_flips=int((dot <= 0).sum()),
            moving_mean=float(
                (torch.from_numpy(pred[4][:, nv:]) - truth[:, nv:]).norm(dim=-1).mean()
            ),
        )
        if i % 2 and previous is not None:
            row["pair_drift"] = distance(previous, pred[4][0, :nv])
        previous = pred[4][0, :nv]
        rows.append(row)
    stats["native"] = {
        "summary": summary(rows),
        "hair": summary([r for r in rows if r["hair"]]),
        "rows": rows,
    }
    if args.contacts:
        np.savez_compressed(
            args.identity.with_suffix(".contacts.npz"),
            predicted=np.stack(contact_rows),
            reference=v[DEV_END:].cpu().numpy(),
            faces=indices.numpy(),
            parts=json.dumps(src["parts"]),
            credit=src["credit"],
            license=src["license"],
            source=src["source_url"],
        )
    print("native", stats["native"]["summary"], flush=True)
    if args.calibrate:
        inputs, tokens = calibration_inputs(meta["sources"], args.device)
        for complete in (False, True):
            rows = []
            for j, (name, view, path, skin, credit, url) in enumerate(inputs):
                image = rgb(path).to(args.device)
                row = {"case": name, "view": view, "credit": credit, "source": url}
                try:
                    swap = (j + 3) % len(inputs)
                    pred, _ = infer(
                        image,
                        tokens[j : j + 1],
                        tokens[swap : swap + 1],
                        complete,
                        skin,
                    )
                    row.update(pred)
                except ValueError as exc:
                    row["error"] = str(exc)
                rows.append(row)
            key = "complete" if complete else "auto"
            by_subject = {
                name: summary([r for r in rows if r["case"] == name]) for name in FRONT
            }
            stats[key] = {
                "summary": summary(rows),
                "by_subject": by_subject,
                "rows": rows,
            }
            print(key, stats[key]["summary"], flush=True)
    out = args.identity.with_suffix(
        ".calibration.json" if args.calibrate else ".native.json"
    )
    out.write_text(json.dumps(stats, indent=2), encoding="utf8")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("joint", type=Path)
    p.add_argument("identity", type=Path)
    p.add_argument("--device", default="cuda")
    p.add_argument("--data", type=Path)
    p.add_argument("--calibrate", action="store_true")
    p.add_argument("--contacts", action="store_true")
    args = p.parse_args()
    with lease(args.device):
        run(args)
