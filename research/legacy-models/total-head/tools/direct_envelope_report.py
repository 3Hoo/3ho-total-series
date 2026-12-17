"""Offline portrait and surface comparison, from actual Blender output and z-buffers."""

import base64
import sys
from html import escape
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from total_head.direct.audit_envelope import projection
from total_head.direct.transfer import BASE, read

OUT = BASE / "envelope/relief"


def embed(path):
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode(
        "ascii"
    )


def outline(depth):
    regions, _ = cv2.findContours(
        np.isfinite(depth).astype("uint8"), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE
    )
    paths = []
    for region in regions:
        r = cv2.approxPolyDP(region, 0.48, True).reshape(-1, 2)
        if len(r) > 2:
            paths.append("M" + "L".join(f"{x},{y}" for x, y in r) + "Z")
    return "".join(paths)


def render(path):
    m = read(path / "head.json")
    _, n, t = m["parts"][0]
    with np.load(path / "head.npz", allow_pickle=False) as z:
        return projection(z["control_vertices"][0, :n], z["faces_local"][:t])


def target(name):
    if name in ("sam", "inspector"):
        p = BASE / "diverse" / name
        _, _, n, t = read(p / "native.json")["parts"][0]
        with np.load(p / "native.npz") as z:
            return p / "frame_0000.png", projection(z["v"][:n], z["f"][:t])
    p = BASE.parents[2] / "rig-graph-head/data/paired-native-v1" / (name + "-v1")
    with np.load(p / "target.npz") as z:
        v = z["vertices"]
        v = (v - (v.min(0) + v.max(0)) * 0.5) * 2 / np.ptp(v, axis=0).max()
        return p / "view-front.png", projection(v, z["faces"][z["role"] == 0])


def card(name, rows):
    held = name in ("sam", "inspector")
    rel = f"without_{name}/unseen" if held else "six/" + name + "_front"
    folder = OUT / rel
    prior = BASE / "dental" / rel
    meta = read(folder / "head.json")
    img, truth = target(name)
    original = render(prior)
    updated = render(folder)
    figures = []
    for angle, title in enumerate(("정면", "옆면")):
        if angle == 1 and name == "inspector":
            continue
        graphic = "".join(
            f'<path class="{key}" d="{outline(z[angle])}"/>'
            for key, z in [("ref", truth), ("prev", original), ("now", updated)]
        )
        figures.append(
            f'<figure><svg viewBox="-4 -4 200 200" aria-label="{title} 겹침">{graphic}</svg><figcaption>{title} 윤곽</figcaption></figure>'
        )
    stats = []
    for k, label in [
        ("front_iou", "정면 IoU ↑"),
        ("profile_iou", "옆면 IoU ↑"),
        ("front_mae", "정면 깊이 오차 ↓"),
        ("p95", "피부 P95 ↓"),
        ("eye", "눈 중심 오차 ↓"),
    ]:
        if k not in rows[0]["before"]:
            continue
        a, b = (np.mean([r[stage][k] for r in rows]) for stage in ("before", "after"))
        cls = "gain" if (b > a) == k.endswith("_iou") else "loss"
        stats.append(
            f'<tr><th>{label}</th><td>{a:.2%}</td><td class="{cls}">{b:.2%}</td></tr>'
        )
    images = "".join(
        f'<figure><img alt="{desc}" src="{embed(path)}"><figcaption>{desc}</figcaption></figure>'
        for desc, path in (
            ("입력", img),
            ("기존", prior / "parts.png"),
            ("단면 보정", folder / "parts.png"),
        )
    )
    return f"""<article id="{name}"><div class="bar"><h2>{name.title()}</h2><a href="{escape(meta["input_source"])}">{escape(meta["input_credit"])}</a></div>
    <div class="tri">{images}</div><div class="chart">{"".join(figures)}<table><thead><tr><th>{len(rows)}시점 평균</th><td>기존</td><td>보정</td></tr></thead>{"".join(stats)}</table></div></article>"""


