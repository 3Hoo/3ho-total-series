"""Offline evidence from paired inputs, real Blender exports and control replay."""

import base64
import hashlib
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
from direct_dental_bundle import write

from total_head.direct.transfer import BASE, read

OUT = BASE / "tissue"
NAMES = ("sam", "inspector", "ellie", "jay", "phil", "rex", "victoria")


def picture(label, path):
    src = base64.b64encode(path.read_bytes()).decode("ascii")
    return f'<figure><img loading="lazy" alt="{label}" src="data:image/png;base64,{src}"><figcaption>{label}</figcaption></figure>'


def check():
    summary = read(OUT / "audit.json")["summary"]
    prior = [summary["before_" + s] for s in ("single", "combined")]
    regular = [summary["after_" + s] for s in ("single", "combined")]
    original = read(OUT / "compound.json")["summary"]
    mixed = [
        read(OUT / f"compound_{seed}.json")["summary"] for seed in (391534, 190621)
    ]
    if [a["states"] for a in regular + mixed] != [2925, 260, 1300, 2080] or any(
        a["intersections"] for a in regular + mixed
    ):
        raise ValueError("Recheck control statistics")
    cold = read(OUT / "cold.json")
    isolated = read(OUT / "isolated.json")
    runtime = BASE / "dental/TotalHead_tissue.zip"
    if (
        isolated["archive_sha"] != hashlib.sha256(runtime.read_bytes()).hexdigest()
        or not isolated["same_topology"]
        or isolated["replay"]["states"] != 76
        or len(cold["extra"]) != 52
        or len(cold["regular"]["frames"]) != 49
        or any(r["skin"] for r in cold["extra"])
        or any(r["count"] for r in cold["regular"]["frames"].values())
    ):
        raise ValueError("Recheck isolated runtime")
    contacts = sum(r["dental"]["outer"] for r in regular) + sum(
        r["teeth"]["outer"] for r in mixed
    )
    return sum(r["intersections"] for r in prior), original["affected"], contacts


