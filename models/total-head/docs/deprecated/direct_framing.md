# TotalHead Direct · 눈 간격과 얼굴 비율 학습

[입력과 표정 7명 비교](../runs/direct/framing/review.html) · [로컬 추론 ZIP](../runs/direct/dental/TotalHead_framing.zip) · [연결본과 17개 파츠 분리본 ZIP](../runs/direct/dental/TotalHead_framing_review.zip)

## 한 장 추론

[피부 보정 모델의 설치 환경](direct_tissue.md)과 같다. 이 PC의 기존 Python 환경 또는 추론 ZIP을 푼 폴더에서 아래 명령을 사용한다. Python 3.12, NumPy, SciPy, Pillow, PyTorch, Transformers와 safetensors를 사용했다. Blender 5.2와 DINOv2 ViT-L/14 reg4, Depth Anything V2 Small은 외부 의존성이다. 가중치 준비 방법은 [단면 실험](direct_envelope.md)과 ZIP의 README.txt에 있다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --framing --out runs/direct/projected
~~~

입력은 눈과 입, 목 윗부분이 보이는 정사각형 구도를 권한다. 기존 폴더 재사용은 거부한다. 출력 runs/direct/projected/input 아래 head.blend는 연결 피부 리그, parts.blend는 편집용 17개 부위다. 각막·안구·눈썹은 좌우별로, 눈꺼풀은 좌우 상하별로 분리했다. 입술 상하, 구강 내벽, 혀, 치열 상하도 분리했다. 숨긴 Rig.Welded는 경계 법선을 전달한다. Scene Custom Properties에서 표정 11개를 제어한다. 이 실험은 선택형이며 이전 실행 옵션도 남겨 두었다.

## 학습 방식

