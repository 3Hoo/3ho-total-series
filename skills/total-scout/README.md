# Total Scout (`total-scout`)

> **파이프라인 Mermaid 정본(SSOT) & 양방향 싱크 규칙**
> 이 파일의 Mermaid 다이어그램과 단계별 판정·업데이트 매핑이 `total-scout`의 정본입니다. 단계나 판정 기준을 바꿀 때는 반드시 **[SKILL.md](SKILL.md)**와 함께 갱신합니다.

외부 신기술(Git 저장소, 논문, 블로그, 공식 문서)을 제공받았을 때, **① 실제 구현 사실을 추출하고 ② 필수 불변식(특히 코드·가중치 분리 라이선스)을 통과하는지 거른 뒤 ③ 현행 파이프라인 단계와 모듈에 대조·비교하고 ④ 승인 시 스킬의 모듈 표와 문서를 양방향으로 갱신**하는 지원 스킬입니다.

---

## 1. 평가 · 반영 흐름

```mermaid
flowchart TB
  Intake["Intake · 원본 수집 & 사실 추출<br/>Git · 논문 · 블로그 · 코드/가중치/의존성"] --> Gate["Gate · 필수 불변식 필터<br/>상용 라이선스(코드·가중치 분리) · 로컬 실행성 · 품질 하한"]
  Gate -->|통과| Map["Map · 파이프라인 단계 매핑<br/>total-3d / total-pixel / total-comfy 현행 모듈 대조"]
  Gate -.->|미달 · 예외 승인 필요| Verdict
  Map --> Compare["Compare · 대체 가능성 비교 & 선택 실증<br/>품질 · I/O · 속도/VRAM · 유지보수 비용"]
  Compare --> Verdict["Verdict · 판정 보고<br/>Replace / Add / Hold / Reject"]
  Verdict -->|승인 시 Replace · Add| Sync["Sync · 스킬 표 & 문서 양방향 업데이트<br/>README.md ↔ SKILL.md · INDEX · catalog"]
  Verdict -.->|Hold · Reject · 미승인| End["종료 · 보류/기각 근거 공유"]
  Sync --> End
```

---

## 2. 판정 유형 (`Verdict`)

| 판정 | 의미 | 반영 범위 |
| :--- | :--- | :--- |
| **`Replace`** | 현행 모듈을 전면 또는 기본 경로로 대체 | 신규 모듈을 표의 기본/우선 슬롯으로 올리고 구형은 보조·`deprecated/`로 이동 |
| **`Add`** | 특정 조건·도메인에서 기존과 병행할 슬롯 추가 | 언제 기존 대신 쓰는지 선택 기준을 명시해 표에 추가 |
| **`Hold`** | 유망하나 약관·실증·성숙도 확인 대기 | 모듈 표에 기본 경로로 넣지 않고 보류 사유 및 해소 조건을 기록 |
| **`Reject`** | 라이선스·품질 하한·중복·비호환으로 기각 | 표에 반영하지 않고 사유와 재검토 조건을 보고 |

---

## 3. 승인 시 업데이트 대상 매핑 (`Sync`)

| 변경 대상 | 함께 갱신할 파일 |
| :--- | :--- |
| `total-3d` 모듈 / 레시피 / 패키지 | [total-3d/README.md](../total-3d/README.md) ↔ [total-3d/SKILL.md](../total-3d/SKILL.md) *(단계 흐름 변경 시 [3d-pipeline-flow.md](../../docs/dev/total-series-roadmap/3d-pipeline-flow.md) 포함)* + [total-3d/modules/INDEX.md](../total-3d/modules/INDEX.md) 및 해당 레시피·트랙 문서 |
| `total-pixel` 도구 / 레시피 | [total-pixel/README.md](../total-pixel/README.md) ↔ [total-pixel/SKILL.md](../total-pixel/SKILL.md) + `skills/total-pixel/pixel-composer/references/*` |
| `total-comfy` 워크플로 | [total-comfy/samples.md](../total-comfy/samples.md) + `skills/total-comfy/workflows/<name>.md` *(대체된 구형은 `workflows/deprecated/`)* |
| `total-vfx` 레시피 | [total-vfx/SKILL.md](../total-vfx/SKILL.md) + [total-vfx/references/INDEX.md](../total-vfx/references/INDEX.md) |
| 공용 / 스테이지 패키지 (`packages/*`) | `packages/<pkg>/README.md` + 루트 [README.md](../../README.md) + [AGENTS.md](../../AGENTS.md) |
| 중요한 채택·기각 근거 | `docs/dev/` 또는 [docs/decisions/](../../docs/decisions/INDEX.md)에 간결히 기록 |
