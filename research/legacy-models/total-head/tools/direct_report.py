"""Write a local review page linking only Blender-verified TotalHead predictions."""

import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "runs/direct/shape_supervised"


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf8"))


def example(name, frame, title):
    data = read(f"{name}/head.json")
    replay = read(f"{name}/driver_replay.json")
    parts = read(f"{name}/roundtrip.json")
    if (
        len(parts) != 10
        or len(replay) != 29
        or max(replay.values()) > 2e-6
        or data["status"] != "review_required"
        or data["shape_updates"] != 50
        or not data["mesh_budget_pass"]
    ):
        raise ValueError(name)
    paths = [f"../identity_clean/frame_{frame:04d}.png", f"{name}/clay.png"]
    if name != "blink":
        paths.append(f"{name}/wire.png")
    files = ("head.blend", "head.obj", "head.json", "driver_replay.json")
    for f in [*paths, *(f"{name}/{f}" for f in files)]:
        if not (ROOT / f).is_file():
            raise FileNotFoundError(f)
    images = "".join(
        f'<figure><a href="{f}"><img src="{f}" alt="{label}"></a><figcaption>{label}</figcaption></figure>'
        for f, label in zip(
            paths, ("입력", "출력 · 파츠 구분색", "출력 · 면 연결"), strict=False
        )
    )
    links = "".join(f'<a href="{name}/{f}">{f}</a>' for f in files)
    return f"<section><h2>{title} <small>{escape(data['pose'])}</small></h2><div>{images}</div><nav>{links}</nav></section>"


def write():
    audit = read("brow.calibration.json")
    contacts = read("brow.contacts.json")
    native, full = (audit[k]["summary"] for k in ("native", "complete"))
    cases = "".join(
        f"<tr><td>{escape(k.title())}</td><td>{s['same_layout_prior']:.2%}</td><td>{s['input_distance']:.2%}</td><td>{s['export_pass']}/{s['count']}</td></tr>"
        for k, s in audit["complete"]["by_subject"].items()
    )
    examples = "".join(
        example(*args)
        for args in [
            ("blink", 240, "머리카락 가림과 한쪽 눈 감기"),
            ("wide_brow", 228, "넓은 두상"),
            ("tall_brow", 254, "긴 두상"),
        ]
    )
    body = f"""<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TotalHead Direct · 두상과 파츠 검수</title>
<style>
*{{box-sizing:border-box}}body{{font:16px/1.65 "Malgun Gothic",sans-serif;color:#ecf2f1;background:#15191b;margin:0 auto;padding:4vw;max-width:1200px}}
h1,h2{{line-height:1.3;letter-spacing:-.04em}}h1{{font-size:clamp(25px,4vw,46px)}}h2{{font-size:22px}}
small,figcaption,footer{{font-size:14px;color:#b1bfbe}}small{{font-family:monospace;letter-spacing:0}}a{{color:#86e3d1;text-underline-offset:4px}}
section,footer{{border-top:1px solid #435150;margin-top:32px;padding-top:14px}}
div,nav{{display:flex;gap:16px}}nav{{flex-wrap:wrap;margin:16px 0;font-size:14px}}figure{{margin:0;flex:1}}
img{{width:100%;display:block;margin-bottom:6px}}table{{width:100%;border-collapse:collapse;text-align:right;font-variant-numeric:tabular-nums}}td,th{{padding:8px;border-bottom:1px solid #384343}}td:first-child,th:first-child{{text-align:left}}
@media(max-width:620px){{div{{display:block}}figure{{margin:16px 0}}table{{font-size:13px}}td,th{{padding:5px}}}}
</style><main>
<small>TOTALHEAD DIRECT &nbsp; / &nbsp; GABBY &nbsp; / &nbsp; CC BY 4.0</small>
<h1>두상과 파츠 검수</h1>
<p>한 캐릭터의 리그 설정을 바꾼 검수본 3개다. 각 입력 한 장에서 피부 2,816쿼드, 총 11,126삼각형 환산, 파츠 10개를 예측했다. 출력에 텍스처와 헤어는 없다. 눈 감기는 곡면 눈과 속눈썹으로 표현하며 독립 눈꺼풀과 입 내부는 없다.</p>
<p>같은 리그의 미학습 이미지 {native["count"]}장 중 {native["export_pass"]}장이 내보내기 검사를 통과했다. 별도 인물 검증에서는 {full["count"]}장 중 {full["closer_to_training"]}장이 대상보다 학습 원본에 가까웠다. <strong>상용 납품 기준 미달.</strong></p>
{examples}
<section><h2>다른 캐릭터 5명 · 각 3시점</h2>
<p>후두부가 있고 예산을 만족하는 구조만 허용했다. 비교값은 정준 박스 장변 대비 피부의 양방향 최근접 정점 거리 P95 중 큰 값의 평균이다. 작을수록 가깝다. 거부된 예측도 평균에 포함한다.</p>
<table><thead><tr><th>인물</th><th>변형 전</th><th>예측</th><th>내보내기</th></tr></thead><tbody>{cases}</tbody></table>
<p>같은 리그에서 {contacts["states"]}개 상태를 검사했다. 원본과 비교해 교차가 생긴 파츠 쌍은 상태별 합계 {sum(contacts["added_states"].values())}건, 사라진 쌍은 {sum(contacts["lost_states"].values())}건이다. 속눈썹 면 방향도 원본과 차이가 있다.</p>
<nav><a href="brow.calibration.json">형상 측정</a><a href="brow.contacts.json">접촉 측정</a><a href="../../../docs/direct.md">실험 기록</a></nav></section>
<footer><a href="{escape(contacts["source"])}">{escape(contacts["credit"])}</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a><br>
원본 리그의 비율과 표정을 조정한 이미지와 모델이 예측한 정점, 면 연결, 제어를 사용했다. 각 head.json에 출처와 변경 기록이 있다.</footer></main></html>"""
    (ROOT / "review.html").write_text(body, encoding="utf8")


if __name__ == "__main__":
    write()
