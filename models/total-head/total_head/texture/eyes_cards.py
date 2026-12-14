"""Bake independent material atlases without changing any artist UV0 corners."""

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

from total_head import contracts as c
from total_head.texture.albedo import uv_raster


def bake_uv(cage, labels, chart):
    faces = cage["faces"]
    uv = cage["uv"].copy()
    slots = cage["face_slot"]
    skin = slots == 0
    uv[skin] = chart
    for slot in range(1, 5):
        for name in np.unique(labels[slots == slot]):
            rows = (slots == slot) & (labels == name)
            f = faces[rows]
            points = cage["V"][f][:, :, [0, 2]] if slot in (1, 2) else uv[rows]
            p = points[f >= 0]
            normalized = (points - p.min(0)) / np.maximum(np.ptp(p, axis=0), 1e-8)
            if slot in (1, 2):
                if name == "Eye.viewport":
                    tex = normalized * 0.88 + 0.06
                elif name == "Eye.white":
                    tex = normalized * 0.02 + 0.01
                else:
                    tex = normalized * 0.02 + 0.97
            elif slot == 4:
                tex = normalized * 0.4 + [0.05 if name.endswith("white") else 0.55, 0.3]
            else:
                tex = normalized * 0.9 + 0.05
            tex[f < 0] = 0
            uv[rows] = tex
    return uv


def image_palette(rgb, skin, landmarks):
    # Find a bilateral pair of sclera regions, then sample pigment inside their bounds.
    y, x = np.indices(rgb.shape[:2])
    pixels = rgb.astype(float)
    _height, width = x.shape
    neutral = (np.ptp(pixels, axis=2) < 9) & (pixels.mean(2) > np.mean(skin) * 0.92)
    regions, _ = ndi.label(neutral)
    eyes = []
    for sl in (c.LANDMARK_SLICES["upper_lid_l"], c.LANDMARK_SLICES["upper_lid_r"]):
        center = landmarks[sl].mean(0)
        span = max(np.ptp(landmarks[sl, 0]), width * 0.09)
        selected = (abs(x - center[0]) < span) & (abs(y - center[1]) < 1.65 * span)
        counts = np.bincount(regions[selected].ravel())
        if len(counts) < 2 or counts[1:].max() < 8:
            raise ValueError("No sclera support; review iris palette")
        box = regions == 1 + counts[1:].argmax()
        yy, xx = np.where(box)
        cx, cy = xx.mean(), yy.mean()
        mask = ((x - cx) ** 2 + (y - cy) ** 2) < (0.75 * max(np.ptp(xx), np.ptp(yy))) ** 2
        chroma = np.ptp(pixels, axis=2)
        interior = (x >= xx.min()) & (x <= xx.max()) & (y >= yy.min()) & (y <= yy.max())
        iris = interior & (chroma > max(24, np.ptp(skin) * 1.5)) & (pixels.mean(2) > np.mean(skin) * 0.35)
        if iris.sum() < 6:
            raise ValueError("Insufficient iris support")
        ink = mask & (pixels.mean(2) < np.mean(skin) * 0.32)
        if not ink.any():
            raise ValueError("No lash samples")
        eyes.append(
            [np.median(pixels[iris], axis=0), np.median(pixels[box], axis=0), np.median(pixels[ink], axis=0)]
        )
    palette = np.array(eyes)
    return {
        "iris": palette[:, 0],
        "white": palette[:, 1].mean(0),
        "ink": palette[:, 2].mean(0),
        "oral": skin * np.array([0.55, 0.25, 0.32]),
    }


def make_maps(directory, uv, faces, slots, palette):
    size = 1024
    y, x = (np.indices((size, size), dtype=np.float32) + 0.5) / size
    dx, dy = (x - 0.5) / 0.44, (y - 0.5) / 0.44
    radius = np.hypot(dx, dy)
    ink, white = palette["ink"], palette["white"]
    for eye in (1, 2):
        pigment = palette["iris"][eye - 1]
        iris = pigment * (0.79 + 0.38 * dy[:, :, None])
        ring = np.clip(1 - abs(radius - 0.72) * 10, 0, 1) * np.clip(dy + 0.1, 0, 1)
        iris += ring[:, :, None] * 0.45 * (255 - pigment)
        border = np.clip((radius - 0.84) * 7, 0, 1)
        pupil = np.clip((0.41 - np.hypot(dx * 1.2, dy)) * 30, 0, 1)
        mix = np.maximum(border, pupil)[:, :, None]
        iris = iris * (1 - mix) + ink * mix
        iris[(x < 0.05) & (y > 0.95)] = white
        iris[(x > 0.95) & (y < 0.05)] = 255
        Image.fromarray(np.clip(iris, 0, 255).astype(np.uint8)).save(
            directory / (c.EXPORT_PART_SLOTS[eye] + ".png")
        )
    oral = np.where((x < 0.5)[:, :, None], white, palette["oral"])
    Image.fromarray(oral.astype(np.uint8)).save(directory / "Oral.png")
    card = slots == 3
    corners = uv[card]
    tris = np.concatenate([corners[:, :3], corners[faces[card, 3] >= 0][:, [0, 2, 3]]])
    footprint = uv_raster(tris, size)[0] >= 0
    coverage = ndi.binary_dilation(footprint, iterations=2)
    if not footprint.any() or coverage.all():
        raise ValueError("Invalid card coverage")
    rgba = np.empty((size, size, 4), np.uint8)
    rgba[:, :, :3] = ink
    rgba[:, :, 3] = coverage * 255
    Image.fromarray(rgba).save(directory / "Eyebrow_Eyelash.png")
    return {
        "coverage_texels": int(footprint.sum()),
        "alpha_guard_px": 2,
        "palette": {k: np.asarray(v).tolist() for k, v in palette.items()},
    }
