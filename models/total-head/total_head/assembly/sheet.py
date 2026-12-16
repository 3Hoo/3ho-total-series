"""CPU orthographic audit of actual replay coordinates. No Blender scene or GPU required."""

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

SIZE = 1024
SPAN = 0.292
CENTER = np.array([0.0, 0.05, 0.015])
BG = (26, 30, 37)
INK = (230, 234, 242)
GOLD = (246, 191, 108)
PALETTE = {
    "Body.Skin": "eed0b4",
    "Body.Mouth": "7e4046",
    "Eye.white": "f8f8f7",
    "Eye.viewport": "298e78",
    "Eye.viewport.001": "f5fffe",
    "Body.Eyebrow": "453341",
    "Body.mouth.white": "fff8eb",
    "Body.mouth.red": "bf5351",
}


def project(x, angle, span=SPAN, center=CENTER):
    t = np.deg2rad(angle)
    co, si = np.cos(t), np.sin(t)
    pts = (x - center) @ np.array([[co, 0, si], [-si, 0, co], [0, -1, 0]])
    pts[:, :2] = pts[:, :2] * (SIZE / span) + SIZE / 2
    return pts


def silhouette(points, keys, angle):
    xy = project(points, angle)[:, :2]
    if xy.min() < 0 or xy.max() >= SIZE:
        raise ValueError("Source clipped by fixed camera")
    im = Image.new("1", (SIZE, SIZE))
    draw = ImageDraw.Draw(im)
    for row in xy[keys[:, 1:]].reshape(-1, 6).tolist():
        draw.polygon(row, fill=1)
    return np.array(im)


def iou(a, b):
    return float((a & b).sum() / (a | b).sum())


def overlay(reference, actual):
    rgb = np.empty((SIZE, SIZE, 3), np.uint8)
    rgb[:] = BG
    rgb[reference] = [73, 176, 235]
    rgb[actual] = [235, 122, 77]
    rgb[actual & reference] = [193, 204, 210]
    return Image.fromarray(rgb)


def render(points, triangles, colors, yaw, close=False):
    pos = project(points, yaw, 0.19, np.array([0, 0.04, -0.017])) if close else project(points, yaw)
    rgb = np.empty((SIZE, SIZE, 3), np.uint8)
    rgb[:] = BG
    depth = np.full((SIZE, SIZE), np.inf)
    t = pos[triangles]
    xy = t[:, :, :2]
    normal = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    normal[:, 2] *= (0.19 if close else SPAN) / SIZE
    normal /= np.linalg.norm(normal, axis=1, keepdims=True).clip(1e-12)
    light = np.clip(normal @ np.array([-0.35, -0.48, -0.8]), 0, 1)
    shaded = (colors * (0.58 + 0.42 * light[:, None])).astype(np.uint8)
    lo = np.maximum(0, np.floor(xy.min(1)).astype(int))
    hi = np.minimum(SIZE, np.ceil(xy.max(1)).astype(int) + 1)
    for tri, (x0, y0), (x1, y1), col in zip(t, lo, hi, shaded):
        if x1 <= x0 or y1 <= y0:
            continue
        a, b, d = tri
        u, v = b - a, d - a
        det = u[0] * v[1] - v[0] * u[1]
        if abs(det) < 1e-9:
            continue
        x = np.arange(x0, x1) - a[0]
        y = np.arange(y0, y1)[:, None] - a[1]
        p = (x * v[1] - y * v[0]) / det
        q = (y * u[0] - x * u[1]) / det
        z = a[2] + p * u[2] + q * v[2]
        tile = depth[y0:y1, x0:x1]
        mask = (p >= 0) & (q >= 0) & (p + q <= 1) & (z < tile)
        tile[mask] = z[mask]
        rgb[y0:y1, x0:x1][mask] = col
    return Image.fromarray(rgb)


def main(work):
    with np.load(work / "views.npz", allow_pickle=False) as packet:
        a = dict(packet)
    colors = np.array([list(bytes.fromhex(PALETTE[k])) for k in a["materials"]])[a["material_ids"]]
    sheet = Image.new("RGB", (1640, 1290), (17, 21, 27))
    draw = ImageDraw.Draw(sheet)

    def label(x, y, txt, size=18, color=INK):
        font = ImageFont.truetype(str(__import__("total_core.paths", fromlist=["resolve_system_font"]).resolve_system_font("segoeui.ttf")), size)
        draw.text((x, y), txt, font=font, fill=color)

    label(24, 12, "TOTALHEAD   /   M0     +     MINT", 32)
    label(
        620,
        24,
        "GLB REIMPORT     /     Flat material IDs + face normals     /     Not final NPR shading",
        20,
        GOLD,
    )

    def panel(i, j, im, txt):
        x, y = 24 + i * 320, 78 + 402 * j
        sheet.paste(im.resize((310, 310), Image.Resampling.LANCZOS), (x, y))
        label(x + 2, y + 318, txt)

    shots = [
        ("pred", 0, "Neutral"),
        ("pred", 35, "Yaw +35"),
        ("pred", 70, "Yaw +70"),
        ("pred", 145, "Rear +145"),
        ("BrowUp", 0, "BrowUp"),
        ("Blink_L", 0, "Blink_L"),
        ("Blink_R", 0, "Blink_R"),
        ("JawOpen", 0, "JawOpen"),
        ("LookLeft", 0, "LookLeft"),
        ("LookRight", 0, "LookRight"),
    ]
    for i, (pose, yaw, title) in enumerate(shots):
        panel(i % 5, i // 5, render(a[pose], a["pred_keys"][:, 1:], colors, yaw, i >= 4), title)
    label(
        24,
        841,
        "DEV    /    Blue: StyleC only      Orange: Mint only      Gray: shared      |      Same orthographic camera in meters",
        19,
        GOLD,
    )
    rows = []
    for i, yaw in enumerate(a["yaws"].tolist()):
        actual = silhouette(a["pred"], a["pred_keys"], yaw)
        correct = silhouette(a["mint"], a["mint_keys"], yaw)
        wrong_angle = 70 if yaw == 0 else 0
        wrong = silhouette(a["mint"], a["mint_keys"], wrong_angle)
        dev = silhouette(a["dev"], a["dev_keys"], yaw)
        rows.append(
            {
                "yaw_deg": yaw,
                "wrong_yaw_deg": wrong_angle,
                "correct_iou": iou(correct, actual),
                "wrong_camera_iou": iou(wrong, actual),
                "wrong_family_iou": iou(dev, actual),
            }
        )
        panel(i, 2, overlay(dev, actual), f"{yaw:+.0f} deg   /   dev IoU {iou(dev, actual):.4f}")
    sheet.save(work / "calibration.png")
    params = {
        "views": rows,
        "camera": {
            "projection": "orthographic",
            "width_px": SIZE,
            "height_px": SIZE,
            "span_m": SPAN,
            "center_m": CENTER.tolist(),
            "mask": "union of all five projected triangle slots, no alpha test",
        },
    }
    (work / "views.json").write_text(json.dumps(params, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
