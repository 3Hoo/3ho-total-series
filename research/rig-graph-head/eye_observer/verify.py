# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
import argparse
from dataclasses import dataclass
import importlib.metadata
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageOps
from scipy.spatial.distance import cdist

from observe import observe, pixels, write_json

SIDES = ("image_left", "image_right")
CURVES = ("upper_lid", "lower_lid")
THRESHOLDS = {"mirror": {"centroid_max_px": .05, "iou_min": .99, "lid_p95_max_px": .10},
              "resized": {"centroid_max_px": 1.5, "iou_min": .75, "lid_p95_max_px": 2.0}}


@dataclass(frozen=True)
class Variant:
    name: str
    scale: float
    mirrored: bool

    def image(self, source):
        dimensions = tuple(round(size * self.scale) for size in source.size)
        resized = source if dimensions == source.size else source.resize(dimensions, Image.Resampling.LANCZOS)
        return ImageOps.mirror(resized) if self.mirrored else resized

    def original_xy(self, points, source, modified):
        xy = np.array(points, dtype=float, copy=True)
        if self.mirrored:
            xy[..., 0] = modified[0] - 1 - xy[..., 0]
        return (xy + .5) * (np.asarray(source) / modified) - .5


def repro(script, *args):
    return ["uv", "run", "--no-project", "--script", Path(__file__).with_name(script).resolve().as_posix(), *map(str, args)]


def require(condition, label):
    if not condition:
        raise ValueError(label)


def point_cloud(curves):
    pieces = []
    for curve in curves:
        points = np.asarray(curve["points_xy_px"])
        length = np.r_[0., np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))]
        t = np.linspace(0, length[-1], max(2, int(np.ceil(length[-1] * 4)) + 1))
        pieces.append(np.column_stack([np.interp(t, length, points[:, i]) for i in (0, 1)]))
    return np.concatenate(pieces)


def check_outputs(payload, image, out):
    require(payload["status"] == "observed" and tuple(payload["eyes"]) == SIDES, f"{out.name}: bilateral observation missing")
    with Image.open(out / "overlay.png") as overlay:
        require(overlay.size == image.size and not np.array_equal(overlay, image), "overlay missing native-size annotations")
    for side in SIDES:
        eye = payload["eyes"][side]
        x0, y0, x1, y1 = eye["crop"]["bbox_xyxy_px"]
        crop = np.asarray(Image.open(out / eye["crop"]["path"]))
        require(np.array_equal(crop, np.asarray(image)[y0:y1, x0:x1]), f"{side}: raw crop with bad offset or contents")
        for kind in (*CURVES, "brow", "lash"):
            expected_type = {"brow": "brow_candidate", "lash": "upper_lash_or_liner_band"}.get(kind, kind)
            curves = eye[kind]["segments"] if kind in ("lash", "brow") else eye[kind]
            require(kind not in CURVES or len(curves) > 0, f"{side}: missing {kind}")
            for curve in curves:
                require(curve["type"] == expected_type, f"{side}: missing {kind} type")
                points = np.asarray(curve["points_xy_px"])
                require(len(points) >= 2 and np.all(np.isfinite(points)), f"{side}: invalid {kind} coordinates")
                require(np.all(points >= [x0, y0]) and np.all(points < [x1, y1]), f"{side}: {kind} outside its crop")
                direction = 1 if side == SIDES[0] else -1
                require(np.all(direction * np.diff(points[:, 0]) > 0), f"{side}: curve order not temporal to nasal")
        upper, lower = [point_cloud(eye[k]) for k in CURVES]
        lo = max(upper[:, 0].min(), lower[:, 0].min())
        hi = min(upper[:, 0].max(), lower[:, 0].max())
        require(hi - lo > 4, f"{side}: too little shared lid coverage")
        x = np.linspace(lo, hi, 30)
        ordered = [p[np.argsort(p[:, 0])] for p in (upper, lower)]
        top, bottom = [np.interp(x, p[:, 0], p[:, 1]) for p in ordered]
        require(np.all(top < bottom), f"{side}: lid curves cross")

        iris = eye["iris"]
        mask = np.asarray(Image.open(out / iris["mask"]["path"]))
        require(mask.shape == crop.shape[:2] and set(np.unique(mask)) == {0, 255}, f"{side}: bad mask shape or encoding")
        yy, xx = np.nonzero(mask)
        require(iris["mask"]["origin_xy_px"] == [x0, y0] and iris["support_pixel_count"] == len(xx), f"{side}: mask metadata mismatch")
        require(np.allclose([xx.mean() + x0, yy.mean() + y0], iris["centroid_xy_px"], atol=.00051), f"{side}: iris centroid not in full-image coords")
        cx, cy = iris["centroid_xy_px"]
        require(lo < cx < hi and np.interp(cx, x, top) < cy < np.interp(cx, x, bottom), f"{side}: color-support centroid outside observed aperture")
    require(payload["eyes"][SIDES[0]]["iris"]["centroid_xy_px"][0] < payload["eyes"][SIDES[1]]["iris"]["centroid_xy_px"][0], "bad image-side assignment")


