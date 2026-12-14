import argparse
import base64
import json
from pathlib import Path
import markdown


def J(p):
    return json.loads(p.read_text("utf8"))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run", type=Path)
    p.add_argument("paper", type=Path)
    a = p.parse_args()
    paper = a.paper
    run = a.run
    rows = []
    ev = []
    for name in ("rain-v4", "amarillo-blender-chan", "gabby-front", "gabby-profile"):
        meta = J(run / name / "inference.json")
        qa = J(run / name / "rig-audit.json")
        vis = qa["visibility"]
        e = [v for k, v in qa["parts"].items() if k.startswith("eye.")]
        front = next(z for z in vis if z["yaw"] == 0 and z["side"] == 0)
        worst = max(
            z["frames"][-1]["fraction"]
            if z["frames"][-1]["fraction"] is not None
            else 1
            for z in vis
        )
        other = [
            abs(z["frames"][-1]["other"] - 1)
            for z in vis
            if z["frames"][-1]["other"] is not None
        ]
        rows.append(
            f"|{name}|{meta['mode']}|{e[0]['euler']} / {e[0]['boundary_components']}|{meta['faces']:,} / {meta['quads']:,}|{front['neutral'][0]} → {front['frames'][-1]['pixels'][0]}|{worst:.3f}|{max(other):.3f}|"
        )
        if (run / name / "evaluation.json").exists():
            m = J(run / name / "evaluation.json")
            g = m["audit"]
            ev.append(
                f"|{name}|{m['partfield']['surface_distance']:.4f}|{m['partfield']['role_surface_macro_f1']:.3f}|{g['nonmanifold_edge_fraction']:.4f}|{g['inconsistent_winding_edges']}|{g['zero_area_faces']}|"
            )
    rain = J(run / "rain-v4/rig-audit.json")
    gb = J(run / "gabby-profile/rig-audit.json")
    x = rain["motion"][0]
    end = [z["frames"][-1]["pixels"][z["side"]] for z in rain["visibility"]]
    r = J(run / "rain-v4/evaluation.json")
    J(run / "gabby-profile/inference.json")
    part = [int(i) for i in r["audit"]["role_faces"]]
    txt = f"""## 5. 차트를 직접 생성하면 다른 눈 조립과 독립 감기를 보존하는가?

[AtlasNet](https://github.com/ThibaultGROUEIX/AtlasNet/tree/c9aba65c670182b71ff55afc5fadcea9e43eecd8)의 공식 `Mapping2Dto3D`(MIT)를 불러와 출력층, 조건, 타깃과 차트 연결 방식을 바꿨다. 원 AtlasNet 모델의 완성 헤드 가중치를 사용한 것은 아니다. DINO 이미지 특징에서 차트 원점·시트/셸 선택을 분류하고, 각도/UV와 이미지 잠재코드에서 피부·광학부 등의 앞뒤 교차 위치, 영역과 변위를 낸다. 차트 축은 작가 메시의 정점 번호가 아니다. 광학부 뒤에서 방향을 펼치고, 실제 정면에서 보이는 개구는 작가의 피부와 눈에 광선을 쏘아 감독한다. 알 수 없는 동작을 정답 0으로 학습하지 않는다.

새로 검수한 [Blender Studio Gabby v3](https://studio.blender.org/characters/gabby/v3/)는 둥근 그림체와 별개로 **실제로 열린 두 Bézier 눈 시트**가 피부를 따라간다. 홍채·동공은 재질이고 눈 감기는 각 시트의 세로 범위를 원래의 약 6.54%로 줄이는 작가 제어다. 크레딧: Gabby (Settlers), Blender Studio / Blender Foundation, 배포 Demeter Dzadik, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). 두부 추출·뷰 렌더·차트 및 동작 라벨로 변환했다. Amarillo는 실제 닫힌 셸을 가진 아니메 캐릭터다. **그림체 이름으로 눈의 기하 방식을 정하지 않았다.**

이 분기의 실데이터는 총 10명(9명 학습, 1명 Rain 평가)이다. 학습 RGB 32장에 Gabby 정면·좌우가 포함되고, 74° 프로필은 제외했다. 초기 직접 차트 36에폭 및 후방 원점·희소부위 개선판 48에폭을 실행했다. 개선판은 훈련 캐릭터의 방향별 거리·영역을 모은 통계적 형상장의 상위 **4개 주성분**을 사전으로 쓰고, RGB로 예측한 4축 계수의 통계 차트에 AtlasNet 출력의 0.16배를 잔차로 더한다. 작가 파일이나 정점 연결을 추론 입력으로 읽지 않지만, 이 작은 코호트의 형상 분포에 강하게 의존한다. 주 손실은 유효 부분의 거리 Huber, 부호 있는 영역 거리 L1, 작은 영역의 Dice·BCE, 알려진 표정의 Huber, 중심 위치와 표현 분류 손실이다. 해당 에폭은 학습 이미지마다 97×192 차트 위치를 모두 방문하고 작은 부위를 추가 표본화한다.

컴파일러는 학습한 영역에 따라 구멍과 파츠를 만들되, 가능한 표현의 **문법은 사람이 설계했다**. 닫힌 눈 셸은 앞·뒤 차트의 외곽 정점을 공유한다. 피부에는 눈마다 개구를 남기고, 주변 피부와 정점 ID를 공유하는 4개의 고리를 자유연까지 채운다. 완전 감기의 위·아래 자유연은 같은 위치에서 만나도록 구성하며 안구에는 blink 변위를 주지 않는다. 폐안구 분기에서 피부·안구의 학습 blink 변위는 쓰지 않는다. 닫힘선은 상하 곡선의 0.25/0.75 보간이고 반대쪽 변화는 0으로 제한한다. 따라서 0픽셀/반대 눈 불변은 **구성한 리그 제약을 렌더로 확인한 결과**이지, 신경망이 닫힘 궤적을 학습했다는 점수가 아니다. 시트형은 열린 차트 자체가 예측 변위로 움직이며 가상의 위·아래꺼풀이나 폐안구를 추가하지 않는다. 한 가지 기본 메시를 골라 변형하는 실행 경로와 다르지만, 임의의 스타일 문법을 무제한 발견하는 모델도 아니다.

작은 특징을 전체 머리 좌표에서 분류하면 미학습 Rain의 눈썹·홍채가 사라졌다. 마지막 분기는 훈련 이미지에서 해당 부위가 실제로 있었는지와, 존재할 때의 윤곽을 **각 눈 개구의 상대 좌표**에서 따로 회귀한다. 양안이 반전 대응한다는 가정을 쓰며, 홍채는 눈 표면의 변을 분할해 재질 영역을 만들고, 눈썹과 윗눈선은 별도 표면이다. 생성된 경계에 연결하는 윗눈선은 중립과 변형 중 뿌리가 따라가도록 선형 보간한다. 재질로 작동하는 시트의 동공/시선 셰이더를 복원했다고 주장하지 않는다.

아래 두 표에서 Rain만 캐릭터 전체가 미학습이다. Amarillo와 Gabby-front는 학습 캐릭터의 학습 뷰, Gabby-profile은 같은 학습 캐릭터의 제외한 시점이다.\n\n|대상|선택한 표현|한쪽 눈 χ / 경계성분 수|전체 면 / 쿼드|정면 좌안 중립 → 감김 픽셀|양안·세 각도 최악 잔류|반대 눈 면적 최대 상대 변화|
|---|---|---:|---:|---:|---:|---:|
{chr(10).join(rows)}

χ=2이며 경계가 없는 눈과 χ=1이며 경계가 하나인 눈은 실제 출력의 변·면을 세어 확인했다. Rain에서 좌우 독립 제어와 정면·±35°를 조합한 완전 감기 6개 결과의 노출 픽셀 수는 `{end}`다. 올바른 해석은 **블링크 하나의 가려짐을 실제 생성 머리에서 달성했다**는 것이다. 모든 시선·조합에서 충돌이 없다는 뜻은 아니다. 형상이 90° 이상 돌아간 면이 곧바로 관통을 의미하지도 않는다. Rain의 좌안 동작에서 활성 삼각형 {x["active_triangle_count"]:,}개 중 원래 면적의 10% 밑으로 줄어든 것이 {x["active_area_under_10pct"]:,}개였다. Gabby-profile은 양쪽 blink에서 활성 면이 각각 {gb['motion'][0]['active_triangle_count']}/{gb['motion'][1]['active_triangle_count']}개이고, 면적이 중립의 10% 미만으로 줄어든 면은 {gb['motion'][0]['active_area_under_10pct']}/{gb['motion'][1]['active_area_under_10pct']}개, 법선이 90° 넘게 돌아간 면은 {gb['motion'][0]['active_normals_over_90deg']}/{gb['motion'][1]['active_normals_over_90deg']}개였다. 눈이 가늘어진 것과 변형 품질 승인은 별개다.

|대상|표면 거리|역할 F1|비다양체 변 비율|와인딩 불일치 변|수치 면적 0에 가까운 면|
|---|---:|---:|---:|---:|---:|
{chr(10).join(ev)}

차트 최종 Rain 정면 표면 거리는 {r['partfield']['surface_distance']:.4f}로 같은 정면 ONet(0.0489) 및 기존 머리 검색(0.0539)보다 크다. 목표한 눈 구조를 얻었다고 전체 형상이 더 닮았다고 말할 수 없다. Rain에서 최종 일곱 역할(피부, 안구/흰자, 홍채, 눈썹, 윗눈선, 구강, 기타)의 면수는 `{part}`였다. 윗눈선 기하 하나가 예술적으로 속눈썹인지 아이라인인지까지 판별한 것은 아니다. Gabby 미학습 시점에서 시트의 완전 감기/중립 세로 길이 비는 양쪽 {gb["parts"]["eye.1"]["blink_z_span_ratio"]:.3f}/{gb["parts"]["eye.-1"]["blink_z_span_ratio"]:.3f}이다. 이는 다른 시트형 캐릭터에 대한 독립 일반화가 아니고, 작가의 0.065와도 다르다. 피부 평활도, 원화 닮음, 귀·목과 입술 형상, 셰이더 동공, 입술·치아·혀의 개별 동작·극단 시선 및 엔진 성능이 검증되지 않았다. 아티스트 납품 조건은 미충족이다.

"""
    base = (paper / "paper.md").read_text("utf8")
    marker = "## 5. 제작 판정 및 적용 범위"
    assert marker in base
    base = base.replace(marker, txt + "## 6. 제작 판정 및 적용 범위")
    (paper / "paper.md").write_text(base, encoding="utf8")
    html = (paper / "paper.html").read_text("utf8")
    start = html.index("<h1>")
    prefix = html[:start]
    im64 = base64.b64encode((run / "heads.png").read_bytes()).decode()
    (paper / "paper.html").write_text(
        prefix
        + markdown.markdown(base, extensions=["tables", "fenced_code"])
        + f'<figure><img width="100%" src="data:image/png;base64,{im64}"><figcaption>차트 생성기. 왼쪽부터 원 그림, 작가 원본 형상, 생성 중립·35°·편측 감기. 재질색은 역할 표시다.</figcaption></figure>',
        encoding="utf8",
    )


if __name__ == "__main__":
    main()
