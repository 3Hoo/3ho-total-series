"""Package paired changes, including regressions, after rig checks."""

import hashlib
import sys
from html import escape
from pathlib import Path

import numpy as np

sys.path[:0] = [
    str(Path(__file__).resolve().parent),
    str(Path(__file__).resolve().parents[1]),
]
from direct_dental_bundle import write
from direct_tissue_report import NAMES, picture

from total_head.direct.transfer import BASE, read

OUT = BASE / "framing"


def compare(rows, metric, label):
    if metric not in rows[0]["before"]:
        return ""
    a, b = (np.mean([r[k][metric] for r in rows]) for k in ("before", "after"))
    color = "good" if b < a else "loss"
    return f'<tr><th>{label}</th><td>{a:.2%}</td><td class="{color}">{b:.2%}</td></tr>'


def build():
    report = read(OUT / "audit.json")
    contact = read(OUT / "contacts.json")["summary"]
    if contact["states"] != 6565 or any(
        contact[k]
        for k in (
            "skin_pairs",
            "unresolved",
            "unattached_teeth",
            "opposing_triangles",
            "same_arch",
            "lip",
            "tongue",
            "tip",
        )
    ):
        raise ValueError("Check for stale or failed animation evidence")
    if (OUT / "contacts.json").stat().st_mtime_ns < (
        OUT / "audit.json"
    ).stat().st_mtime_ns:
        raise ValueError("Contacts predate the exported results")
    isolated = read(OUT / "isolated.json")
    cold = read(OUT / "cold.json")
    if (
        isolated["archive_sha"]
        != hashlib.sha256(
            (BASE / "dental/TotalHead_framing.zip").read_bytes()
        ).hexdigest()
        or not isolated["same_topology"]
        or isolated["replay"]["states"] != 76
        or len(cold["extra"]) != 52
        or len(cold["regular"]["frames"]) != 49
        or any(r["skin"] for r in cold["extra"])
        or any(r["count"] for r in cold["regular"]["frames"].values())
    ):
        raise ValueError("Inspect isolated runtime")
    files = {
        k: OUT / k
        for k in (
            "audit.json",
            "contacts.json",
            "isolated.json",
            "cold.json",
            "six/training.json",
            "without_sam/training.json",
            "without_inspector/training.json",
        )
    }
    blocks = []
    for i, name in enumerate(NAMES):
        rel = f"without_{name}/unseen" if i < 2 else f"six/{name}_front"
        prior = BASE / "tissue" / rel
        folder = OUT / rel
        m = read(folder / "head.json")
        checks = read(folder / "parts.json")
        if (
            checks["states"] != 76
            or checks["max_seam_gap"] != 0
            or checks["max_normal_vector_error"] != 0
            or not checks["exact_uv"]
            or checks["max_position_error"] > 1e-6
            or m["input_license"] != "CC-BY-4.0"
        ):
            raise ValueError("Split audit " + name)
        for k in (
            "head.blend",
            "head.json",
            "parts.blend",
            "parts.json",
            "roundtrip.json",
            "driver_replay.json",
        ):
            files[name + "/" + k] = folder / k
        path = (
            BASE / "diverse" / name / "frame_0000.png"
            if i < 2
            else BASE.parents[2]
            / "rig-graph-head/data/paired-native-v1"
            / (name + "-v1")
            / "view-front.png"
        )
        images = (
            picture("입력", path)
            + picture("기존 파츠", prior / "parts.png")
            + picture("보정 파츠", folder / "parts.png")
            + picture("보정 중립", folder / "aligned.png")
        )
        poses = "".join(
            picture(label, folder / (k + ".png"))
            for k, label in (
                ("blink", "눈 감기"),
                ("smile", "미소"),
                ("open", "턱 열기"),
            )
        )
        rows = [r for r in report["rows"].values() if r["identity"] == name]
        metrics = "".join(
            compare(rows, k, label)
            for k, label in (
                ("gap", "눈 간격"),
                ("eye", "눈 중심"),
                ("p95", "피부 P95"),
                ("front_mae", "정면 깊이"),
                ("landmark", "기준점"),
            )
        )
        split = "본인 제외 학습" if i < 2 else "교정용"
        blocks.append(f"""<section id="{name}"><h2>{name.title()} <small>{split} · {len(rows)}시점 평균 · 정면 출력 {m["mesh_triangle_equivalent"]:,} tris</small></h2>
        <div class="grid">{images}</div><details><summary>표정 3종과 오차표</summary><div class="grid">{poses}
        <table><thead><tr><th>오차 ↓</th><td>기존</td><td>보정</td></tr></thead><tbody>{metrics}</tbody></table></div></details>
        <p><a href="{escape(m["input_source"])}">{escape(m["input_credit"])}</a> · CC BY 4.0</p></section>""")
    links = "".join(f'<a href="#{n}">{n.title()}</a>' for n in NAMES)
    a, b = [report["summary"]["six"][k] for k in ("before", "after")]
    stats = "".join(
        f"<div>{label}<b>{a[k]:.2%} → {b[k]:.2%}</b></div>"
        for k, label in (
            ("gap", "눈 간격 오차"),
            ("eye", "눈 중심 오차"),
            ("p95", "피부 거리 P95"),
        )
    )
    html = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>TotalHead · 얼굴 비율 비교</title>
    <style>
    body{{font:16px/1.6 system-ui,sans-serif;background:#141a1e;color:#f0f1ed;max-width:1350px;margin:auto;padding:3vw;word-break:keep-all}}
    h1{{font-size:clamp(26px,4vw,54px);line-height:1.23;margin:.25em 0}}p,small,figcaption{{color:#c2c9cf;font-size:14px;font-weight:400}}p{{max-width:92ch}}nav,.stats{{display:flex;gap:1.4em;flex-wrap:wrap}}.stats{{gap:4vw;margin:24px 0}}b{{font-size:clamp(20px,2.2vw,32px);display:block}}a,summary,header,b,.good{{color:#79e6cf}}.loss{{color:#ffac82}}section{{border-top:1px solid #45515a;margin-top:2em}}figure{{margin:0}}img{{width:100%;aspect-ratio:1;object-fit:contain;background:#353535;border-radius:8px}}figcaption{{text-align:center}}summary{{cursor:pointer;padding:12px 0}}.grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}}table{{font-size:14px;text-align:right;align-self:center;border-collapse:collapse}}td,th{{padding:5px;border-bottom:1px solid #45515a}}th{{text-align:left}}@media(max-width:900px){{.grid{{grid-template-columns:repeat(2,1fr)}}small{{display:block}}}}@media(max-width:530px){{table{{grid-column:1/-1}}}}
    </style><header>TOTALHEAD DIRECT / FRAMING</header><h1>눈 간격과 얼굴 비율</h1>
    <p>교정용 5명 15시점 평균이다. 눈 간격은 좌우 안구 중심 사이의 가로 거리 차이, 눈 중심은 각 눈의 3차원 위치 오차다. 정규화한 두상 경계 상자의 가장 긴 변을 기준으로 표시했다.</p>
    <div class="stats">{stats}</div>
    <p>Victoria의 눈 중심 오차가 커졌고 교정용 {b["closer_to_donor"]}시점은 목표보다 기준 두상에 가깝다. 피부 제어망 자체 교차가 검출된 상태는 {contact["affected"]:,} / {contact["states"]:,}개다. 치면과 내벽 접촉, 입꼬리 틈, 눈과 피부 사이 조립은 별도 검수가 필요하다.</p>
    <p>파츠 색은 부위 표시용이다. 피부색 렌더에는 Vincent의 재질과 표시용 세분화를 사용했다. 헤어와 입력의 색은 생성하지 않는다. 각 인물 아래에서 표정과 지표를 펼칠 수 있다. 주황색 수치는 오차가 커진 항목이다.</p>
    <nav>{links}</nav>{"".join(blocks)}
    <footer><p><a href="{escape(m["source_url"])}">{escape(m["credit"])}</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a><br>두상·눈 간격 변형, 치아 및 피부 접촉 보정, 조건별 루프 삽입, 파츠 분리와 표정 제어.</p></footer></html>"""
    page = OUT / "review.html"
    page.write_text(html, encoding="utf8")
    files["review.html"] = page
    write(
        "TotalHead_framing_review.zip",
        files,
        {
            "README.txt": """TotalHead · 얼굴 비율 실험
review.html에서 입력과 예측, 각 표정 및 오차를 비교하세요. Blender 5.2에서 head.blend는 연결본, parts.blend는 17개 부위 분리본입니다. Scene Custom Properties에서 표정을 조절합니다. Rig.Welded는 숨김 상태로 유지하세요.
Vincent by Blender Foundation. Inputs, individual source credits and changes in review.html and each head.json. CC BY 4.0 https://creativecommons.org/licenses/by/4.0/
"""
        },
    )


if __name__ == "__main__":
    build()
