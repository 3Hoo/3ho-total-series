# TotalHead Direct · 얼굴 단면 예측과 조립

[입력·이전·수정 렌더 비교와 너비 곡선](../runs/direct/profile_fit/review.html) · [실행 ZIP](../runs/direct/dental/TotalHead_profile.zip) · [검수 ZIP과 Blender 파일 8개](../runs/direct/dental/TotalHead_profile_review.zip)

## 이미지에서 리그 만들기

저장소의 models/total-head 또는 실행 ZIP을 푼 폴더에서 실행한다. $py는 Python 3.12, $bl은 Blender 5.2 실행 파일의 경로다. NumPy, SciPy, Pillow와 외부 인코더 DINOv2 ViT-L/14 reg4를 사용했다. TOTALHEAD_DINO_ROOT 아래 checkpoints/dinov2_vitl14_reg4_pretrain.pth를 준비한다. 해시는 ZIP의 README.txt에 있다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --profile --blender $bl --out runs/direct/profile_result
~~~

얼굴이 정면이나 약한 사선으로 보이고 두 눈과 입을 확인할 수 있는 이미지가 적합하다. runs/direct/profile_result/input이 이미 있으면 새 --out 경로를 쓴다. head.blend에는 연결된 피부와 눈·구강 레이어 등 메시 16개가 있다. parts.blend는 위·아래 눈꺼풀, 입술, 구강 내벽을 따로 편집할 수 있는 23개 부위와 경계 법선 전달용 숨긴 Rig.Welded를 포함한다. Scene Custom Properties에서 눈 감기, 턱 열기, 미소, 시선, 눈썹 등 11개 채널을 조절한다. 목 밑에는 몸체 연결용 32정점 경계가 있다. 기존 리그는 --contour로 실행할 수 있다.

## 학습 신호와 조립 방식

[이전 단계](direct_contour.md)에서는 이미지로부터 예측한 비율의 오차가 작아져도 최종 얼굴 너비가 학습 평균보다 덜 정확했다. 이번에는 원본 메시와 출력 메시 양쪽에서 단면과 에지의 교점을 구한다.

