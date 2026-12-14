# TotalHead Direct · 얼굴 너비 기준 눈 간격과 크기 학습

[시점별 비교와 지표](../runs/direct/orbital/review.html) · [실행 ZIP](../runs/direct/dental/TotalHead_orbital.zip) · [검수 ZIP과 Blender 파일 8개](../runs/direct/dental/TotalHead_orbital_review.zip)

## 이미지 한 장에서 실행

실행 ZIP을 푼 폴더 또는 models/total-head에서 실행한다. $py와 $bl에 Python 3.12와 Blender 5.2 실행 경로를 지정한다. Python에는 NumPy, SciPy, Pillow가 필요하다. DINOv2 ViT-L/14 reg4 가중치는 ZIP 외부에 있으며 TOTALHEAD_DINO_ROOT 아래 checkpoints/dinov2_vitl14_reg4_pretrain.pth에서 읽는다. SHA-256은 ZIP의 README.txt에 있다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --orbital --blender $bl --out runs/direct/orbital_result
~~~

눈과 입을 볼 수 있는 정면 또는 약한 사선의 얼굴을 권한다. 실행할 때마다 새 출력 경로를 사용한다. runs/direct/orbital_result/input에 연속 피부를 유지한 head.blend와 23개 편집 부위의 parts.blend를 저장한다. 눈썹, 위아래 눈꺼풀과 속눈썹, 흰자, 홍채, 하이라이트, 입술, 구강 내벽, 치열, 혀 등을 분리했다. 숨긴 Rig.Welded는 경계 법선 전달에 사용한다. Scene Custom Properties에서 Blink_L, Blink_R, JawOpen 등 11개 제어 값을 0~1로 바꿀 수 있다. 이전 모델은 --canthus로 선택한다.

## 모델과 학습 함수

[다층 얼굴과 이미지 특징](direct_anime.md), [뒤통수 루프의 RLOO 정책](direct_cranial.md), [구강 리그](direct_oral.md), [얼굴 단면](direct_profile.md), [눈매 예측](direct_aperture.md), [속눈썹 뿌리 연결과 눈꺼풀 두께](direct_canthus.md)를 이어서 사용한다. 이번에 학습한 부분은 얼굴 너비를 기준으로 눈의 위치와 크기를 예측하는 회귀 모델이다. 기존 강화학습 정책과 이미지 인코더의 파라미터는 고정했다.

[훈련 코드](../total_head/direct/fit_orbital.py)는 허가된 원본의 정준 정면에서 피부와 속눈썹에 가리지 않은 눈 영역을 960×960으로 계산한다. 좌우 눈의 중심 간격, 눈 한쪽의 가로와 세로 크기를 머리 너비로 나눈 세 값이 학습 표적이다. 너비는 귀 쪽 피부의 최대 좌우 거리로 근사한다. 크기는 투영 영역의 가로 표준편차와 기울기를 제거한 세로 표준편차에 각각 4를 곱해 측정한다. 이는 눈 양끝을 잰 거리와 다르다.

학습 함수는 이미지 특징 X와 위 표적 Y의 가중 제곱오차에 행렬 W의 제곱합 규제를 더한다. 계보별 표본 수를 n이라 하면 각 이미지의 가중치는 n의 −0.72승이다. [전체 6개 계보 296장](../runs/direct/orbital/six/training.json), [Inspector 제외 289장](../runs/direct/orbital/without_inspector/training.json)을 각각 학습했다. Gabby는 설정 96개로 훈련하고 16개로 검증해 두 모델 모두 릿지 계수 0.003을 선택했다. 별도 설정 16개는 시험에만 사용했다. 같은 설정의 두 시점을 한 분할에 뒀다.

[출력 조립](../total_head/direct/orbital.py)은 속눈썹 뿌리에서 멀어질수록 원래 가닥의 위치와 동작을 복원한다. 연결된 눈매를 다시 측정하고 이미지 특징의 계보 유사도에 따라 새 회귀와 앞 단계의 검출 결과를 혼합한다. 신뢰도가 낮으면 눈 간격의 이동을 제한한다. 눈꺼풀과 안쪽 레이어에 동일한 변형을 주고 볼과 관자놀이의 변위는 원래 에지 길이에 역비례하는 가중치로 45회 평활화한다. 피부 경계와 입술, 구강 내벽은 평활화 대상에서 뺀다.

