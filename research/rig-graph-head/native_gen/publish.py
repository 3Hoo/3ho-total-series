import argparse
import base64
import html
import json
from pathlib import Path
import numpy as np
from io import BytesIO

import markdown
from PIL import Image


def avg(numbers):
    return sum(numbers) / len(numbers)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run", type=Path)
    p.add_argument("--adapter-run", type=Path)
    a = p.parse_args()
    root = Path(__file__).resolve().parent
    run = a.run.resolve()
    summary = json.loads((run / "summary.json").read_text("utf8"))
    pack = json.loads((run / "pack/manifest.json").read_text("utf8"))["cases"]
    cfg = summary["config"]
    hist = [
        json.loads(line)
        for line in (run / "model/history.jsonl").read_text().splitlines()
    ]
    metrics = json.loads((run / "eval-012/metrics.json").read_text("utf8"))
    views = sum(len(c["views"]) for c in pack)
    train = [c for c in pack if c["split"] == "train"]
    test = [c for c in pack if c["split"] == "test"]
    screen = sum(
        v["topology_screen"] == "reject" for c in metrics["cases"] for v in c["views"]
    )
    tab = (run / "tables.md").read_text("utf8")
    test_rows = [
        v for c in metrics["cases"] if c["split"] == "test" for v in c["views"]
    ]
    rs = []
    rs.append(
        f"**판정:** 이미지 단독 생성 {views}개 중 {screen}개가 구조 검사에서 거부되었다. 구조 검사에서 미거부라는 것은 단지 특정 오류가 없다는 뜻이다. 같은 인덱스 패턴으로 이어진 좁은 띠조차 미거부가 될 수 있다. 납품 가능한 생성 메시로 확인한 사례는 없다. 평가된 캐릭터의 블렌더 소스나 영상은 정답 확인용이며 생성 결과가 아니다.\n"
    )
    rs.append(
        f"### 6.1 코호트와 전체 에폭\n\n서로 다른 원본 {len(pack)}개 중 {len(train)}개({len(set(c['family'] for c in train))} 제작 계열, {summary['train_views']}뷰)를 학습하고, {len(test)}개({len(set(c['family'] for c in test))} 계열, {summary['test_views']}뷰)를 독립 평가에만 사용했다. {cfg['parameters']:,}개 학습 파라미터, 에폭당 {cfg['blocks_per_epoch']:,}개 블록 및 {hist[0]['steps']:,}회 갱신이다. {cfg['device']} 한 장에서 디코더 학습만 {summary['training_seconds']:.1f}초, PyTorch peak allocated {summary['peak_bytes'] / 2**20:.1f} MiB였다. 얼려 둔 이미지 인코더·Blender 전처리·GPU 컨텍스트는 이 수치에 들어가지 않는다. 온라인 학습 목적함수는 첫 에폭 {hist[0]['total']:.4f}, 마지막 에폭 {hist[-1]['total']:.4f}였다. 정답을 본 학습 중 지표이지 추론 점수가 아니다.\n"
    )
    if "amarillo-blender-chan" in {c["id"] for c in pack}:
        rs.append(
            "먼저 아니메 원본을 제외한 8개 헤드로 동일한 12에폭 실험을 완료했다(Rain 표면 거리 0.1756, 검색 0.0539). 이후 권리·품질 검사를 통과한 Amarillo 원본을 추가하면서 같은 구조·학습률·시드·에폭으로 처음부터 학습했다. Rain은 두 실행 모두 학습에 넣지 않았지만 두 번째 결과는 새로운 봉인 평가가 아니다. Amarillo의 후면 이미지는 데이터에 보관하되 얼굴이 보이지 않아 학습에서는 제외했다. 시각적 스타일에 아니메가 포함되어도 이 원본의 눈은 실제로 중첩된 닫힌 입체 셸이다. 검사한 곡면 시트형 VRoid 후보는 완전한 헤드 타깃으로 채택하지 않았으므로 시트형 대 입체형 선택을 검증하지 못했다.\n"
        )
    rs.append(tab)
    rs.append(
        "분모는 캐릭터별 뷰 수다. 표면 거리와 비다양체 변 비율은 측정할 면/변이 있는 뷰에서만 평균하고, 유효 표면 뷰 수와 전체 분모를 별도로 표기한다. 유효 면이 없는 뷰는 구조 실패로 남기고 역할 F1은 0이다. 면적 표본 거리와 검색은 같은 스케일 및 표본 예산이다. 게이트 열은 공개할 만한 작품 수가 아니라 기술 검사에서 거부되지 않은 뷰 수다.\n"
    )
    for c in metrics["cases"]:
        if c["split"] == "test":
            y = [
                v["surface_distance"]
                for v in c["views"]
                if v["surface_distance"] is not None
            ]
            b = [v["retrieval"]["surface_distance"] for v in c["views"]]
            control = c["train_mean_image_control"]["surface_distance"]
            rs.append(
                f"**{c['case']}**: 입력별 추론의 평균 표면 거리 {avg(y):.4f}, 동일 모델에서 그림 대신 학습 평균 특징을 준 대조군 {control:.4f}, 작가 메시 검색 {avg(b):.4f}. 이 한 계열의 측정치로 보편적인 우열이나 통계적 유의성을 주장하지 않는다."
                if y and control is not None
                else f"**{c['case']}**: 일부 예측에 표면 표본을 뽑을 유효 면이 없다."
            )
    rs.append(
        "### 6.2 표정 근사 오차\n\n독립 평가의 실제 가동 영역에서 측정한 변위 오차이다. 아래 값은 정점별 3차원 **L2 길이**의 평균이며 무동작 예측과 비교한다. 원본에서 감독할 수 없는 열은 생략한다.\n\n|채널|예측|무동작|평가 뷰|\n|---|---:|---:|---:|"
    )
    for j, name in enumerate(
        [
            "blink.L",
            "blink.R",
            "jaw",
            "smile",
            "brow.L",
            "brow.R",
            "look_left",
            "look_right",
            "look_up",
            "look_down",
        ]
    ):
        ss = [v["pose_proxy"][j] for v in test_rows if v["pose_proxy"][j]]
        if ss:
            rs.append(
                f"|{name}|{avg([s['active_delta_mean_l2'] for s in ss]):.5f}|{avg([s['active_no_motion_mean_l2'] for s in ss]):.5f}|{len(ss)}|"
            )
    if a.adapter_run:
        ad = a.adapter_run
        conf = json.loads((ad / "adapt/config.json").read_text())
        base = json.loads((ad / "base-eval/metrics.json").read_text())
        adapt = json.loads((ad / "adapt-eval/metrics.json").read_text())
        rs.append(
            f"\n### 6.3 한 캐릭터 LoRA 적응 (독립 보조 실험)\n\n실사 Vitruvian만 4에폭 학습한 **별도 베이스**를 고정했다. Victoria 한 명으로 [LoRA](https://arxiv.org/abs/2106.09685) rank 8의 {conf['trainable']:,}개 파라미터만 4에폭 갱신했다. 모든 원래 가중치의 비트 일치를 검사했다. 같은 영화의 미학습 캐릭터에 대한 결과이며, 새로운 제작 계열 전체나 아니메로의 전이를 입증하지 않는다.\n\n|캐릭터|적응 전 표면 거리 ↓|적응 후 ↓|\n|---|---:|---:|"
        )
        for c, d in zip(base["cases"], adapt["cases"]):
            if c["split"] in ("test", "train"):
                before = [v["surface_distance"] for v in c["views"]]
                after = [v["surface_distance"] for v in d["views"]]
                rs.append(
                    f"|{c['case']}|{avg(before):.4f}|{avg(after):.4f}|"
                    if all(z is not None for z in before + after)
                    else f"|{c['case']}|일부 표면 없음|일부 표면 없음|"
                )
    rs.append(
        "\nLoRA 가중치를 바꾸는 데는 성공했으나, 이 보조 실험에서는 미학습 Ellie·Rex 모두 표면 거리가 증가했고 원래 학습한 Vitruvian도 악화되었다. 좋은 스타일 전이에 성공한 것이 아니다."
    )
    rs.append(
        "\n### 6.4 산출물과 원본 권리\n\n[실측 요약](summary.json) · [12에폭 원자료](eval-012/metrics.json) · [이미지/원본/생성 전수 진단 그림](figure.png). 그림의 두 오른쪽 열은 작가 와이어와 생성 좌표·면을 같은 정규화 정면에 투영한 진단으로, 제작 렌더가 아니다. 첫 번째 입력 시점이 정면이 아닐 수 있다.\n"
    )
    rs.append(
        "원본 이용 조건: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).\\n".replace(
            "\\n", "\n"
        )
    )
    for c in pack:
        rs.append(
            f"- [{c['id']}]({c['source_url']}): {c['credit']} · {c['license']}. 두부 추출·뷰 렌더·학습용 변환."
        )
    raw = (root / "manuscript.md").read_text("utf8")
    body = raw.replace("<!-- RESULTS -->", "\n".join(rs))
    winner = summary["checkpoints"]["12"][-1]
    assert winner["split"] == "test"
    abstract = f"본 코호트에서 총 {len(pack)}개 실제 헤드 중 {len(train)}개로 12에폭을 학습했다. 보류한 {winner['case']}에서 평균 표면 거리는 {winner['surface']:.4f}로, 기존 학습 헤드를 검색한 기준선 {winner['retrieval']:.4f}보다 컸다. 독립 평가 {winner['views']}개 뷰 중 제작 가능한 헤드는 확인되지 않았다."
    body = body.replace("<!-- ABSTRACT_RESULT -->", abstract)

    def motifs(f):
        rel = np.where(f[:, 1:] >= 0, f[:, 1:] - f[:, :1], -1)
        u, cnt = np.unique(rel, axis=0, return_counts=True)
        return len(u), cnt.max(), u[cnt.argmax()].tolist()

    tid = winner["case"]
    rf = np.load(run / "eval-012" / f"{tid}.npz")["faces"]
    nr, mr, top = motifs(rf)
    rawrel = np.load(run / "pack" / tid / "native.npz")["rel"]
    native = len(np.unique(rawrel, axis=0))
    msg = f"{tid} 첫 뷰에서 생성된 {len(rf):,}면 중 {mr:,}면이 하나의 상대 인덱스 배열 `{top}`을 반복했다. 정답에는 서로 다른 배열이 {native:,}종이지만 생성본에는 {nr}종이었다. 이 결과는 실제 연결 분포의 붕괴를 보여준다. 데이터 규모, 블록 간 상태 부재, 자리별 분류, greedy 디코딩 중 무엇이 주원인인지는 이 실험만으로 분리할 수 없다."
    body = body.replace("<!-- MOTIFS -->", msg)
    body = body.replace("](../study.md)", "](../../study.md)")
    for f in [
        "run.ps1",
        "protocol.json",
        "prepare.py",
        "model.py",
        "generate.py",
        "evaluate.py",
    ]:
        body = body.replace("](" + f + ")", "](../../native_gen/" + f + ")")
    (run / "paper.md").write_text(body, encoding="utf8")
    h = markdown.markdown(body, extensions=["tables", "fenced_code"])
    sheet = Image.open(run / "figure.png")
    sections = []
    for i, c in enumerate(pack):
        if c["split"] != "test":
            continue
        row = sheet.crop((0, 55 + i * 240, sheet.width, 55 + i * 240 + 230))
        buf = BytesIO()
        row.convert("RGB").save(buf, format="JPEG", quality=90)
        sections.append(
            '<figure><img width="100%" src="data:image/jpeg;base64,'
            + base64.b64encode(buf.getvalue()).decode()
            + '"><figcaption>'
            + html.escape(c["id"])
            + " · RGB / 원본 면 / 이미지 단독 예측</figcaption></figure>"
        )
    css = '@page{size:A4;margin:16mm}body{font:10pt/1.55 "Malgun Gothic",sans-serif;color:#18212c;max-width:900px;margin:auto}h1{font-size:23pt;line-height:1.3}h2{margin-top:1.5em;border-bottom:1px solid #9cabb8}h1,h2,h3{break-after:avoid}table{border-collapse:collapse;font-size:8.2pt;width:100%;margin:1em 0}td,th{border-bottom:1px solid #ccd5da;padding:3px}th{background:#f0f3f5}tr,figure{break-inside:avoid}a{color:#125575}code{overflow-wrap:anywhere}img{max-width:100%}'
    (run / "paper.html").write_text(
        "<!doctype html><meta charset=utf-8><title>NativeHead · 연구 결과</title><style>"
        + css
        + "</style>"
        + h
        + "\n"
        + "".join(sections),
        encoding="utf8",
    )


if __name__ == "__main__":
    main()
