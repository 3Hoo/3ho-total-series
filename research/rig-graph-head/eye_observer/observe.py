# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi


class NotObserved(ValueError):
    pass


@dataclass(frozen=True)
class Seed:
    x: float
    y: float
    w: int
    h: int
    area: int
    strength: float


CONNECT8 = np.ones((3, 3), bool)
LIMITS = [
    "2D visible image evidence only. No projection, depth, rig controls, anatomical IDs or closed hidden geometry.",
    "Operating domain: one roughly frontal color illustration, two cool irides against warmer light skin, with dark upper liner. Side is image-relative, including on mirrored inputs.",
    "No pretrained weights used. Color/contrast scores are heuristic evidence, not calibrated probabilities.",
    "Lids trace visible aperture-facing contrast only; endpoints are not canthus measurements. No forced connection across hair or low contrast.",
    "Iris masks contain only contiguous cool-chroma pixel support; dark iris, highlights or antialiased borders can be missing. Centroid is not pupil/eyeball center. No fitted complete iris or sclera/aperture mask.",
    "Lash-band observations cannot separate individual lashes from eyeliner; brow candidates are partial and hair can invalidate them.",
]


def pixels(path):
    with Image.open(path) as image:
        rgba = image.convert("RGBA")
        return Image.alpha_composite(Image.new("RGBA", rgba.size, (224, 224, 224, 255)), rgba).convert("RGB")


def color(rgb):
    r, g, b = np.moveaxis(rgb, -1, 0)
    return 0.213 * r + 0.715 * g + 0.072 * b, np.minimum(g - r, b - r), r - g


def iris_pair(rgb):
    lum, cool, warm = color(rgb)
    labels, _ = ndi.label((cool >= .12) & (lum >= .22), CONNECT8)
    counts = np.bincount(labels.ravel())
    seeds = []
    height, width = lum.shape
    for i, (ys, xs) in enumerate(ndi.find_objects(labels), 1):
        w, h = xs.stop - xs.start, ys.stop - ys.start
        area = int(counts[i])
        if not (5 <= w <= .2 * width and 3 <= h and .9 <= w / h <= 3.8 and area >= .37 * w * h):
            continue
        yy, xx = np.nonzero(labels[ys, xs] == i)
        strength = float(np.mean(cool[ys.start + yy, xs.start + xx]))
        seeds.append(Seed(xs.start + float(xx.mean()), ys.start + float(yy.mean()), w, h, area, strength))
    seeds.sort(key=lambda s: s.area * s.strength, reverse=True)
    skin = (lum > .46) & (warm > .047) & (warm < .30)

    def skin_fraction(x, y, w, h):
        x0, x1 = round(x - w / 2), round(x + w / 2)
        y0, y1 = round(y - h / 2), round(y + h / 2)
        if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
            return 0.
        return float(skin[y0:y1, x0:x1].mean())

    candidates = []
    seeds = sorted(seeds[:96], key=lambda s: s.x)
    for i, a in enumerate(seeds):
        for b in seeds[i + 1:]:
            scale = (a.w + b.w) / 2
            separation, slope = (b.x - a.x) / scale, abs(b.y - a.y) / scale
            size_match = min(a.area, b.area) / max(a.area, b.area)
            if not (2.5 <= separation <= 6.5 and slope < .62 and size_match >= .45):
                continue
            cheeks = [skin_fraction(s.x, s.y + .86 * scale, scale, .45 * scale) for s in (a, b)]
            bridge = skin_fraction((a.x + b.x) / 2, (a.y + b.y) / 2 + 1.0 * scale, scale, .50 * scale)
            if min(cheeks) < .64 or bridge < .64:
                continue
            score = (min(cheeks) + bridge + size_match + 2 * min(a.strength, b.strength)
                     - .4 * slope - .07 * abs(separation - 4.2))
            candidates.append((score, a, b, cheeks, bridge))
    candidates.sort(key=lambda c: c[0], reverse=True)
    if not candidates:
        raise NotObserved("no bilateral cool-iris pair with cheek and bridge support")
    score, a, b, cheeks, bridge = candidates[0]
    gap = score - candidates[1][0] if len(candidates) > 1 else None
    if gap is not None and gap < .20:
        raise NotObserved("ambiguous bilateral iris pairs")
    return (a, b), {"candidate_pairs": len(candidates), "score": round(score, 4),
                    "runner_up_gap": None if gap is None else round(gap, 4),
                    "cheek_support_fraction_image_order": cheeks, "bridge_support_fraction": bridge}