def build():
    hits, mixed, outer = check()
    metric = read(OUT / "identity.json")["summary"]["six"]
    after = metric["after"]
    files = {}
    sections = []
    for i, name in enumerate(NAMES):
        held = i < 2
        rel = f"without_{name}/unseen" if held else f"six/{name}_front"
        folder = OUT / rel
        m = read(folder / "head.json")
        checks = read(folder / "parts.json")
        if (
            checks["states"] != 76
            or not checks["exact_uv"]
            or checks["max_seam_gap"] != 0
            or checks["max_normal_vector_error"] != 0
            or checks["max_position_error"] > 1e-6
            or m["input_license"] != "CC-BY-4.0"
        ):
            raise ValueError(name)
        for k in (
            "head.blend",
            "parts.blend",
            "parts.png",
            "parts.json",
            "head.json",
            "roundtrip.json",
            "driver_replay.json",
        ):
            files[name + "/" + k] = folder / k
        path = (
            BASE / "diverse" / name / "frame_0000.png"
            if held
            else BASE.parents[2]
            / "rig-graph-head/data/paired-native-v1"
            / (name + "-v1")
            / "view-front.png"
        )
        images = picture("입력", path)
        if held:
            images += picture(
                "이전 중립", BASE / "envelope/relief" / rel / "aligned.png"
            )
            for k, label in (
                ("aligned", "보정 중립"),
                ("blink", "양쪽 눈 감기"),
                ("smile", "미소"),
                ("open", "턱 열기"),
            ):
                images += picture(label, folder / (k + ".png"))
                files[name + "/" + k + ".png"] = folder / (k + ".png")
        images += picture("분리본", folder / "parts.png")
        scope = "해당 인물 제외 학습" if held else "교정용 별도 인물"
        sections.append(f"""<section id="{name}"><h2>{name.title()} <small>{scope} · 삼각형 환산 {m["mesh_triangle_equivalent"]:,}개</small></h2>
        <div class="grid">{images}</div>
        <p><a href="{escape(m["input_source"])}">{escape(m["input_credit"])}</a> · CC BY 4.0</p></section>""")
    links = "".join(f'<a href="#{n}">{n.title()}</a>' for n in NAMES)
    html = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>TotalHead Direct | 표정과 분리 경계</title>
    <style>
    *{{box-sizing:border-box}}body{{background:#121619;color:#f3f1ed;font:16px/1.65 system-ui,sans-serif;margin:auto;max-width:1360px;padding:3vw;word-break:keep-all}}
    h1{{font-size:clamp(28px,4vw,54px);margin:.2em 0;line-height:1.25}}small,p,figcaption{{font-size:14px;color:#bfcbcf;font-weight:400}}p{{max-width:90ch}}a,b,header{{color:#81e2cc}}a{{text-underline-offset:4px}}nav{{display:flex;gap:18px;flex-wrap:wrap}}section{{border-top:1px solid #405053;margin-top:2em;padding-top:.6em}}
    .grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}}figure{{margin:0}}img{{width:100%;aspect-ratio:1;object-fit:contain;background:#373737;border-radius:8px}}figcaption{{text-align:center}}.stats{{display:flex;gap:5vw;flex-wrap:wrap;margin:24px 0}}b{{font-size:26px;display:block}}@media(max-width:760px){{.grid{{grid-template-columns:1fr 1fr}}small{{display:block}}}}
    </style><header>TOTALHEAD / DIRECT · 실험 기록</header>
    <h1>표정에 따른 피부 교차와 파츠 경계</h1>
    <p>같은 인물의 여러 시점과 리그 설정을 포함한 입력 65장에 각각 101개 상태를 적용했다. 아래의 검사는 세분화 전 피부 제어망을 대상으로 한다.</p>
    <div class="stats"><div><b>{hits:,} → 0</b>기본 49상태의 교차 면 쌍 누계</div>
    <div><b>{mixed:,} → 0</b>혼합 표정 1,300건 중 교차 발생 건수</div><div><b>0 / 2,080</b>새 혼합 표정의 교차 발생 건수</div></div>
    <p>분리본 7개를 Blender에서 각각 76가지 표정으로 확인했다. 경계 틈과 법선 차이는 0이었다. 치아 바깥쪽과 구강 내벽 접촉은 전체 검사에서 {outer:,}건 남았다. 양쪽 입꼬리의 틈과 눈 주변 조립도 추가 검수가 필요하다.</p>
    <p>교정용 5명 15시점에서 피부 거리 P95 평균은 {metric["before"]["p95"]:.6f}에서 {after["p95"]:.6f}으로 변했다. {after["closer_to_donor"]}개 결과가 목표보다 학습 기준 두상에 가깝다. 입력의 헤어·색·재질은 생성하지 않는다. 피부색 렌더는 Vincent의 기존 재질과 표시용 세분화를 썼고 분리본의 색은 부위 표시다.</p>
    <nav>{links}</nav>{"".join(sections)}
    <footer><p><a href="{escape(m["source_url"])}">{escape(m["credit"])}</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a><br>얼굴 비율 변형, 구강·눈꺼풀 보정, 조건별 루프 추가, 표정 제어와 부위 분리. 원작자가 결과를 보증하지 않는다.</p></footer></html>"""
    page = OUT / "review.html"
    page.write_text(html, encoding="utf8")
    files["review.html"] = page
    for key in (
        "atlas",
        "replay",
        "audit",
        "identity",
        "isolated",
        "cold",
        "compound",
        "compound_391534",
        "compound_190621",
    ):
        files["metrics/" + key + ".json"] = OUT / (key + ".json")
    notes = """TotalHead Direct · 표정 제어 실험
review.html에서 입력과 표정 결과를 비교할 수 있습니다.
Blender 5.2에서 head.blend는 연결본, parts.blend는 17개 영역 분리본입니다. Scene Custom Properties에서 11개 표정 채널을 조절하세요. Rig.Welded는 숨김 상태로 유지하세요.
입력 외양, 구강 접촉, 눈 주위 조립은 추가 검수가 필요합니다.
Vincent by Blender Foundation, individual sources and modifications in each head.json and review.html.
CC BY 4.0 https://creativecommons.org/licenses/by/4.0/
Metrics include repeated frames. compound.json precedes the blink corrective. The two seeded reports include it.
"""
    write("TotalHead_tissue_review.zip", files, {"README.txt": notes})


if __name__ == "__main__":
    build()