기존 DINOv2 화면 히트맵에서 검출한 눈 사이 거리와 눈에서 입까지의 수직 거리를 정준 3D 길이로 바꾸는 [회귀기](../total_head/direct/fit_framing.py)를 학습했다. 투영에서 자세와 변형을 분리하는 문제가 있다는 [Sariyanidi 외의 연구](https://openaccess.thecvf.com/content_CVPR_2020/papers/Sariyanidi_Can_Facial_Pose_and_Expression_Be_Separated_With_Weak_Perspective_CVPR_2020_paper.pdf)를 참고했다. 여기서는 실제 카메라의 초점거리나 회전각을 복원하지 않는다.

- 축별 목표는 log(실제 길이 / 화면 거리)다. 양쪽 눈의 중점과 화면 중심의 가로 차이 제곱, 눈 중점과 입 중심의 가로 차이, 상수항에 3×2 행렬을 적용한다. 두 차이는 각각 3.5와 1.5에서 제한하고 첫 값은 제곱 전에 3으로 나눈다. 각 원본 계보의 가중치 합을 같게 두고 잔차 r에 1/√(1+(r/0.12)²) 가중치를 곱해 20회 다시 푼다.
- [6종 296장 중 245장](../runs/direct/framing/six/training.json)이 관측 범위에 들어왔다. 간격 0.55 이하, 눈과 입 거리 1.5 이하, 눈 중점이 중심에서 가로 4칸 이상 벗어난 관측 등은 비율 학습에서 제외했다. 단위는 24×24 특징 격자다. Sam과 Inspector를 각각 뺀 실험에서는 본인이 빠진 289장 중 238장씩 사용했다. 교정용 Sprite Fright 가족과 Coloso 자료는 학습에서 제외했다.
- [변형 코드](../total_head/direct/framing.py)는 눈 주변의 가로 비율을 0.54~1.18로 제한한다. 가로 변형은 눈 중심 부근에서 선형이고 관자놀이로 갈수록 원래 폭으로 이어진다. 각막과 눈꺼풀의 깊이·높이도 함께 조절한다. 위 치열의 12개 상태에 걸친 최고점에서 0.018 위까지 보호하고 정수리 쪽으로는 높이 변화가 사라진다. 모든 상태의 면 방향을 검사하고 전체 조정량을 줄일 수 있다. 이 단계 뒤에 기존 홍채 보정, 치열 배치, 피부 접촉 보정, 루프 삽입을 실행한다.
- [기존 지도학습·강화학습](direct_dental.md) 정책을 재사용했다. 이번 추가 학습은 화면 비율에 대한 지도 회귀다. 현재 학습량에는 H100이 필요하지 않다.

## 결과

[평가 코드](../total_head/direct/audit_framing.py) · [입력별 수치](../runs/direct/framing/audit.json) · [표정별 접촉](../runs/direct/framing/contacts.json)

같은 입력에 이전 `--tissue`와 새 `--framing`을 적용했다. 다음 수치는 반복 점검한 교정용 5명 각 3시점 평균이다. 인물 유사도 점수로 해석할 수 없다. 거리의 분모는 정규화한 두상 상자의 최장 변이다.

|항목|기존|비율 보정|
|---|---:|---:|
|좌우 눈 중심 가로 간격의 절대 오차|5.97%|3.14%|
|3D 눈 중심 위치 오차|9.70%|7.92%|
|피부 양방향 최근접 정점 거리 P95|15.40%|15.18%|
|정면 겹침 영역의 깊이 평균 절대 오차|12.27%|11.17%|
|정면 실루엣 IoU|82.53%|82.73%|
|목표보다 기준 두상 평균에 가까운 경우|12/15|10/15|

- Phil의 눈 중심 오차는 6.85%에서 1.87%로 감소했다. Victoria는 눈 간격이 좋아져도 눈 중심 오차가 2.84%에서 4.32%로 악화됐다. Jay의 오른쪽 시점은 면 방향 제약 때문에 조정량이 0.03으로 제한됐다.
- 본인 제외 7시점 평균에서 Sam의 눈 중심 오차는 2.68%에서 1.96%로 줄었지만 정면 IoU는 85.46%에서 85.24%로 낮아졌다. Inspector의 눈 중심 오차는 10.20%에서 10.10%로 거의 그대로다. 후면이 불완전해 피부 P95는 생략했다.
- 단일 시점에서 후두부, 턱, 목에 남는 모호성이 크다. 기준 얼굴과 닮는 경향, 입꼬리 틈, 홍채 좌우 명암 차이도 남아 있다. 7명의 정면 리그는 삼각형 환산 10,796~11,004개다. 비교 렌더는 Vincent 재질과 표시용 세분화를 적용했다. 입력 헤어와 피부색은 생성하지 않는다. 제작 기준은 미달이다.

## 조립과 재생 검사

[이전 피부 실험](direct_tissue.md)과 같은 65개 입력에 각각 101개 상태를 적용했다. 처음에는 Jay 정면에서 웃음과 다른 제어를 섞을 때 치아와 구강 내벽의 접촉이 총 10건 누락됐다. 예를 들어 턱을 0.2 열고 양쪽 미소를 1로 설정하면 아랫니 두 개의 접촉이 사라졌다. 위 치열을 기준으로 변형 시작 높이를 올리고 다시 평가했다.

- 총 6,565상태에서 세분화 전 피부 자체 교차, 치아와 내벽의 접촉 누락, 인접·대향 치아의 교차, 치아와 입술·혀의 교차, 치아 끝과 내벽 교차는 각각 0건이다. 뿌리에서 두 줄 이상 떨어진 치면과 내벽의 접촉은 190,241건으로 이전보다 15건 늘었다. 같은 면 쌍도 여러 상태에서 반복 집계된다.
- 7개 연결본을 다시 열어 기본 키 12개의 좌표가 내보낸 배열과 일치함을 확인했다. 각 분리본은 76가지 제어 조합에서 경계 틈과 법선 차이가 0이고 UV가 일치했다. 표시용 세분화 결과, 눈꺼풀과 안구 간 접촉, 모든 가능한 동시 입력은 보증하지 않는다.
- [독립 압축 해제 검사](../runs/direct/framing/isolated.json)에서 Phil 정면 이미지를 다시 인코딩했다. 면 연결은 동일하고 캐시 평가 대비 제어 좌표 최대 차이는 0.000107 미만이다. [추가 101상태](../runs/direct/framing/cold.json)는 피부 자체 교차가 없었다. 6,565상태의 집계에서 제외했다.

## 재현

이전 학습 캐시와 허가된 원본이 있는 저장소에서 실행한다. 비교를 위해 기존 Vincent 설정 36개는 면과 정점의 완전 일치를 요구한다. 이 PC의 BLAS 스레드 수를 1로 바꾸면 기존 모델과 새 모델 간에는 같은데 저장된 결과와 약 1.2×10⁻⁷만큼 다른 좌표가 나와 비교가 중단됐다. 기존 캐시와 동일한 설정을 사용했다.

~~~powershell
$env:OPENBLAS_NUM_THREADS = "2"
$env:OMP_NUM_THREADS = "2"
& $py tools/direct.py fit_framing
& $py tools/direct.py audit_framing --full
& $bl -b -t 3 --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_framing_check.py
& $py tools/direct_dental_bundle.py --runtime --framing
& $py tools/direct_tissue_isolated.py --framing
$root = "runs/direct/framing"
$dirs = @("$root/without_sam/unseen", "$root/without_inspector/unseen")
$dirs += "ellie","jay","phil","rex","victoria" | ForEach-Object { "$root/six/$_" + "_front" }
& $bl -b -t 3 --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- @dirs
& $bl -b -t 3 --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_parts.py -- --preview @dirs
& $bl -b -t 3 --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_vincent_look.py -- --align-iris @dirs
& $bl -b -t 3 --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_tissue_views.py -- @dirs
& $py tools/direct_framing_report.py
~~~
