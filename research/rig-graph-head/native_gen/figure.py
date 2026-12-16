import argparse
import json
from pathlib import Path
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate import target


def projection(p, w):
    x = p["vertices"]
    f = p["faces"]
    im = Image.new("RGB", (w, w), "#1e242d")
    draw = ImageDraw.Draw(im)
    pix = np.stack([0.5 + x[:, 0] * 0.46, 0.5 - x[:, 2] * 0.46], axis=-1) * w
    colors = [
        "#c0a6a8",
        "#94bec5",
        "#397790",
        "#794b4e",
        "#4c3849",
        "#af686a",
        "#7e828d",
    ]
    depth = x[np.maximum(f, 0), 1]
    depth[:, 3] = np.where(f[:, 3] >= 0, depth[:, 3], depth[:, 0])
    order = np.argsort(-depth.mean(1))
    for i in order:
        ids = f[i][f[i] >= 0]
        xy = pix[ids]
        pt = [tuple(v) for v in xy]
        draw.polygon(pt, fill=colors[int(p["role"][i])], outline="#414650")
    return im


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pack", type=Path)
    ap.add_argument("eval", type=Path)
    ap.add_argument("out", type=Path)
    a = ap.parse_args()
    m = json.loads((a.pack / "manifest.json").read_text("utf8"))
    n = len(m["cases"])
    w = 230
    im = Image.new("RGB", (3 * w + 220, 70 + n * (w + 10)), "#121921")
    d = ImageDraw.Draw(im)
    font = ImageFont.truetype(str(Path(__import__("os").environ.get("SYSTEMROOT", "")) / "Fonts/malgun.ttf"), 16)
    d.text(
        (12, 13),
        "이미지 입력                 원본 면 연결 (정면 투영)       이미지 단독 예측 (정면 투영)       데이터 / 판정",
        font=font,
        fill="white",
    )
    stats = json.loads((a.eval / "metrics.json").read_text("utf8"))["cases"]
    for j, (c, case) in enumerate(zip(m["cases"], stats)):
        y = 55 + j * (w + 10)
        cid = c["id"]
        img = Image.open(c["views"][0]["path"])
        im.paste(ImageOps.contain(img.convert("RGB"), (w, w)), (0, y))
        t = target(dict(np.load(a.pack / cid / "native.npz")))
        p = dict(np.load(a.eval / (cid + ".npz")))
        im.paste(projection(t, w), (w, y))
        im.paste(projection(p, w), (2 * w, y))
        g = case["views"][0]["geometry"]
        text = f"{cid}\n{c['split']}\nGT: {c['V']:,} V\n예측: {g['vertices']:,} V\n사용 정점: {100 * g['used_vertex_fraction']:.1f}%\n비다양체 변: {100 * (g['nonmanifold_edge_fraction'] or 0):.1f}%"
        d.multiline_text(
            (3 * w + 9, y + 15), text, font=font, fill="#d4e1e6", spacing=6
        )
    im.save(a.out)


if __name__ == "__main__":
    main()
