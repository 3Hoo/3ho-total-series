# TotalHead Direct · 눈썹 곡선과 이마 움직임

[표정 전환과 눈썹 윤곽 비교](../runs/direct/brow/review.html) · [실행 ZIP](../runs/direct/dental/TotalHead_brow.zip) · [Blender 파일 8개와 검수 기록](../runs/direct/dental/TotalHead_brow_review.zip)

## 로컬 추론

실행 ZIP을 푼 폴더 또는 models/total-head에서 아래처럼 실행한다. $py는 Python 3.12, $bl은 Blender 5.2 실행 경로다. NumPy, SciPy, Pillow를 사용했다. DINOv2 ViT-L/14 reg4 외부 가중치는 TOTALHEAD_DINO_ROOT 아래 checkpoints/dinov2_vitl14_reg4_pretrain.pth를 사용한다. 해시는 실행 ZIP의 README.txt에 있다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --brow --blender $bl --out runs/direct/brow_result
~~~

눈썹과 눈, 입이 보이는 정면이나 약한 사선의 정사각형 이미지를 권한다. 매번 새 출력 경로를 쓴다. runs/direct/brow_result/input의 head.blend는 피부가 연결된 리그, parts.blend는 위아래 눈꺼풀과 속눈썹, 흰자, 홍채, 하이라이트, 눈썹, 입술, 구강 내벽, 치열, 혀 등 23개 편집 부위를 담는다. 분리본에서 경계 법선을 전달하는 숨긴 Rig.Welded를 유지한다. Scene Custom Properties에서 BrowUp_L/R과 Blink_L/R 등 11개 표정을 0~1로 조절한다. 이전 모델은 --sagittal로 실행한다.

## 학습과 조립

[이전 얼굴 조립](direct_sagittal.md)과 [뒤통수 RLOO 정책](direct_cranial.md)은 고정하고 두 가지 지도학습을 추가했다.

- [원본 측정과 학습](../total_head/direct/fit_brow.py)에서 눈썹의 안쪽과 바깥쪽 X 좌표, 가로 길이의 4.5~95.5%를 같은 간격으로 나눈 15개 지점에서 중심의 높이와 세로 두께를 구한다. 좌우를 따로 예측해 출력이 64개다. 높이는 가려지지 않은 눈의 중심을 기준으로 계산하고 각 길이를 귀 쪽 피부의 반폭으로 나눈다. 면이 있는 눈썹은 투영된 삼각형 에지와 세로선의 교점을 사용한다. Einar는 원본 가닥 정점의 가로 백분위와 국소 높이 분포를 쓴다.
- [회귀 학습 함수](../total_head/direct/fit_orbital.py)는 DINOv2 이미지 특징에서 측정값으로 가는 가중 릿지 회귀다. 각 이미지에 같은 계보의 표본 수의 −0.72승을 가중치로 둔다. [전체 296장](../runs/direct/brow/six/training.json)과 [Inspector 제외 289장](../runs/direct/brow/without_inspector/training.json)을 별도로 학습했다. Gabby 설정 96개로 학습하고 별도 16개로 검증해 두 모델 모두 규제 강도 0.03을 택했다. 같은 설정의 두 시점은 같은 분할로 두었다.
- [국소 검출기](../total_head/direct/eye_pixels.py)는 촬영 카메라에 원본 눈썹을 투영하고 피부·눈·속눈썹 뒤로 가려진 부분을 걸러낸다. 384×384에서 4×4픽셀 단위의 점유율을 계산하고 이미지 특징의 24×24 위치마다 16개 값을 예측한다. [추론](../total_head/direct/brow.py)에서는 96×96 눈과 눈썹 반응 지도의 영역을 짝지어 눈썹 높이를 보정한다. 학습 계보와의 유사도가 낮으면 국소 검출과 기존 리그의 비중을 높인다.
- 원래 눈썹의 가운데 능선과 두 외곽선을 따라 곡선을 바꾸고 양 끝 삼각형을 쿼드로 전환한다. 각 눈썹이 정점 51개, 쿼드 32개다. 끝의 새 UV는 기존 삼각형 안에 배치했다. 얼굴 쪽이 열린 리본 구조다. 기존 분리 파츠와 목 아래의 연결 경계를 유지했다. 전체 삼각형 환산은 13,384~13,496개다.
- 48개 출력 모두 예측 곡선의 적용 강도가 1이었다. 위 속눈썹과의 수직 간격을 확보하기 위해 필요한 만큼 눈썹을 올렸다. 이마 표면의 앞뒤 좌표를 구하고 눈을 감을 때 앞으로 나오는 피부 이동량을 같은 쪽 눈썹의 Blink 키에 적용했다. gabby_254와 gabby_255는 추가로 머리 반폭의 0.3%만큼 앞으로 옮겼다. [면적 검사](../total_head/direct/rig_bound.py)는 같은 쪽의 눈 감기와 눈썹 올리기를 결합해 검사한다. head.json의 brow 항목에서 예측값, 간격 조정량과 구간 검사 결과를 확인할 수 있다.

## 결과

[원본별 표적·예측·대조군](../runs/direct/brow/brows.json) · [검사 코드](../total_head/direct/brow_metrics.py) · [표정 조합](../runs/direct/brow/motion.json)

이전 51개 입력 중 조립된 48개를 비교했다. komachi_±64와 gabby_243은 이전 단계에서 거부됐다. 머리 너비와 눈높이를 맞춘 뒤 1024×1024에서 좌우 눈썹 메시를 함께 투영해 교집합을 합집합으로 나눴다. 원본 헤어의 가림은 반영하지 않는다. 얇은 모양이므로 높이가 조금만 달라도 점수가 크게 바뀐다. 전체 얼굴의 유사도와는 별개의 지표다.