1. [학습](../total_head/direct/fit_profile.py)에는 이전과 같은 승인된 6개 계보의 296장, 원본·설정 126개를 사용했다. 별도로 Inspector를 제외한 289장으로도 훈련했다. Coloso와 외부 평가용 Blender-chan은 학습에서 제외했다. 얼굴 원본은 [小倉小町 by keiichiisozaki](https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c), 후두부 대응점은 [Gabby, Blender Studio](https://studio.blender.org/characters/gabby/v3/)다. 두 원본은 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)이다. 계보별 출처는 CREDITS.txt와 [학습 기록](../runs/direct/profile_fit/six/training.json)에 있다.
2. 눈에서 턱까지의 높이를 1로 두고 턱 위 0.04~1.30 범위의 33개 수평면에서 앞쪽 피부 에지와의 교점을 찾는다. 좌우 최외곽 교점 사이 거리를 귀를 포함한 전체 너비로 나눈다. 눈에서 턱까지의 높이를 귀를 포함한 반폭으로 나눈 값도 학습한다. 목·어깨를 제외하는 깊이 기준은 계보마다 지정했다. 정면 윤곽의 근사치로, 근육이나 조직 두께를 뜻하지 않는다.
3. 기존 DINOv2 중간 특징 32,768개에서 34개 값을 릿지 회귀로 예측한다. 표본 가중치는 계보별 장수의 −0.72승이다. Gabby의 두 시점을 같은 분할에 유지했다. 96개 학습 설정, 16개 검증 설정, 16개 시험 설정을 썼다. 정규화 강도는 4개 후보 중 두 모델 모두 0.03을 선택했다. [얼굴 보정과 두피 루프의 기존 강화학습 정책](direct_cranial.md)은 유지했다. 새 단면 예측은 지도학습이다. 이 단계에는 H100을 사용하지 않았다.
4. [조립](../total_head/direct/profile_fit.py)은 각 교점에 대한 가로 변위의 영향을 선형식으로 계산한다. 3차 B 스플라인의 계수와 인접 계수의 이차 차분을 작게 유지하면서 단면 오차를 줄인다. 외곽 에지를 세 번 다시 선택해 푼다. 같은 변형장을 모든 표정 키에 적용하며 입·눈 주변과 귀 뒤의 변위를 줄인다. 세로 배율은 눈높이를 중심으로 0.925~1.20 범위에서 조절한다.
5. [Laplacian Surface Editing](https://www.cs.tau.ac.il/~dcor/articles/2004/Laplacian-Surface-Editing.pdf)에서 원본의 국소 형태를 유지하는 접근을 참고했다. [피부 보정 코드](../total_head/direct/fair.py)는 원본과의 좌표 차이와 스플라인 기저에 같은 7회 반복 필터를 적용한다. 원작 에지 길이의 역수로 가중하고 눈꺼풀과 입술 및 구강 내벽은 고정한다. 이 처리는 단면 보정 강도와 별개로 모든 입력에 적용한다.
6. 입력 특징과 각 학습 계보의 중심 사이 코사인 유사도의 최댓값으로 추가 변형의 강도를 정한다. 다른 계보 점수의 97.5백분위부터 자기 표본을 뺀 같은 계보 점수의 10백분위까지 부드럽게 보간한다. 같은 설정의 다른 시점은 남아 있어 독립적인 신뢰 확률로 쓸 수 없다. 실제 강도의 평균은 Gabby 97.01%, Inspector 4.14%, Blender-chan 0.08%, Komachi 100%였다. 새 캐릭터에 대한 추가 변형은 제한적이다.

## 최종 메시 평가

[단면별 원본과 출력](../runs/direct/profile_fit/metrics.json) · [입력별 거부와 면적 검사](../runs/direct/profile_fit/audit.json) · [대조 실험](../runs/direct/profile_fit/ablation.json) · [표면 측정](../runs/direct/profile_fit/surface.json)

시험용 Gabby 설정 16개의 32장에 대한 단면 및 높이 예측 평균 절대오차는 0.01277이었다. 학습 평균은 0.04399, 다른 설정의 예측을 대입하면 0.06268이었다. 아래 표는 조립한 최종 메시의 결과다. 이전 단계와 같은 평가용 47개 높이에서 너비 비율의 절대 차이를 평균했다. 각 높이에서 귀를 포함한 전체 너비를 기준으로 한다.

|원본|출력 / 시도|이전 너비 오차|수정 너비 오차|개선된 입력|
|---|---:|---:|---:|---:|
|Gabby 새 설정|31 / 32|7.13%|2.90%|31|
|Inspector 계보 제외|7 / 7|8.77%|8.94%|1|
|Blender-chan 외부 평가|3 / 3|5.92%|5.51%|3|
|Komachi 기준 원본|7 / 9|1.15%|0.78%|4|

- [대조 코드](../total_head/direct/profile_ablation.py)는 Gabby에서 나머지 리그와 이미지별 보정 강도를 고정하고 새 34개 값만 바꾼다. 같은 설정의 예측을 쓰면 2.90%, Gabby 학습 평균을 넣으면 4.18%, 다른 설정으로 순환 교체하면 5.10%였다. 31장 중 30장에서 해당 이미지의 예측이 평균보다 정확했다. 이전 단계 대조는 그 단계의 14개 값을 교체했으므로 이번 대조와 조건이 다르다.
- Gabby에서 눈과 턱 사이 높이 비율 오차는 0.2274에서 0.0594로 줄었지만 귀 중심 오차는 0.0275에서 0.0366으로 늘었다. Komachi의 높이 비율 오차도 0.0011에서 0.0311로 늘었다. Inspector는 너비 오차가 악화됐다. 평가 입력은 네 캐릭터의 여러 시점과 설정이다. 개발 중 동일한 사례의 수치와 렌더를 보며 변형장을 조정했다. 새로운 캐릭터 전반의 성능은 입증하지 못했다.
- [같은 외부 피부 에지 680개](../tools/direct_profile_surface.py)에서 인접 면의 법선 각도를 비교했다. Gabby의 입력별 95백분위 평균은 22.41°에서 19.18°로 줄었고 99백분위 평균은 38.98°에서 43.05°로 늘었다. 일부 턱선과 관자놀이가 여전히 꺾인다. 두피와 목 쿼드의 긴 에지와 짧은 에지 비율은 최대 11.49였다.

## 검증 범위와 남은 문제

[기본·혼합 4,848상태](../runs/direct/profile_fit/after.json)에서 피부 자체와 치열·혀·내벽 사이의 검사 대상 교차, 면 반전이 검출되지 않았다. [눈 주변 추가 1,536상태](../runs/direct/profile_fit/eyes.json)에서 피부와 눈 주변 오브젝트 사이 교차는 검출되지 않았다. 속눈썹과 하이라이트 내부 겹침은 남아 있다. [구강의 연속 제어 범위 검사](direct_oral.md)는 새 좌표에서 다시 수행했다. 세분화나 삼각분할을 바꾸면 재검사가 필요하다.

[실행 ZIP 재현](../runs/direct/profile_fit/isolated.json)은 Blender-chan 입력에서 좌표 차이 최댓값 1.79×10⁻⁷ 미만이었다. [추가 Gabby 재현](../runs/direct/profile_fit/replication.json)은 원본 이미지를 양쪽에서 새로 인코딩하면 저장소와 ZIP의 좌표가 일치했다. 기존 특징 캐시를 사용한 검수본과는 좌표 차이가 평균 0.000273, 최대 0.001670이었다. 면 연결·UV·눈꺼풀 배열은 일치했다. [Blender-chan](../runs/direct/profile_fit/cold.json)과 [Gabby](../runs/direct/profile_fit/replication_contacts.json)의 별도 133상태 검사는 위 합계에 넣지 않았다.

출력은 삼각형 환산 13,290~13,402개이며 피부에 삼각형 208개가 남는다. 원작에 치우친 눈매와 코, 뾰족한 옆모습과 두피·귀 조립의 굴곡을 더 다듬어야 한다. 입력의 헤어와 색상은 생성하지 않는다. 비교 화면은 원작 눈 색상 맵과 검수용 피부 재질을 사용했다. 상용 납품 기준 충족은 확인되지 않았다.

## 저장소에서 재현

[이전 단계](direct_contour.md)의 승인된 원본·특징·학습 결과와 평가 자료가 필요하다. 실행 ZIP만 사용하는 경우는 첫 절의 명령 하나로 추론한다.

~~~powershell
$env:OPENBLAS_NUM_THREADS="2"
$env:OMP_NUM_THREADS="2"
& $py tools/direct.py fit_profile
& $py tools/direct.py profile_audit
& $py tools/direct.py profile_metrics
& $py tools/direct.py profile_ablation
& $py tools/direct_profile_surface.py
$dirs=@("runs/direct/profile_fit/gabby_230","runs/direct/profile_fit/inspector_0","runs/direct/profile_fit/amarillo_front","runs/direct/profile_fit/source_0")
$opts=@("-b","-t","4","--factory-startup","--disable-autoexec","--python-exit-code","1")
& $bl @opts -P tools/direct_blend.py -- @dirs
& $bl @opts -P tools/direct_parts.py -- --preview @dirs
& $bl @opts -P tools/direct_contour_views.py -- @dirs
& $bl @opts -P tools/direct_oral_contacts.py -- --profile
& $bl @opts -P tools/direct_oral_contacts.py -- --profile --eyes
& $py tools/direct_anime_bundle.py --profile --verify
& $bl @opts -P tools/direct_oral_contacts.py -- --profile --cold
& $py tools/direct_profile_replay.py
& $bl @opts -P tools/direct_oral_contacts.py -- --profile --cold --replication
& $py tools/direct_contour_report.py --profile
~~~
