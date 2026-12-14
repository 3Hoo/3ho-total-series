# TotalHead Direct · 애니메풍 헤드의 뒤통수와 목 연결

[실제 Blender 비교 페이지](../runs/direct/cranial/review.html) · [실행 ZIP](../runs/direct/dental/TotalHead_cranial.zip) · [검수 ZIP과 Blender 파일 8개](../runs/direct/dental/TotalHead_cranial_review.zip)

## 사용

실행 ZIP을 푼 폴더 또는 저장소의 models/total-head에서 아래처럼 실행한다. 기존 [다층 눈 모듈](direct_anime.md)의 설치 환경을 쓴다. 이 PC에서는 Python 3.12, NumPy, SciPy, Pillow, Blender 5.2와 외부 DINOv2 ViT-L/14 reg4 가중치를 사용했다. 다른 PC에서는 TOTALHEAD_DINO_ROOT 아래 checkpoints/dinov2_vitl14_reg4_pretrain.pth를 준비한다. 가중치 SHA-256은 README.txt에 있다. Blender 경로는 BLENDER_EXE 또는 --blender로 지정할 수 있다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --cranial --out runs/direct/cranial_result
~~~

출력 폴더 runs/direct/cranial_result/input이 이미 있으면 다른 경로를 쓴다. head.blend는 연결 피부 리그, parts.blend는 21개 편집 부위와 법선 전달용 숨긴 Rig.Welded로 구성된다. Scene Custom Properties의 11개 표정 값은 0~1 범위다. 원래 얼굴과 눈의 코너 UV는 유지했다. 새 두피와 목은 UDIM 1002에 별도 차트로 배치했다. 목 아래의 32개 정점은 몸체에 연결하는 경계로 남겼다. head.json의 cranial.neck_socket에서 정점 순서를 확인할 수 있다. 곡면의 홍채, 눈썹, 하이라이트, 속눈썹, 입술·혀·치열 등을 분리했다. 헤어와 입력의 원래 색상·재질을 복원하지 않는다. --anime는 기존 뒷면이 열린 얼굴 모듈이다.

## 모델과 학습

