# TotalHead Direct · 코와 입, 턱의 깊이

[원본과 두 리그의 시점별 비교](../runs/direct/sagittal/review.html) · [실행 ZIP](../runs/direct/dental/TotalHead_sagittal.zip) · [검수 ZIP과 Blender 파일 8개](../runs/direct/dental/TotalHead_sagittal_review.zip)

## 로컬 실행

실행 ZIP을 푼 폴더나 models/total-head에서 실행한다. $py와 $bl에 Python 3.12와 Blender 5.2의 실행 경로를 지정한다. NumPy, SciPy, Pillow가 필요하다. DINOv2 ViT-L/14 reg4 외부 가중치는 TOTALHEAD_DINO_ROOT 아래 checkpoints/dinov2_vitl14_reg4_pretrain.pth를 사용한다. SHA-256은 실행 ZIP의 README.txt에서 확인할 수 있다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --sagittal --blender $bl --out runs/direct/sagittal_result
~~~

정면이나 약한 사선에서 눈과 입이 보이는 정사각형 얼굴 이미지를 권한다. 매 실행에 새 출력 폴더를 지정한다. runs/direct/sagittal_result/input/head.blend는 연결된 피부와 표정 리그, parts.blend는 23개 편집 부위를 담는다. 위아래 눈꺼풀과 속눈썹, 흰자, 홍채, 하이라이트, 눈썹, 입술, 구강 내벽, 치열, 혀를 구분한다. 분리본의 숨긴 Rig.Welded는 경계 법선을 전달한다. Scene Custom Properties에서 Blink_L, Blink_R, JawOpen 등 11개 채널을 0~1로 조절한다. 이전 버전은 --orbital로 선택한다.

## 학습 목표와 조립

[앞 단계의 눈과 얼굴 조립](direct_orbital.md), [다층 얼굴](direct_anime.md), [뒤통수 루프 선택 정책](direct_cranial.md)을 사용한다. 이번에는 얼굴 앞면의 깊이를 지도학습했다. 기존 RLOO 정책과 이미지 인코더는 고정했다. H100은 사용하지 않았다.

1. [원본 표적](../total_head/direct/fit_sagittal.py)은 눈꺼풀과 속눈썹에 가리지 않은 눈의 평균 높이와 피부 앞쪽의 턱 아래 경계로 좌표를 맞춘다. 턱에서 눈까지 높이를 1로 두고 0.04~1.22 구간에서 같은 간격으로 49개 높이를 표본화한다. 피부에 별도 코·입이 있는 원본은 해당 파츠를 포함한다.
2. [단면 계산](../total_head/direct/sagittal.py)에서 삼각형 에지와 수평면의 교점을 구한다. 정면 기준 90°, 67.5°, 45°에서 각 높이의 바깥 윤곽을 잡는다. 구체적으로 좌우 각각에서 −Y ± X × tan(90°−회전각)의 최댓값을 구해 평균한다. 거리를 턱과 눈 사이 높이로 나누고 모든 방향에서 측면 곡선의 평균 깊이를 뺀다. 이 값은 각도에 맞춰 정규화한 깊이 성분이다.
3. [학습 함수](../total_head/direct/fit_orbital.py)는 DINOv2 중간 특징에서 147개 표적을 예측하는 가중 릿지 회귀다. 계보별 표본 수의 −0.72승을 이미지 가중치로 쓴다. [전체 296장](../runs/direct/sagittal/six/training.json)과 [Inspector 제외 289장](../runs/direct/sagittal/without_inspector/training.json)을 따로 학습했다. Gabby 설정 96개로 훈련하고 별도 16개로 검증해 두 모델 모두 규제 계수 0.003을 선택했다. 동일 설정의 두 시점을 같은 분할에 뒀다.
4. [추론](../total_head/direct/sagittal.py)은 메시에 대한 예측 윤곽의 변화량을 이용해 입·눈 높이의 앞뒤 이동량, 턱 끝 보정과 코 주변 네 개의 국소 보정 계수를 세 번 갱신한다. 눈 주변을 고정하고 깊이 방향만 바꾼다. 입술·구강 내벽·치열·혀의 모든 표정 키에는 같은 전단 변환을 적용한다. 깊이에 대한 신뢰도가 낮은 계보는 코 주변의 세부 변화량을 줄인다. 치아에도 전단이 적용되므로 강체 치열이 필요한 경우에는 추가 작업이 필요하다.
5. [조립 검사](../runs/direct/sagittal/audit.json)에서 면 방향, 제어값 범위의 삼각형 최소 투영 면적, 눈과 입의 접촉, 피부와 구강 내벽의 간격을 확인한다. 47개는 계보별 제한을 적용한 변형량 전체를 사용했다. gabby_233은 구강 내벽 간격 때문에 85%를 적용했다. 적용 계수와 거부 사유는 head.json의 sagittal에 기록한다.

## 측정과 한계

[검사 코드](../total_head/direct/sagittal_metrics.py) · [입력별 깊이 곡선과 결과](../runs/direct/sagittal/depth.json) · [정면 눈매](../runs/direct/sagittal/metrics.json)

이전 모델의 51개 입력 중 48개를 비교했다. komachi_-64, komachi_64, gabby_243은 앞 단계에서 거부됐다. 원본과 출력에서 각각 0.048~1.207 사이 73개 높이와 90°, 75°, 60°, 45°의 네 방향을 측정했다. 표의 값은 정규화한 깊이의 평균 절대오차다. 낮을수록 원본과 가깝다.