def rounded(values):
    return np.round(values, 3).tolist()


def contiguous(indices):
    return [part for part in np.split(indices, np.flatnonzero(np.diff(indices) != 1) + 1) if len(part)]


def path_trace(score, penalty, max_step):
    rows, columns = score.shape
    paths = np.empty((columns, rows), dtype=np.int32)
    offsets = np.arange(-max_step, max_step + 1)
    predecessors = np.arange(rows)[None, :] + offsets[:, None]
    valid = (predecessors >= 0) & (predecessors < rows)
    predecessors = np.clip(predecessors, 0, rows - 1)
    previous = score[:, 0]
    for j in range(1, columns):
        transitions = np.where(valid, previous[predecessors] - penalty * np.abs(offsets[:, None]), -np.inf)
        best = np.argmax(transitions, axis=0)
        paths[j] = predecessors[best, np.arange(rows)]
        previous = score[:, j] + transitions[best, np.arange(rows)]
    traced = np.empty(columns, dtype=int)
    traced[-1] = np.argmax(previous)
    for j in range(columns - 1, 0, -1):
        traced[j - 1] = paths[j, traced[j]]
    return traced


class EyePatch:
    UNITS = 40

    def __init__(self, rgb, seed, side):
        self.seed = seed
        self.side = side
        self.direction = 1 if side == "image_left" else -1
        s = self.UNITS
        # Work temporal-to-nasal; normalize by observed iris support width, not image size.
        self.u = np.arange(-50, 51) / s
        self.v = np.arange(-69, 42) / s
        xx, yy = np.meshgrid(seed.x + self.u * seed.w * self.direction, seed.y + self.v * seed.w)
        self.ygrid = yy
        self.in_image = (xx >= 0) & (xx <= rgb.shape[1] - 1) & (yy >= 0) & (yy <= rgb.shape[0] - 1)
        self.lum, self.cool, self.warm = color(np.stack([
            ndi.map_coordinates(rgb[:, :, i], [yy, xx], order=1, mode="nearest") for i in range(3)
        ], axis=-1))
        sigma = .69
        self.lum, self.cool, self.warm = [ndi.gaussian_filter(channel, sigma) for channel in (self.lum, self.cool, self.warm)]
        self.cols = np.arange(len(self.u))

    def curve(self, kind, rows, indices, scores, status):
        seed = self.seed
        y = self.ygrid[rows, indices]
        if kind in ("upper_lid", "lower_lid"):
            y = ndi.gaussian_filter1d(y, .55 * self.UNITS / seed.w, mode="nearest")
        pts = np.column_stack((seed.x + self.u[indices] * seed.w * self.direction, y))
        n = max(2, int(round(len(indices) * seed.w / self.UNITS)) + 1)
        subset = np.unique(np.rint(np.linspace(0, len(indices) - 1, n)).astype(int))
        return {"type": kind, "status": status, "order": "temporal_to_nasal", "points_xy_px": rounded(pts[subset]),
                "contrast_scores": rounded(scores[subset])}

    def lids(self):
        lum, cool, warm = self.lum, self.cool, self.warm

        def shift(a, i):
            return a[np.clip(np.arange(a.shape[0]) + i, 0, a.shape[0] - 1)]

        ink_above = np.maximum(shift(lum, -6), shift(lum, -8)) - lum
        ink_below = np.maximum(shift(lum, 6), shift(lum, 8)) - lum
        ink_score = (.57 * np.maximum(0., ink_above) + .61 * np.maximum(0., ink_below)) * np.clip((.40 - lum) / .32, 0, 1)
        top = -.5 * self.seed.h / self.seed.w - .28
        ink_roi = (self.v >= -.91) & (self.v <= -.08)
        ink_fit = ink_score - .50 * np.abs(self.v[:, None] - top)
        ink_rows = path_trace(np.where(ink_roi[:, None], ink_fit, -10.), .057, 3)

        rise = shift(lum, 3) - shift(lum, -3)
        edge_offset = np.arange(len(self.v))[:, None] - ink_rows
        edge_fit = rise - .028 * np.abs(edge_offset - 4)
        upper_rows = path_trace(np.where((edge_offset >= 2) & (edge_offset <= 7), edge_fit, -10.), .065, 4)
        up_score = np.maximum(0., rise) + .30 * ink_score[ink_rows, self.cols]

        lo_diff = shift(warm, 2) - shift(warm, -3)
        lo_dark = shift(lum, -2) - shift(lum, 2)
        lo_blue = shift(cool, -3) - shift(cool, 2)
        lo_score = 1.45 * lo_diff + .48 * lo_dark + .50 * lo_blue
        bottom = .5 * self.seed.h / self.seed.w + .025
        lower_roi = (self.v >= .035) & (self.v <= .56)
        lower_fit = lo_score - .46 * np.abs(self.v[:, None] - bottom)
        lower_rows = path_trace(np.where(lower_roi[:, None], lower_fit, -10.), .044, 3)

        c, s = self.cols, self.UNITS
        cheek_y = np.clip(lower_rows + 9, 0, len(self.v) - 1)
        cheek = (lum[cheek_y, c] > .51) & (warm[cheek_y, c] > .043)
        depth = (lower_rows - upper_rows) / s
        contained = self.in_image[upper_rows, c] & self.in_image[lower_rows, c] & self.in_image[cheek_y, c]
        edge_ok = contained & cheek & (depth > .12) & (depth < .88)

        def observed(rows, score, threshold, kind):
            strengths = score[rows, c]
            valid = edge_ok & (strengths >= threshold)
            segments = [seg for seg in contiguous(np.flatnonzero(valid)) if np.any(np.abs(self.u[seg]) < .28)]
            segment = max(segments, key=len, default=[])
            if len(segment) < .55 * s:
                raise NotObserved(f"{self.side}: insufficient {kind} contrast connected to iris neighborhood")
            return [self.curve(kind, rows[segment], segment, strengths[segment], "observed_contrast_proxy")]

        curves = {
            "upper_lid": observed(upper_rows, up_score, .083, "upper_lid"),
            "lower_lid": observed(lower_rows, lo_score, .062, "lower_lid"),
        }

        lash_dark = lum[ink_rows, c]
        lash_drop = ink_above[ink_rows, c]
        lash_support = (edge_ok & self.in_image[ink_rows - 8, c] &
                        (up_score[upper_rows, c] >= .10) & (lash_dark < .20) & (lash_drop > .13))
        lash = [self.curve("upper_lash_or_liner_band", ink_rows[seg], seg,
                           lash_drop[seg], "ambiguous_lash_or_liner")
                for seg in contiguous(np.flatnonzero(lash_support)) if len(seg) >= .20 * s]

        brow_center = lum
        above, below = shift(lum, -4), shift(lum, 4)
        brow_score = np.minimum(above, below) - brow_center
        brow_roi = (self.v[:, None] < self.v[upper_rows][None, :] - .33) & (self.v[:, None] >= -1.45)
        brow_support = brow_roi & shift(self.in_image, -4) & shift(self.in_image, 4) & (above > .42) & (below > .42) & (brow_score > .13)
        brow_grid = np.where(brow_support, brow_score, 0.)
        brow_best = np.argmax(brow_grid, axis=0)
        strong = brow_grid[brow_best, c] > 0.
        breaks = np.flatnonzero((np.abs(np.diff(brow_best)) > 2) | ~strong[:-1] | ~strong[1:]) + 1
        brow = [self.curve("brow_candidate", brow_best[seg], seg, brow_grid[brow_best[seg], seg],
                           "uncertain_visible_dark_ridge")
                for seg in np.split(c, breaks) if len(seg) >= .25 * s and np.all(strong[seg])]
        return curves, lash, brow


