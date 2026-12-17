# TotalHead Direct · 눈 깊이와 아래 눈매 분리

[입력과 표정 비교](../runs/direct/ocular/review.html) · [로컬 실행 ZIP](../runs/direct/dental/TotalHead_ocular.zip) · [검수 파일과 Blender 8개](../runs/direct/dental/TotalHead_ocular_review.zip)

## 이미지 한 장에서 생성

저장소의 models/total-head 또는 실행 ZIP을 푼 폴더에서 실행한다. 이 PC의 Python 3.12, NumPy, SciPy, Pillow, Blender 5.2를 사용했다. 외부 DINOv2 ViT-L/14 reg4 가중치는 TOTALHEAD_DINO_ROOT 아래 checkpoints/dinov2_vitl14_reg4_pretrain.pth가 필요하다. 경로와 해시는 ZIP 안의 README.txt를 참조한다. $py는 파이썬 실행 파일, $bl은 Blender 실행 파일의 경로다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --ocular --blender $bl --out runs/direct/ocular_result
~~~

새 폴더 runs/direct/ocular_result/input에 결과를 쓴다. 같은 이름으로 다시 실행할 때는 --out을 바꾼다. 정면이나 약한 사선에서 눈과 입이 잘 보이는 이미지를 권장한다. --cranial과 --anime 경로도 유지했다.

- head.blend에는 연결된 얼굴 피부와 독립 눈·구강 파츠 등 메시 16개가 있다. parts.blend에는 위·아래 눈꺼풀 네 개, 위·아래 입술, 구강 내벽을 추가 분리한 23개 편집 부위가 있다. 경계의 법선을 전달하는 숨겨진 Rig.Welded는 그대로 둔다.
- Blender의 Scene Custom Properties에서 Blink_L/R, JawOpen, Smile_L/R, LookLeft/Right/Up/Down, BrowUp_L/R을 0~1 범위로 조절한다. 목 아래 32개 정점은 몸체 연결용 경계다. 전체 삼각형 환산 13,290개 또는 13,402개다. 피부에는 삼각형 208개가 남아 있다.
- 비교 페이지에서는 검수용 피부와 Komachi의 눈 색상 맵을 썼다. 입력의 재질, 헤어와 색상을 생성하지 않는다.

## 학습과 조립 범위