1. [데이터와 학습 함수](../total_head/direct/cranial_fit.py)는 [Komachi](https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c) by keiichiisozaki의 56개 두피 경계 정점, 32개 목 경계 정점을 복원한다. 같은 원작의 몸체와 대응하는 목 정점 32개를 검사한 후 연결된 세 줄 96쿼드를 사용했다. 좌우가 겹치던 원본 목 UV는 뒤쪽 한 곳을 잘라 다시 펼쳤다.
2. [Gabby (Settlers), Blender Studio](https://studio.blender.org/characters/gabby/v3/)의 실제 스킨에서 449개 대응 위치를 원본 삼각형 인덱스와 무게중심 좌표로 기록했다. 두 원본은 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)이다. 앞선 실험과 같은 출처·검수 기록과 훈련 분할을 사용했다. Coloso 자료와 외부 평가용 Blender-chan은 학습에 넣지 않았다.
3. 56개 경계와 내부 393점의 두피 차트를 사용했다. [템플릿 기반 쿼드 구성 연구](https://www.sciencedirect.com/science/article/pii/S009784931100063X)를 참고해 경계 방향에 맞춘 쿼드 연결을 정하고 이산 조화 가중치를 구했다. [추론](../total_head/direct/cranial.py)에서는 이미지별로 예측한 Gabby 두피에서 경계로 설명되는 성분을 빼고 나머지 변위를 새 얼굴의 경계 좌표에 더한다. 귀 뒤의 접힌 부분을 제외하고 접선 방향을 보정했다. 목은 얼굴과 같은 공간 변환을 적용하고 원본의 세 줄을 따라 에지 간격을 재분배했다. 턱 움직임은 아래로 갈수록 감쇠해 마지막 줄에서 0이다.
4. [학습 지표](../runs/direct/cranial/training.json)의 주성분 12개는 Gabby의 96개 학습 설정에서 구했다. 각 설정 두 시점을 같은 분할로 둬서 학습·검증·시험이 각각 192·32·32장이다. DINOv2 특징에서 주성분 계수를 예측하는 릿지 회귀의 규제 강도는 검증으로 선택했다. 시험용 설정 16개에서 내부 393점의 평균 거리 오차는 기준 길이 2로 나눠 평균 형상 3.34%, 이미지 조건부 0.93%, 다른 설정의 입력으로 순환 교체했을 때 4.82%다. 이 수치는 Gabby 내부의 대응점 예측을 측정한다. 새 인물의 후두부 복원 오차와는 구별해야 한다.
5. [루프 정책](../total_head/direct/crown_policy.py)은 4개 띠에 대해 중간점 근사 오차 감소와 에지 비율 변화, 추가 56쿼드 비용을 비교한다. 실제 스킨에서 따로 표본화한 중간점을 보상에 사용했다. 띠마다 표준화한 관측 8개와 편향으로 이진 정책을 학습한다. 지도학습 300스텝 후 96표본, 표본당 행동 8개와 나머지 7개의 평균 보상을 기준으로 RLOO 500스텝을 실행했다. 선택된 띠에는 에르미트 중간점으로 한 줄씩 최대 두 줄을 삽입한다. [검증용 이미지에서 추론한 형상 기준](../runs/direct/cranial/policy.json)으로 지도학습 평균 보상 0.3634, 강화학습 후 0.3701이어서 후자를 탑재했다. 시험 보상은 지도학습 0.3993, 강화학습 0.3960, 훈련 평균으로 고정 두 줄을 선택하면 0.3710이다. 강화학습이 지도학습보다 일관되게 좋다는 근거는 없다. 같은 시험 설정 두 시점의 선택이 16쌍 중 1쌍에서 달랐다.

## 검증 범위

[입력별 검사](../runs/direct/cranial/audit.json) · [표정별 검사](../runs/direct/cranial/contacts.json) · [후면 지표](../runs/direct/cranial/metrics.json) · [독립 압축 해제](../runs/direct/cranial/isolated.json)

|입력|출력 / 시도|두피 루프 추가|
|---|---:|---|
|배제 모델로 본 Inspector|7 / 7|모두 두 줄|
|외부 평가 Blender-chan|3 / 3|모두 두 줄|
|Komachi 학습 시점과 ±64도|7 / 9|모두 두 줄|
|Gabby 별도 리그 설정|31 / 32|한 줄 8장, 두 줄 23장|

Komachi 양쪽 64도와 Gabby 한 장은 눈 또는 입의 근거가 부족해 거부했다. 정면·약한 사선에서 사용하는 편이 좋다. 출력 48개는 인물 4명의 여러 설정과 시점이다. 피부 쿼드 2,756~2,812개, 피부 삼각형 208개, 전체 삼각형 환산 13,290~13,402개다. 연결본 피부는 단일 연결 성분이고 눈 둘레 28개씩과 목 아래 32개만 열린다. 원래 얼굴의 면 인덱스와 코너 UV를 대조했다. 4개 연결본은 모든 키를 다시 읽어 정점 일치를 확인했고 분리본은 각각 76조합에서 경계 틈·법선 차이 0과 UV 일치를 확인했다. ZIP을 별도 폴더에 풀어 Blender-chan 정면으로 다시 실행한 경우 최대 좌표 차이는 5.97×10⁻⁷ 미만이었다.

Blender-chan 세 시점에서 같은 좌표의 결과에서 뒤통수와 목의 추가 면을 제외한 경우와 포함한 경우를 비교했다. 측면 실루엣 IoU는 40.55%에서 85.22%로, Gabby 31장에서는 40.08%에서 77.50%로 올랐다. 후면 겹침은 기준 후면 중 예측과 겹친 픽셀 비율이고 후면 오차는 이 교집합에서만 계산한다. 후면이 없던 결과와의 비교이므로 이 차이를 곧바로 인물 재현도의 개선으로 해석할 수 없다.

첫 검사에서 Gabby 입력 하나의 혼합 표정 두 곳에서 입술 삼각형이 뒤집혔다. [연속 제어 검사](../total_head/direct/rig_bound.py)는 삼각형 두 에지의 외적을 중립 법선에 투영해 제어값의 2차식으로 본다. 서로 겹치지 않는 제어 그룹인지 먼저 확인한 뒤 구간 꼭짓점 보간에서 대각 2차항의 최대 오차를 뺀다. 보수적 하한이 작으면 한 제어는 극값을 직접 확인하고 여러 제어는 각 구간을 반으로 나눠 다시 검사한다. 적용한 표정 값은 선형 혼합의 0~1이다. 해당 입력 하나에서만 미소 변위를 80%로 줄였고 최소 투영 면적 하한은 중립 대비 약 0.355%다. 수치 하한이며 서로 다른 면 사이의 접촉을 보장하지 않는다.

별도 Blender BVH 표본 검사에서 48개 × 101상태의 피부 자체 교차와 삼각형 방향 반전, 혀와 치열 교차는 검출되지 않았다. 흰자와 피부의 교차 삼각형 쌍은 67,953건, 치아와 구강 내벽은 112,520건 남았다. 상태마다 반복 집계하며 피부 자체 교차에서는 정점을 공유하는 삼각형을 제외했다. 귀 뒤 접힘, 각진 이마, 눈·턱선의 원작 편향, 목 부근의 긴 쿼드가 남아 있다. 특히 Gabby 일부 설정에서는 새 쿼드 한 면의 긴 에지와 짧은 에지 비율이 10.7을 넘었다. 아직 상용 납품 수준이 아니다. 현 규모의 추가 학습에는 H100을 사용하지 않았다.

## 재현

원본과 기존 다층 눈 학습·검증 자료가 준비된 저장소에서 실행한다. 마지막 검수 경로는 한 줄 추가를 선택한 첫 번째 Gabby 예시다.

~~~powershell
$env:OPENBLAS_NUM_THREADS = "2"
$env:OMP_NUM_THREADS = "2"
& $py tools/direct.py cranial_fit
& $py tools/direct.py crown_policy
& $py tools/direct.py cranial_audit
& $py tools/direct.py cranial_metrics
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_cranial_check.py
$dirs = @("runs/direct/cranial/inspector_0", "runs/direct/cranial/source_0", "runs/direct/cranial/amarillo_front", "runs/direct/cranial/gabby_230")
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- @dirs
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_parts.py -- --preview @dirs
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_cranial_views.py -- @dirs
& $py tools/direct_anime_bundle.py --cranial --verify
& $py tools/direct_cranial_report.py
~~~