def iris_support(rgb, seed, bounds):
    x0, y0, x1, y1 = bounds
    lum, cool, _ = color(rgb[y0:y1, x0:x1])
    y, x = np.indices(cool.shape)
    near = (np.abs(x + x0 - seed.x) < .74 * seed.w) & (np.abs(y + y0 - seed.y) < .70 * seed.w)
    labels, _ = ndi.label(near & (cool >= .086) & (lum >= .20), CONNECT8)
    seed_label = labels[(x + x0 - seed.x) ** 2 + (y + y0 - seed.y) ** 2 <= (.26 * seed.w) ** 2]
    population = np.bincount(seed_label)
    if len(population) < 2:
        raise NotObserved("iris color component does not cover its seed neighborhood")
    selected = int(np.argmax(population[1:]) + 1)
    mask = labels == selected
    yy, xx = np.nonzero(mask)
    if len(xx) < seed.area or len(xx) > 2.4 * seed.area or np.any(mask[[0, -1], :]) or np.any(mask[:, [0, -1]]):
        raise NotObserved("no reliable bounded iris chroma support")
    return mask, {
        "status": "visible_chroma_support_only",
        "centroid_xy_px": rounded([xx.mean() + x0, yy.mean() + y0]),
        "seed_centroid_xy_px": rounded([seed.x, seed.y]),
        "support_bbox_xyxy_px": [int(xx.min() + x0), int(yy.min() + y0), int(xx.max() + x0 + 1), int(yy.max() + y0 + 1)],
        "support_pixel_count": len(xx),
        "mean_cool_chroma": round(float(cool[mask].mean()), 4),
        "pupil_center_xy_px": None,
        "full_iris_boundary": None,
    }