def build():
    rows = read(OUT / "audit.json")
    names = ("inspector", "sam", "phil", "jay", "rex", "ellie", "victoria")
    links = "".join(f'<a href="#{name}">{name.title()}</a>' for name in names)
    cards = "".join(
        card(name, [r for r in rows if r["identity"] == name]) for name in names
    )
    html = (
        """<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>TotalHead · 두상 비교</title>
<style>
*{box-sizing:border-box}body{background:#12161a;color:#f8f5ec;font:16px/1.6 "Malgun Gothic",sans-serif;max-width:1160px;margin:auto;padding:30px 4%}
h1,h2{line-height:1.35;letter-spacing:-.05em;margin:.3em 0}h1{font-size:clamp(26px,4vw,45px)}
a,small,.gain{color:#87ebca}.loss{color:#ffb38c}p{color:#c4c9cd;max-width:870px}.tri,.chart{display:grid;gap:14px;grid-template-columns:repeat(3,1fr);align-items:center}.chart{grid-template-columns:1fr 1fr 1.5fr;margin-top:18px}.chart table:last-child:nth-child(2){grid-column:span 2}
table{border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:14px}th,td{border-bottom:1px solid #39404c;padding:8px 3px}th{text-align:left;font-weight:400}td{text-align:right}article{border-top:1px solid #424950;margin-top:28px;scroll-margin-top:100px;padding-top:12px}
figure{margin:0}img,svg{width:100%;border-radius:7px;display:block}svg{background:#20282c}figcaption{text-align:center;color:#ccd1d7;font-size:13px;margin-top:4px}
path{fill:none;stroke-width:1.4}path.ref{stroke:#fff;fill:#fafafa13;fill-rule:evenodd}path.prev{stroke:#ffb38c;stroke-dasharray:3 2}path.now{stroke:#87ebca}
nav,.bar,aside{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}.bar a{font-size:12px;overflow-wrap:anywhere}
nav a{text-decoration:none}nav{border-bottom:1px solid #35404b;padding-bottom:10px}aside{position:sticky;top:0;background:#12161af7;padding:12px 0;justify-content:flex-start;font-size:14px}label{cursor:pointer}input{accent-color:#88dcc8}body:has(#prev:not(:checked)) path.prev,body:has(#now:not(:checked)) path.now{display:none}
@media(max-width:760px){.chart{grid-template-columns:1fr 1fr}.chart table{grid-column:1/-1}.tri{gap:5px}figure{font-size:12px}}
</style><body><small>TOTALHEAD DIRECT · CROSS-RIG EVALUATION</small><h1>이미지 한 장에서 예측한 두상</h1>
<p>각 인물의 정면 결과와 실제 피부 윤곽을 겹쳐 보세요. 청록색은 새 모델, 주황색 점선은 이전 모델입니다. 입력의 헤어와 옷은 피부 윤곽에서 제외했습니다. 생성 결과의 색은 파츠를 구분하기 위한 표시입니다.</p>
<nav>"""
        + links
        + """</nav>
<aside><span>흰색 · 원본 피부</span><label class="loss"><input id="prev" type="checkbox" checked>기존</label><label class="gain"><input id="now" type="checkbox" checked>단면 보정</label></aside>
"""
        + cards
        + """<p>Inspector와 Sam은 본인의 모든 이미지를 뺀 모델로 예측했습니다. Inspector는 두피 경계가 열려 있어 옆면과 피부 전체 오차를 표시하지 않습니다. 나머지 5명은 개발용 교정 자료입니다. 오차는 정준 최대 변 길이 대비 거리이며 IoU는 실루엣 교집합을 합집합으로 나눈 값입니다. 표의 청록색은 개선, 주황색은 악화입니다.</p>
<p>출력은 <a href="https://studio.blender.org/characters/vincent/v1/">Blender Studio Vincent</a>의 리그와 학습된 형상 및 루프 변형을 사용합니다. 원작 정보 및 변형 이력은 head.json에 있습니다. <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></p></body></html>"""
    )
    (OUT / "review.html").write_text(html, encoding="utf8")


def package():
    from tools.direct_dental_bundle import write

    files = {
        name: OUT / name
        for name in (
            "audit.json",
            "stress.json",
            "contacts.json",
            "review.html",
            "isolated.json",
        )
    }
    for name in ("sam", "inspector", "ellie", "jay", "phil", "rex", "victoria"):
        folder = OUT / (
            "without_" + name + "/unseen"
            if name in ("sam", "inspector")
            else "six/" + name + "_front"
        )
        checks = read(folder / "parts.json")
        if (
            checks["states"] != 24
            or checks["max_seam_gap"] > 1.0e-6
            or checks["max_normal_vector_error"] > 1.0e-3
            or not checks["exact_uv"]
        ):
            raise ValueError("Split validation failed for " + name)
        for key in (
            "head.blend",
            "head.json",
            "parts.blend",
            "parts.png",
            "parts.json",
            "roundtrip.json",
            "driver_replay.json",
        ):
            files[name + "/" + key] = folder / key
        if name in ("sam", "inspector"):
            files[name + "/aligned.png"] = folder / "aligned.png"
    notes = """TotalHead Direct · 두상 단면 비교
review.html에서 입력과 전후 결과를 확인하세요. Blender 5.2의 Scene Custom Properties에서 11개 표정 제어값을 조절합니다.
head.blend는 연결본, parts.blend는 17개 영역 분리본입니다. Rig.Welded는 경계 법선에 필요합니다.
제작 검수용 결과입니다. 시점에 따른 변화와 피부 교차가 남았습니다. 입력의 외양과 머리카락은 생성하지 않습니다.
Blender Studio Vincent and referenced artists, CC BY 4.0 https://creativecommons.org/licenses/by/4.0/
See each head.json for source and input credits. Surface support transfer, dental corrections, loop subdivision and regional splits.
External depth model Depth Anything V2 Small (Apache-2.0), https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf
"""
    write("TotalHead_relief_review.zip", files, {"README.txt": notes})


if __name__ == "__main__":
    build()
    package()
