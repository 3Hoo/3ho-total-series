# Rig-Graph Head

**현재 실험:** [공개 모델 재현 및 차트 생성 연구 (PDF)](runs/published-head-study/paper.pdf) · [생성된 시트/폐안구 4초 모션](runs/atlas-head-final/chart-blink.mp4) · [작가 원본과 생성 형상 비교](runs/atlas-head-final/heads.png) · [코드와 재현](published_rig/ENVIRONMENT.md). 공식 PartCrafter·SOAP RGB를 각각 실행하고, 별도로 정식 ONet·ConvONet·DiffusionNet·AtlasNet 구현을 얼굴 과제에 맞춰 학습했다. 최종 차트 모델은 RGB 한 장에서 열린 눈 시트 또는 닫힌 안구와 용접된 눈꺼풀 루프를 구성한다. 표현 문법과 닫힘 조건은 설계된 제약이다. 제작급 닮음·구강 리그·시트형의 독립 제작 계열 전이는 달성하지 않았다.

## 이전 실험: 정점 인덱스 차이 직접 예측

[NativeHead 연구 초안 (PDF)](runs/native-head-film-anime/paper.pdf) · [학습·평가 원자료](runs/native-head-film-anime/summary.json) · [마녀 이미지 단독 추론 결과](runs/native-head-film-anime/witch.png). [실제 학습 코드](native_gen/train.py)는 작가 원본의 가변 면 연결과 알려진 표정 변위를 지도한다. 베이스 메시 없이 정점·면·부위·모프를 **예측하는 경로는 실행되지만, 독립 계열의 애니메이션용 머리를 생성하는 데 실패했다.** Akane·마녀는 훈련에 사용하지 않는다.

캐시된 데이터와 가중치가 있는 Windows 환경에서의 예:

```powershell
python native_gen/train.py runs/native-head-film-anime/pack runs/new-training --epochs 12
python native_gen/generate.py runs/native-head-film-anime/model/last.pt portrait.png prediction.npz
```

첫 명령에는 PyTorch CUDA, NumPy가 필요하다. 새 RGB를 받는 두 번째 명령에는 Pillow와 [DINOv2](https://github.com/facebookresearch/dinov2)의 코드·ViT-L/14 reg4 가중치가 추가로 필요하다. 기본 설치 위치가 다르면 `--dino-src`와 `--weights`로 지정한다. 출력 NPZ는 검사할 숫자 배열이지 검수된 Blender 에셋이 아니다. 여러 시점은 같은 캐릭터의 독립 입력이며 인물 수를 늘리지 않는다. [연구 제안과 사전 구조 실험](study.md)의 가상 레코드·조건부 flow는 NativeHead 학습 점수와 별개다.

[마녀 눈 3D 가동 데모](docs/dev/witch-eye/handoff.md)는 기존 제작 얼굴에 이미지 조건부 눈꺼풀을 새로 구성한다. [영상](runs/witch-eye-release/rig/Witch_EyeRig.mp4)과 [Blender 원본](runs/witch-eye-release/rig/Witch_EyeRig.blend)을 볼 수 있다. 절차적 눈 리그 시연과, 별도의 TOPOS 머리 생성 실험 및 학습 모델의 성능 평가는 구분한다.

## 가상 레코드 실험 재현

[FaceHead의 잠금 환경](../face-head/pyproject.toml)과 같은 Python 3.12 / PyTorch 2.8.0+cu128 / NumPy를 사용한다. 아래는 해당 Python이 활성화된 Linux에서 이 디렉터리를 기준으로 실행하는 명령이다. RTX 5070 Ti, WSL2가 실측 환경이다. 3090은 미검증이다.

```bash
export CUBLAS_WORKSPACE_CONFIG=:4096:8
export OMP_NUM_THREADS=1
python -m unittest discover -v
for arm in local context typed; do
  python structural_probe.py "$arm" --out runs/reproduction
done
for arm in local context typed; do
  python structural_probe.py "$arm" --sealed --out runs/reproduction
done
python analyze.py runs/reproduction
python profile_flow.py --out runs/reproduction
```

`structural_probe.py`는 시드별 체크포인트, 가상 계열별 혼동행렬·연결 정확도와 입력-라벨 대응을 깨뜨린 대조군 결과를 보존한다. 새 실험은 새 출력 디렉터리를 사용한다. `analyze.py`는 계열 단위 paired bootstrap을 계산한다. `profile_flow.py`는 지정한 디렉터리에 새 `flow-profile.json`을 생성하며 기존 프로필을 덮어쓰지 않는다. [이산 분할 수 모듈](layout_budget.py)은 작은 사각 패치 프로그램의 정수 제약을 검사한다. 학습 결과와 profiling은 서로 다른 신경망에 대한 것이다.

[고정 test 결과](runs/structural-01/summary.json) · [개발 split AutoResearch 로그](runs/native-session/.auto/log.jsonl) · [flow 측정 범위](runs/structural-01/flow-profile.json). 폐기할 수 있는 재현 세션의 체크포인트 대신 실제 결과를 인용할 때는 split, 분모, 시드, 코드 및 데이터 생성 규칙을 함께 인용한다.
