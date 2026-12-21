# `total-motion`

Stage 8 (**`Motion · 모션 · 게임 조합`**)용 정준 클립 검증·출처 관리·FK/IK·리타겟·SOMA 교환·인비트위닝·스킨/접지 점검·인계 패키지입니다.

- 담당 파이프라인 단계: [total-3d/README.md](../../skills/total-3d/README.md) · `Motion`
- 설계/수용 기준: [docs/dev/total-motion/handoff.md](../../docs/dev/total-motion/handoff.md)

## CLI 명령 (`total-motion`)

모든 명령은 `--catalog <approved.json>`과 `--clip`/`--mesh` 또는 `--request <job.json>`으로 실행합니다.

| 명령 | 역할 |
| :--- | :--- |
| `import-glb` | 승인된 GLB 동작을 정준 클립 형식으로 가져오기 |
| `validate` | 클립 구조·출처·사용권 확인 |
| `fk` / `ik` | 월드 자세 평가 및 사지 목표 제어 |
| `map` / `retarget` | 본 대응표 컴파일(`ue5_soma30` 프로파일 포함) 및 동명·동일 부모 계층 체형 전환 |
| `to-soma` / `from-soma` / `restore-soma` | SOMA 77본 교환 및 `--preserve` 잔차 복원 |
| `inbetween` | 적격 클립의 두 키포즈 사이 Transition 생성(선택 `--plant-feet`) |
| `audit` | 실제 지지 구간·발바닥 이동·스킨 교차·루프 경계 점검 |
| `handoff` | 게임 설정 계획(`--plan`) 기준 인계 파일 생성/확인 |

## 라이선스 예외 범위 (로컬 추론 전용)

- **MotionBricks (OQ-05)**: NVIDIA Open Model Agreement 준수 및 출처·해시를 확인한 공식 SOMA 가중치의 로컬 추론만 허용. BONES 평가 샘플·파생 클립·재배포·학습 제외.
- **Kimodo (OQ-07)**: 공식 `Kimodo-SOMA-RP-v1.2`와 기본 LLM2Vec 인코더(`Meta-Llama-3-8B-Instruct`)의 약관·접근 승인·출처·해시를 확인한 로컬 추론만 허용.

## 설치 및 테스트

```powershell
python -m pip install -e packages/total-core -e packages/total-motion
python -m pytest -q packages/total-motion/tests
```

## 교체 · 독립성 경계

- `total-core`에만 의존합니다. 직접 키잉(Blender/Sequencer)이나 기존 엔진 클립만 쓰는 프로젝트에서는 이 패키지를 생략할 수 있습니다.