def mask_at_original_pixels(variant, eye, out, source_dims, modified_dims, bounds):
    spec = eye["iris"]["mask"]
    mask = np.asarray(Image.open(out / spec["path"])) != 0
    x0, y0, x1, y1 = bounds
    yy, xx = np.mgrid[y0:y1, x0:x1]
    x = (xx + .5) * modified_dims[0] / source_dims[0] - .5
    y = (yy + .5) * modified_dims[1] / source_dims[1] - .5
    if variant.mirrored:
        x = modified_dims[0] - 1 - x
    x = np.floor(x + .5).astype(int) - spec["origin_xy_px"][0]
    y = np.floor(y + .5).astype(int) - spec["origin_xy_px"][1]
    inside = (x >= 0) & (x < mask.shape[1]) & (y >= 0) & (y < mask.shape[0])
    result = np.zeros(inside.shape, dtype=bool)
    result[inside] = mask[y[inside], x[inside]]
    return result


def compare(variant, original, observed, out, source_dims, modified_dims):
    result = {}
    thresholds = THRESHOLDS["mirror" if variant.scale == 1 else "resized"]
    for i, side in enumerate(SIDES):
        transformed_side = SIDES[1 - i] if variant.mirrored else side
        base, candidate = original["eyes"][side], observed["eyes"][transformed_side]
        back = variant.original_xy(candidate["iris"]["centroid_xy_px"], source_dims, modified_dims)
        center_dist = np.linalg.norm(back - base["iris"]["centroid_xy_px"])
        bounds = list(base["crop"]["bbox_xyxy_px"])
        orig_mask = mask_at_original_pixels(Variant("original", 1., False), base, out / "original", source_dims, source_dims, bounds)
        cand_mask = mask_at_original_pixels(variant, candidate, out / variant.name, source_dims, modified_dims, bounds)
        iou = (orig_mask & cand_mask).sum() / (orig_mask | cand_mask).sum()
        require(center_dist <= thresholds["centroid_max_px"], f"{variant.name} {side}: iris support drift {center_dist:.3f} px")
        require(iou >= thresholds["iou_min"], f"{variant.name} {side}: iris support IoU {iou:.3f}")
        data = {"variant_eye": transformed_side, "iris_centroid_error_source_px": round(float(center_dist), 3), "iris_support_iou": round(float(iou), 4)}
        for k in CURVES:
            src = point_cloud(base[k])
            alt = variant.original_xy(point_cloud(candidate[k]), source_dims, modified_dims)
            d = cdist(src, alt)
            distances = np.r_[d.min(axis=0), d.min(axis=1)]
            q95, worst = np.quantile(distances, .95), distances.max()
            require(q95 <= thresholds["lid_p95_max_px"], f"{variant.name} {side}: {k} p95 drift {q95:.3f} px")
            data[k] = {"symmetric_nearest_curve_p95_source_px": round(float(q95), 3), "symmetric_nearest_curve_max_source_px": round(float(worst), 3)}
        result[side] = data
    return result


