# TotalHead Direct · 눈의 노출 크기와 기울기 학습

[표정 선택과 원본 눈 윤곽 비교](../runs/direct/aperture/review.html) · [실행 ZIP](../runs/direct/dental/TotalHead_aperture.zip) · [검수 ZIP과 Blender 8개](../runs/direct/dental/TotalHead_aperture_review.zip)

## 이미지 한 장에서 생성

실행 ZIP을 푼 폴더 또는 저장소의 models/total-head에서 실행한다. $py는 Python 3.12, $bl은 Blender 5.2 실행 파일의 경로다. NumPy, SciPy, Pillow가 필요하다. 외부 DINOv2 ViT-L/14 reg4 가중치는 TOTALHEAD_DINO_ROOT 아래 checkpoints/dinov2_vitl14_reg4_pretrain.pth를 사용한다. 해시는 ZIP의 README.txt에 있다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --aperture --blender $bl --out runs/direct/aperture_result
~~~

눈과 입이 보이는 정면이나 약한 사선의 입력을 권한다. 같은 이름으로 다시 실행할 때는 --out을 변경한다. 새 폴더 runs/direct/aperture_result/input에 피부를 연결한 head.blend와 23개 편집 부위의 parts.blend가 생성된다. 분리본은 위·아래 눈꺼풀과 속눈썹, 흰자, 홍채, 하이라이트, 눈썹, 입술, 구강 내벽, 치열과 혀를 포함한다. 법선 전달용 Rig.Welded는 숨긴 채 유지한다. Scene Custom Properties에서 11개 채널을 0~1로 조절한다. 목 아래에는 몸체 연결을 위한 경계가 있다. [이전 리그](direct_profile.md)는 --profile로 실행한다.

## 학습과 추론

