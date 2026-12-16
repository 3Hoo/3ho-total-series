import os
import argparse
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps


def main():
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--obs", type=Path, required=True)
    a = p.parse_args()
    out = a.out
    im = Image.open(out / "neutral.png").convert("RGB")
    wire = im.copy()
    d = ImageDraw.Draw(wire)
    w = json.loads((out / "neutral-wire.json").read_text())
    for group in w.values():
        for line in group["lines"]:
            d.line([tuple(v) for v in line], fill="#1f7779", width=1)
        rim = [tuple(v) for v in group["rim"]]
        d.line(rim + rim[:1], fill="#ed9536", width=2)
    wire.save(out / "neutral-wire.png")
    data = json.loads(a.obs.read_text())
    source = Image.open(data["image"]["path"]).convert("RGB")
    c = [e["iris"]["centroid_xy_px"] for e in data["eyes"].values()]
    gap = abs(c[1][0] - c[0][0])
    cx = (c[0][0] + c[1][0]) / 2
    cy = (c[0][1] + c[1][1]) / 2
    source = source.crop(
        (
            round(cx - 1.23 * gap),
            round(cy - 0.72 * gap),
            round(cx + 1.23 * gap),
            round(cy + 0.66 * gap),
        )
    )
    fnt = Path(os.environ.get("SYSTEMROOT", "")) / "Fonts"
    font = lambda n: ImageFont.truetype(str(fnt / "malgun.ttf"), n)
    bold = lambda n: ImageFont.truetype(str(fnt / "malgunbd.ttf"), n)
    sheet = Image.new("RGB", (1504, 805), "#17202a")
    d = ImageDraw.Draw(sheet)
    d.text((25, 13), "CRIMSON WITCH    /    EYE MOTION", font=bold(33), fill="white")
    d.text(
        (27, 64),
        "정면 이미지 → 눈매·홍채 색 추출 → 새 눈꺼풀 링과 깜빡임 제어",
        font=font(20),
        fill="#a3d3d2",
    )
    panels = [
        (source, "01   입력 · 안경 없는 마녀 가이드"),
        (im, "02   정면 · 중립"),
        (wire, "03   새 눈꺼풀 링 · 주황색은 자유연"),
        (Image.open(out / "three-quarter-half.png"), "04   35° · 반감기 + 시선 이동"),
        (Image.open(out / "three-quarter-closed.png"), "05   35° · 완전히 감기"),
        (Image.open(out / "wink.png"), "06   한쪽만 감기 + 눈썹 올리기"),
    ]
    for k, (pic, label) in enumerate(panels):
        x = 25 + k % 3 * 490
        y = 122 + k // 3 * 317
        sheet.paste(ImageOps.fit(pic.convert("RGB"), (472, 266)), (x, y))
        d.text((x + 1, y + 271), label, font=bold(18), fill="#e3ebf0")
    d.text(
        (26, 760),
        "얼굴 바탕·안구 원형: 기존 제작 자산  /  새로 구성: 눈꺼풀·속눈썹 메시와 모션, 이미지 조건 홍채 재질  /  Blender 렌더",
        font=font(16),
        fill="#b8c8cf",
    )
    sheet.save(out / "Witch_EyeRig_Review.png")


if __name__ == "__main__":
    main()
