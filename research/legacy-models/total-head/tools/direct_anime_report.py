"""Offline side-by-side inspection of the actual Blender outputs, with provenance."""

import hashlib
import sys
from html import escape
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
from direct_dental_bundle import write
from direct_tissue_report import picture

from total_head.direct.sheet import OUT
from total_head.direct.transfer import BASE, read

TESTS = [
    ("neutral", "중립"),
    ("blink", "눈 감기"),
    ("smile", "미소와 윙크"),
    ("open", "턱 열기"),
    ("gaze", "시선 이동"),
]


def build():
    images = {
        "inspector": (
            "Inspector",
            "본인 제외 · 7시점",
            BASE / "diverse/inspector/frame_0000.png",
        ),
        "amarillo": (
            "Blender-chan",
            "외부 평가 · 3시점",
            BASE.parents[2]
            / "rig-graph-head/data/paired-native-film-anime/amarillo-blender-chan/view-front.png",
        ),
        "komachi": ("Komachi", "학습 원본 · 7시점", BASE / "komachi/view_0.png"),
    }
    files = {}
    stats = read(OUT / "audit.json")
    valid = [r for r in stats["rows"] if "error" not in r]
    contacts = read(OUT / "contacts.json")
    check = contacts["summary"]
    visibility = read(OUT / "visibility.json")["summary"]
    isolated = read(OUT / "isolated.json")
    if (
        isolated["digest"]
        != hashlib.sha256(
            (BASE / "dental/TotalHead_anime.zip").read_bytes()
        ).hexdigest()
        or not isolated["face_uv_lid_equal"]
        or isolated["max_coordinate_difference"] > 1.0e-5
    ):
        raise ValueError("Check extracted runtime")
    if (
        len(valid) != 17
        or set(contacts["cases"]) != {r["key"] for r in valid}
        or any(len(row["frames"]) != 101 for row in contacts["cases"].values())
    ):
        raise ValueError("Unexpected inventory")
    if any(
        check[k]
        for k in ("skin", "inverted", "opposing", "tongue", "tongue_skin", "outside")
    ):
        raise ValueError("Rig validation failed")
    for n in (
        "audit.json",
        "contacts.json",
        "isolated.json",
        "visibility.json",
        "six/training.json",
        "without_inspector/training.json",
    ):
        files["metrics/" + n] = OUT / n
    blocks = []
    for name, (title, label, path) in images.items():
        d = OUT / name
        meta = read(d / "head.json")
        report = read(d / "parts.json")
        if (
            len(report["parts"]) + len(meta["parts"]) - 1 != 21
            or report["states"] != 76
            or report["max_seam_gap"] != 0
            or report["max_normal_vector_error"] != 0
            or not report["exact_uv"]
        ):
            raise ValueError("Check split " + name)
        for k in (
            "head.json",
            "head.npz",
            "head.blend",
            "parts.blend",
            "parts.png",
            "parts.json",
            "roundtrip.json",
            "driver_replay.json",
        ):
            files[name + "/" + k] = d / k
        with np.load(d / "head.npz") as z:
            if z["control_vertices"].shape != (12, 6644, 3):
                raise ValueError("Key count changed")
        pictures = "".join(
            f'<div class="pose {k}">' + picture(desc, d / (k + ".png")) + "</div>"
            for k, desc in TESTS
        )
        blocks.append(f"""<section><h2>{title} <small>{label}</small></h2><div class="images">
        {picture("입력 이미지", path)}{picture("편집용 파츠", d / "parts.png")}{pictures}</div>
        <p><a href="{escape(meta["input_source"])}">{escape(meta["input_credit"])}</a> · {escape(meta["input_license"])}</p></section>""")
    menu = "".join(
        f'<input type="radio" name="state" id="{k}" {"checked" if k == "neutral" else ""}><label for="{k}">{name}</label>'
        for k, name in TESTS
    )
    css = "".join(f"#{k}:checked~section .{k}{{display:block}}" for k, _ in TESTS)
    rows = []
    for key, label in (
        ("inspector", "Inspector · 눈·눈썹·코·입 8개"),
        ("amarillo", "Blender-chan · 홍채·눈썹 4개"),
        ("source", "Komachi · 학습 원본 8개"),
    ):
        s = stats["summary"][key]
        numbers = "".join(
            f"<td>{s[t]['mean']:.2%}</td>" for t in ("fixed", "supervised", "policy")
        )
        rows.append(f"<tr><th>{label}</th>{numbers}</tr>")
    doc = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>TotalHead Direct · 애니메풍 얼굴 조립</title>
    <style>
    *{{box-sizing:border-box}}body{{background:#11161c;color:#f5f4f3;font:16px/1.65 system-ui,sans-serif;word-break:keep-all;margin:auto;max-width:1270px;padding:4vw}}
    h1{{font-size:clamp(26px,4vw,54px);letter-spacing:-.05em;line-height:1.2;margin:.35em 0}}h2{{margin-bottom:14px}}a,header{{color:#87dfd7}}p,small,figcaption{{font-size:14px;font-weight:400;color:#c2cbd6}}p{{max-width:86ch}}figure{{margin:0}}img{{display:block;width:100%;aspect-ratio:1;object-fit:contain;border-radius:8px;background:#404040}}.images{{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}}figcaption{{text-align:center;margin-top:6px}}
    section{{border-top:1px solid #36414a;margin-top:24px}}input{{position:absolute;opacity:0;width:1px}}label{{background:#242f3a;padding:.55em 1.2em;display:inline-block;border-radius:30px;cursor:pointer;margin:.3em .35em .2em 0}}input:checked+label{{background:#87dfd7;color:#132826}}input:focus-visible+label{{outline:2px solid white}}.pose{{display:none}}{css}
    table{{border-collapse:collapse;width:min(100%,840px);font-size:14px}}td,th{{text-align:right;padding:10px 8px;border-bottom:1px solid #35404a}}th:first-child{{text-align:left}}@media(max-width:700px){{.images{{grid-template-columns:1fr 1fr;gap:8px}}.pose{{grid-column:span 2}}small{{display:block}}label{{font-size:13px}}td,th{{padding:5px 3px;font-size:12px}}}}
    </style><header>TOTALHEAD DIRECT / ANIME SHEET</header>
    <h1>애니메풍 얼굴과 표정 비교</h1><p>세 얼굴에 같은 표정을 적용해 비교할 수 있다. 가운데 색은 분리한 21개 부위를 나타낸다. 표정 렌더는 Komachi의 기존 색상 맵을 공통으로 사용했다. 입력의 색이나 헤어를 생성하지 않으며 뒤통수와 목의 경계는 열려 있다.</p>
    {menu}{"".join(blocks)}
    <section><h2>기준점 평균 거리 오차</h2>
    <table><thead><tr><th>비교 대상</th><th>고정 원본</th><th>지도학습</th><th>RLOO 추가</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
    <p>두상 기준 길이 2로 나눈 값이다. 대상마다 측정 부위가 다르다. Inspector는 본인을 제외한 가중치로 검사했다. Komachi의 ±64° 두 장은 검출 신뢰도가 낮아 거부했다. 강화학습 정책은 성공한 17장 모두에서 같은 보정 행동을 골랐다. 이미지별 차이는 회귀기와 화면 측정값에서도 생긴다.</p>
    <h2>표정 재생과 접촉</h2><p>17개 입력에 각각 101개 상태를 적용했다. 피부 자체 교차, 중립 기준 삼각형 방향 반전, 혀와 치아 교차는 검출되지 않았다. 흰자와 피부 {check["white_skin"]:,}건, 치아와 입 안쪽 {check["lining"]:,}건의 교차 삼각형 쌍이 남았다. 같은 쌍을 상태별로 반복 집계한다.</p>
    <p>양쪽 눈을 감았을 때 열린 눈 대비 남은 눈 표면의 픽셀 수 비율은 정면 최대 {visibility["front"]["maximum"]:.3%}, 좌우 25도 최대 {visibility["side"]["maximum"]:.3%}다. 눈 모양과 귀, 턱선은 추가 조형 검수가 필요하다.</p></section>
    <footer><p><a href="{escape(meta["source_url"])}">{escape(meta["credit"])}</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> · 원작 얼굴에 비율 조정, 쿼드 복원, 혀 배치, 부위 분리와 표정 제어를 추가했다.</p></footer></html>"""
    page = OUT / "review.html"
    page.write_text(doc, encoding="utf8")
    files["review.html"] = page
    write(
        "TotalHead_anime_review.zip",
        files,
        {
            "README.txt": """TotalHead · 3개 얼굴 모듈
review.html에서 표정을 선택하세요. Blender 5.2 연결본 head.blend, 편집용 분리본 parts.blend를 제공합니다. 각 장면의 Custom Properties에서 표정 채널 11개를 사용할 수 있습니다. Rig.Welded는 숨겨 둡니다.
열린 헤어·목 경계가 있는 연구용 얼굴입니다. 입력 재질을 재현하지 않습니다. 원본 작가의 맵은 검수 렌더에 사용했습니다.
Komachi by keiichiisozaki and listed artists. Credits and modifications in head.json, review.html and metrics.
CC BY 4.0 https://creativecommons.org/licenses/by/4.0/
"""
        },
    )


if __name__ == "__main__":
    build()