def check_iris_between_lids(iris, curves):
    x, y = iris["centroid_xy_px"]
    upper, lower = [np.asarray(curves[k][0]["points_xy_px"]) for k in ("upper_lid", "lower_lid")]
    values = []
    for points in (upper, lower):
        ordered = points[np.argsort(points[:, 0])]
        values.append(np.interp(x, ordered[:, 0], ordered[:, 1], left=np.nan, right=np.nan))
    if not values[0] < y < values[1]:
        raise NotObserved("iris chroma centroid is not bracketed by visible lid contrasts")


PALETTE = {"upper_lid": "#5dff70", "lower_lid": "#ffcf4f", "upper_lash_or_liner_band": "#ff70c9", "brow_candidate": "#c3a3ff"}


def draw_eye(image, eye, mask, origin=(0, 0), scale=1):
    (x0, y0, x1, y1) = eye["crop"]["bbox_xyxy_px"]

    def local(x, y):
        return round((x - origin[0] + .5) * scale - .5), round((y - origin[1] + .5) * scale - .5)

    region = ((x0 - origin[0]) * scale, (y0 - origin[1]) * scale, (x1 - origin[0]) * scale, (y1 - origin[1]) * scale)
    tint = Image.new("RGB", (region[2] - region[0], region[3] - region[1]), "#35d9ff")
    alpha = Image.fromarray((mask * 120).astype(np.uint8)).resize(tint.size, Image.Resampling.NEAREST)
    image.paste(tint, region[:2], alpha)
    draw = ImageDraw.Draw(image)
    for curve in (*eye["upper_lid"], *eye["lower_lid"], *eye["lash"]["segments"], *eye["brow"]["segments"]):
        draw.line([local(*p) for p in curve["points_xy_px"]], fill=PALETTE[curve["type"]], width=max(1, scale // 3))
    cx, cy = local(*eye["iris"]["centroid_xy_px"])
    radius = 2 * scale
    draw.line((cx - radius, cy, cx + radius, cy), fill="#35d9ff", width=max(1, scale // 3))
    draw.line((cx, cy - radius, cx, cy + radius), fill="#35d9ff", width=max(1, scale // 3))


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def observe(input_path, out, command=None):
    image = pixels(input_path)
    rgb = np.asarray(image, dtype=np.float32) / 255
    width, height = image.size
    payload = {
        "schema": "eye_observer.v1", "method": "local_cpu_cv_cool_chroma_pair_and_contrast_traces", "pretrained": False,
        "image": {"path": input_path.resolve().as_posix(), "sha256": hashlib.sha256(input_path.read_bytes()).hexdigest(),
                  "width_px": width, "height_px": height},
        "coordinate_system": {"origin": "top-left pixel center is (0,0)", "axes": "x right, y down",
                              "bbox": "integer xyxy; max exclusive", "laterality": "image-relative, never anatomical"},
        "curve_semantics": {"upper_lid": "aperture-facing edge of the observed dark upper line",
                            "lower_lid": "contrast boundary between aperture and lower lid/skin",
                            "contrast_scores": "unitless, uncalibrated and not comparable across curve types"},
        "limits": LIMITS, "reproduce_argv": command, "status": "not_observed", "eyes": {},
    }
    out.mkdir(parents=True, exist_ok=True)
    overlay = image.copy()
    try:
        seeds, evidence = iris_pair(rgb)
    except NotObserved as exc:
        payload["reason"] = str(exc)
    else:
        payload["pair_evidence"] = evidence
        for side, seed in zip(("image_left", "image_right"), seeds):
            bounds = (max(0, int(np.floor(seed.x - 1.56 * seed.w))), max(0, int(np.floor(seed.y - 1.83 * seed.w))),
                      min(width, int(np.ceil(seed.x + 1.56 * seed.w)) + 1), min(height, int(np.ceil(seed.y + 1.16 * seed.w)) + 1))
            try:
                mask, iris = iris_support(rgb, seed, bounds)
                curves, lash, brow = EyePatch(rgb, seed, side).lids()
                check_iris_between_lids(iris, curves)
            except NotObserved as exc:
                payload["eyes"][side] = {"status": "not_observed", "reason": str(exc)}
                continue
            crop_path, zoom_path, mask_path = (f"{side}_{suffix}.png" for suffix in ("crop", "overlay", "iris_support"))
            iris["mask"] = {"path": mask_path, "origin_xy_px": list(bounds[:2]), "foreground_value": 255, "background_value": 0}
            eye = {"status": "observed", "crop": {"path": crop_path, "overlay_path": zoom_path, "bbox_xyxy_px": bounds},
                   "iris": iris, **curves,
                   "lash": {"status": "uncertain" if lash else "not_resolved", "segments": lash,
                            "reason": "dark band near upper lid; individual lashes and liner not separable"},
                   "brow": {"status": "uncertain" if brow else "not_resolved", "segments": brow,
                            "reason": "only local thin dark ridges with lighter pixels on both sides; no completion through bangs"}}
            payload["eyes"][side] = eye
            crop = image.crop(bounds)
            crop.save(out / crop_path)
            Image.fromarray((mask * 255).astype(np.uint8)).save(out / mask_path)
            zoom = crop.resize((crop.width * 8, crop.height * 8), Image.Resampling.NEAREST)
            draw_eye(zoom, eye, mask, origin=bounds[:2], scale=8)
            zoom.save(out / zoom_path)
            draw_eye(overlay, eye, mask)
        n = sum(eye["status"] == "observed" for eye in payload["eyes"].values())
        payload["status"] = ("not_observed", "partial", "observed")[n]
    overlay.save(out / "overlay.png")
    payload["overlay"] = {"path": "overlay.png", "color_key": {**PALETTE, "iris_support_and_centroid": "#35d9ff"}}
    write_json(out / "observation.json", payload)
    return payload


def main():
    parser = argparse.ArgumentParser(description="Observe a visible bilateral eye pair in a color illustration, CPU only.")
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    command = ["uv", "run", "--no-project", "--script", str(Path(__file__).resolve()), *sys.argv[1:]]
    result = observe(args.input, args.out, command)
    print(f"{result['status']}: {args.out / 'observation.json'}")
    return 0 if result["status"] == "observed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
