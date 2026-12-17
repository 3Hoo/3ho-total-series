"""Offline inspection and verified release for the revised layered eye assembly."""

import hashlib
import sys
from html import escape
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
from direct_dental_bundle import write
from direct_tissue_report import picture

from total_head.direct.ocular import OUT
from total_head.direct.transfer import BASE, read

VIEWS = [
    ("oblique", "사선 35°"),
    ("half", "반쯤 감기"),
    ("closed", "눈 감기"),
    ("gaze", "위쪽 시선"),
    ("wink", "미소와 윙크"),
    ("parts", "파츠 표시"),
]


def verified():
    valid = read(OUT / "audit.json")
    prior = read(OUT / "before.json")
    after = read(OUT / "after.json")
    extra = read(OUT / "after_stress.json")

    def check(d):
        if any(n for k, n in d.items() if not k.startswith("internal_")):
            raise ValueError("Unexpected eye contact")

    for report, n in ((prior, 101), (after, 101), (extra, 32)):
        if (
            set(report["cases"]) != set(valid)
            or len(valid) != 48
            or any(r["total"] != n for r in report["cases"].values())
        ):
            raise ValueError("Unexpected test population")
    check(after["summary"])
    check(extra["summary"])
    if min(r["minimum_area_ratio"] for r in valid.values()) <= 0.001:
        raise ValueError("Unsafe blend interval")
    iso = read(OUT / "isolated.json")
    if (
        iso["digest"]
        != hashlib.sha256(
            (BASE / "dental/TotalHead_ocular.zip").read_bytes()
        ).hexdigest()
        or not iso["face_uv_lid_equal"]
        or iso["max_coordinate_difference"] > 1e-5
    ):
        raise ValueError("Check extracted ZIP")
    cold = read(OUT / "cold.json")
    for label, n in (("regular", 101), ("stress", 32)):
        if cold[label]["total"] != n:
            raise ValueError("Missing cold controls")
        check(cold[label]["counts"])
    return prior["summary"], after["summary"]