[Lightweight Eye Capture Using a Parametric Model](https://studios.disneyresearch.com/wp-content/uploads/2019/03/Lightweight-Eye-Capture-Using-a-Parametric-Model.pdf)에서 관측 가능한 눈의 특징과 형상 파라미터를 연결하는 접근을 참고했다. 여기서는 다층 애니메풍 리그의 눈 노출 영역을 측정한다.

1. [원본에서 표적 추출](../total_head/direct/eye_targets.py) 시 정준 정면의 피부와 속눈썹, 흰자·홍채·하이라이트를 깊이 버퍼에 따로 투영한다. 원본에 독립 속눈썹 파츠가 없으면 피부만으로 가림을 판정한다. 화면 각 절반에서 가장 큰 눈 영역을 선택하고 바깥쪽을 향하도록 좌우 좌표를 정렬한다. 영역의 가로 표준편차 4배, 기울기를 뺀 세로 표준편차 4배를 양 눈 중심 간격으로 나눈다. 세 번째 값은 가로 위치에 대한 높이의 회귀 기울기다. 양쪽 측정값의 평균을 사용한다. 절대적인 눈꼬리 좌표나 눈의 실제 지름과는 다르다.
2. [전체 이미지 회귀](../total_head/direct/fit_aperture.py)는 DINOv2의 중간 특징 32,768개로 세 값을 예측한다. [전체 6개 계보 296장](../runs/direct/aperture/six/training.json)과 [Inspector 제외 289장](../runs/direct/aperture/without_inspector/training.json)에서 각각 학습했다. 계보별 표본 수의 −0.72승으로 가중했다. Gabby 96개 설정을 학습에, 별도 16개를 검증에 썼고 같은 설정 두 시점은 묶었다. 다섯 후보에서 두 모델 모두 릿지 계수 0.003을 선택했다.
3. [국소 검출기](../total_head/direct/eye_pixels.py)는 촬영 시점과 표정에 맞춰 투영한 눈의 노출 마스크를 사용한다. DINOv2 중간층의 24×24 위치마다 특징 1,024개와 편향으로 4×4 영역의 점유율을 예측해 96×96 지도를 얻는다. 캐릭터별 노출 면적과 장수의 차이를 줄이기 위해 점유율과 계보별 장수에 가중치를 둔다. 384×384 투영에서 학습한 선형 회귀다. 두 눈 후보의 크기와 좌우 간격이 불충분하면 이 추정치를 사용하지 않는다.
4. [조립](../total_head/direct/aperture.py) 시 이전 얼굴 단면 모델의 계보 유사도 기반 강도를 제곱해 전체 이미지 회귀에 적용하고 나머지 가중치는 국소 검출기에 준다. 국소 검출에 실패한 Gabby 12장에서는 기존 메시 측정값과 전체 이미지 회귀를 섞었다. 둘을 구분할 수 있도록 head.json의 aperture 항목에 회귀, 관측값, 적용 강도와 변환을 기록한다.
5. 눈 주변 피부·눈꺼풀·속눈썹에 공통 좌표 변환을 적용하고 눈에서 멀어질수록 변위를 줄인다. 흰자·홍채·하이라이트는 얇은 레이어 안에서 변형이 달라지지 않도록 하나의 아핀 변환으로 함께 옮긴다. 세로 기본 배율은 0.81~2.16, 가로는 0.965~1.14로 제한했다. 표정 범위의 면 방향과 [구강 접촉](direct_oral.md)을 재검사한다. 검사에 따라 Inspector 한 장은 강도를 55%, Gabby 한 장은 85%로 낮췄다. 눈 주변 BVH 검사는 일괄 평가에서 수행한다.
6. [얼굴 보정](direct_anime.md)과 [두피 루프](direct_cranial.md)의 기존 RLOO 정책은 유지했다. 이번 두 모델은 지도학습으로 훈련했고 H100을 쓰지 않았다. 승인된 기존 원본만 사용했으며 Coloso와 외부 평가용 Blender-chan은 훈련에서 제외했다. [小倉小町 by keiichiisozaki](https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c)와 [Gabby, Blender Studio](https://studio.blender.org/characters/gabby/v3/)는 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)이다. 나머지 계보도 실행 ZIP의 CREDITS.txt에 표기했다.

## 결과와 한계

[입력별 결과](../runs/direct/aperture/metrics.json) · [거부 기록](../runs/direct/aperture/audit.json) · [대조 실험](../runs/direct/aperture/ablation.json)

[평가 코드](../total_head/direct/aperture_metrics.py)는 960×960에서 원본 메시와 생성본의 중립 정면 눈 영역을 추출하고 양 눈 중심 간격과 위치를 맞춘다. 좌우를 따로 256×256 격자에 옮겨 두 눈의 교집합 면적을 합집합 면적으로 나눈다. 이 IoU는 노출 모양의 일치도다. 얼굴 안에서의 절대 위치, 전체 캐릭터 유사도나 토폴로지 품질을 측정하지 않는다.

|캐릭터|출력 / 시도|이전 IoU|수정 IoU|
|---|---:|---:|---:|
|Blender-chan 외부 평가|3 / 3|53.1%|83.1%|
|Inspector 계보 제외|7 / 7|71.6%|80.1%|
|Gabby 별도 설정|31 / 32|29.0%|65.0%|
|Komachi 기준 원본|7 / 9|88.9%|93.9%|

네 캐릭터의 여러 설정과 시점이다. 48개 출력 모두 이전보다 정면 IoU가 증가했다. 거부된 세 입력은 앞 단계와 동일하다. 학습·검증에서 분리한 Gabby 32장의 전체 이미지 회귀 평균 절대오차는 0.0414, 학습 평균은 0.1342, 다른 설정의 예측을 대입하면 0.2115였다. 개발 중 이 사례를 보면서 조립 방식을 조정했으므로 새 캐릭터 전반의 성능은 추가 원본에서 평가해야 한다.

[다른 조건을 고정한 비교](../total_head/direct/aperture_ablation.py)에서 국소 검출기를 끄고 전체 이미지 회귀만 쓰면 Inspector의 IoU는 59.5%, Blender-chan은 45.4%였다. Gabby에서 세 목표를 해당 계보 학습 평균으로 고정한 IoU는 65.9%로 이미지별 예측 65.0%보다 높았다. 이미지별 예측은 31장 중 12장에서만 평균형보다 좋았다. 세로로 긴 눈은 변형 제한으로 원본보다 덜 열려 보인다.

- [기본·혼합 4,848상태](../runs/direct/aperture/eyes_regular.json)와 [대각선 시선 1,536상태](../runs/direct/aperture/eyes.json)에서 눈 오브젝트 사이 또는 피부와의 교차, 흰자·홍채 자체 교차는 검출되지 않았다. 속눈썹과 하이라이트 내부에는 각각 상태당 96쌍과 4쌍이 남는다. [구강과 피부 검사](../runs/direct/aperture/after.json)는 4,848상태에서 수행했다. 같은 정점을 공유하는 삼각형끼리는 자체 교차에서 제외했다. 임의의 모든 중간 표정과 세분화 이후까지 보증하지 않는다.
- [가시성 검사](../runs/direct/aperture/visibility.json)는 512×512 정면과 좌우 25도에서 두 눈을 감았을 때 눈 노출 픽셀이 열린 상태의 최대 0.194% 남았다. 중립 정면과 좌우 25·35도에서 피부 뒷면 노출은 0이었다. 좌우 45도에서 이전 0개에서 6개 입력 누적 19개, 한 화면 최대 5개로 악화됐다. 55도에서 최대 10개에서 20개로 늘었다.
- [독립 실행](../runs/direct/aperture/isolated.json)에서 Blender-chan 원본으로 재추론한 좌표 차이 최댓값은 1.79×10⁻⁷ 미만이었다. [Gabby 재현](../runs/direct/aperture/replication.json)은 원본을 새로 인코딩하면 ZIP과 저장소가 일치했고, 저장된 특징을 쓴 검수본과는 최대 0.001670 차이가 있었다. 두 경우 면·UV·눈꺼풀 배열은 일치했다. 별도 [Blender-chan 검사](../runs/direct/aperture/cold.json)와 [Gabby 검사](../runs/direct/aperture/replication_contacts.json)는 위 합계에 넣지 않았다.
- 연결본 네 개에서 모든 표정 키와 면·코너 UV 일치를 확인했다. 분리본마다 76상태에서 경계 틈과 법선 차이는 0이었다. 삼각형 환산은 13,290~13,402개이며 피부에는 삼각형 208개가 남아 있다. 각진 윗눈매, 두꺼운 속눈썹, 원작의 코와 턱선이 남는다. 입력의 헤어와 색상은 생성하지 않는다. 비교 화면은 Komachi의 원작 눈 색상 맵과 검수용 피부 재질을 사용한다. 상용 납품 기준은 아직 충족하지 못했다.

## 재현

저장소에서 [이전 단계](direct_profile.md)의 원본과 특징 캐시, 학습 결과 및 평가 파일을 사용한다. 일괄 평가와 리포트에는 Numba와 OpenCV가 필요하다.

~~~powershell
$env:OPENBLAS_NUM_THREADS="2"
$env:OMP_NUM_THREADS="2"
& $py tools/direct.py fit_aperture
& $py tools/direct.py eye_pixels
& $py tools/direct.py aperture_audit
& $py tools/direct.py aperture_metrics
& $py tools/direct.py aperture_ablation
$dirs=@("runs/direct/aperture/amarillo_front","runs/direct/aperture/gabby_230","runs/direct/aperture/inspector_0","runs/direct/aperture/source_0")
$opts=@("-b","-t","4","--factory-startup","--disable-autoexec","--python-exit-code","1")
& $bl @opts -P tools/direct_blend.py -- @dirs
& $bl @opts -P tools/direct_parts.py -- --preview @dirs
& $bl @opts -P tools/direct_aperture_views.py -- @dirs
& $bl @opts -P tools/direct_oral_contacts.py -- --aperture
& $bl @opts -P tools/direct_oral_contacts.py -- --aperture --eyes
& $bl @opts -P tools/direct_oral_contacts.py -- --aperture --eyes --regular
& $py tools/direct_ocular_visibility.py --aperture
& $py tools/direct_anime_bundle.py --aperture --verify
& $bl @opts -P tools/direct_oral_contacts.py -- --aperture --cold
& $py tools/direct_profile_replay.py --aperture
& $bl @opts -P tools/direct_oral_contacts.py -- --aperture --cold --replication
& $py tools/direct_aperture_report.py
~~~
