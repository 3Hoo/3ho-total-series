"""Package a self-contained comparison of the finished control cages and measured limits."""

import hashlib
import sys
from html import escape
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
from direct_dental_bundle import write
from direct_tissue_report import picture

from total_head.direct.cranial import BASE, OUT
from total_head.direct.transfer import read

VIEWS = [
    ("profile", "옆면"),
    ("rear", "뒷면"),
    ("edges", "쿼드 흐름"),
    ("parts", "파츠 구분"),
    ("motion", "표정 조합"),
]


def verify():
    stats = read(OUT / "audit.json")
    valid = {k: r for k, r in stats.items() if "error" not in r}
    result = read(OUT / "contacts.json")
    if (
        set(result["cases"]) != set(valid)
        or len(valid) != 48
        or any(len(r["frames"]) != 101 for r in result["cases"].values())
    ):
        raise ValueError("Recheck stress coverage")
    counts = result["summary"]
    if any(
        counts.get(k, 0)
        for k in (
            "skin",
            "inverted",
            "opposing",
            "tongue",
            "outside",
            "tongue_skin",
            "outer_lip",
        )
    ):
        raise ValueError("Contact regression")
    if any(
        row["minimum_area_ratio"] <= 0
        or row["min_uv_determinant"] <= 0
        or row["boundaries"] != [32, 28, 28]
        for row in valid.values()
    ):
        raise ValueError("Unexpected motion or topology")
    runtime = BASE / "dental/TotalHead_cranial.zip"
    iso = read(OUT / "isolated.json")
    if (
        iso["digest"] != hashlib.sha256(runtime.read_bytes()).hexdigest()
        or iso["max_coordinate_difference"] > 1e-5
        or not iso["face_uv_lid_equal"]
    ):
        raise ValueError("Recheck inference kit")
    return valid, counts


