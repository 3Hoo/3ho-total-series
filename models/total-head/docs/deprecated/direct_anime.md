# TotalHead Direct · 애니메풍 얼굴 모듈

[표정 선택과 비교](../runs/direct/anime_rig/review.html) · [실행 ZIP](../runs/direct/dental/TotalHead_anime.zip) · [Blender 3종과 검사 기록](../runs/direct/dental/TotalHead_anime_review.zip)

## 실행

저장소의 models/total-head 또는 실행 ZIP을 푼 위치에서 사용한다. 테스트한 환경은 Python 3.12, NumPy, SciPy, Pillow와 Blender 5.2다. 별도 [DINOv2](https://github.com/facebookresearch/dinov2) ViT-L/14 reg4 가중치를 사용한다. 이 PC의 기존 경로를 자동으로 읽으며 다른 PC에서는 TOTALHEAD_DINO_ROOT 아래 checkpoints/dinov2_vitl14_reg4_pretrain.pth를 준비한다. 가중치 해시는 ZIP의 README.txt에 있다. BLENDER_EXE 또는 `--blender`로 실행 파일을 지정할 수 있다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --anime --out runs/direct/anime_prediction
~~~

정면에 가까운 정사각형 얼굴 단일 이미지를 권한다. 출력은 runs/direct/anime_prediction/input 아래 생성한다. 폴더가 겹치면 새 경로를 지정한다. 연결본 head.blend와 편집용 분리본 parts.blend, 기본 OBJ, 제어 정점과 UV가 든 head.npz, 저작자·검사 정보가 든 JSON을 제공한다. 분리본은 피부, 위아래 눈꺼풀 좌우 4개, 위아래 입술, 구강 내벽, 치열 상하, 혀, 눈썹·눈 표면·홍채·하이라이트·속눈썹 각 좌우로 21개다. 경계 법선을 전달하는 Rig.Welded는 숨겨 둔다.

Blender Scene의 Custom Properties에서 Blink_L/R, JawOpen, Smile_L/R, LookLeft/Right/Up/Down, BrowUp_L/R을 0~1로 제어한다. 시선은 곡면을 따라 홍채와 하이라이트를 이동한다. 헤어·목 조립을 전제로 후두부와 목의 경계가 열려 있다. 입력의 피부색, 눈 색, 헤어, 텍스처는 생성하지 않는다. 비교 페이지의 렌더는 동일한 작가 색상 맵을 표시용으로 사용했다. 비교용 원본 이미지와 해당 색상 맵은 실행 ZIP에 넣지 않았다.

## 형상과 학습

[단일 초상에서 애니메이션 가능한 만화 얼굴을 복원하는 연구](https://www.sciencedirect.com/science/article/pii/S2096579623000359)를 참고해 얼굴 형상 추정과 제어 연결을 분리했다. 사용권 확인 기록은 [원본 검토](direct.md#세-번째-제작-원본과-일반화-검증)에 있다. [Komachi](https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c) by keiichiisozaki, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 기반이다. 원작자의 삼각형을 기존 대각선과 코너 UV를 보존하는 쿼드로 묶었다. 내보내기 전 원작자의 쿼드 구성은 알 수 없다. 얼굴 피부는 쿼드 2,184개, 삼각형 208개이며 전체는 정점 6,644개, 삼각형 환산 12,146개다. 이 경로의 면 연결과 UV는 고정이다. [기존 구형 안구 경로](direct_framing.md)도 유지한다.

- [리그 구성](../total_head/direct/anime_rig.py)은 원본의 눈별 경계 28개 에지와 입 주위의 36쿼드 띠 두 줄을 따른다. 눈꺼풀 접촉 곡선의 움직임을 에지별 변위 차와 라플라시안의 제곱을 줄이는 방식으로 주변에 전파했다. 입을 열 때는 턱과 혀, 아랫니가 함께 회전하며 미소는 입꼬리에서 시작한다. 원작에 없는 제어 동작을 구현했다. 이 동작들은 작가의 표정 정답에서 학습한 결과가 아니다.
- [학습](../total_head/direct/fit_sheet.py)에서는 DINOv2 중간층 특징과 화면 관측 10개를 결합해 8개 3D 기준점과 머리 폭을 예측한다. 전체 6종 296장, Inspector를 뺀 5종 289장으로 각각 학습했다. 계보별 표본 수의 −0.85승을 가중치로 둔 릿지 회귀다. [추론](../total_head/direct/sheet.py)은 좌우 눈 간격, 눈썹 기준 깊이, 눈과 입의 높이 차이를 보정한다. 같은 공간 변환을 모든 레이어와 표정 키에 적용한다.
- 정책 학습 자료는 계보 한 개씩을 회귀 학습에서 제외하고 그 계보를 예측해 만들었다. 이 내부 실험의 화면 검출기와 축별 투영 배율은 각 전체 학습 분할에서 공유한다. 조건을 통과한 245장과 238장의 18개 행동별 보상은 기준점 가중 평균 거리의 −12배에서 행동 벡터 제곱합의 0.08배를 뺀 값이다. 보상에 눈과 입의 비중을 높였다. 이 보상은 최종 메시 품질을 직접 재지 않는다.
- 보상 분포로 160스텝 지도학습 후 매 스텝 64장, 이미지당 행동 8개를 샘플링해 RLOO 600스텝을 수행했다. 나머지 7개의 평균 보상을 기준선으로 쓴다. [전체 학습 기록](../runs/direct/anime_rig/six/training.json)에서 확률에 따른 기대 보상은 −1.7242에서 −1.6548로 상승했지만 최고 확률 행동의 평균 보상은 −1.6154에서 −1.6193으로 하락했다. 성공한 17장 모두 행동 10번을 선택했다. 이미지별로 다른 행동을 골라야 할 때의 유용성은 입증되지 않았다.

## 검증

[입력별 기록](../runs/direct/anime_rig/audit.json) · [접촉 검사](../runs/direct/anime_rig/contacts.json) · [눈 감기 가시성](../runs/direct/anime_rig/visibility.json) · [압축 해제 검사](../runs/direct/anime_rig/isolated.json)

두상 길이 기준 2로 나눈 3D 기준점 평균 거리다. 각 행에서만 직접 비교한다. Inspector의 8개 점은 양안·양쪽 눈썹·코끝·입술 중앙·양쪽 입꼬리다. Blender-chan은 홍채와 눈썹의 좌우 중심 4개만 비교한다. 눈 구성과 기준점 정의 차이가 있어 전체 얼굴 유사도와 구별해야 한다.

|자료|성공 / 시도|고정 Komachi|지도학습|RLOO 추가|
|---|---:|---:|---:|---:|
|[Inspector](https://sketchfab.com/3d-models/inspector-8a911a4788444d3eabbf7543c3642315) 본인 제외|7 / 7|20.44%|3.80%|3.40%|
|[Blender-chan 무료 CC0판](https://amarilloarts.itch.io/blender-chan) 외부 평가 전용|3 / 3|9.91%|6.18%|6.18%|
|Komachi 학습 시점|7 / 7|0%|2.89%|2.89%|
|Komachi ±64° 별도 시점|0 / 2|미측정|검출 거부|미실행|

Inspector의 기존 구형 안구 버전 오차는 4.80%였다. 같은 인물을 반복해서 개발 검수에 사용했다. 외부 평가 캐릭터의 이미지와 좌표는 학습에 넣지 않았다. 최초 평가 후 전체 리그의 눈꺼풀 삼각형과 혀에 공통 보정을 적용했다. 전후 모델에서 학습 파라미터가 그대로임을 대조했다. 학습에 사용한 원본 7장은 일반화 근거가 아니다. 서로 다른 3명이며 두상의 윤곽, 특히 귀와 턱선 및 눈 모양에 원본 편향과 과도한 늘어짐이 남는다.

17장에 각각 101가지 제어를 적용했다. [수정 전](../runs/direct/anime_rig/pre_contacts.json) 중립 상태 대비 삼각형 방향 반전 211건, 혀와 치열 교차 128,775건이 있었다. 눈 안팎 모서리 근처를 입력별 중립 방향과 원본 중립 방향에 대해 다시 투영했다. 혀는 폭을 10% 줄이고 정준 좌표에서 뒤로 0.028 이동한 뒤 턱에 연결했다. 최종 1,717상태에서 위 두 항목, 비인접 피부 삼각형 간 자체 교차, 위아래 치열 교차, 혀와 피부 교차는 검출되지 않았다. 흰자와 피부 교차 18,504건, 치열과 구강 내벽 교차 40,010건은 남았다. 같은 쌍도 상태마다 세며 모든 접촉이 육안 결함에 해당하는지는 확인하지 못했다.

768×768에서 양쪽 눈을 감고 흰자·홍채·하이라이트가 남은 픽셀 수를 열린 상태와 비교했다. 최대 잔존 비율은 정면 0.054%, 좌우 25°에서 0.089%였다. 3개 분리본을 Blender에서 각각 76상태로 재생해 경계 틈과 법선 차이 0, UV 일치를 확인했다. 새 폴더에 푼 실행 ZIP으로 Blender-chan 정면을 재추론했다. 면과 UV, 부위 가중치는 같았고 제어 좌표 차이는 최대 5.97×10⁻⁷ 미만이었다. 상용 완성품 검수는 통과하지 않았다. 이 규모에 H100은 필요하지 않았다.

## 재현

이전 실험의 승인된 훈련 자료와 관측 캐시가 있는 작업 PC에서 실행한다. 런타임 전용 ZIP에는 훈련 자료를 넣지 않았다.

~~~powershell
$env:OPENBLAS_NUM_THREADS = "2"
$env:OMP_NUM_THREADS = "2"
& $py tools/direct.py anime_rig
& $py tools/direct.py fit_sheet
& $py tools/direct.py audit_sheet --cache
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_anime_contacts.py
& $py tools/direct_anime_visibility.py
$dirs = @("runs/direct/anime_rig/komachi", "runs/direct/anime_rig/inspector", "runs/direct/anime_rig/amarillo")
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- @dirs
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_parts.py -- --preview @dirs
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_anime_views.py -- @dirs
& $py tools/direct_anime_bundle.py --verify
& $py tools/direct_anime_report.py
~~~
