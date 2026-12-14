# TotalHead Direct · 서로 다른 얼굴 비율 학습

## 현재 판정

한 장에서 눈·입 위치와 단면별 폭을 예측하고 Vincent의 12개 제어 상태 전체에 적용한다. 기존 모델의 고정된 면 연결 구조를 계속 쓴다. 다른 인물의 이목구비, 표정과 머리 형태를 정확히 복원하거나 그 인물에 맞는 새 연결 구조를 만드는 단계에는 도달하지 못했다. 특히 코와 귀, 턱과 목 경계에 Vincent의 형태가 강하게 남는다. 검수 파일은 연구용이다.

[로컬 비교](../runs/direct/transfer_shape/review.html) · [교정 결과 15장](../runs/direct/transfer_shape/calibration.json) · [기본 모델](globe.md)

## 학습

- [Vincent](https://studio.blender.org/characters/vincent/v1/)의 판정을 통과한 26개 설정 78장, [Gabby](https://studio.blender.org/characters/gabby/v3/) 96개 설정 192장, [Einar](https://studio.blender.org/characters/einar/v1/) 5장, [小倉小町](https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c) 7장을 사용했다. 모두 CC BY 4.0 원본이다. 실제 캐릭터는 네 종류다. 모든 사용 원본, 해시, 변경 이력은 가중치에 포함한 credits와 출력 head.json에 있다. 강의 자료와 별도 인물 교정셋은 학습에 포함하지 않았다.
- [Deep ViT Features as Dense Visual Descriptors](https://arxiv.org/abs/2112.05814)의 부위 대응과 [Neural Mesh Flow](https://arxiv.org/abs/2007.10973)의 변형 중 연결 보존 문제를 참고했다. 이 구현은 원본 제작 리그에서 시작하며 논문의 생성기나 초기 메시를 사용하지 않는다.
- `transfer.py`는 머리 맨 아래, 입, 눈, 정수리를 기준으로 세로 좌표를 맞춘 후 17개 높이에서 좌우 폭과 앞뒤 깊이, 깊이 중심을 구한다. 입·눈 높이, 반쪽 안구 간격까지 54개 값을 회귀한다. 곡면 눈 모델은 입 표면 중심을, 치열이 있는 모델은 앞쪽 치열의 높이를 사용해 대응 오차가 있다. DINOv2 두 층의 공간 특징을 4×4로 요약하고 계보별 이미지 수의 −0.7제곱을 가중치로 사용하는 릿지 회귀로 학습했다. 원본의 헤어 경계가 열린 小倉小町는 후두부 깊이와 깊이 중심을 지도하지 않는다.
- `evidence.py`는 280장에서 원본 피부 투영 면적과 양쪽 눈, 눈썹, 입의 위치를 패치 단위로 회귀한다. 小倉小町의 ±50도 두 장을 제외했다. 눈 위치는 연결된 눈꺼풀 그룹 또는 눈 표면에서, 입은 입술·입 표면·앞니 중 원본에 맞는 부위에서 가져온다. 기울기와 가림은 근사했다. 추론에서 신뢰도와 화면 속 폭으로 첫 번째 회귀값을 보정한다. 눈썹은 위치를 함께 측정하며 좌우 눈과 입이 세로 보정 기준이다.
- 훈련 이미지의 특징으로 Vincent 분포와 타 계보의 경계를 정한다. 분포 안에서 기존 형상에 가깝게 유지하고 밖에서 공통 비율을 적용한다. 높이는 단조 보간하고, 단면은 부드러운 스케일과 중심 이동을 사용한다. 눈과 눈꺼풀 부근에서는 국소적으로 균일한 확대·축소에 가까워지도록 한다. 모든 파츠와 표정 상태에 같은 함수를 적용한다. 형상을 예측한 뒤 정답에 맞춰 정렬하는 과정은 없다.
- 기준 표정별 면 방향 내적이 0.02보다 커질 때까지 정해진 후보 안에서 주성분 변화량과 보정 강도를 줄인다. 전부 실패하면 내보내기를 거부한다. 이 검사는 삼각형 관통, 비정상적인 눈 모양 또는 합성 표정의 품질을 보장하지 않는다. 각 후보의 최종 강도와 최솟값은 결과 JSON에 남긴다. 별도의 강화학습은 기존 면 연결 디코더에 들어 있다. 이번에 추가한 두 회귀 모델은 지도학습이다.

## 측정

다른 계보인 Sprite Fright의 Ellie, Jay, Phil, Rex, Victoria 정면과 좌우 사선 15장을 각각 독립 입력으로 사용했다. 이 자료는 설계와 오류 분석에 여러 차례 확인한 교정셋이다. 블라인드 테스트로 취급하지 않는다. 동일한 CPU 특징과 기존 가중치에서 출발해 비교했다.

| 지표 | 기존 Vincent | 공통 비율과 화면 보정 |
|---|---:|---:|
| 피부 양방향 최근접 정점 P95 평균 | 19.59% | 17.10% |
| 양쪽 안구 중심 거리 평균 | 14.90% | 10.02% |
| 실제 대상보다 학습 평균에 가까운 입력 | 15/15 | 12/15 |

거리 단위는 각 정준 박스 장변 2에 대한 비율이다. 피부는 중립 상태에서 양방향 P95의 큰 값을 사용했다. 눈은 각 안구의 정점 평균과 대상 눈 표면을 좌우로 나눈 정점 평균 간 거리다. 서로 다른 눈 조립 구조나 정점 분포, 구강과 목의 절단 범위가 수치에 영향을 준다. 피부 표면의 실제 연속 거리나 얼굴 유사도 점수는 아니다.

- 원본보다 피부 오차가 작은 경우는 9/15다. 같은 시점의 다음 인물로 입력을 순환 교체한 평균은 21.97%였고 원래 입력이 15/15에서 더 가까웠다. 모두 내보내기 수치 검사를 통과했지만 표정 분류기는 중립에서도 입 벌림, 시선 등을 잘못 활성화했다. 비교 이미지는 중립 상태이며 OBJ는 자동 활성 상태다.
- 첫 버전의 피부 오차는 17.12%, 안구 중심 오차는 9.84%였다. 정수리가 뾰족해지는 현상을 확인해 정수리와 목 부근 기울기를 제한하고 안와 주변 보정을 추가했다. 수정 후 안구 중심 오차가 소폭 커졌다. 피부 오차의 작은 차이로 우열을 단정하지 않는다.
- 출력에 머리카락과 새 텍스처는 없다. 입력 원본의 사용권과 각 변경 내역은 결과 파일에 포함했다. 비교 이미지는 실제 예측 제어망을 직교 투영한 것으로 눈을 구분색으로 표시했다. 내보내기 15/15는 기존과 동일한 수치 게이트에 추가로 방향 보정을 적용한 결과다.

## 실행

모델 폴더에서 실행한다. 원본 PC의 로컬 Python 경로는 `D:/AIProjects/ComfyUI-3D/ComfyUI-Easy-Install/python_embeded/python.exe`다. 새 RGB 이미지에서는 머리와 목을 포함하고 좌우 30도 이내가 학습 범위에 가깝다.

~~~sh
python tools/direct.py portable input.png --pose Neutral --out runs/direct/portable
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- runs/direct/portable/input
~~~

`portable`은 NumPy, SciPy, Pillow로 고정된 두 가중치를 실행한다. 로컬 DINOv2 ViT-L/14 reg4 체크포인트가 `TOTALHEAD_DINO_ROOT/checkpoints/dinov2_vitl14_reg4_pretrain.pth`에 있어야 한다. 가중치의 SHA-256을 확인한 다음 읽기 전용으로 매핑해서 층별로 실행한다. 다른 체크포인트는 지원하지 않는다. `--pose`를 생략하면 활성 상태를 자동으로 선택한다. 결과는 head.npz, head.json, head.obj다. Blender에서 제어를 편집할 때는 위 두 번째 명령으로 head.blend를 만든다.

~~~sh
python tools/direct.py globe predict input.png --checkpoint runs/direct/portrait_v2/best.pt --anatomy runs/direct/transfer_shape/anatomy.npz --pose Neutral --out runs/direct/globe_adapt
~~~

위 PyTorch 경로는 원래의 globe 모델에 새 비율 가중치를 연결한다. 이전과 같이 `--anatomy`를 생략하면 단일 Vincent 모델이다. 학습 및 로컬 교정 재현에는 기존 [기본 모델 실험](direct.md) 및 [Vincent](globe.md)의 원본 데이터, 리그 촬영본, 가중치와 패치 캐시가 필요하다. 기본 모델 PC의 경로를 기준으로 한다.

~~~sh
python tools/direct.py transfer
python tools/direct.py evidence
python tools/direct.py cross_eval --cache --export
python tools/direct_surface_review.py
python tools/direct_cross_report.py
python tools/direct_portable_check.py --fresh
~~~

동일한 이력에서 `cross_eval`의 `--cache`를 생략하면 교정용으로 분리된 CPU 특징과 원래 예측을 사용한다. 교정 입력은 관련 프로젝트의 승인된 읽기 전용 경로에 있어야 한다. 교정 결과는 학습 데이터에 합치지 않는다. 이번 학습은 로컬에서 수행했다. H100 또는 원격 3090 실기는 확인하지 않았다.
