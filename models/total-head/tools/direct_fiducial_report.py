"""Produce an offline, paired image review with the exact inspected Blender files."""

import base64
import hashlib
import json
import zipfile
from html import escape
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parents[1] / "runs/direct"
ROOT = BASE / "landmarks"


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def png(path):
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode(
        "ascii"
    )


def page(dest):
    rows = read(dest / "held.json")
    cards = []
    for name, title in (("inspector", "Inspector"), ("sam", "Stand-Up Sam")):
        folder = dest / ("without_" + name) / "unseen"
        before = BASE / "diverse" / ("without_" + name) / "routed/unseen"
        meta = read(folder / "head.json")
        images = [
            png(BASE / "diverse" / name / "frame_0000.png"),
            png(before / "parts.png"),
            png(folder / "parts.png"),
        ]
        source = escape(meta["input_source"])
        caption = escape(meta["input_credit"])
        tr = []
        for label, k in (
            ("8개 지점 평균", "landmarks"),
            ("눈 중심", "eye_center"),
            ("코끝", "nose"),
            ("입술 중앙", "mouth"),
            ("입꼬리", "corners"),
        ):
            pair = []
            for stage in ("before", "after"):
                x = [r[k] for r in rows if r["mode"] == stage and r["case"] == name]
                if len(x) != 7:
                    raise ValueError("View inventory changed")
                pair.append(np.mean(x))
            tr.append(
                f"<tr><th>{label}</th><td>{pair[0]:.2%}</td><td>{pair[1]:.2%}</td></tr>"
            )
        cards.append(f"""
        <section><div class="bar"><h2>{title}</h2><a href="{source}">{caption}</a></div>
        <div class="triptych">
        <figure><img src="{images[0]}" alt="{title} 정면"><figcaption>입력 · 작가 원본 렌더</figcaption></figure>
        <figure><img src="{images[1]}" alt="이전 결과"><figcaption>기존 비율 회귀</figcaption></figure>
        <figure><img src="{images[2]}" alt="새 결과"><figcaption>3D 기준점 보정</figcaption></figure>
        </div><div class="bottom">
        <table><thead><tr><th>7시점 평균 오차</th><td>기존</td><td>보정</td></tr></thead><tbody>{"".join(tr)}</tbody></table>
        <div class="compare"><img src="{images[1]}" alt="기존"><img class="top" src="{images[2]}" alt="보정 후">
        <input type="range" min="0" max="100" value="50" aria-label="{title} 비교 경계" oninput="this.parentElement.style.setProperty('--p',this.value+'%')">
        <small>왼쪽 보정 후 · 오른쪽 기존</small></div>
        </div></section>""")
    html = (
        """<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TotalHead · 얼굴 기준점 비교</title><style>
*{box-sizing:border-box}body{background:#11161c;color:#eef3fa;font:16px/1.65 "Malgun Gothic",sans-serif;margin:32px auto;padding:0 4%;max-width:1230px}
h1,h2{margin:0;letter-spacing:-.04em;line-height:1.4}h1{font-size:clamp(25px,4vw,40px)}h2{font-size:24px}a,small,thead,figcaption{color:#98d5cd;font-size:14px}
section{border-top:1px solid #384550;margin:30px 0;padding-top:18px}.bar{display:flex;align-items:center;gap:12px;justify-content:space-between;flex-wrap:wrap}
.triptych,.bottom{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-top:18px}.bottom{grid-template-columns:1fr 1fr;align-items:center;gap:5%}
figure{margin:0}img{width:100%;display:block;border-radius:6px}figcaption{text-align:center;padding-top:6px}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th{text-align:left;font-weight:500}td{text-align:right}th,td{border-bottom:1px solid #384550;padding:10px 4px}
.compare{position:relative;--p:50%;text-align:center}.top{position:absolute;top:0;clip-path:inset(0 calc(100% - var(--p)) 0 0)}
input{width:100%;margin:14px 0 0;accent-color:#98d5cd}p{max-width:850px;color:#c6d1de}
@media(max-width:660px){.bottom{grid-template-columns:1fr;gap:20px}.triptych{gap:4px}figcaption{font-size:12px}}
</style><header><small>TOTALHEAD DIRECT &nbsp; / &nbsp; 3D LANDMARKS</small><h1>인물별 학습 제외 비교</h1>
<p>각 인물을 학습에서 제외하고 같은 7시점으로 비교했습니다. 입력에는 원작 재질을, 생성 결과에는 부위 구분색을 썼습니다. 각 표 아래 슬라이더로 같은 위치에서 변화를 확인할 수 있습니다.</p></header>"""
        + "".join(cards)
        + """
<p>오차는 정준 좌표의 최대 변 길이 대비 3D 거리입니다. 두 인물 모두 입 주변 위치는 개선됐지만 코와 턱에 Vincent의 특징이 남습니다. 볼륨, 표정, 시선과 관통은 별도 검수가 필요합니다.</p>
<p>출력 기반은 <a href="https://studio.blender.org/characters/vincent/v1/">Blender Studio의 Vincent v1</a>입니다. 이 페이지의 입력 및 원본 모델은 <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>이며 각 head.json에 출처와 변경 사항이 있습니다.</p></html>"""
    )
    (dest / "review.html").write_text(html, encoding="utf8")


def bundle(dest):
    page(dest)
    path = dest / "TotalHead_landmarks.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name in ("inspector", "sam", "ellie", "jay", "phil", "rex", "victoria"):
            folder = dest / (
                "without_" + name + "/unseen"
                if name in ("inspector", "sam")
                else "six/" + name + "_front"
            )
            check = read(folder / "parts.json")
            if (
                check["max_seam_gap"] > 1e-6
                or check["max_normal_vector_error"] > 1e-3
                or not check["exact_uv"]
                or check["states"] != 24
            ):
                raise ValueError("Invalid split")
            for f in (
                "head.json",
                "head.blend",
                "parts.blend",
                "parts.png",
                "parts.json",
                "regions.json",
                "driver_replay.json",
                "roundtrip.json",
            ):
                z.write(folder / f, name + "/" + f)
        for f in ("review.html", "held.json", "six/audit.json", "contacts.json"):
            z.write(dest / f, f)
        z.writestr(
            "README.txt",
            "TotalHead Direct | Blender 5.2 | development review\nOpen review.html locally. parts.blend contains 17 visible objects. Keep the hidden Rig.Welded for normals. Use Scene Custom Properties. The connected edition is head.blend. Intersections and donor bias remain.\nOriginal Vincent by Blender Studio. CC BY 4.0 https://creativecommons.org/licenses/by/4.0/\nSee each head.json for all input and training credits. Changes include trained landmark deformation, controlled loop subdivision, custom pose controls and regional splits.\n",
        )
    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None:
            raise ValueError("Broken archive")
    print(path, path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    import sys

    bundle(ROOT / "oral" if "--oral" in sys.argv else ROOT)
