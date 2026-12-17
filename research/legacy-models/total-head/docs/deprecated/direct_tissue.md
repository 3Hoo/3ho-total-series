# TotalHead Direct · 피부 교차와 혼합 표정

[입력과 Blender 표정 비교](../runs/direct/tissue/review.html) · [로컬 추론 ZIP](../runs/direct/dental/TotalHead_tissue.zip) · [7명 연결본·분리본과 검사 기록](../runs/direct/dental/TotalHead_tissue_review.zip)

## 실행

기존 [단면 보정 실험](direct_envelope.md)과 동일한 환경이다. 저장소의 models/total-head 또는 실행 ZIP을 푼 위치에서 시작한다. Python 3.12, NumPy, SciPy, Pillow, PyTorch 2.8, Transformers 5.2, safetensors, Blender 5.2를 사용했다. DINOv2 ViT-L/14 reg4, Depth Anything V2 Small 가중치와 Blender는 별도로 필요하다. 이 PC에서는 기존 파일을 사용한다. 다른 PC의 경로와 체크섬은 ZIP의 README.txt 및 [인코더 준비](direct_envelope.md)를 참고한다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --tissue --out runs/direct/tissue_output
~~~

출력 폴더 runs/direct/tissue_output/input이 이미 있으면 다른 출력 경로를 쓴다. 얼굴과 목 윗부분이 정면으로 보이는 정사각형 구도를 권한다. 기본 실행 경로는 유지했다. 비교용으로 `--relief`, `--dental`을 각각 지정할 수 있다.

- head.blend는 연결 피부를 가진 9개 부위 리그다. parts.blend는 피부, 눈꺼풀 네 장, 위·아래 입술, 혀, 구강, 좌우 눈·각막·눈썹, 위·아래 치열 등 17개 편집 부위다. 숨긴 Rig.Welded는 경계 법선을 전달한다.
- Scene의 Custom Properties에서 좌우 눈 감기·미소·눈썹 올리기, 턱 열기, 상하좌우 시선 총 11개를 조절한다. 눈꺼풀 보정 키는 같은 장면 속성을 읽는다. 직접 키 값을 바꾸면 제어기와 동기화되지 않을 수 있다.
- 7개 정면 예시의 삼각형 환산 수는 10,796~11,004개다. 형상과 UV는 Vincent v1 기반이며 입력에 따라 폐루프를 추가한다. 재질이 있는 비교 이미지는 Vincent의 원작 재질, 홍채 셰이더 좌표 보정, 표시용 세분화를 사용한다. 헤어와 원본 외양 복원은 지원하지 않는다.

## 학습과 보정 범위

[학습 모델](direct_envelope.md)은 6종 296장의 화면 특징과 깊이로 얼굴 비율·기준점·단면을 예측한다. Sam과 Inspector는 각각 본인을 뺀 모델로 검사했다. [루프 정책과 치열 정책](direct_dental.md)의 지도학습과 RLOO를 유지했다. 치아 정책은 개발용 통과 표본 5개에서 고정 행동보다 평균 보상이 낮았다. 이번 교차 감소는 추론 및 리그 보정의 결과다. 새 강화학습의 성과로 해석할 수 없다. 학습 권한을 확인하지 못한 강의 자료는 제외했다.

1. [접촉 후보 수집](../tools/direct_skin_atlas.py)은 Vincent 훈련 설정 26개에서 각각 10개 상태를 검사한다. 정점을 공유하지 않는 교차 삼각형 쌍 1,010개를 두 단계 이웃까지 확장해 후보 101,210개를 만든다.
2. [피부 보정](../total_head/direct/tissue.py)은 앞뒤 방향으로 구강 내벽 간격을 확보하고 귀, 눈꺼풀, 입술의 교차를 분리축과 국소 이동 제약으로 푼다. 미소가 입 안쪽으로 전달되는 양을 제한한다. 입꼬리 10개 면은 턱을 연 기준 방향을 사용하고, 미소의 잇몸 4개 면과 턱을 열었을 때 목 뒤 2개 면은 중립 방향을 사용한다. 면 순서는 유지하고 보정 뒤 기준 법선 내적이 0.02 이하이면 거부한다.
3. [눈꺼풀 보정](../total_head/direct/lid_mix.py)은 좌우 눈꺼풀 가중치를 주변 쿼드로 확장하고 합을 1 이하로 제한한다. 눈 감기 외의 피부 변위를 각 정점에서 `1 − wL × Blink_L − wR × Blink_R`배 한다. 안구와 눈썹 오브젝트에는 이 감쇠를 적용하지 않는다. Blender에서 곱셈 드라이버와 보정 키로 구현해 자동 스크립트 실행을 꺼도 동작한다.
4. [재현](../tools/direct_tissue_replay.py)은 이전 결과의 삽입 루프를 제거하고 원래 루프 정책으로 정점·면을 정확히 복원할 수 있는지 검사한 후 보정을 적용한다. 65개에서 이전 정책의 면 연결이 유지됐다.

## 검증과 한계