눈을 감는 동안 윗속눈썹 삼각형의 투영 면적이 가장 작아지는 시점을 계산하고, 필요한 경우 감은 표정의 정점을 면적 기울기 방향으로 옮긴다. 눈과 입의 기존 검사 외에도 구강 내벽과 외부 피부가 선형 표정 조합에서 겹치는지 확인한다. 47개 입력에 변형 강도 1을 적용했고 inspector_5는 면적 제약으로 0.1을 적용했다. 모든 입력에 속눈썹 끝 복원을 적용했다. head.json의 orbital에는 예측값, 초기 측정값, 변형 계수, 적용 강도, 내벽 검사가 있다. canthus의 white와 margin 값은 추가 변형 전 단계에서 측정된 값이다.

## 결과와 한계

[회귀 시험과 출력 오차](../runs/direct/orbital/frames.json) · [정면 윤곽](../runs/direct/orbital/metrics.json) · [분리본 예시](../runs/direct/orbital/gabby_230/parts.blend)

원본의 정면 눈 노출 영역과 생성 결과를 깊이 버퍼로 비교했다. IoU는 두 눈의 중심과 간격을 정렬한 뒤 겹친 면적을 전체 합집합 면적으로 나눈 값이다. 비율 오차는 정렬 없이 눈 간격과 가로·세로 크기를 머리 너비로 나눈 세 값의 평균 절대오차다. 뒤통수와 목까지 포함한 전체 얼굴의 유사도는 이 점수로 알 수 없다.

|입력|장수|이전 IoU|수정 IoU|이전 비율 오차|수정 비율 오차|
|---|---:|---:|---:|---:|---:|
|Blender-chan|3|82.27%|82.83%|0.01292|0.01338|
|Inspector 제외 모델|7|79.26%|79.86%|0.05000|0.05240|
|Gabby|31|63.85%|80.51%|0.04682|0.01363|
|Komachi|7|89.44%|92.20%|0.00731|0.00006|
|전체|48|70.98%|82.27%|0.03940|0.01729|

이전 51개 중 48개가 조립돼 같은 조건에서 비교했다. komachi_±64와 gabby_243은 이전 단계에서 거부됐다. 수정 후 IoU가 낮아진 입력은 gabby_225, gabby_247, gabby_253이다. 특히 gabby_225는 85.66%에서 80.83%로 하락했다. Blender-chan과 Inspector는 정렬 후 윤곽 일치도가 소폭 올랐지만 얼굴에서 차지하는 비율의 오차는 커졌다. 48장은 네 캐릭터의 다양한 시점과 설정이다. Komachi는 학습 원본이며 Gabby의 시험 설정과 외부 평가 입력도 개발 중 결과를 확인했다. 새 캐릭터 전반에 대한 독립 시험이 남아 있다.

