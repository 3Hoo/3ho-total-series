# FaceHead

컨셉 이미지 한 장에서 저폴리 헤드와 표정 변형을 내는 로컬 모델의 훈련 도구입니다. 승인 데이터 검증·매니페스트 구성, 고정 이미지 인코더의 특징 캐시, PyTorch 학습·체크포인트 재개를 제공합니다. 수치 스모크는 얼굴 파일이나 체크포인트 다운로드 없이 실행됩니다. 제작급 얼굴 생성 성능은 별도 검증 대상입니다.

## Linux GPU 시작

x86_64 Linux, CUDA 12.8 바이너리와 호환되는 NVIDIA 드라이버, 인터넷, 충분한 디스크가 필요합니다. 시스템 CUDA Toolkit 설치는 필요하지 않습니다. RTX 3090의 예상 실행 설정은 BF16입니다.

```bash
bash scripts/bootstrap.sh
export PATH="$HOME/.local/bin:$PATH"
uv run --no-sync python -m face_head smoke --device cuda --out runs/smoke-01
```

이 `smoke` 명령은 기본 전역 모델만 검사합니다. 수치 훈련 결과의 최소 확인은 `FACE_HEAD_TRAINING_SMOKE_OK` 및 `resume_exact: true`입니다. 출력 디렉터리는 실행마다 새로 선택합니다. 실제 가중치까지 미리 받아 검사하려면 `bash scripts/bootstrap.sh --encoder`를 실행합니다.

현재 소스의 `train --decoder global|vertex`는 같은 단일뷰 특징 팩에서 전역 회귀 또는 공통 베이스의 정점별 변형 예측을 학습합니다. 기존 v0.1 번들에는 전역 회귀만 있습니다. [학습 후보의 범위와 검증](docs/dev/image-to-rigged-head/tasks/T5.md)을 참조하세요.

서버 한 번 다운로드, 체크포인트 재개, 승인 데이터 준비 절차는 [인계 문서](docs/dev/image-to-rigged-head/handoff.md)에서 시작합니다.