|계보|입력|이전|수정|개선된 입력|
|---|---:|---:|---:|---:|
|Blender-chan|3|0.07034|0.06481|3|
|Inspector 제외 모델|7|0.03859|0.03875|2|
|Gabby|31|0.04634|0.03685|31|
|Komachi|7|0.03334|0.01756|7|
|전체|48|0.04481|0.03606|43|

- 전체 오차가 19.5% 줄었다. 측면 90°에서는 0.04770에서 0.03435로 감소했다. 45°에서는 0.03624에서 0.03365로 감소했다. Inspector의 0, 1, 2, 3, 6번 시점은 평균 오차가 증가했다.
- 별도 Gabby 시험 설정 16개, 32장의 회귀 오차는 0.00918이었다. 훈련 평균을 대입하면 0.03535, 다른 설정의 예측으로 순환 교체하면 0.05232였다. 이 값은 조립 전 147개 표적의 예측 오차다.
- 실제 조립된 Gabby 31개에서 깊이 예측만 훈련 평균으로 교체하면 0.03877이었다. 이미지별 예측은 0.03685로 25개에서 훈련 평균보다 좋았다. 이전 모델 대비 개선에는 조립 방식의 기여도 크다. 네 캐릭터의 여러 설정과 시점을 반복 측정했고 개발 중 이 출력을 확인했으므로 별도의 새 캐릭터 평가가 필요하다.
- [일반 눈 표정 4,848상태](../runs/direct/sagittal/eyes_regular.json), [대각선 시선 1,536상태](../runs/direct/sagittal/eyes.json), [구강과 피부 4,848상태](../runs/direct/sagittal/after.json)에서 검사한 교차와 반전은 없었다. [아래 눈꺼풀 두께 면과 홍채·하이라이트](../runs/direct/sagittal/grid.json)는 152,880개 조합에서 교차가 없었다. 같은 정점을 공유하는 면 쌍은 자체 교차 검사에서 제외했다. 세분화 후와 임의의 모든 표정 조합을 보증하지 않는다.
- [1024×1024 가시성](../runs/direct/sagittal/sweep.json) 검사에서 피부 뒷면이 비친 화면은 4,752개 중 276개에서 248개로 줄었다. 눈높이의 좌우 45°와 50°에서는 0개였고 55°부터 틈이 남았다. 정면 눈 윤곽 IoU는 82.27%로 유지됐다.
- [Blender-chan 원본으로 실행 ZIP 검증](../runs/direct/sagittal/isolated.json) 시 좌표 차이는 최대 6.56×10⁻⁷ 이하였다. [Gabby 독립 재실행](../runs/direct/sagittal/replication.json)은 저장소와 ZIP의 재인코딩 결과가 같았다. 캐시를 사용한 검수본과는 최대 0.001670 차이가 있었다. 면 연결, UV, 눈꺼풀 가중치는 일치했다.
- 48개 출력의 X·Z 좌표와 토폴로지, 코너 UV, 눈꺼풀 배열은 유지했다. 네 연결본에서 재개방 후 표정 키와 면, UV를 확인했다. 네 분리본 각각 76상태에서 경계 틈과 법선 차이는 0이었다. 삼각형 환산은 13,376~13,488개다.

목 아래는 몸체와 연결하기 위한 경계다. 원본 헤어와 색상은 생성하지 않는다. 검수 이미지에는 Komachi 원작의 눈 색상 맵과 검수용 피부 재질을 썼다. 뾰족한 코끝과 턱선, 각진 속눈썹에는 기준 원본의 특징이 남아 있다. 상용 납품 품질은 아직 충족하지 못했다.

## 저장소에서 재현

[이전 단계](direct_orbital.md)의 원본과 특징 캐시, 검수용 리그, 학습 결과를 사용한다. 실행 ZIP은 추론 전용이다. 지표와 검수 페이지 생성에는 Numba와 OpenCV도 필요하다.

~~~powershell
& $py tools/direct.py fit_sagittal
& $py tools/direct.py sagittal_audit
$dirs = 'inspector_0','amarillo_front','gabby_230','source_0' | ForEach-Object { "runs/direct/sagittal/$_" }
$opts = '-b','--factory-startup','--disable-autoexec','--python-exit-code','1'
& $bl @opts -P tools/direct_blend.py -- @dirs
& $bl @opts -P tools/direct_parts.py -- --preview @dirs
$previous = 'inspector_0','amarillo_front','gabby_230','source_0' | ForEach-Object { "runs/direct/orbital/$_" }
& $bl @opts -P tools/direct_sagittal_views.py -- --baseline @previous
& $bl @opts -P tools/direct_sagittal_views.py -- @dirs
& $bl @opts -P tools/direct_oral_contacts.py -- --sagittal
& $bl @opts -P tools/direct_oral_contacts.py -- --sagittal --eyes
& $bl @opts -P tools/direct_oral_contacts.py -- --sagittal --eyes --regular
& $bl @opts -P tools/direct_canthus_motion.py -- --sagittal
& $py tools/direct.py sagittal_metrics
& $py tools/direct_canthus_sweep.py --sagittal
& $py tools/direct_ocular_visibility.py --sagittal
& $py tools/direct_anime_bundle.py --sagittal --verify
& $py tools/direct_profile_replay.py --sagittal
& $bl @opts -P tools/direct_oral_contacts.py -- --sagittal --cold
& $bl @opts -P tools/direct_oral_contacts.py -- --sagittal --cold --replication
& $py tools/direct_canthus_report.py --sagittal
~~~