def build():
    valid, counts = verify()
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
        ("source_0", "Komachi", "얼굴 원본의 학습 시점", BASE / "komachi/view_0.png"),
    ]
    key = next(k for k, r in valid.items() if r.get("review"))
    cases.append(
        (
            key,
            "Gabby",
            "별도 리그 설정 · 한 줄 추가 첫 성공",
            BASE / "identity_clean" / f"frame_{int(key.split('_')[1]):04d}.png",
        )
    )
    files = {}
    for k in ("training", "policy", "metrics", "audit", "contacts", "isolated"):
        files[f"metrics/{k}.json"] = OUT / (k + ".json")
    cards = []
    for key, title, role, path in cases:
        d = OUT / key
        info = read(d / "head.json")
        checks = read(d / "parts.json")
        with (
            np.load(OUT / "validation" / (key + ".npz")) as z,
            np.load(d / "head.npz") as y,
        ):
            if not np.array_equal(
                z["vertices"], y["control_vertices"]
            ) or not np.array_equal(z["faces"], y["faces_local"]):
                raise ValueError("Stale geometry")
        if (
            not checks["exact_uv"]
            or checks["states"] != 76
            or checks["max_seam_gap"] != 0
            or checks["max_normal_vector_error"] != 0
            or max(read(d / "driver_replay.json").values()) > 2e-6
            or checks["max_position_error"] > 2e-6
        ):
            raise ValueError("Split drift")
        for item in (
            "head.json",
            "parts.json",
            "roundtrip.json",
            "driver_replay.json",
            "head.npz",
            "head.obj",
            "head.blend",
            "parts.blend",
            "parts.png",
        ):
            files[key + "/" + item] = d / item
        shots = "".join(
            f'<div class="pose {v}">' + picture(label, d / (v + ".png")) + "</div>"
            for v, label in VIEWS
        )
        row = valid[key]
        cards.append(f"""<section><h2>{title} <small>{role}</small></h2><div class="grid">{picture("입력", path)}{picture("정면", d / "front.png")}{shots}</div>
        <div class="facts"><strong>피부 쿼드 {row["skin_quads"]:,}개 · 두피 루프 +{len(row["actions"])} · 삼각형 환산 {row["triangles"]:,}개</strong>
        <a href="{escape(info["input_source"])}">{escape(info["input_credit"])}</a> {escape(info["input_license"])}</div></section>""")
    controls = "".join(
        f'<input name="view" type="radio" id="{v}" {"checked" if v == "profile" else ""}><label for="{v}">{label}</label>'
        for v, label in VIEWS
    )
    css = "".join(f"#{v}:checked~section .{v}{{display:block}}" for v, _ in VIEWS)
    metrics = read(OUT / "metrics.json")["summary"]
    comparisons = []
    for key, title in [("amarillo", "Blender-chan · 3장"), ("gabby", "Gabby · 31장")]:
        prior, now = (metrics[key][k] for k in ("without_patch", "completed"))
        cells = "".join(
            f"<td>{prior[k]:.1%} → {now[k]:.1%}</td>"
            for k in ("profile", "rear_coverage", "rear_mae")
        )
        comparisons.append(f"<tr><th>{title}</th>{cells}</tr>")
    doc = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>TotalHead | 뒤통수와 목 조립</title>
    <style>
    *{{box-sizing:border-box}}body{{background:#13181e;color:#efefeb;max-width:1380px;margin:auto;padding:4vw;font:16px/1.6 system-ui,sans-serif;word-break:keep-all}}
    h1{{font-size:clamp(30px,4vw,52px);letter-spacing:-.04em;margin:.24em 0;line-height:1.25}}p,small,.facts,figcaption{{font-size:14px;color:#c0cbd3;font-weight:400}}p{{max-width:90ch}}header,a,strong{{color:#8fe0d2}}.facts{{display:flex;flex-wrap:wrap;gap:1em;margin-top:12px}}strong{{margin-right:auto}}
    section{{border-top:1px solid #38444f;margin-top:24px}}.grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}}figure{{margin:0}}img{{width:100%;aspect-ratio:1;object-fit:contain;background:#3d4248;border-radius:10px}}figcaption{{text-align:center}}
    input{{position:absolute;opacity:0;width:1px}}label{{display:inline-block;cursor:pointer;border-radius:6px;padding:9px 18px;margin:5px 7px 4px 0;background:#29323b}}input:checked+label{{background:#92e2d6;color:#14312f}}input:focus-visible+label{{outline:2px solid white}}.pose{{display:none}}{css}
    table{{border-collapse:collapse;width:min(100%,860px);font-size:14px}}th,td{{border-bottom:1px solid #38444f;text-align:right;padding:10px 6px}}th:first-child{{text-align:left}}
    @media(max-width:750px){{.grid{{grid-template-columns:repeat(2,1fr)}}.pose{{grid-column:1/-1}}label{{padding:7px 10px;font-size:14px}}small{{display:block}}td,th{{font-size:12px;padding:5px 2px}}}}
    </style><header>TOTALHEAD DIRECT / CRANIAL</header>
    <h1>뒤통수와 목이 연결된 얼굴 리그</h1>
    <p>버튼으로 세 번째 열을 바꿔 볼 수 있다. 실제 Blender 제어망에 부위 표시용 재질을 적용했다. 원본의 헤어와 피부 색은 복원하지 않는다. 목 아래 정점 32개는 몸체 연결용으로 열어 두었다.</p>
    {controls}{"".join(cards)}
    <section><h2>같은 정준 좌표에서 두피·목 추가 전후</h2>
    <table><thead><tr><th>대상</th><th>옆면 IoU ↑</th><th>후면 겹침 ↑</th><th>후면 깊이 오차 ↓</th></tr></thead><tbody>{"".join(comparisons)}</tbody></table>
    <p>완성된 결과에서 새 두피와 목의 면만 제외한 경우와 비교했다. 기준 모델의 뒤쪽 표면이 있는 픽셀 중 예측 표면이 뒤쪽에 겹치는 비율을 계산했다. 겹친 부분에서만 깊이 오차를 측정하므로 전후 측정 영역이 다르다. Gabby는 학습과 다른 리그 설정을 사용했다.</p>
    <h2>검사 범위</h2><p>51장 중 48장이 출력됐다. Komachi ±64도와 Gabby 한 장은 눈 또는 입의 관측 조건을 통과하지 못했다. 48장 × 101개 표정에서 피부 자체 교차와 삼각형 방향 반전은 검출되지 않았다. 흰자와 피부 교차 {counts["white_skin"]:,}건, 치아와 구강 내벽 교차 {counts["lining"]:,}건은 여전히 남았다. 같은 삼각형 쌍이 여러 표정에서 반복 집계된다.</p>
    <p>두피의 각진 부분과 귀 뒤 주름, 과도하게 늘어난 면, 부위 간 접촉에는 수작업 검수가 필요하다. 의도한 형상과의 유사성은 캐릭터마다 다르다.</p></section>
    <footer><p><a href="https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c">小倉小町 by keiichiisozaki</a> · <a href="https://studio.blender.org/characters/gabby/v3/">Gabby (Settlers), Blender Studio / Blender Foundation</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>. 얼굴 비율 변경, 부분 분리, 뒤통수 생성, 목 연결, UV와 표정 제어 추가.</p></footer></html>"""
    page = OUT / "review.html"
    page.write_text(doc, encoding="utf8")
    files["review.html"] = page
    write(
        "TotalHead_cranial_review.zip",
        files,
        {
            "README.txt": """TotalHead Direct · 두피와 목 조립 실험
review.html에서 각도를 선택하세요. Blender 5.2에서 head.blend는 연결본, parts.blend는 21개 편집 부위입니다. Scene Custom Properties에서 11개 표정을 조절합니다. Rig.Welded는 경계 법선 전달용으로 유지합니다. 머리카락과 입력 텍스처를 제공하지 않습니다. 목 아래는 연결 경계입니다.
Original geometry and learning sources including Komachi by keiichiisozaki and Gabby (Blender Studio) credited in each head.json. Derived proportions, scalp, cervical rows, UV and facial controls. CC BY 4.0 https://creativecommons.org/licenses/by/4.0/
"""
        },
    )


if __name__ == "__main__":
    build()