- Gabby 시험 32장의 회귀 출력 평균 절대오차는 0.00901이었다. 학습 평균 대입은 0.02718, 두 시점을 묶어 다른 설정의 결과로 바꿨을 때는 0.04080이었다.
- 조립된 Gabby 31장에서 새 회귀의 예측만 학습 평균으로 교체했다. 이때 평균 IoU는 63.17%, 이미지별 예측에서는 80.51%였다. 29장에서 이미지별 예측이 높았다. 조립과 표정 제약은 양쪽에 동일하게 적용했다.
- [일반 표정 4,848상태](../runs/direct/orbital/eyes_regular.json), [극단 시선 1,536상태](../runs/direct/orbital/eyes.json), [입·피부 4,848상태](../runs/direct/orbital/after.json)에서 검사 항목의 위반은 0이었다. [눈꺼풀 안쪽 두께 면 검사](../runs/direct/orbital/grid.json)는 65단계 눈 감기와 가로·세로 7단계 시선을 조합한 152,880개 상태에서 홍채와 하이라이트 교차가 없었다. 같은 정점을 공유하는 삼각형 쌍은 자체 교차 검사에서 제외했다. 모든 파츠의 임의 조합, 세분화 후 형태까지 보증하지 않는다.
- [1024×1024 투영 4,752화면](../runs/direct/orbital/sweep.json)에서 눈가를 통해 피부 뒷면이 비친 화면이 324개에서 276개로 줄었다. 눈높이의 좌우 45°와 50°에서는 0개였다. 55°에서는 누적 53픽셀에서 55픽셀로 늘었다. 60°에서 수직 기울기를 더한 경우 한 화면 최대 184픽셀이 남았다. [512×512 눈 감기](../runs/direct/orbital/visibility.json)에서 정면과 좌우 25°의 노출은 열린 상태의 최대 0.1243%였다.
- [실행 ZIP으로 Blender-chan 추론](../runs/direct/orbital/isolated.json) 시 검수본과 최대 좌표 차이는 6.56×10⁻⁷ 이하였다. [Gabby 원본 재추론](../runs/direct/orbital/replication.json) 시 동일한 입력에서 저장소와 ZIP이 일치했고 캐시 기반 검수본과는 최대 0.001670 차이가 났다. 두 사례에서 면과 코너 UV, 눈꺼풀 가중치는 일치했다.
- 48개 모두 이전 면 연결, UV, 눈꺼풀 가중치를 유지했다. 네 연결본은 Blender에서 재개방해 표정 키와 면, UV까지 대조했다. 네 분리본은 각 76상태에서 경계 틈과 법선 차이가 0이었다. 삼각형 환산 13,376~13,488개이며 목 아래는 몸체 연결용으로 열려 있다.

비교 렌더는 Komachi의 원작 눈 색상 맵과 검수용 피부 재질을 사용한다. 헤어와 입력의 재질은 복원하지 않는다. 특히 눈·코·입의 세부 형태와 속눈썹 두께에 기준 리그의 특징이 강하게 남아 있다. 얼굴 외곽과 볼의 굴곡도 추가 검수가 필요하다. 상용 납품 품질은 아직 달성하지 못했다. 현 단계는 로컬에서 학습과 검증이 가능했고 H100은 사용하지 않았다.

## 저장소에서 재현

[이전 단계](direct_canthus.md)의 원본과 특징 캐시, 검수용 리그, 학습 결과를 사용한다. 실행 ZIP은 추론 전용이다. 지표와 검수 페이지 생성에는 Numba와 OpenCV도 필요하다.

~~~powershell
& $py tools/direct.py fit_orbital
& $py tools/direct.py orbital_audit
$dirs = 'inspector_0','amarillo_front','gabby_230','source_0' | ForEach-Object { "runs/direct/orbital/$_" }
$opts = '-b','--factory-startup','--disable-autoexec','--python-exit-code','1'
& $bl @opts -P tools/direct_blend.py -- @dirs
& $bl @opts -P tools/direct_parts.py -- --preview @dirs
& $bl @opts -P tools/direct_canthus_views.py -- @dirs
& $bl @opts -P tools/direct_oral_contacts.py -- --orbital
& $bl @opts -P tools/direct_oral_contacts.py -- --orbital --eyes
& $bl @opts -P tools/direct_oral_contacts.py -- --orbital --eyes --regular
& $bl @opts -P tools/direct_canthus_motion.py -- --orbital
& $py tools/direct.py orbital_metrics
& $py tools/direct_canthus_sweep.py --orbital
& $py tools/direct_ocular_visibility.py --orbital
& $py tools/direct_anime_bundle.py --orbital --verify
& $py tools/direct_profile_replay.py --orbital
& $bl @opts -P tools/direct_oral_contacts.py -- --orbital --cold
& $bl @opts -P tools/direct_oral_contacts.py -- --orbital --cold --replication
& $py tools/direct_canthus_report.py --orbital
~~~
