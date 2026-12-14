import argparse
import base64
import json
from pathlib import Path
import numpy as np
import markdown


def read(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    r = a.root.resolve()
    dst = a.out.resolve()
    dst.mkdir(parents=True, exist_ok=True)
    runs = r / "runs"
    field = runs / "onet-headfield-v1"
    fusion = runs / "pc-convonet-head"
    q = read(runs / "diffusionrig-v1/evaluation.json")["cases"]
    views = read(field / "rain-three-views.json")
    soap = read(runs / "soap-worker/evaluation-rgb/metrics.json")["pairs"]
    ids = ["amarillo-blender-chan", "rain-v4"]
    rows = []
    static = {}
    blink = {}
    for case in ids:
        one = read(field / case / "evaluation.json")
        two = read(fusion / case / "evaluation.json")
        static[case] = {
            "PartCrafter": one["original_partcrafter_distance"],
            "Occupancy Networks": one["partfield"],
            "PartCrafter + ConvONet": two["partfield"],
        }
        for method, j in [("ONet", one), ("PC + ConvONet", two)]:
            b = next(
                z
                for z in j["blink"]
                if z["yaw"] == 0 and z["channel"] == 0 and z["source"] == "field"
            )
            native = next(
                z
                for z in j["blink"]
                if z["yaw"] == 0 and z["channel"] == 0 and z["source"] == "native"
            )
            worst = max(
                (z["fraction"] if z["fraction"] is not None else 1.0)
                for z in j["blink"]
                if z["source"] == "field"
            )
            blink[(case, method)] = b
            rows.append(
                f"|{case}|{method}|{j['partfield']['surface_distance']:.4f}|{j['partfield']['role_surface_macro_f1']:.3f}|{native['closed'][0]}/{native['opened'][0]}|{b['closed'][0]}/{b['opened'][0]}|{worst:.3f}|"
            )
    qrows = []
    for case in ids:
        z = q[case]
        s = next(
            t
            for t in z["occlusion"]
            if t["yaw"] == 0 and t["channel"] == 0 and t["blink"] == 1.0
        )
        qrows.append(
            f"|{case}|{z['semantic_macro_f1']:.3f}|{z['nearest_macro_f1']:.3f}|{s['pred_target_eye_fraction']:.3f}|{s['pred_other_eye_fraction']:.3f}|"
        )
    oracle = read(runs / "partfield-native-oracle/rain-v4.json")
    m = read(runs / "native-head-film-anime/pack/manifest.json")
    credits = "\n".join(
        f"- [{x['id']}]({x['source_url']}): {x['credit']}, {x['license']}."
        for x in m["cases"]
    )
    o = read(runs / "diffusionrig-v1/run.json")
    onehist = [json.loads(x) for x in (field / "train.jsonl").read_text().splitlines()]
    twohist = [
        json.loads(x) for x in (fusion / "history.jsonl").read_text().splitlines()
    ]
    s = [x["silhouette_iou"] for x in soap]
    control = read(runs / "native-head-film-anime/summary.json")["checkpoints"]["12"][
        -1
    ]
    msg = f"""# 공개 생성 구조의 재현과 얼굴 조립 실패의 분리

**NativeHead 후속 기술 보고서 · 연구 초안, 동료심사 전**

## 질문과 판정

이미지에서 정점 번호를 직접 추측하지 않고, 공간상 같은 경계에서 연결이 정해지는 표면 표현을 쓰면 얼굴·분리 부위·표정을 생성할 수 있는가? 지난 실험의 인덱스 분류기는 PolyGen 자체가 아니다. 이 후속 실험은 **공식 구현의 실제 구성요소**를 사용한다. 원저자 가중치 재현과 얼굴 데이터로 새로 학습한 모듈을 구분한다. 거리가 낮아져도 작품의 눈매, 빈 눈구멍, 구강, 변형 루프와 독립 제어가 실패하면 납품 성공이 아니다.

## 1. 원저자 체크포인트를 그대로 실행한 대조군

- [SOAP](https://github.com/TingtingLiao/soap)의 공개 **RGB 다중 시점 모델**을 Amarillo 정면에 실행했다. 정답을 보지 않은 세 방향에서 전경 실루엣 IoU는 {s[0]:.3f}, {s[1]:.3f}, {s[2]:.3f}였다. 실제 비교 각도는 각각 7°, 7°, 14° 차이가 나며 보정하지 않았다. 정면에서 보이지 않은 두피에 어두운 모자 같은 무늬가 생겼다. 배포 조건을 확인할 수 없는 추가 템플릿·normal 가중치와 별도 이용 조건이 있는 FLAME 등을 포함한 **전체 SOAP 머리/리그는 실행하지 않았다**.
- [PartCrafter](https://github.com/wgsxm/PartCrafter)는 아티스트 얼굴 이미지 한 장에서 4개 슬롯을 공동 생성했다. Amarillo와 Rain 모두 실제 독립 메시 4개가 출력되고 파일 재로딩에도 성공했다. 하지만 Amarillo 슬롯은 앞·뒤 머리, 눈썹 부근의 띠, 작은 고리 등으로 갈렸고 Rain에는 얼굴, 머리카락/눈썹, 뒤섞인 조각 및 한쪽 눈 일부가 나왔다. 슬롯 번호를 피부·안구·입의 정답으로 취급하지 않았다. 정면 입력만 사용한 표면 거리: Amarillo **{static[ids[0]]["PartCrafter"]:.4f}**, Rain **{static[ids[1]]["PartCrafter"]:.4f}**. 고정 프리셋 하나의 결과이지 원 방법의 한계 전체에 대한 결론은 아니다.

## 2. 데이터·학습·추론 분리

형상 모델 학습에는 기존에 입수한 4계열 8개 승인 헤드를 썼고, Rain은 학습·검색 DB에 넣지 않았다. 이미 앞 실험에서 검사한 Rain은 **새로 봉인한 테스트가 아니다**. 독립 계열 통계나 유의성 검정을 할 수 없는 관찰이다. 입력은 RGB(옆에서 찍은 경우 ONet 비교에서 촬영 yaw도 제공), 타깃은 정규화한 작가의 원래 중립 표면, 얼굴 부위 및 감독 가능한 10개 표정 변위다. 정답이 없는 동작은 손실에서 마스킹한다. 사적인 마녀 그림과 Akane는 학습이나 논문 그림에 쓰지 않는다.

1. **ONet**: [Occupancy Networks](https://github.com/autonomousvision/occupancy_networks)의 `DecoderCBatchNorm`과 5개의 conditional residual block을 그대로 사용한다. DINOv2의 지역·전역 특징과 질의 XYZ의 푸리에 특징에서 피부·눈·눈썹·속눈썹·입속·기타 여섯 공간장, 일곱 표면 역할과 표정 변위를 낸다. 일방 blink/눈썹 출력은 해당 반쪽에만 허용한다. 피부·눈은 공간 점의 부호 있는 거리, 얇은 기타 표면은 원 표면으로부터 거리 0.014 이내의 띠로 감독한다. 예측한 장의 영등위면을 marching cubes로 추출하고 그 정점에서 변위를 다시 질의한다. 조건부 모델 **구조는 공식 소스**, 얼굴 디코더 가중치는 이 실험에서 처음부터 학습한 것이다. 학습 {len(onehist)}에폭, 에폭당 질의 {onehist[-1]["query_coverage"]:,}점, 총 {onehist[-1]["elapsed_seconds"]:.1f}초. 손실은 근표면/공간 거리 L1, 점유 BCE, 면 역할 CE 및 감독 가능한 표정 Smooth L1의 가중 합이다.
2. **PC + ConvONet**: 실제 PartCrafter 출력의 네 무명 슬롯을 슬롯 순서를 바꿔도 같은 3D 특징(합집합 SDF, 가장 큰 두 슬롯 SDF, 가장 가까운 표면 거리)으로 바꾼다. 이미지 좌표는 +Y up에서 Blender +Z up으로 한 번 바꾸고 생성물 자체의 박스로 정규화한다. [ConvONet](https://github.com/autonomousvision/convolutional_occupancy_networks)의 공식 `UNet3D`와 `LocalDecoder`가 3D 특징, 좌표, 정면 DINO 특징으로 국소 부위장을 예측한다. 피부는 사전의 SDF에 저해상도 보정장과 제한된 국소 잔차를 더하므로 사전에서 보존할 디테일을 처음부터 다시 만들 필요가 없다. 타깃 표면에 가까운 질의는 원본 법선으로 부호를 보완하고, 표면 및 법선 양편에 가까운 점에서 위치 손실을 준다. 중립 메시를 공급하지 않고 ShapeNet 얼굴 템플릿도 사용하지 않았다. **개별 RGB마다 새로 생성된 사전**을 쓴다. 학습 {len(twohist)}에폭, 에폭당 질의 {twohist[-1]["queries"]:,}점, 총 {twohist[-1]["elapsed_s"]:.1f}초. 모델 입력 분포와 지도 손실도 함께 바뀌므로 이 비교로 UNet 자체의 인과 효과를 주장할 수 없다.

## 3. 얼굴처럼 가까운 표면과 실제 닫히는 눈은 다른가?

거리는 양측에 면적 비례 16,384점을 뽑은 대칭 최근접 거리다(정답 최장변=2, ICP 없음). 얼굴 역할 F1은 최근접 표본의 라벨 비교다. 아래는 정면 이미지로 생성한 중립 형상에 해당한다. 완전히 감기 명령 전후에 보이는 광학부 픽셀 수는 **감긴 상태 / 열린 상태**이다(448², 진단용 불투명 Z-buffer). 마지막 열은 양눈×정면·좌우 35°에서 가장 큰 잔류 비율이다. 중립 광학부 자체가 보이지 않는 경우 감기 성공으로 세지 않는다.

|캐릭터|생성기|표면 거리 ↓|역할 F1 ↑|작가 좌안 감기/중립|생성 좌안 감기/중립|최악 잔류|
|---|---|---:|---:|---:|---:|---:|
{chr(10).join(rows)}

이전 NativeHead의 Rain 3입력 평균은 **{control["surface"]:.4f}**, 검색 기준선은 **{control["retrieval"]:.4f}**였다. 동일한 세 입력에서 ONet은 **{np.mean([x["surface_distance"] for x in views.values()]):.4f}**였다. PC + ConvONet은 정면 사전으로만 학습·측정했으므로 세 시점 평균으로 바꾸어 쓰지 않는다. 위 거리들은 중립 형태 지표이지 귀·눈꺼풀·입안이 제대로 만들어졌다는 뜻이 아니다. 리그 변위에 따른 삼각형 면적 붕괴와 90° 이상 법선 회전도 별도 측정한다. 이것은 정확한 자기충돌 판정은 아니다.

## 4. 리그와 표현을 따로 검사한 실험

[DiffusionNet](https://github.com/nmwsharp/diffusion-net)의 실제 spectral block 3개를 사용해 원본 중립 메시에서 역할과 변위를 학습했다. 분리 성분끼리의 문맥 교환은 별도 구현이다. [RigAnyFace](https://wenchao-m.github.io/RigAnyFace.github.io/)와 같은 문제 분해를 시험하지만 저자 모델이나 가중치를 재현한 것은 아니다. 7개 학습 헤드, {o["epochs"]}에폭, {o["steps"]}회 갱신, 학습 파라미터 {o["parameters"]:,}개. 이 검사에는 **작가가 만든 중립 면**을 입력한다. 원본 연결을 생성했다는 증거로 쓰지 않는다.

|미학습 헤드|면 역할 F1|최근접 변형 전이 역할 F1|좌안 완전 감기 시 좌안 잔류|반대 눈 유지|
|---|---:|---:|---:|---:|
{chr(10).join(qrows)}

Rain에서 표정이 반대쪽 눈으로 새었다. 또 한 가지 별도 진단에서는 Rain 원본의 표면과 실제 표정값까지 준 다음 112³ 부위장으로 바꾸고 원본 변위를 최근접 면에서 보간했다. 좌안 정면은 작가 원본에서 완전히 가려지지만 재표면화 후 **{oracle["coverage"][0]["closed_fraction"] * 100:.1f}%**가 남았다. 이 구현의 체적화·재샘플링·변위 전이 결합이 자유연 접촉을 보존하지 못한다는 증거다. 모든 암시적 표현의 수학적 상한은 아니다.

## 5. 제작 판정 및 적용 범위

Marching cubes의 국소 연결 보장은 얼굴용 edge loop가 아니다. 두 눈꺼풀의 자유연이 별도 정점으로 움직이고, 감을 때 만나고, 속눈썹이 따라가며, 눈동자가 다른 상태에서도 관통하지 않아야 한다. 표현을 기존 기본 메시에 고정하지 않은 것만으로 이 조건이 성립하지 않는다. 이번 결과를 제작 납품 리그나 다양한 눈 구조의 일반화 성공으로 인정하지 않는다. 선행 모델을 실제로 재현한 부분과 개조해서 학습한 부분을 [재현 명령](../../published_rig/ENVIRONMENT.md)에 구분했다. LoRA가 부족한 토폴로지와 닫힘 제약을 대신 해결한다는 근거도 없다.

## 데이터 저작자·조건

이미지와 정규화·두부 추출·표정 학습에 사용한 원본에 대한 크레딧이다. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [CC0](https://creativecommons.org/publicdomain/zero/1.0/).

{credits}
"""
    (dst / "paper.md").write_text(msg, encoding="utf8")
    photo = base64.b64encode((fusion / "heads.png").read_bytes()).decode()
    h = markdown.markdown(msg, extensions=["tables", "fenced_code"])
    css = '@page{size:A4;margin:16mm}body{font:10pt/1.5 "Malgun Gothic",sans-serif;color:#18222d}h1{font-size:22pt}h2{border-bottom:1px solid #aaa;break-after:avoid}td,th{font-size:8pt;border-bottom:1px solid #ccc;padding:3px}table{border-collapse:collapse}a{color:#176179}figure{break-inside:avoid}'
    (dst / "paper.html").write_text(
        "<!doctype html><meta charset=utf-8><title>NativeHead · 공개 모델 후속 실험</title><style>"
        + css
        + "</style>"
        + h
        + f'<figure><img width="100%" src="data:image/png;base64,{photo}"><figcaption>진단: 입력, 작가 원본 형상, PC + ConvONet 생성 형상과 한쪽 눈 감기. 제작 승인 그림이 아니다.</figcaption></figure>',
        encoding="utf8",
    )


if __name__ == "__main__":
    main()
