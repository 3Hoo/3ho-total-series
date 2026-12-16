import argparse
from pathlib import Path
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps
from numba import njit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure import read


@njit(cache=True)
def drawmesh(v, t, colors, light, res):
    img = np.zeros((res, res, 3), dtype=np.uint8)
    img[:, :, 0] = 30
    img[:, :, 1] = 37
    img[:, :, 2] = 47
    depth = np.full((res, res), -100.0)
    uv = np.column_stack(((0.5 + 0.45 * v[:, 0]) * res, (0.5 - 0.45 * v[:, 2]) * res))
    for i in range(len(t)):
        p, q, r = t[i]
        ax, ay = uv[p]
        bx, by = uv[q]
        cx, cy = uv[r]
        det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(det) < 1e-10:
            continue
        for y in range(
            max(0, int(np.floor(min(ay, by, cy)))),
            min(res - 1, int(np.ceil(max(ay, by, cy)))) + 1,
        ):
            for x in range(
                max(0, int(np.floor(min(ax, bx, cx)))),
                min(res - 1, int(np.ceil(max(ax, bx, cx)))) + 1,
            ):
                s = ((by - cy) * (x + 0.5 - cx) + (cx - bx) * (y + 0.5 - cy)) / det
                u = ((cy - ay) * (x + 0.5 - cx) + (ax - cx) * (y + 0.5 - cy)) / det
                w = 1 - s - u
                if min(s, u, w) < 0:
                    continue
                z = -(s * v[p, 1] + u * v[q, 1] + w * v[r, 1])
                if z > depth[y, x]:
                    depth[y, x] = z
                    img[y, x] = colors[i] * (s * light[p] + u * light[q] + w * light[r])
    return img


def picture(d, yaw=0, pose=None, b=0, res=320):
    v = d["vertices"].copy()
    if pose is not None:
        v += d["delta"][:, pose] * b
    f = d["faces"]
    t = np.concatenate([f[:, :3], f[f[:, 3] >= 0][:, [0, 2, 3]]])
    lab = np.r_[d["role"], d["role"][f[:, 3] >= 0]]
    th = np.deg2rad(yaw)
    v = v @ np.array(
        [[np.cos(th), -np.sin(th), 0], [np.sin(th), np.cos(th), 0], [0, 0, 1]]
    )
    tri = v[t]
    cr = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normal = np.zeros_like(v)
    for j in range(3):
        np.add.at(normal, t[:, j], cr)
    normal /= np.linalg.norm(normal, axis=1, keepdims=True).clip(1e-12)
    light = 0.52 + 0.48 * np.maximum(0, normal @ np.array([-0.35, -0.79, 0.5]))
    palette = np.array(
        [
            [242, 207, 199],
            [239, 241, 246],
            [63, 110, 134],
            [75, 57, 64],
            [50, 44, 54],
            [172, 106, 107],
            [153, 154, 158],
        ],
        float,
    )
    return Image.fromarray(drawmesh(v, t, palette[lab], light, res))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("corpus", type=Path)
    p.add_argument("run", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    r = 280
    sel = ["rain-v4", "amarillo-blender-chan"]
    im = Image.new("RGB", (r * 5, 57 + 2 * (r + 30)), "#162029")
    dr = ImageDraw.Draw(im)
    font = ImageFont.truetype(str(Path(__import__("os").environ.get("SYSTEMROOT", "")) / "Fonts/malgun.ttf"), 17)
    cols = [
        "입력 RGB",
        "작가 원본 형상",
        "이미지 → 부위별 표면",
        "생성 · 35°",
        "생성 · 한쪽 눈 감기",
    ]
    for i, h in enumerate(cols):
        dr.text((i * r + 9, 14), h, fill="white", font=font)
    for i, n in enumerate(sel):
        y = 51 + i * (r + 30)
        d = dict(np.load(a.run / n / "prediction.npz"))
        gt = read(a.corpus / n)
        image = Image.open(a.corpus / n / "view-front.png")
        for j, s in enumerate(
            [
                ImageOps.fit(image.convert("RGB"), (r, r)),
                picture(gt, res=r),
                picture(d, res=r),
                picture(d, 35, res=r),
                picture(d, 0, 0, 1, res=r),
            ]
        ):
            im.paste(s, (j * r, y))
        dr.text(
            (8, y + r),
            n + ("   /   미학습 원본" if i == 0 else "   /   학습 원본"),
            fill="white",
            font=font,
        )
    im.save(a.out)


if __name__ == "__main__":
    main()