|입력|장수|이전 IoU|수정 IoU|대조군 IoU|
|---|---:|---:|---:|---:|
|Blender-chan|3|0.00%|55.94%|국소 검출 제외 41.00%|
|Inspector|7|1.54%|37.02%|국소 검출 제외 10.05%|
|Gabby|31|0.14%|37.19%|학습 평균 대입 26.93%|
|Komachi|7|65.33%|92.22%|학습 원본|
|전체|48|9.84%|46.36%|계보별 대조|

48개에서 모두 IoU가 증가했다. 64개 측정값의 평균 절대오차는 0.09084에서 0.01633으로 줄었다. 원본 계보 4개의 여러 시점과 설정을 반복 평가했으며 개발 중 출력도 확인했다. 학습에서 제외한 새 캐릭터의 추가 검사가 필요하다.

- Gabby 시험용 설정 16개 32장의 회귀 오차는 0.01444, 훈련 평균은 0.03555, 다른 설정의 예측을 대입하면 0.05427이었다. 조립된 31장 중 24장에서 학습 평균보다 IoU가 높았다. 외부 두 계보는 검출기를 제외할 때 나머지 혼합과 조립 단계를 동일하게 유지했다.
- gabby_245는 3.34%, gabby_255는 3.64%, gabby_230은 6.41%로 여전히 낮다. gabby_230은 속눈썹과의 간격을 확보하며 정준 좌표에서 오른쪽 눈썹을 0.0541, 왼쪽을 0.0648 올렸다. 큰 눈의 위 속눈썹과 눈썹 위치를 함께 예측하는 과제가 남았다.
- [별도 Blender 검사](../tools/direct_brow_motion.py)는 한쪽씩 눈 감기와 눈썹 올리기 각 17단계를 조합했다. 48개 × 양쪽 × 289조합에서 이마·윗속눈썹과 눈썹의 교차, 눈썹 자체 교차, 쿼드 뒤집힘이 검출되지 않았다. 같은 정점을 공유하는 삼각형끼리는 자체 교차에서 제외했다. 각 눈썹의 UV 방향과 경계 에지 수도 검사했다. 임의의 모든 조합과 세분화 후 상태를 보증하지 않는다.
- [일반 눈 표정 4,848상태](../runs/direct/brow/eyes_regular.json), [대각선 시선 1,536상태](../runs/direct/brow/eyes.json), [입과 피부 4,848상태](../runs/direct/brow/after.json)에서 기존 검사 항목 위반은 없었다. 눈썹 외의 정점·표정 키와 면, UV를 보존했다. 눈가의 [사선 틈](../runs/direct/brow/sweep.json)은 기존과 같이 남는다.
- [실행 ZIP 단독 추론](../runs/direct/brow/isolated.json)에서 Blender-chan 원본의 최대 좌표 차이는 6.56×10⁻⁷ 이하였다. [Gabby 재추론](../runs/direct/brow/replication.json)은 저장소와 ZIP에서 같은 입력을 새로 인코딩한 결과가 같았다. 특징 캐시 기반 검수본과는 최대 0.001670 차이가 있었다. 면·UV·눈꺼풀 가중치는 모두 일치했다. 네 연결본에서 재개방 후 표정 키, 면과 코너 UV를 대조했다. 분리본은 각각 76상태에서 경계 틈과 법선 차이가 0이었다.

검수용 눈 색상에는 Komachi 원작 맵을 사용했다. 입력 헤어와 재질은 복원하지 않는다. 얼굴형, 코, 입술과 눈의 세부 형태에 기준 원본의 특징이 남는다. 상용 납품 품질은 아직 달성하지 못했다. 이 학습은 로컬에서 진행했고 H100은 사용하지 않았다.

## 저장소에서 재현

[이전 단계](direct_sagittal.md)의 원본과 특징 캐시, 검수용 리그, 학습 결과를 사용한다. 실행 ZIP은 추론 전용이다. 지표와 검수 페이지 생성에는 Numba와 OpenCV도 필요하다.

~~~powershell
& $py tools/direct.py fit_brow
& $py tools/direct.py brow_pixels
& $py tools/direct.py brow_audit
$dirs = 'inspector_0','amarillo_front','gabby_230','source_0' | ForEach-Object { "runs/direct/brow/$_" }
$opts = '-b','--factory-startup','--disable-autoexec','--python-exit-code','1'
& $bl @opts -P tools/direct_blend.py -- @dirs
& $bl @opts -P tools/direct_parts.py -- --preview @dirs
& $bl @opts -P tools/direct_brow_motion.py
& $bl @opts -P tools/direct_brow_views.py -- @dirs
& $bl @opts -P tools/direct_oral_contacts.py -- --brow
& $bl @opts -P tools/direct_oral_contacts.py -- --brow --eyes
& $bl @opts -P tools/direct_oral_contacts.py -- --brow --eyes --regular
& $bl @opts -P tools/direct_canthus_motion.py -- --brow
& $py tools/direct.py brow_metrics
& $py tools/direct_canthus_sweep.py --brow
& $py tools/direct_ocular_visibility.py --brow
& $py tools/direct_anime_bundle.py --brow --verify
& $py tools/direct_profile_replay.py --brow
& $bl @opts -P tools/direct_oral_contacts.py -- --brow --cold
& $bl @opts -P tools/direct_oral_contacts.py -- --brow --cold --replication
& $py tools/direct_canthus_report.py --brow
~~~
