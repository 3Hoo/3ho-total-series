"""Small CPU z-buffer for comparing actual production-cage coordinates without a DCC."""

import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1] / "runs/direct"
OUT = ROOT / "transfer_shape"
COLORS = {
    "Skin": [0.86, 0.68, 0.52],
    "Brow": [0.21, 0.101, 0.06],
    "Cornea": [0.54, 0.81, 0.88],
    "Eye": [0.45, 0.66, 0.72],
    "Teeth": [0.93, 0.90, 0.77],
}


def unit(x):
    return x / np.linalg.norm(x, axis=-1, keepdims=True).clip(1e-9)


def render(v, f, parts, yaw=0.0, size=440):
    zbuf = np.full((size, size), -9.0, np.float32)
    image = np.empty((size, size, 3), np.uint8)
    image[:] = [36, 40, 44]
    c, s = np.cos(yaw), np.sin(yaw)
    tr = np.array([[c, s, 0], [0, 0, 1], [s, -c, 0]], np.float32)
    points = v @ tr.T
    vi = fi = 0
    for label, n, m in parts:
        p = points[vi : vi + n]
        q = f[fi : fi + m]
        vi += n
        fi += m
        # Original quad corners are split along 0-2 only for rasterization.
        tris = np.concatenate([q[:, :3], q[q[:, 3] >= 0][:, [0, 2, 3]]])
        a, b, d = [p[t] for t in tris.T]
        face = unit(np.cross(b - a, d - a))
        normals = np.zeros_like(p)
        for ids in tris.T:
            np.add.at(normals, ids, face)
        normals = unit(normals)
        light = unit(np.array([-0.47, 0.71, 0.68]))
        fill = unit(np.array([0.6, -0.2, 0.7]))
        albedo = np.array(COLORS[label.split(".")[0]])
        shade = (
            0.26
            + 0.66 * np.maximum(normals @ light, 0)
            + 0.26 * np.maximum(normals @ fill, 0)
        )
        color = (albedo * shade[:, None] * 255).clip(0, 255)
        screen = np.array(p)
        screen[:, :2] = p[:, :2] * [size * 0.468, -size * 0.468] + (size - 1) * 0.5
        screen = screen[tris]
        mins = np.maximum(np.ceil(screen[:, :, :2].min(1)).astype(int), 0)
        maxs = np.minimum(np.floor(screen[:, :, :2].max(1)).astype(int) + 1, size)
        for k in np.flatnonzero(np.all(maxs > mins, 1)):
            x0, y0 = mins[k]
            x1, y1 = maxs[k]
            a, b, d = screen[k]
            u = b - a
            w = d - a
            area = u[0] * w[1] - u[1] * w[0]
            if abs(area) < 1e-6:
                continue
            x = np.arange(x0, x1, dtype=np.float32)[None] - a[0]
            y = np.arange(y0, y1, dtype=np.float32)[:, None] - a[1]
            r = (x * w[1] - y * w[0]) / area
            t = (y * u[0] - x * u[1]) / area
            z = a[2] + u[2] * r + w[2] * t
            region = zbuf[y0:y1, x0:x1]
            active = (r >= 0) & (t >= 0) & (r + t <= 1) & (z > region)
            if active.any():
                region[active] = z[active]
                ca, cb, cd = color[tris[k]]
                image[y0:y1, x0:x1][active] = (
                    ca + (cb - ca) * r[active, None] + (cd - ca) * t[active, None]
                ).clip(0, 255)
    return Image.fromarray(image)


def main():
    with np.load(ROOT / "cross_eval/original.npz") as z:
        original = z["vertices"]
    rows = json.loads((OUT / "calibration.json").read_text(encoding="utf8"))["rows"]
    for i, row in enumerate(rows):
        if row["view"] != "front":
            continue
        folder = OUT / row["case"]
        meta = json.loads((folder / "head.json").read_text(encoding="utf8"))
        with np.load(folder / "head.npz") as z:
            c = z["control_vertices"]
            faces = z["faces_local"]
        for name, v, yaw in [
            ("before", original[i, 0], 0.0),
            ("after", c[0], 0.0),
            ("angle", c[0], 0.75),
        ]:
            render(v, faces, meta["parts"], yaw).save(folder / (name + ".png"))
        print(folder, flush=True)


if __name__ == "__main__":
    main()
