"""Local cross-identity comparison with direct links to the native calibration views."""

import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs/direct/transfer_shape"


def read(p):
    return json.loads(p.read_text(encoding="utf8"))


def element(row):
    name = row["case"]
    folder = OUT / name
    meta = read(folder / "head.json")
    base = f"../../../research/rig-graph-head/data/paired-native-v1/{name}-v1/view-front.png"
    images = [
        (base, "입력 · 헤어 포함"),
        (name + "/before.png", "이전 · 중립"),
        (name + "/after.png", "비율 적용 · 중립"),
        (name + "/angle.png", "비율 적용 · 사선"),
    ]
    if not all((OUT / link).is_file() for link, _ in images):
        raise FileNotFoundError(name)
    if meta["status"] != "review_required" or not row["export"]:
        raise ValueError(name)
    content = "".join(
        f'<figure><a href="{link}"><img src="{link}" alt="{name} {label}"></a><figcaption>{label}</figcaption></figure>'
        for link, label in images
    )
    return f"""<section><h2>{escape(name.title())}</h2><div class="views">{content}</div>
    <p>정면 피부 오차 {row["original"]:.2%} → {row["prediction"]:.2%}　·　안구 중심 {row["original_eye"]:.2%} → {row["prediction_eye"]:.2%}</p>
    <p>자동 선택 표정은 <code>{meta["pose"]}</code>이다. OBJ에는 자동 선택 상태가 담겨 있다.</p>
    <nav><a href="{name}/head.obj">OBJ</a><a href="{name}/head.npz">전체 제어 좌표</a><a href="{name}/head.json">구조와 출처</a></nav>
    <small>입력 제공　<a href="{escape(row["source"])}">{escape(row["credit"])}</a></small></section>"""


def write():
    data = read(OUT / "calibration.json")
    s = data["summary"]
    panels = "".join(element(r) for r in data["rows"] if r["view"] == "front")
    body = f"""<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TotalHead · 다른 인물의 두상 비교</title>
<style>
*{{box-sizing:border-box}}body{{background:#15191d;color:#e8eeef;font:16px/1.7 "Malgun Gothic",sans-serif;margin:auto;max-width:1480px;padding:4vw}}
h1,h2{{letter-spacing:-.045em;line-height:1.25}}h1{{font-size:clamp(26px,4vw,46px)}}p{{max-width:88ch}}a,strong{{color:#a5e7d5}}a{{text-underline-offset:4px}}small,figcaption{{font-size:14px;color:#b2bfc6}}
section,footer{{margin-top:34px;border-top:1px solid #3f494e;padding-top:12px}}nav{{display:flex;flex-wrap:wrap;gap:24px;margin:12px 0}}figure{{margin:0}}img{{display:block;width:100%;border-radius:5px}}figcaption{{padding:7px 0}}
.views{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}}footer{{font-size:14px;color:#b2bfc6}}
@media(max-width:780px){{.views{{grid-template-columns:1fr 1fr;gap:8px}}}}
</style><main><small>TOTALHEAD DIRECT　/　CROSS-RIG　/　15 VIEWS</small>
<h1>다른 인물의 두상 비교</h1>
<p>별도 인물 5명의 정면과 양쪽 사선에서 각각 이미지 한 장만 입력했다. 아래에는 정면 입력과 같은 표정으로 맞춘 두 출력의 제어망을 표시한다. 눈 표면은 파란색으로 구분했다. 재질과 헤어는 생성하지 않았다.</p>
<p>15장 평균 피부 오차 <strong>{s["original"]:.2%} → {s["prediction"]:.2%}</strong>　·　안구 중심 <strong>{s["original_eye"]:.2%} → {s["prediction_eye"]:.2%}</strong></p>
<p>피부 오차가 감소한 경우는 {s["beats_original"]}/15다. {s["closer_to_donor"]}/15는 목표보다 Vincent 평균에 가까웠다. 자동 표정에는 오판이 있다. 반복 평가한 교정셋이며 상용 납품 기준에 미달한다.</p>
<nav><a href="calibration.json">15장 측정값</a><a href="../../../docs/cross_rig.md">설계와 재현 절차</a></nav>
{panels}
<footer>원본과 변경 기록　<a href="https://studio.blender.org/characters/vincent/v1/">Vincent v1</a> · Blender Cloud / Blender Foundation · Juan Pablo Bouza · Andy Goralczyk. 실제 제작 리그에서 두상과 표정을 학습하고 이미지별 비율을 추정해 변형했다. 입력 캐릭터와 학습 자료별 출처는 각 head.json에 수록했다. <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></footer></main></html>"""
    (OUT / "review.html").write_text(body, encoding="utf8")


if __name__ == "__main__":
    write()
