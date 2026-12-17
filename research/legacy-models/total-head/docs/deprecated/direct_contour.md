# TotalHead Direct · 이미지에서 턱선과 귀 비율 학습

[렌더와 원본 너비 곡선 비교](../runs/direct/contour/review.html) · [실행 ZIP](../runs/direct/dental/TotalHead_contour.zip) · [검수 ZIP과 Blender 파일 8개](../runs/direct/dental/TotalHead_contour_review.zip)

## 실행

실행 ZIP을 풀거나 저장소의 models/total-head에서 실행한다. $py는 Python 3.12, $bl은 Blender 5.2 실행 파일의 경로다. NumPy, SciPy, Pillow와 별도 DINOv2 ViT-L/14 reg4 가중치가 필요하다. TOTALHEAD_DINO_ROOT 아래 checkpoints/dinov2_vitl14_reg4_pretrain.pth를 둔다. 가중치 해시는 ZIP의 README.txt에 있다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --contour --blender $bl --out runs/direct/contour_result
~~~

정면 또는 약한 사선에서 눈과 입이 보이는 입력을 권한다. 새 폴더 runs/direct/contour_result/input 아래에 16개 오브젝트의 연결 피부 리그 head.blend와 23개 편집 부위의 parts.blend를 만든다. 같은 이미지 이름으로 재실행할 때는 --out을 변경한다. 위·아래 눈꺼풀과 입술, 눈썹, 속눈썹, 안구 레이어, 치열과 혀 등을 분리한다. 숨긴 Rig.Welded는 경계 법선을 전달하므로 유지한다. 표정은 Scene Custom Properties의 11개 값을 0~1로 조절한다. 목 밑은 몸체 연결을 위해 열어 두었다. 이전 모드는 --oral이다.

## 무엇을 학습했나

