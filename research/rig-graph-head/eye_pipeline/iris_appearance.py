"""Reconstruct iris-only color tiles from visible pixel samples; extrapolate the unseen perimeter."""

from pathlib import Path
import argparse
import json
import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, map_coordinates, distance_transform_edt


def build(obs, atlas, out):
    data = json.loads(obs.read_text("utf8"))
    img = np.asarray(Image.open(data["image"]["path"]).convert("RGB"), float) / 255
    out.mkdir(parents=True, exist_ok=False)
    authored = Image.open(atlas).convert("RGB")
    for side, eye in data["eyes"].items():
        x0, y0, x1, y1 = eye["crop"]["bbox_xyxy_px"]
        mask = np.asarray(Image.open(obs.parent / eye["iris"]["mask"]["path"])) > 0
        crop = img[y0:y1, x0:x1]
        ir = eye["iris"]
        cx, cy = ir["centroid_xy_px"]
        width = (ir["support_bbox_xyxy_px"][2] - ir["support_bbox_xyxy_px"][0]) * 1.08
        N = 384
        y, x = np.mgrid[0:N, 0:N]
        u = (x + 0.5) / N - 0.5
        v = (y + 0.5) / N - 0.5
        xy = np.empty((2, N, N))
        xy[0] = cy - y0 + width * (v * 0.99 - 0.048)
        xy[1] = cx - x0 + width * u
        nearest = distance_transform_edt(
            ~mask, return_distances=False, return_indices=True
        )
        padded = crop[tuple(nearest)]
        measured = np.stack(
            [
                map_coordinates(padded[..., i], xy, order=1, mode="nearest")
                for i in range(3)
            ],
            axis=-1,
        )
        md = map_coordinates(distance_transform_edt(~mask), xy, order=1, mode="nearest")
        palette = np.quantile(crop[mask], [0.06, 0.35, 0.72, 0.96], axis=0)
        g = np.clip(0.48 + 0.82 * v + 0.11 * np.cos(7 * u), 0, 1)
        prior = np.stack(
            [np.interp(g, [0, 0.43, 0.72, 1], palette[:, i]) for i in range(3)], -1
        )
        weight = np.exp(-((md / (width * 0.20)) ** 2))[..., None]
        rgb = weight * measured + (1 - weight) * prior
        rect = (217, 468, 318, 623) if side == "image_left" else (322, 468, 423, 623)
        ref = (
            np.asarray(
                authored.crop(
                    tuple(round(t * authored.width / 640) for t in rect)
                ).resize((N, N), Image.Resampling.LANCZOS),
                float,
            )
            / 255
        )
        lum = ref @ np.array([0.2126, 0.7152, 0.0722])
        local = gaussian_filter(lum, N * 0.067)
        ratio = np.clip((lum + 0.035) / (local + 0.035), 0.4, 1.55)
        rgb *= np.power(ratio, 0.58)[..., None]
        pupil = np.exp(-((u / 0.126) ** 4 + ((v + 0.015) / 0.19) ** 4))
        rgb *= 1 - 0.65 * pupil[..., None]
        sparkle = np.exp(-2 * (((u + 0.09) / 0.037) ** 2 + ((v + 0.115) / 0.045) ** 2))
        rgb = (
            rgb * (1 - 0.77 * sparkle[..., None])
            + np.array([0.84, 0.95, 0.99]) * 0.77 * sparkle[..., None]
        )
        rad = np.hypot(u, v)
        rim = np.clip((rad - 0.405) / 0.095, 0, 1) ** 1.25
        rgb = rgb * (1 - rim[..., None] * 0.73)
        Image.fromarray(np.uint8(np.clip(rgb, 0, 1) * 255 + 0.5)).save(
            out / (side + ".png")
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("obs", type=Path)
    p.add_argument("atlas", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    build(a.obs, a.atlas, a.out)
