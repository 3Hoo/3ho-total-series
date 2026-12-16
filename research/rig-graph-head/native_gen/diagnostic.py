import argparse
import json
from pathlib import Path
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
from figure import projection
from evaluate import audit
from codec import sha


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rgb", type=Path)
    ap.add_argument("prediction", type=Path)
    ap.add_argument("checkpoint", type=Path)
    ap.add_argument("out", type=Path)
    a = ap.parse_args()
    p = dict(np.load(a.prediction))
    g = audit(p)
    m = Image.new("RGB", (880, 404), "#16202a")
    d = ImageDraw.Draw(m)
    font = ImageFont.truetype(str(Path(__import__("os").environ.get("SYSTEMROOT", "")) / "Fonts/malgun.ttf"), 16)
    big = ImageFont.truetype(str(Path(__import__("os").environ.get("SYSTEMROOT", "")) / "Fonts/malgunbd.ttf"), 24)
    d.text((12, 12), "CRIMSON WITCH  /  이미지 단독 추론", font=big, fill="white")
    m.paste(ImageOps.fit(Image.open(a.rgb).convert("RGB"), (310, 310)), (12, 60))
    m.paste(projection(p, 310), (332, 60))
    d.text((12, 375), "입력 그림 (훈련 제외)", font=font, fill="white")
    d.text((332, 375), "신경망이 생성한 면 · 정면 투영", font=font, fill="white")
    dr = g["nonmanifold_edge_fraction"]
    d.multiline_text(
        (660, 75),
        f"정점 {g['vertices']:,}개\n면 {g['faces']:,}개\n사용 정점 {g['used_vertex_fraction'] * 100:.1f}%\n비다양체 변 {100 * (dr or 0):.1f}%\n\n입력: RGB 한 장\n베이스 메시: 없음",
        font=font,
        fill="#e0eaf0",
        spacing=9,
    )
    m.save(a.out)
    r = {
        "scope": "single portrait, no ground-truth geometry or fitting; diagnostic only",
        "image_sha256": sha(a.rgb),
        "checkpoint_sha256": sha(a.checkpoint),
        "npz_sha256": sha(a.prediction),
        "structural_metrics": g,
    }
    a.out.with_suffix(".json").write_text(json.dumps(r, indent=2))


if __name__ == "__main__":
    main()