def occlusion_check(source, original, out):
    name = "left_eye_occluded"
    target = out / name
    target.mkdir(exist_ok=True)
    image = source.copy()
    x0, y0, x1, y1 = original["eyes"]["image_left"]["crop"]["bbox_xyxy_px"]
    ImageDraw.Draw(image).rectangle((x0, y0, x1 - 1, y1 - 1), fill=(224, 224, 224))
    path = target / "input.png"
    image.save(path)
    result = observe(path, target, repro("observe.py", path, "--out", target))
    require(result["status"] == "not_observed" and not result["eyes"], "occluded eye was not rejected by the bilateral gate")
    return {"variant": name, "modified_bbox_xyxy_px": [x0, y0, x1, y1], "status": result["status"],
            "reason": result["reason"], "observation": f"{name}/observation.json"}


def contact_sheet(out, variants):
    thumbs = [(v.name, [Image.open(out / v.name / f"{side}_overlay.png").convert("RGB") for side in SIDES]) for v in variants]
    cell_w = max(im.width for _, eyes in thumbs for im in eyes) + 20
    row_heights = [max(im.height for im in eyes) + 33 for _, eyes in thumbs]
    sheet = Image.new("RGB", (2 * cell_w, sum(row_heights) + 28), "#181826")
    draw = ImageDraw.Draw(sheet)
    y = 0
    for (name, eyes), row_h in zip(thumbs, row_heights):
        for j, im in enumerate(eyes):
            x = 10 + j * cell_w
            draw.text((x, y + 7), f"{name} / {SIDES[j]}", fill="white")
            sheet.paste(im, (x, y + 24))
        y += row_h
    draw.text((10, sheet.height - 22), "Green: upper lid   Gold: lower lid   Cyan: iris color support   Pink: lash/liner   Purple: brow candidate", fill="white")
    sheet.save(out / "contact_sheet.png")


def main():
    parser = argparse.ArgumentParser(description="Run independent PNG observations and check equivariance on the same source image.")
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.input, out = args.input.resolve(), args.out.resolve()
    source = pixels(args.input)
    variants = [Variant("original", 1., False), Variant("resized", .75, False),
                Variant("mirrored", 1., True), Variant("resized_mirrored", .625, True)]
    evidence = {"status": "failed", "source": args.input.resolve().as_posix(),
                "reproduce_argv": repro("verify.py", *sys.argv[1:]),
                "runtime": {"python": sys.version.split()[0], **{p: importlib.metadata.version(p) for p in ("pillow", "numpy", "scipy")}},
                "checks": "re-detect from each full PNG independently; check coordinate/mask invariants, compare inverse-mapped curves/masks",
                "limits": ["Self-consistency, not independently annotated landmark accuracy or cross-character validation.",
                           "Brow/lash candidates are excluded from numeric accuracy claims.",
                           "Nearest-curve distance includes coverage/endpoint changes and does not assume corresponding point indices."],
                "acceptance_thresholds_in_source_pixels_except_iou": THRESHOLDS,
                "variants": {}}
    out.mkdir(parents=True, exist_ok=True)
    try:
        for variant in variants:
            target = out / variant.name
            target.mkdir(exist_ok=True)
            transformed = variant.image(source)
            path = args.input
            if variant.name != "original":
                path = target / "input.png"
                transformed.save(path)
            observed = observe(path, target, repro("observe.py", path, "--out", target))
            check_outputs(observed, transformed, target)
            entry = {"size_wh_px": transformed.size, "lanczos_scale": variant.scale, "horizontal_mirror_after_resize": variant.mirrored,
                     "observation": f"{variant.name}/observation.json", "overlay": f"{variant.name}/overlay.png"}
            if variant.name == "original":
                original = observed
            else:
                entry["comparison_by_original_image_side"] = compare(variant, original, observed, out, source.size, transformed.size)
            evidence["variants"][variant.name] = entry
        evidence["negative_control"] = occlusion_check(source, original, out)
        contact_sheet(out, variants)
        evidence["visual_evidence"] = "contact_sheet.png"
        evidence["status"] = "passed"
    except ValueError as exc:
        evidence["reason"] = str(exc)
    write_json(out / "verification.json", evidence)
    print(f"{evidence['status']}: {out / 'verification.json'}")
    if evidence["status"] != "passed":
        print(evidence["reason"], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