입력 65개는 Vincent 설정 36개, 별도 교정용 5명 각 3시점, Sam과 Inspector 각 7시점이다. 같은 제어값을 여러 입력에 적용했다. 서로 다른 사람 65명을 검증한 결과로 해석해서는 안 된다.

|제어 조건|상태 수|보정 전 교차 발생 상태|보정 후 교차 발생 상태|
|---|---:|---:|---:|
|중립과 단일 키 4단계|2,925|2,925|0|
|턱과 미소 4조합|260|260|0|
|혼합 20조합, 눈꺼풀 보정 전후|1,300|707|0|
|새 혼합 32조합|2,080|미측정|0|

[기본 검사](../runs/direct/tissue/audit.json)의 교차 면 쌍 누계는 304,577건에서 0건으로 줄었다. [혼합 실패 사례](../runs/direct/tissue/compound.json)는 눈꺼풀끼리 겹친 37,898건이다. [동일 조합](../runs/direct/tissue/compound_391534.json)과 [추가 조합](../runs/direct/tissue/compound_190621.json)은 두 시선 축에서 반대 방향을 동시에 켜지 않고 각 축의 강도를 0.75 이하로 했다. 혼합 네 번 중 한 번은 양쪽 눈을 완전히 감겼다.

Blender BVH에서 피부를 삼각분할해 정점을 공유하지 않고 원래 면이 서로 다른 삼각형의 교차를 센다. 같은 면 쌍은 상태별 한 번씩 센다. 이는 세분화 전 피부 제어망 검사다. 임의 조합, 인접 삼각형의 접힘, 눈과 눈꺼풀 또는 눈썹과 피부 사이의 접촉까지 보증하지 않는다. 단일 키 보간의 면 대각선 외적은 2차식이다. 16개 구간에서 현의 최소 길이에서 2차항 크기의 1/1024를 빼면 하한을 얻는다. 보정 전 판정 불가 2건, 보정 후 0건이고 최소 하한은 7.15×10⁻⁶이다. 면을 구성하는 모든 개별 삼각형의 무결성 증명은 아니다.

전체 6,565상태에서 위아래 치열 간 교차, 인접 치아끼리의 교차, 치아와 입술·혀, 치아 끝과 구강 내벽의 교차는 검출되지 않았다. 뿌리에서 두 줄 이상 떨어진 치면과 내벽 접촉은 190,226건 남았다. 중립 렌더에서 입꼬리 틈과 양쪽 홍채 명암 차이가 보인다. 분리본 7개를 각각 76상태로 다시 열어 경계 틈·법선 차이 0, UV 일치를 확인했다.

[독립 추론](../runs/direct/tissue/isolated.json)은 ZIP을 새 폴더에 풀고 Phil 정면 이미지를 다시 인코딩한다. 면 연결은 같았고 캐시 경로 대비 좌표 절댓값 차이는 99백분위 0.000047, 최대 0.0001062였다. 이전 ZIP에서는 피부 보정 함수를 중복 호출해 최대 차이가 0.014647이었다. 중복을 제거하고 단일 호출 회귀 검사를 추가했다. [해당 결과 101상태](../runs/direct/tissue/cold.json)에서 피부 자체 교차가 없었다. 입력 하나를 재검사한 수치이며 전체 표에 합산하지 않았다.

[인물별 오차](../runs/direct/tissue/identity.json)는 5명 15시점에서 머리 최대 폭·높이·깊이 중 가장 큰 길이로 정규화한다. 피부 정점 양방향 최근접 거리 P95 중 큰 값의 평균이 0.153981에서 0.153984로 소폭 증가했고 정면 실루엣 IoU는 0.82535다. 12시점에서 목표 피부보다 기준 두상 평균에 가깝다. Sam도 7시점 모두 같은 문제를 보였다. Inspector는 후면 자료가 불완전하여 같은 거리 비교에서 제외했다. 상용 납품 기준에 도달하지 않았다. 다음 학습 우선순위는 새로운 권리 확인 인물의 눈·입 경계와 두상 대응을 확보하고 기준 두상에 쏠리는 오차를 줄이는 것이다. 현재 규모에서 H100 대여의 근거는 없다. [원격 학습 판단 기준](direct.md#원격-3090-및-h100)을 따른다.

## 저장소에서 재현

기존 훈련 자산, 교정 자료와 단면 보정 캐시가 있는 작업 PC에서 실행한다. 단독 추론 ZIP에는 훈련·평가 자료를 넣지 않았다.

~~~powershell
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_skin_atlas.py
& $py tools/direct.py tissue
& $py tools/direct_tissue_replay.py
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_tissue_audit.py
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_tissue_extra.py
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_tissue_extra.py -- --fresh
& $py tools/direct_tissue_identity.py
& $py tools/direct_dental_bundle.py --runtime --tissue
& $py tools/direct_tissue_isolated.py
~~~

검수용 7개 폴더에서 direct_blend.py, direct_parts.py --preview를 실행하고, 두 unseen 폴더에서 direct_vincent_look.py --align-iris, direct_tissue_views.py를 실행한다. 보정 전 이력 compound.json과 이전 렌더가 있는 경우 `& $py tools/direct_tissue_report.py`로 비교 페이지와 검수 ZIP을 묶을 수 있다.