기존 [구강 리그](direct_oral.md)의 얼굴 변형은 중앙·눈 중심·외곽의 세 가로 위치를 단조 보간한다. 눈 간격이 좁을수록 입과 턱까지 좁아지고 바깥쪽에 있는 귀가 늘어난다. [Soft Rasterizer](https://arxiv.org/abs/1901.05567)에서 이미지에 따른 메시 변형을 실루엣으로 평가하는 접근을 검토했다. 여기서는 실제 대응 원본의 단면을 직접 지도 신호로 썼다. 미분 렌더러 없이 학습한다.

- [학습 함수](../total_head/direct/fit_contour.py)와 [형상 변형](../total_head/direct/contour.py)은 원본의 눈높이와 턱 끝을 세로 기준으로 쓴다. 목과 어깨가 있는 원본은 계보별로 앞쪽 깊이 범위를 제한해 턱을 찾는다. 가로 기준은 귀를 포함한 머리 반폭이다. 턱에서 눈 위까지 11개 높이에서 앞쪽 정점의 가로 비율을 측정한다. 목표 높이에서 벗어난 거리 제곱의 16배를 빼고 최댓값을 취한다. 눈에서 턱까지 높이, 귀 바깥 5%의 평균 높이와 세로 범위를 추가한다. 귀 끝 측정은 외곽 정점 분포에 따라 달라진다.
- DINOv2 중간 특징을 32,768차원으로 집계해 14개 값을 릿지 회귀로 예측한다. 계보별 표본 수의 −0.72승으로 가중한다. [6개 계보 296장](../runs/direct/contour/six/training.json)은 원본과 설정을 묶으면 126개다. [Inspector를 뺀 모델](../runs/direct/contour/without_inspector/training.json)은 289장이다. Gabby는 두 시점을 같은 분할에 두고 96개 설정으로 학습하고 16개 설정으로 규제 계수를 정했다. 두 모델 모두 5가지 후보 중 0.03을 선택했다. 예측은 학습 자료의 항목별 범위로 제한한다.
- [얼굴 조립](../total_head/direct/sheet.py)에서 턱 끝 높이와 너비, 볼에서 눈 주변으로의 전환, 관자놀이와 귀의 비율을 조정한다. 입 주변은 가로 배율을 공유한다. 턱 끝에서 세로 변위의 기울기를 줄이고, 귀는 단조 보간으로 위아래 간격을 조절한다. 턱 보정이 목 아래까지 커지지 않도록 목의 배율을 분리했다. 턱 높이의 변화 폭은 기존 구강 제약을 만족하도록 제한했다. 원본의 면과 UV를 보존하며 얼굴과 부속물의 모든 표정 키에 같은 함수를 적용한다.
- [얼굴 정책](direct_anime.md)과 [두피 루프 정책](direct_cranial.md)은 기존 RLOO 가중치를 사용했다. 이번 윤곽 모델은 지도학습이다. 이 단계에 H100은 필요하지 않았다. 기준 얼굴은 [小倉小町 by keiichiisozaki](https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c), 후두부 대응점은 [Gabby, Blender Studio](https://studio.blender.org/characters/gabby/v3/)이며 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)이다. 모든 학습 계보는 실행본 CREDITS.txt에 기록했다. Coloso 자료와 Blender-chan은 학습에서 제외했다.

## 평가

[평가 코드](../total_head/direct/contour_metrics.py) · [수치와 입력별 곡선](../runs/direct/contour/metrics.json) · [원본 예측과 평균형의 비교](../runs/direct/contour/ablation.json)

Gabby의 학습·검증에서 제외한 16개 설정 32장의 14개 **비율 예측** 평균 절대오차는 학습 평균 0.05028, 이미지별 예측 0.01453, 다른 설정의 예측으로 순환 교체하면 0.07450이었다. 같은 리그의 새 설정을 측정했다.

**최종 메시**는 학습 때 사용한 정점 최댓값과 별도로 삼각형 에지와 수평면의 교점으로 측정했다. 턱에서 눈까지를 1로 둔 높이 0.035~1.25에서 47개 단면을 자른다. 각 단면에서 앞쪽 절반의 가로 너비를 귀를 포함한 전체 너비로 나누고, 원본과의 절대 차이를 평균한다. 아래 값은 전체 너비를 기준으로 한 오차다. 화면상 유사도나 3D 표면 전체의 오차로 해석할 수 없다.

|원본|출력 / 시도|이전 너비 오차|수정 너비 오차|개선된 입력|
|---|---:|---:|---:|---:|
|Gabby 별도 설정|31 / 32|16.17%|7.13%|31|
|Inspector 계보 제외|7 / 7|17.23%|8.77%|7|
|Blender-chan 외부 평가|3 / 3|8.39%|5.92%|3|
|Komachi 기준 원본|7 / 9|1.66%|1.15%|6|

입력 48장은 네 캐릭터의 여러 시점과 설정이다. [시도별 결과](../runs/direct/contour/audit.json)에서 Komachi ±64도와 Gabby 한 장은 이전과 동일하게 눈·입 근거 부족으로 거부했다. Komachi −18도는 0.43%에서 0.58%로 악화됐다. Inspector에서 눈과 턱 사이 높이 비율의 오차가 0.0975에서 0.1717로 늘었다. 조립 알고리즘을 개발하면서 이 검사 사례들의 렌더와 수치를 확인했으므로 최종 성능을 평가하려면 추가 미공개 원본이 필요하다.

[대조 실험](../total_head/direct/contour_ablation.py)에서 다른 이미지 조건은 유지하고 새 비율 14개만 Gabby의 학습 평균으로 바꿨다. 31장 중 10장에서만 이미지별 예측의 최종 너비 오차가 더 작았다. 평균형 6.84%, 이미지별 예측 7.13%였다. 눈과 턱 사이 높이 오차는 0.2443에서 0.2274, 귀 중심 위치 오차는 0.0419에서 0.0275로 줄었다. 기존 리그 대비 개선에는 변형 함수 변경과 새 학습이 모두 포함된다. 예측한 비율을 제어망에서 재현하는 정확도는 더 개선해야 한다.

## 리그와 배포본 검증

- [4,848개 표정](../runs/direct/contour/after.json)에서 피부 자체 교차, 면 방향 반전, 치열과 내벽·혀 사이 교차가 검출되지 않았다. [추가 1,536상태](../runs/direct/contour/eyes.json)에서 눈 주변 오브젝트끼리 또는 피부와의 교차는 검출되지 않았다. 속눈썹과 하이라이트 내부 겹침은 남아 있다. 이전 눈 틈은 이번 실험에서 별도로 측정하지 않았다.
- 연결본 네 개의 표정 키, 면, UV가 저장 전과 일치했다. 분리본마다 76조합에서 경계 틈과 법선 차이는 0이었다. 전체 삼각형 환산은 13,290~13,402개이며 피부에 삼각형 208개가 있다. 새 두피·목 쿼드의 가장 긴 에지와 짧은 에지의 비가 최대 10.60으로 일부 면이 여전히 길다.
- [독립 추론](../runs/direct/contour/isolated.json)에서 계산 스레드 수를 검증과 동일하게 2로 고정했다. 4개로 실행했을 때 오른쪽 흰자 깊이에 최대 0.000065 차이가 있었다. 최종 ZIP에서 Blender-chan 정면으로 재생성한 좌표 차이 최댓값은 1.20×10⁻⁷ 미만이었다. [독립 출력의 표정 검사](../runs/direct/contour/cold.json)는 위 합계에 포함하지 않았다.
- 볼과 관자놀이의 굴곡, 옆모습의 뾰족한 코·턱, 기준 캐릭터의 눈매가 남아 있다. 입력의 색상과 헤어는 복원하지 않는다. 렌더는 표시용 피부와 Komachi의 원작 눈 색상 맵을 사용한다. 상용 납품 품질은 아직 충족하지 못했다.

## 저장소에서 재현

[기존 구강 단계](direct_oral.md)의 실행 결과와 학습·평가 원본 및 특징 캐시가 필요하다. 단일 이미지 실행 ZIP에는 이 자료를 넣지 않았다.

~~~powershell
$env:OPENBLAS_NUM_THREADS="2"
$env:OMP_NUM_THREADS="2"
& $py tools/direct.py fit_contour
& $py tools/direct.py contour_audit
& $py tools/direct.py contour_metrics
& $py tools/direct.py contour_ablation
$dirs = @("runs/direct/contour/gabby_230","runs/direct/contour/amarillo_front","runs/direct/contour/inspector_0","runs/direct/contour/source_0")
$opts = @("-b","-t","4","--factory-startup","--disable-autoexec","--python-exit-code","1")
& $bl @opts -P tools/direct_blend.py -- @dirs
& $bl @opts -P tools/direct_parts.py -- --preview @dirs
& $bl @opts -P tools/direct_contour_views.py -- @dirs
& $bl @opts -P tools/direct_oral_contacts.py -- --contour
& $bl @opts -P tools/direct_oral_contacts.py -- --contour --eyes
& $py tools/direct_anime_bundle.py --contour --verify
& $bl @opts -P tools/direct_oral_contacts.py -- --contour --cold
& $py tools/direct_contour_report.py
~~~
