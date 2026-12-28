"""Measure a registered pair of 8-bit sRGB PNGs, without realignment or a quality verdict."""

import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np


def read_png(path: Path, *, mask=False):
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or data[24:25] != b"\x08":
        raise ValueError(f"{path.name}: expected 8-bit PNG")
    a = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if a is None or a.dtype != np.uint8:
        raise ValueError(f"{path.name}: unreadable PNG")
    if mask:
        if a.ndim != 2 or not np.isin(a, [0, 255]).all() or not a.any():
            raise ValueError("Region must be a non-empty black/white grayscale mask")
        a = a == 255
    elif a.ndim != 3 or a.shape[2] not in (3, 4):
        raise ValueError("Use RGB or RGBA; alpha must represent opacity")
    return a, hashlib.sha256(data).hexdigest()


def measure(ref: np.ndarray, result: np.ndarray, region: np.ndarray | None = None):
    """Compare OpenCV BGR(A) arrays. A region selects samples, not a new contour."""
    if (
        ref.dtype != np.uint8
        or result.dtype != np.uint8
        or ref.ndim != 3
        or ref.shape[-1] not in (3, 4)
    ):
        raise ValueError("Expected 8-bit BGR or BGRA arrays")
    if ref.shape != result.shape:
        raise ValueError(
            "Canvas or channel mismatch; no automatic scaling or conversion"
        )
    if region is None:
        region = np.ones(ref.shape[:2], bool)
    if region.dtype != bool or region.shape != ref.shape[:2] or not region.any():
        raise ValueError("Region must match the canvas and select at least one pixel")
    metrics = {
        "width": ref.shape[1],
        "height": ref.shape[0],
        "region_px": int(region.sum()),
    }
    delta = cv2.absdiff(ref, result)
    visible = region.copy()
    shared = region.copy()
    heat = np.zeros((*region.shape, 3), np.uint8)
    if ref.shape[2] == 4:
        a, b = ref[:, :, 3], result[:, :, 3]
        visible &= (a > 0) | (b > 0)
        fg, got = a >= 128, b >= 128
        shared &= fg & got
        union = int(((fg | got) & region).sum())
        extra, missing = region & got & ~fg, region & fg & ~got
        heat[extra], heat[missing] = (0, 0, 255), (255, 255, 0)
        metrics.update(
            alpha_threshold=128,
            alpha_changed_px=int(((a != b) & region).sum()),
            extra_px=int(extra.sum()),
            missing_px=int(missing.sum()),
            silhouette_iou=float(shared.sum()) / union
            if union and not (fg.all() and got.all())
            else None,
        )
        # Compute edges on the entire image: a region boundary is not a silhouette.
        kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
        edges = [
            m
            & ~cv2.erode(
                m.astype("uint8"), kernel, borderType=cv2.BORDER_CONSTANT, borderValue=0
            ).astype(bool)
            for m in (fg, got)
        ]
        distances = []
        for src, dst in (edges, edges[::-1]):
            if fg.all() or got.all():
                break
            if (src & region).any() and dst.any():
                dist = cv2.distanceTransform(
                    (~dst).astype("uint8"), cv2.DIST_L2, cv2.DIST_MASK_PRECISE
                )
                distances.append(dist[src & region])
        both = np.concatenate(distances) if len(distances) == 2 else None
        metrics["boundary_p95_px"] = (
            float(np.percentile(both, 95)) if both is not None else None
        )
        metrics["boundary_max_px"] = float(both.max()) if both is not None else None
    metrics["shared_px"] = int(shared.sum())
    metrics["visible_changed_px"] = int((visible & delta.any(axis=2)).sum())
    metrics["deltaE76_mean"] = metrics["deltaE76_p95"] = None
    if shared.any():
        lab = [
            cv2.cvtColor(a[:, :, :3].astype("f4") / 255, cv2.COLOR_BGR2LAB)
            for a in (ref, result)
        ]
        error = np.linalg.norm(lab[0] - lab[1], axis=2)
        metrics["deltaE76_mean"] = float(error[shared].mean())
        metrics["deltaE76_p95"] = float(np.percentile(error[shared], 95))
        heat[shared] = cv2.applyColorMap(
            np.clip(error * 5, 0, 255).astype("uint8"), cv2.COLORMAP_MAGMA
        )[shared]
    return metrics, heat


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reference", type=Path)
    p.add_argument("candidate", type=Path)
    p.add_argument(
        "--region",
        type=Path,
        help="Optional same-canvas 8-bit grayscale PNG, white = measure",
    )
    p.add_argument("--out", type=Path, required=True, help="New output directory")
    args = p.parse_args()
    ref, ref_hash = read_png(args.reference)
    got, got_hash = read_png(args.candidate)
    roi, roi_hash = read_png(args.region, mask=True) if args.region else (None, None)
    metrics, image = measure(ref, got, roi)
    metrics.update(
        reference_sha256=ref_hash,
        candidate_sha256=got_hash,
        region_sha256=roi_hash,
        opencv=cv2.__version__,
    )
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "diff.png").write_bytes(cv2.imencode(".png", image)[1].tobytes())
    report = json.dumps(metrics, indent=2, allow_nan=False)
    (args.out / "metrics.json").write_text(report + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
