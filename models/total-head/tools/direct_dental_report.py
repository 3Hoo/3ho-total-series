"""Write a local visual comparison using only the audited Blender renders."""

import base64
import json
from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "runs/direct/dental"


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def image(path, alt):
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f'<img alt="{alt}" src="data:image/png;base64,{data}">'


def page():
    matched = read(OUT / "comparison.json")["summary"]["single"]
    stress = read(OUT / "stress.json")["summary"]
    cards = []
    for name, title in (("sam", "Stand-Up Sam"), ("inspector", "Inspector")):
        folder = OUT / ("without_" + name) / "unseen"
        meta = read(folder / "head.json")
        comparisons = []
        for mode, label in (("jaw", "턱 열기"), ("arch", "중립 치열")):
            pairs = "".join(
                f"<figure>{image(folder / (version + '_' + mode + '.png'), label)}<figcaption>{caption}</figcaption></figure>"
                for version, caption in (("prior", "이전"), ("new", "치아별 보정"))
            )
            comparisons.append(f'<div class="pair {mode}">{pairs}</div>')
        cards.append(f"""<article>
        <div class="bar"><h2>{title}</h2><a href="{escape(meta["input_source"])}">{escape(meta["input_credit"])}</a></div>
        <div class="panels"><div class="head">{image(folder / "aligned.png", "보정 결과")}</div>{"".join(comparisons)}</div></article>""")
    rows = []
    for k, label in (
        ("same_arch", "같은 치열의 치아끼리"),
        ("opposing_triangles", "윗니와 아랫니"),
        ("lip", "치아와 입술"),
        ("tongue", "치아와 혀"),
        ("outer", "뿌리에서 두 줄 이상 떨어진 면과 구강"),
        ("tip", "그중 세 줄 이상 떨어진 면과 구강"),
        ("unattached_teeth", "구강 안쪽에 닿지 않은 치아 수"),
    ):
        rows.append(
            f"<tr><th>{label}</th><td>{matched['before'][k]:,}</td><td>{matched['after'][k]:,}</td><td>{stress['single'][k] + stress['combined'][k]:,}</td></tr>"
        )
    html = (
        """<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>TotalHead · 치열과 표정 검수</title>
<style>
*{box-sizing:border-box}body{max-width:1270px;margin:40px auto;padding:0 4%;background:#131719;color:#f5f3ea;font:16px/1.65 "Malgun Gothic",sans-serif}
h1,h2{margin:0;font-weight:650;letter-spacing:-.04em}h1{font-size:clamp(25px,4vw,42px)}h2{font-size:22px}p{color:#bdc9c8;max-width:860px}
a,small{color:#91e2c6;font-size:13px}article,section{border-top:1px solid #364045;padding:22px 0;margin-top:18px}
.bar{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;margin-bottom:16px}
.panels{display:grid;grid-template-columns:23% 1fr;gap:1.2%}.pair{display:grid;grid-template-columns:1fr 1fr;gap:1.6%}
figure{margin:0;}figcaption{text-align:center;color:#bec8c9;font-size:14px;padding-top:5px}img{display:block;width:100%;border-radius:6px}
input{position:absolute;opacity:0}label{display:inline-block;border:1px solid #465058;background:#20282b;border-radius:6px;margin-right:6px;padding:6px 18px;cursor:pointer}input:checked+label{background:#99e3c9;color:#111}input:focus-visible+label{outline:2px solid white}
#jaw:checked~article .arch,#arch:checked~article .jaw{display:none}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;margin-top:16px}th,td{border-bottom:1px solid #38444c;padding:9px 4px}th{text-align:left;font-weight:400}td{text-align:right}thead{color:#91e2c6}
@media(max-width:750px){.panels{display:block}.head{display:none}th,td{font-size:12px}}
</style><small>TOTALHEAD DIRECT · BLENDER 5.2</small><h1>치열과 표정 검수</h1>
<p>같은 입력에서 생성한 두 결과를 같은 카메라로 비교합니다. 각 인물은 해당 모델의 학습에서 제외했습니다. 중립 치열을 선택하면 치아를 가리는 피부와 구강을 숨겨서 볼 수 있습니다.</p>
<input id="jaw" name="view" type="radio" checked><label for="jaw">턱 열기</label><input id="arch" name="view" type="radio"><label for="arch">중립 치열</label>
"""
        + "".join(cards)
        + """
<section><h2>블렌더 교차 검사</h2>
<p>앞의 두 열은 7명에게 각각 45개 상태를 적용한 결과입니다. 마지막 열은 65장에 단독 45개와 복합 4개 상태를 적용한 추가 검사입니다. 같은 인물과 같은 교차가 여러 번 집계됩니다.</p>
<table><thead><tr><th>검사 대상</th><td>이전 315</td><td>보정 315</td><td>보정 3,185</td></tr></thead><tbody>"""
        + "".join(rows)
        + """</tbody></table>
<p>윗니와 아랫니는 삼각형 쌍, 그 밖의 교차는 원래 면 쌍을 셌습니다. 구강에 닿지 않은 치아는 상태별 개수입니다. 뿌리 부착과 씹는 면의 관통은 구분해서 봐야 합니다. 피부 자체 교차가 남아 있고, 특정 인물의 고유 얼굴과 표정을 그대로 복원하지 못합니다.</p>
<p>검수용 표면과 재질은 <a href="https://studio.blender.org/characters/vincent/v1/">Blender Studio Vincent</a>에서 가져왔습니다. <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> 원본을 변형하고 제어망과 치아 배치를 보정했습니다. 생성된 텍스처는 없습니다.</p></section></html>"""
    )
    (OUT / "review.html").write_text(html, encoding="utf8")


if __name__ == "__main__":
    page()