[6개 계보의 얼굴 회귀와 RLOO 보정 정책](direct_anime.md), [뒤통수 회귀와 두피 에지 루프 정책](direct_cranial.md)을 사용한다. 이번 변경은 추론 뒤 눈 파츠를 조립하는 알고리즘이다. 가중치를 다시 학습하지 않았고 H100도 쓰지 않았다. 얼굴 토폴로지는 [小倉小町, keiichiisozaki](https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c), 뒤통수 대응점은 [Gabby, Blender Studio](https://studio.blender.org/characters/gabby/v3/)에 기반한다. 두 원본은 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)이며 변경 내역과 출처를 함께 제공한다. Coloso 자료와 외부 평가용 Blender-chan은 학습에서 제외했다.

1. [파츠 분리](../total_head/direct/ocular.py)에서 흰자와 정점 6개를 공유하던 검은 아래 눈매를 UV 차트로 구분한다. 좌우 각각 36정점 28면을 Lash.Lower.L과 Lash.Lower.R로 옮기고 눈꺼풀의 움직임을 가로 위치에 따라 가중 전달한다. 면과 코너 UV를 보존하면서 정점을 총 12개 복제했다. 흰자는 각각 85정점이며 외곽의 에지 수는 흰자 28개, 아래 눈매 25개다.
2. [흰자 맞춤](../total_head/direct/socket_fit.py)에서 눈 양 끝을 넓히고, 눈꺼풀 4단계와 홍채 시선 9방향에서 정면 투영이 겹치는 위치의 깊이 제약을 만든다. 정점과 삼각형, 에지와 에지에서 얻은 선형 제약을 적용하고 인접 정점 사이의 변위 차를 줄인다. 흰자 내부에서 면 방향과 앞뒤 순서를 보존하도록 보정한다. 홍채, 하이라이트, 속눈썹, 눈썹도 깊이를 조정한다.
3. 눈을 감을 때 두 눈꺼풀 경계의 가로 좌표 28곳에서 깊이와 높이 차를 함께 줄인다. [기준 출력 대조](../runs/direct/ocular/audit.json)에서 피부 변경은 눈 감기 키의 눈 둘레에 한정됐고, 정규화 좌표의 최대 절대 차이는 0.003444 이하다. [표정 혼합 시 투영 면적 비율 하한](../total_head/direct/rig_bound.py)의 최솟값은 0.003554였다. 면이 뒤집히는지와 서로 다른 면이 교차하는지는 별도로 검사했다.

## 검사 결과와 한계

기존 51건 중 눈·입 근거가 부족해 거부된 3건은 제외했다. 나머지 48건은 Inspector 7장, 외부 평가 Blender-chan 3장, Komachi 7장, Gabby 31장이다. 네 캐릭터의 여러 시점과 리그 설정을 포함한다. Inspector는 해당 계보를 뺀 얼굴 모델을 썼다. [일괄 비교](../total_head/direct/ocular_audit.py)는 이전 예측을 고정하고 면 연결 전체가 일치하는 기준 내보내기에서 UV를 가져온다.

[수정 전](../runs/direct/ocular/before.json)과 [수정 후](../runs/direct/ocular/after.json)를 Blender BVH로 검사했다. 입력별 101개 상태에서 교차한 삼각형 쌍을 반복 합산했다. 같은 오브젝트에서는 정점을 공유하는 쌍을 제외했다. 기존 흰자에는 아래 눈매가 포함됐다.

|검사 대상|이전 4,848상태|수정 후 4,848상태|
|---|---:|---:|
|피부와 눈썹|701,492|0|
|피부와 흰자|67,953|0|
|피부와 하이라이트|21,784|0|
|피부와 속눈썹|214,345|0|
|흰자와 홍채|500,664|0|
|흰자와 하이라이트|68,958|0|
|하이라이트와 홍채|24,240|0|
|흰자와 속눈썹|2,106|0|
|하이라이트와 속눈썹|1,095|0|
|흰자 자체|1,010|0|
|속눈썹 자체|465,408|465,408|
|하이라이트 자체|19,392|19,392|

[대각선 시선과 눈 감기 8단계](../runs/direct/ocular/after_stress.json) 1,536상태까지 합쳐 6,384상태에서 검사한 눈 부위 오브젝트 사이와 피부와의 교차, 피부와 흰자 자체 교차는 검출되지 않았다. 속눈썹 뿌리와 하이라이트 조각 내부에는 상태마다 각각 96쌍, 4쌍의 겹침이 남았다. [연속 접촉 연구](https://cims.nyu.edu/gcl/papers/2020-IPC.pdf)를 참고해 표본 검사와 연속 동작 검증을 구분했다. 여기서는 IPC를 구현하지 않았다. 모든 중간 동작이나 세분화 후까지 보증할 수 없다.

[가시성 검사](../runs/direct/ocular/visibility.json)는 512×512 직교 투영과 깊이 버퍼를 썼다. 중립 정면과 좌우 25°, 35°, 45°에서는 눈 높이 구간에 피부 뒷면이 비친 픽셀이 없었다. 좌우 55°에서는 이전 0개에서 누적 121개, 한 화면 최대 9개로 악화됐다. 정면과 좌우 25°에서 두 눈을 감았을 때 남는 눈 픽셀 비율은 열린 상태 대비 최대 0.1542%에서 0.1513%로 줄었고 평균은 0.0419%에서 0.0433%로 늘었다. 아래 눈매는 분리 뒤 속눈썹으로 집계된다.

네 사례에서 저장한 연결본의 모든 표정 키를 다시 읽어 좌표 일치를 확인했다. 분리본마다 76조합에서 UV 일치, 경계 틈과 법선 차이 0을 확인했다. [실행 ZIP의 독립 추론](../runs/direct/ocular/isolated.json)은 Blender-chan 정면 원본 한 장으로 면 연결·UV·눈꺼풀 배열이 일치하고 좌표 차이 최댓값이 5.97×10⁻⁷ 미만이었다. 이 출력에 대한 [133상태 검사](../runs/direct/ocular/cold.json)는 앞의 합계에서 제외했다.

치아와 내벽은 이번 보정에 포함하지 않았다. 이전 검사에서 두 부위 사이에 교차 삼각형 쌍 112,520건이 있었다. 귀 뒤의 접힘과 턱선의 원작 편향도 남았다. 상용 납품 품질은 아직 확인되지 않았다.

## 일괄 검증 재현

저장소에서 [이전 두상 실험](direct_cranial.md)의 validation, audit.json과 네 기준 출력, 검수용 원작 색상 맵 및 평가 입력을 준비한 상태에서 실행한다. 가시성 검사에는 Numba가 필요하다. 실행 ZIP에서 단일 추론할 때는 이 과정이 필요 없다.

~~~powershell
& $py tools/direct.py ocular_audit
$dirs = @("runs/direct/ocular/source_0", "runs/direct/ocular/inspector_0", "runs/direct/ocular/amarillo_front", "runs/direct/ocular/gabby_230")
$opts = @("-b", "-t", "4", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1")
& $bl @opts -P tools/direct_blend.py -- @dirs
& $bl @opts -P tools/direct_parts.py -- --preview @dirs
& $bl @opts -P tools/direct_ocular_views.py -- @dirs
& $bl @opts -P tools/direct_ocular_contacts.py -- --baseline
& $bl @opts -P tools/direct_ocular_contacts.py --
& $bl @opts -P tools/direct_ocular_contacts.py -- --stress
& $py tools/direct_ocular_visibility.py
& $py tools/direct_anime_bundle.py --ocular --verify
& $bl @opts -P tools/direct_ocular_contacts.py -- --cold
& $py tools/direct_ocular_report.py
~~~
