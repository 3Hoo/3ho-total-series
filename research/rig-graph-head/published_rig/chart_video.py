import argparse
import json
from pathlib import Path
import subprocess
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
from preview import picture


def blink(frame, a, b, c, d):
    return float(np.clip(min((frame - a) / (b - a), (d - frame) / (d - c)), 0, 1))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run", type=Path)
    p.add_argument("--font", default=str(Path(__import__("os").environ.get("SYSTEMROOT", "")) / "Fonts/malgun.ttf"))
    a = p.parse_args()
    r = Path(__file__).resolve().parents[1]
    names = ["rain-v4", "gabby-profile"]
    inputs = [
        r / "data/paired-native-film-anime/rain-v4/view-front.png",
        r / "runs/sheet-eye-intake/cases/blender-studio-gabby-v3/view-profile.png",
    ]
    d = [dict(np.load(a.run / k / "prediction.npz")) for k in names]
    info = [json.loads((a.run / k / "inference.json").read_text()) for k in names]
    font = ImageFont.truetype(a.font, 18)
    small = ImageFont.truetype(a.font, 14)
    images = [ImageOps.fit(Image.open(p).convert("RGB"), (163, 163)) for p in inputs]
    out = a.run / "chart-blink.mp4"
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-n",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "1024x480",
        "-r",
        "24",
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-crf",
        "17",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for f in range(96):
            l = blink(f, 8, 20, 26, 40)
            rr = blink(f, 50, 62, 68, 83)
            ang = 35 * min(1, max(0, (f - 28) / 20))
            im = Image.new("RGB", (1024, 480), "#182029")
            dr = ImageDraw.Draw(im)
            dr.text(
                (15, 8),
                "RGB 입력으로 생성한 메시 · 눈 제어 검사",
                font=font,
                fill="white",
            )
            dr.text(
                (660, 10),
                f"왼쪽 {l:3.0%}  /  오른쪽 {rr:3.0%}  /  {ang:.0f}°",
                font=font,
                fill="#a6dce1",
            )
            for i, name in enumerate(names):
                x = i * 512
                im.paste(images[i], (x + 8, 118))
                posed = dict(d[i])
                posed["vertices"] = (
                    d[i]["vertices"]
                    + l * d[i]["delta"][:, 0]
                    + rr * d[i]["delta"][:, 1]
                )
                im.paste(picture(posed, ang, res=328), (x + 177, 63))
                dr.text((x + 8, 288), "입력 RGB", font=small, fill="white")
                dr.text(
                    (x + 10, 399),
                    f"{name}   /   {info[i]['mode']}",
                    font=font,
                    fill="white",
                )
                dr.text(
                    (x + 10, 433),
                    "미학습 캐릭터" if i == 0 else "학습 캐릭터의 미학습 시점",
                    font=small,
                    fill="#b6c4d0",
                )
            proc.stdin.write(im.tobytes())
            if f == 20:
                im.save(a.run / "chart-motion-review.png")
    finally:
        proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed")


if __name__ == "__main__":
    main()