def build():
    old, new = verified()
    vis = read(OUT / "visibility.json")["summary"]["after"]
    cases = [
        (
            "amarillo_front",
            "Blender-chan",
            "외부 평가",
            BASE.parents[2]
            / "rig-graph-head/data/paired-native-film-anime/amarillo-blender-chan/view-front.png",
        ),
        (
            "inspector_0",
            "Inspector",
            "본인 제외 모델",
            BASE / "diverse/inspector/frame_0000.png",
        ),
        ("source_0", "Komachi", "얼굴 기준 원본", BASE / "komachi/view_0.png"),
        (
            "gabby_230",
            "Gabby",
            "다른 리그 설정",
            BASE / "identity_clean/frame_0230.png",
        ),
    ]
    files = {}
    for k in (
        "before",
        "after",
        "after_stress",
        "audit",
        "visibility",
        "cold",
        "isolated",
    ):
        files[f"metrics/{k}.json"] = OUT / (k + ".json")
    panels = []
    for key, title, role, img in cases:
        d = OUT / key
        info = read(d / "head.json")
        checks = read(d / "parts.json")
        with (
            np.load(d / "head.npz") as a,
            np.load(OUT / "validation" / (key + ".npz")) as b,
        ):
            if not np.array_equal(
                a["control_vertices"], b["vertices"]
            ) or not np.array_equal(a["faces_local"], b["faces"]):
                raise ValueError("Mesh drift")
        if (
            len(info["parts"]) + len(checks["parts"]) - 1 != 23
            or checks["states"] != 76
            or not checks["exact_uv"]
            or checks["max_seam_gap"] != 0
            or checks["max_normal_vector_error"] != 0
            or checks["max_position_error"] > 2e-6
            or max(read(d / "driver_replay.json").values()) > 2e-6
        ):
            raise ValueError("Recheck Blender rig")
        for file in (
            "head.blend",
            "parts.blend",
            "head.json",
            "head.npz",
            "parts.json",
            "driver_replay.json",
            "roundtrip.json",
            "head.obj",
            "parts.png",
        ):
            files[f"{key}/{file}"] = d / file
        shots = "".join(
            f'<div class="shot {k}">' + picture(label, d / (k + ".png")) + "</div>"
            for k, label in VIEWS
        )
        panels.append(f"""<section><h2>{title} <small>{role} · 삼각형 환산 {info["mesh_triangle_equivalent"]:,}개</small></h2>
        <div class="grid">{picture("입력", img)}{picture("정면", d / "front.png")}{shots}</div>
        <p><a href="{escape(info["input_source"])}">{escape(info["input_credit"])}</a> · {escape(info["input_license"])}</p></section>""")
    buttons = "".join(
        f'<input type="radio" name="shot" id="{k}" {"checked" if k == "oblique" else ""}><label for="{k}">{label}</label>'
        for k, label in VIEWS
    )
    css = "".join(f"#{k}:checked~section .{k}{{display:block}}" for k, _ in VIEWS)
    numbers = "".join(
        f"<tr><th>{title}</th><td>{old.get(k, 0):,}</td><td>{new.get(k, 0):,}</td></tr>"
        for k, title in (
            ("skin_Eye", "피부와 흰자 오브젝트"),
            ("skin_Highlight", "피부와 하이라이트"),
            ("skin_Brow", "피부와 눈썹"),
            ("skin_Lash", "피부와 속눈썹"),
            ("Eye_Iris", "흰자와 홍채"),
            ("Eye_Highlight", "흰자와 하이라이트"),
            ("Highlight_Iris", "하이라이트와 홍채"),
            ("internal_Lash", "속눈썹 내부"),
            ("internal_Highlight", "하이라이트 내부"),
        )
    )
    page = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>TotalHead · 눈과 눈꺼풀</title><style>
    *{{box-sizing:border-box}}body{{font:16px/1.65 system-ui,sans-serif;background:#11161b;color:#edece7;word-break:keep-all;max-width:1440px;margin:auto;padding:3.2vw}}
    header,a,b{{color:#91e2d7}}h1{{font-size:clamp(27px,4vw,56px);letter-spacing:-.04em;line-height:1.18;margin:.36em 0}}small,p,figcaption{{font-size:14px;font-weight:400;color:#c6ced7}}p{{max-width:92ch}}section{{margin:26px 0;border-top:1px solid #34434c}}figure{{margin:0}}img{{width:100%;aspect-ratio:704/592;object-fit:contain;background:#3c4248;border-radius:9px}}figcaption{{text-align:center}}
    .grid{{display:grid;grid-template-columns:1fr 1.24fr 1.42fr;gap:14px;align-items:center}}input{{position:absolute;opacity:0;width:1px}}label{{cursor:pointer;background:#273440;display:inline-block;border-radius:7px;margin:4px 6px 4px 0;padding:8px 15px}}input:checked+label{{background:#91e2d7;color:#0e2825}}input:focus-visible+label{{outline:2px solid white}}.shot{{display:none}}{css}
    table{{width:min(100%,780px);border-collapse:collapse;font-size:14px}}td,th{{padding:6px 10px;text-align:right;border-bottom:1px solid #33424e}}th:first-child{{text-align:left}}@media(max-width:800px){{.grid{{grid-template-columns:1fr 1fr;gap:8px}}.shot{{grid-column:1/-1}}small{{display:block}}label{{font-size:13px;padding:6px 10px}}}}
    </style><header>TOTALHEAD DIRECT / OCULAR</header>
    <h1>눈과 눈꺼풀의 조립 상태</h1>
    <p>버튼을 누르면 네 캐릭터의 세 번째 이미지가 함께 바뀐다. 표정 렌더는 실제 Blender 제어망에 확인용 피부 재질과 Komachi 원작의 눈 색상 맵을 적용했다. 입력 이미지의 헤어와 재질은 복원하지 않는다. 편집본은 눈 아래의 검은 띠를 따로 분리한 23개 부위로 구성된다.</p>
    {buttons}{"".join(panels)}
    <section><h2>기본·혼합 표정 4,848건의 교차 삼각형 쌍 누계</h2>
    <table><thead><tr><th>대상</th><th>이전</th><th>보정</th></tr></thead><tbody>{numbers}</tbody></table>
    <p>같은 면 쌍을 상태마다 반복 집계했다. 기존 흰자에는 눈 아래의 검은 띠도 속했다. 분리 뒤 이 띠와 다른 눈 파츠 또는 피부 사이 교차는 0건이었다. 추가로 눈 감기와 대각선 시선 끝값을 조합한 1,536상태에서도 눈 주변 오브젝트 사이 교차는 검출되지 않았다.</p>
    <p>같은 오브젝트 내부에서는 속눈썹 뿌리와 하이라이트 조각이 겹친다. 눈을 감았을 때 정면과 좌우 25도에서 눈의 노출 픽셀은 열린 상태 대비 최대 {vis["remaining_eye_max"]:.3%}였다. 정면에서 좌우 45도까지 검사한 중립 시점에서는 피부 뒷면이 비치지 않았지만, 55도에서는 512×512 기준 최대 {vis["55"]["max_back"]}픽셀이 비쳤다. 세분화 이후의 결과나 임의의 모든 조합은 보증하지 않는다.</p></section>
    <footer><p><a href="https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c">小倉小町 by keiichiisozaki</a> · <a href="https://studio.blender.org/characters/gabby/v3/">Gabby (Settlers), Blender Studio / Blender Foundation</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> · 조건부 두상, 뒤통수, 목, 눈 조립과 제어 리그를 추가했다.</p></footer></html>"""
    output = OUT / "review.html"
    output.write_text(page, encoding="utf8")
    files["review.html"] = output
    write(
        "TotalHead_ocular_review.zip",
        files,
        {
            "README.txt": """TotalHead Direct · 다층 눈과 얼굴 리그
review.html에서 각도와 표정을 선택하세요. Blender 5.2의 Scene Custom Properties에서 11개 채널을 조절합니다. head.blend는 연결 피부, parts.blend는 23개 부위로 분리된 편집본입니다. 숨긴 Rig.Welded를 유지해야 경계 법선이 전달됩니다. 목 아래는 몸체 연결용 경계입니다.
Original sources include Komachi by keiichiisozaki and Gabby by Blender Studio. Individual credits in each head.json. Adapted shape, posterior, eyelids, UV charts, depths, control rig and object partition. CC BY 4.0 https://creativecommons.org/licenses/by/4.0/
"""
        },
    )


if __name__ == "__main__":
    build()
