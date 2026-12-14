"""Joint model vs continuous controls, including full native control meshes and input ablation."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch

from .audit_spatial import FRONT, errors, summary
from .continuous import apply_controls, load_controls
from .data import ROOT, read_json, rgb
from .decode import decode
from .infer import load, validate_prediction
from .orientation import directions, global_faces
from .patches import descriptors, load_dinov2, pixels
from .spatial import MID, NAMES, NATIVE, centers, project, slices
from .train import lease


def flipped(row):
    return sum(value for key, value in row.items() if key.endswith("_flips"))


def gesture_metrics(controls, truth, parts, f):
    rows = [errors(p, q, parts, f) for p, q in zip(controls, truth, strict=True)]
    return {
        "mean_p95": float(np.mean([r["moving_mean_p95"] for r in rows])),
        "flips": sum(flipped(r) for r in rows),
        "worst_slot": max(r[k] for r in rows for k in NAMES),
    }


def calibration(base, meta, model, codebook, ck, device):
    encoder = load_dinov2(device)
    rows = []
    for name, points in FRONT.items():
        folder = ROOT.parent / "rig-graph-head/data/paired-native-v1" / (name + "-v1")
        info = read_json(folder / "case.json")
        if (
            info["license"] != "CC-BY-4.0"
            or info["family"] != "studio-sprite-fright"
            or any(s["family"] == info["family"] for s in meta["sources"])
        ):
            raise ValueError("Invalid calibration split")
        path = folder / "view-front.png"
        layout, prior = decode(base, meta, rgb(path).to(device), codebook)
        row = {
            "id": name,
            "source_url": info["source_url"],
            "credit": info["credit"],
            "license": info["license"],
            "layout": layout["id"],
        }
        matched = {
            "komachi": ROOT / "runs/direct/komachi",
            "blender-studio-gabby-v3": MID,
            "einar-v1": ROOT / "runs/direct/einar_groom",
        }[layout["id"]]
        with np.load(matched / "pack.npz", allow_pickle=False) as z:
            row["wrong_faces_vs_chosen_layout"] = int(
                (prior[1] != z["faces"]).any(1).sum()
            )
        if matched == MID:
            features = descriptors(encoder, pixels(path)[None].to(device))
            result = apply_controls(model, ck, features, layout, prior)
            row["pose"] = layout["poses"][result[3]]
            mu = np.array(list(layout["projected_centers"].values()))
            row["detector"] = np.linalg.norm((mu + 1) * 224 - points, axis=1).tolist()
            for key, xyz in (("quantized_only", prior[0]), ("continuous", result[0])):
                anchors = centers(torch.tensor(xyz[None]), layout["parts"])
                pos = project(anchors, torch.zeros(1), layout)[0].numpy()
                row[key] = np.linalg.norm((pos + 1) * 224 - points, axis=1).tolist()
        rows.append(row)
    return rows


@torch.no_grad()
def audit(args):
    device = args.device
    base, meta = load(args.joint, device)
    model, codebook, ck = load_controls(args.controls, args.joint, device)
    parts = ck["parts"]
    with np.load(MID / "pack.npz", allow_pickle=False) as z:
        f = z["faces"]
    rows = []
    root = NATIVE / "fresh" if args.fresh else NATIVE
    test_range = range(24) if args.fresh else range(192, 224)
    if args.fresh:
        if ck.get("channels") != 8:
            raise ValueError("The fresh fold uses the eight-state model")
        encoder = load_dinov2(device)
        live = {}
        for folder in [root, root / "closed", root / "facial"]:
            for offset in range(0, 24, 8):
                images = torch.stack(
                    [
                        pixels(folder / f"frame_{i:04d}.png")
                        for i in range(offset, offset + 8)
                    ]
                ).to(device)
                for i, t in enumerate(descriptors(encoder, images), offset):
                    live[folder, i] = t[None].half()
        del encoder
    for i in test_range:
        stem = f"frame_{i:04d}"
        facial = ck.get("channels") == 8
        with np.load(
            root / ("facial" if facial else "controls") / (stem + ".npz"),
            allow_pickle=False,
        ) as z:
            truth = z["vertices"]
            action = int(z["action"])
        variants = [
            (0, root),
            (action, root / ("facial" if facial else "controls")),
        ]
        if facial:
            variants.append((1 + i % 2, root / "closed"))
        for target, folder in variants:
            img = rgb(folder / (stem + ".png")).to(device)
            # Preserve the input state when permuting. Blink alternates every two
            # settings and the mouth action cycles every three.
            swap = test_range.start + (i - test_range.start + 6) % len(test_range)
            if facial and folder.name == "facial":
                group = [k for k in test_range if k % 3 == i % 3]
                swap = group[(group.index(i) + 1) % len(group)]
            if args.fresh:
                tokens = live[folder, i]
                shuffled = live[folder, swap]
            else:
                with np.load(
                    folder / "patches" / (stem + ".npz"), allow_pickle=False
                ) as z:
                    tokens = torch.tensor(z["patches"][None], device=device)
                with np.load(
                    folder / "patches" / f"frame_{swap:04d}.npz", allow_pickle=False
                ) as z:
                    shuffled = torch.tensor(z["patches"][None], device=device)
            row = {"index": i, "target": target}
            layout, original = decode(base, meta, img)
            if layout["parts"] == parts and np.array_equal(original[1], f):
                row["baseline"] = errors(original[0], truth[target], parts, f)[
                    "moving_mean_p95"
                ]
            layout, prior = decode(base, meta, img, codebook)
            if layout["parts"] != parts or not np.array_equal(prior[1], f):
                row["rejected"] = True
                rows.append(row)
                continue
            output_meta = layout.copy()
            result = apply_controls(model, ck, tokens, output_meta, prior)
            try:
                row["mesh_budget_pass"] = validate_prediction(output_meta, *result)[3]
            except ValueError as exc:
                row["export_rejection"] = str(exc)
            swapped = apply_controls(model, ck, shuffled, layout.copy(), prior)
            blink = []
            for j, side in enumerate("LR", 1):
                sl = slices(parts)["Eye." + side]
                span = np.ptp(result[4][:3, sl, 2], axis=1)
                native = np.ptp(truth[:3, sl, 2], axis=1)
                blink.append(
                    [
                        float(span[j] / span[0]),
                        float(native[j] / native[0]),
                        float(abs(1 - span[3 - j] / span[0])),
                    ]
                )
            row["blink_ratios"] = blink
            row["pose"] = result[3]
            row["correct"] = result[3] == target
            if "face_dirs" in ck:
                corners = torch.tensor(global_faces(parts, f))
                for label, verts in (("reference", truth), ("generated", result[4])):
                    dot = (
                        directions(torch.from_numpy(verts), corners) * ck["face_dirs"]
                    ).sum(-1)
                    row[label + "_orientation_outliers"] = int((dot <= 0).sum())
            row["controls"] = gesture_metrics(result[4], truth, parts, f)
            row["shuffled"] = gesture_metrics(swapped[4], truth, parts, f)
            row["prior"] = gesture_metrics(prior[4], truth[: len(prior[4])], parts, f)
            if facial:
                mouth = slices(parts)["Mouth"]
                gap = np.ptp(result[4][5, mouth, 2])
                expected_gap = np.ptp(truth[5, mouth, 2])
                row["mouth_open_span_rel_error"] = float(abs(gap / expected_gap - 1))
                row["mouth_open_over_neutral"] = float(
                    gap / np.ptp(result[4][0, mouth, 2])
                )
                blink_widths = []
                for j, side in enumerate("LR", 1):
                    eye = slices(parts)["Eye." + side]
                    blink_widths.append(
                        float(
                            np.ptp(result[4][j, eye, 2]) / np.ptp(result[4][0, eye, 0])
                        )
                    )
                row["blink_height_over_width"] = blink_widths
                motions = []
                for controls in (result[4], truth):
                    points = controls[:, mouth]
                    left = points[0, :, 0].argmax()
                    right = points[0, :, 0].argmin()
                    motions.append(
                        (
                            points[6:8, [left, right], 2] - points[0, [left, right], 2]
                        ).tolist()
                    )
                row["corner_motion_z"] = motions
            row["prediction"] = errors(result[0], truth[target], parts, f)
            rows.append(row)
    ok = [r for r in rows if "prediction" in r]
    if not ok:
        raise ValueError("No valid outputs")
    stats = {
        "count": len(rows),
        "decode_failed": len(rows) - len(ok),
        "export_pass": sum("export_rejection" not in r for r in ok),
        "export_and_pose_pass": sum(
            "export_rejection" not in r and r["correct"] for r in ok
        ),
        "pose_correct": sum(r["correct"] for r in ok),
        "active_flips": sum(flipped(r["prediction"]) for r in ok),
        "all_control_flips": sum(r["controls"]["flips"] for r in ok),
        "baseline_n": sum("baseline" in r for r in rows),
        "active_mean": summary([r["prediction"] for r in ok]),
    }
    if "face_dirs" in ck:
        for label in ("reference", "generated"):
            stats[label + "_orientation_outliers"] = sum(
                r[label + "_orientation_outliers"] for r in ok
            )
    for k in ("controls", "shuffled", "prior"):
        stats[k] = summary([r[k] for r in ok])
    stats["confusion"] = {}
    for row in ok:
        key = str(row["target"])
        pred = str(row["pose"])
        counts = stats["confusion"].setdefault(key, {})
        counts[pred] = counts.get(pred, 0) + 1
    if ck.get("channels") == 8:
        shifts = np.asarray([r["corner_motion_z"] for r in ok])
        stats["max_eye_height_over_width"] = float(
            np.max([r["blink_height_over_width"] for r in ok])
        )
        stats["max_opposite_eye_change"] = float(
            np.max(np.asarray([r["blink_ratios"] for r in ok])[..., 2])
        )
        stats["max_mouth_open_relative_error"] = max(
            r["mouth_open_span_rel_error"] for r in ok
        )
        stats["min_mouth_open_ratio"] = min(r["mouth_open_over_neutral"] for r in ok)
        stats["max_corner_motion_error"] = float(abs(shifts[:, 0] - shifts[:, 1]).max())
        stats["min_smile_lift"] = float(
            np.diagonal(shifts[:, 0], axis1=1, axis2=2).min()
        )
    aligned = [r for r in ok if "baseline" in r]
    stats["paired_errors"] = [
        float(np.mean(a))
        for a in (
            [r["baseline"] for r in aligned],
            [r["prediction"]["moving_mean_p95"] for r in aligned],
        )
    ]
    result = {"stats": stats, "rows": rows, "step": ck["step"]}
    print(stats, flush=True)
    if args.calibrate:
        result["calibration"] = calibration(base, meta, model, codebook, ck, device)
        for r in result["calibration"]:
            print(
                r["id"],
                r["layout"],
                r["wrong_faces_vs_chosen_layout"],
                np.round(r.get("continuous", []), 1),
            )
    args.controls.with_suffix(
        ".fresh.json" if args.fresh else ".audit.json"
    ).write_text(json.dumps(result, indent=2), encoding="utf8")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("joint", type=Path)
    p.add_argument("controls", type=Path)
    p.add_argument("--calibrate", action="store_true")
    p.add_argument("--fresh", action="store_true")
    p.add_argument("--device", default="cuda")
    args = p.parse_args()
    with lease(args.device):
        audit(args)
