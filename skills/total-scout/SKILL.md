---
name: total-scout
description: 새 기술·버전·모델 또는 실물 제작에서 얻은 기법을 평가하고, 승인 시 스킬의 경로(route)와 레시피·패키지·독립 도구의 설치 및 사용법을 함께 관리한다.
---

# Total Scout (`total-scout`)

링크 설치 시 이 문서의 실제 경로(`Path(...).resolve(strict=True)`)를 먼저 구해 그 위치에서 상대 링크를 엽니다. 원본 읽기가 차단되면 필요한 권한을 요청합니다.

> **파이프라인 Mermaid 정본(SSOT) & 양방향 싱크**
> 전체 평가·반영 흐름은 **[README.md](README.md)**에 있습니다. 이 `SKILL.md`는 `README.md`의 6단계 ID(`Intake → Gate → Map → Compare → Verdict → Sync`)를 그대로 따르며, 단계나 판정 기준을 바꿀 때는 **`README.md`와 `SKILL.md`를 항상 함께 갱신**합니다.

- 공용 규약(플러그형 모듈 관리·양방향 싱크): **[COMMON.md](../COMMON.md)**
- 강제 상태 파일이나 형식적 점수표를 만들지 않고, **라이선스·호환성·대체 가치** 판단과 **정확한 표 동기화**에 집중합니다.

---

## 실행 흐름 (`README.md` 단계 ID와 1:1 싱크)

### `Intake` · 원본 수집 & 사실 추출
- 새 기술, 기존 버전 교체, 프로젝트에서 반복된 제작 문제 중 무엇인지 확인합니다. 기존 경로와 대상 버전, 보존할 입력·산출물을 먼저 정합니다.
- 제공된 URL(GitHub, Hugging Face, 논문, 블로그, 공식 문서)의 실제 구현 정보를 읽습니다. 마케팅 요약이나 데모 영상만 보고 결론 내리지 않습니다.
- 최소한 다음 사실을 추출합니다:
  - **기능 요약 및 I/O**: 입력 포맷 → 출력 포맷(표준 GLB, OBJ, PNG/FrameSet, NPZ, Blender 애드온, ComfyUI 노드 등)
  - **코드와 모델 가중치**: 별도 체크포인트·사전학습 모델·API·외부 데이터 의존 여부
  - **환경 및 실행성**: OS/빌드 도구, Python/Rust/C++/Blender/UE 요구 버전, 로컬 PC 기준 실행 가능성
  - **유지보수 상태**: 최근 커밋/릴리스, 이슈 반응, 문서 완성도, 전이 의존성
- 확인되지 않은 항목은 추측하지 않고 **"미확인"**으로 표시합니다.
- 게이티드 저장소(`401` 등) 때문에 배포 `config.yaml`이나 모델 카드 원문을 직접 읽지 못하면 **"코드 기본값 확인 / 게이티드 배포 설정 미확인"**으로 분리해 적습니다.

### `Gate` · 필수 불변식 필터
- **상용 라이선스 (코드와 가중치를 반드시 분리 확인)**:
  - 허용: `MIT`, `Apache-2.0`, `BSD`, `CC0`, 프로세스 격리된 `GPL-3.0`(외부 CLI·Blender 헤드리스).
  - 제외: `AGPL`, 비상용(`NC`), `NoAI`, 지역 제한(`Hunyuan3D` 계열 등), 공식 MMD, 평가 전용 데이터(`BONES` 샘플 등).
  - **자주 놓치는 함정**: *"코드는 MIT인데 사전학습 가중치나 기본 인코더가 NC/연구 전용"*인 경우를 반드시 분리해 확인합니다.
- **아키텍처·품질 하한**:
  - 상용 게임 납품(ZZZ급) 기준에 부합하는지, 표준 교환 경계(3D: GLB + 정준 좌표/파츠 분리, Pixel: `FrameSet`/무손실 1× PNG)로 연결 가능한지, 특정 부위 스키마를 강제하지 않는지 점검합니다.
- 게이트를 통과하지 못하면 통합 검토를 멈추고 바로 `Verdict`(`Reject`, 또는 별도 약관·예외 승인이 필요하면 `Hold`)로 넘어갑니다. 이 경우 `Compare` 비교표는 생략하거나 참고용 1줄 요약만 남겨도 됩니다.

### `Map` · 파이프라인 단계 매핑
- 해당 매체의 요소별 선택표에서 [레시피](../../recipes/README.md)와 도구까지 따라갑니다. 판단 실수라면 기법·검수 기준을 고치고, 직접 짜기 쉬운 프로젝트 코드는 남겨 둡니다. 경로가 없으면 추가가 필요한 이유부터 확인합니다.
- 후보가 어느 단계 슬롯에 들어가고 현행 담당 모듈(Incumbent)이 무엇인지 아래 정본 표를 직접 읽어 특정합니다:
  - 3D: [total-3d/README.md](../total-3d/README.md) (`Concept`, `Split`, `S1`~`S4`, `Assemble`, `Engine`, `Rig`, `Motion`, 선택 보조) + [total-3d/modules/INDEX.md](../total-3d/modules/INDEX.md)
  - Pixel / HD-2D: [total-pixel/README.md](../total-pixel/README.md) (`Concept`, `P0`~`P4`)
  - ComfyUI 워크플로: [total-comfy/samples.md](../total-comfy/samples.md)
  - VFX: [total-vfx/SKILL.md](../total-vfx/SKILL.md)
  - 독립 도구: 해당 패키지의 README와 실제 진입점([픽셀](../../packages/total-pixel/README.md) 포함).
- 단일 도구가 여러 단계를 덮는 경우(예: `S1` 형상 + `S3` 텍스처) 각 단계별로 쪼개서 매핑합니다.
- 현행 워크플로·레시피 문서에 `License / Views / VRAM` 등 비교 메타데이터가 없으면 추측하지 말고 `미확인`으로 두거나 필요 시 업스트림을 확인합니다.

### `Compare` · 대체 가능성 비교 & 선택 실증
- **1차 비교표 (문서·코드 기반)**: 현행 모듈과 후보를 아래 항목으로 나란히 비교합니다.
  - 적용 단계 | 라이선스(코드 / 가중치) | I/O·교환 호환성 | 품질·기능 격차 | 속도·VRAM/RAM | 설치·격리 비용 | 대체 범위(`전면` / `특정 조건` / `보완` / `대체 불가`)
- **2차 실물 비교**: 새 제작 경로를 채택하기 전에는 같은 입력·시점에서 직접 작성한 코드나 기존 방법과 품질·부분 수정 비용을 비교합니다. 도구는 독립 환경에서 설치·최소 실행·출력 재개방까지 확인합니다. 단순 문구 정리는 영향받는 링크와 사실만 대조합니다.
  - 기본 도형 대역 메시 금지(`AGENTS.md` #1). 권리가 확인된 적격 실물 에셋으로 동일 조건에서 품질·실행 시간·메모리를 비교합니다.
  - 문서·코드만 검토했다면 보고서에 반드시 **"문서·코드 기준 1차 평가 (실물 미검증)"**라고 적습니다.

### `Verdict` · 판정 보고 & 반영 전 확인
- [README.md §2](README.md#2-판정-유형-verdict) 기준에 따라 `Replace` / `Add` / `Hold` / `Reject` 중 하나를 제시합니다.
- **반영 전 확인**: 사용자가 *"바로 업데이트/반영해"*라고 명시하지 않았다면, **판정 보고서와 수정 예정 파일 목록을 먼저 보여주고 승인을 받은 뒤** `Sync`로 넘어갑니다.

### `Sync` · 스킬 표 & 문서 양방향 업데이트
- `Hold`·`Reject`는 정식 경로에 넣지 않습니다. 승인된 변경은 관련 대상만 갱신합니다. 요소별 선택표에는 조건과 링크만, 개별 레시피에는 기법·검수·복귀 방법만 남깁니다. 대체할 때는 구 경로의 호출처를 검색하고 이전 버전으로 돌아갈 방법을 남깁니다.
- 승인 후 [COMMON.md §2](../COMMON.md#2-플러그형-모듈레시피-관리-및-양방향-싱크-규칙)와 [README.md §3](README.md#3-승인-시-업데이트-대상-매핑-sync)에 따라 **영향받는 표를 한 번에 싱크**합니다:
  1. `total-3d`: `skills/total-3d/README.md` ↔ `skills/total-3d/SKILL.md` *(단계 구조 자체가 바뀌면 `docs/dev/total-series-roadmap/3d-pipeline-flow.md` 포함)* + `skills/total-3d/modules/INDEX.md` 및 해당 레시피·트랙
  2. `total-pixel`: `skills/total-pixel/README.md` ↔ `skills/total-pixel/SKILL.md` + `skills/total-pixel/pixel-composer/references/*`
  3. `total-comfy`: `skills/total-comfy/samples.md` + `workflows/<name>.md` *(신규·수정 시 비교 재사용을 위해 `License / Views / VRAM` 1줄 요약 포함; 대체된 구형은 `workflows/deprecated/`)*
  4. `total-vfx`: `skills/total-vfx/SKILL.md` + `skills/total-vfx/references/INDEX.md`
  5. 독립 도구: 패키지 README 또는 특화 스킬에 환경 격리, 버전과 라이선스, 최소 준비·실행 명령, 입력과 예상 출력, 검사법, 실패 시 대안을 명시합니다. 전역 구조가 달라질 때만 루트 안내도 수정합니다.
  6. 채택·기각 근거를 남겨야 할 만큼 큰 결정이면 `docs/dev/` 또는 `docs/decisions/`에 간결히 기록합니다.
- **마무리 확인**: 수정한 문서의 상대 링크가 모두 유효한지, `README.md` ↔ `SKILL.md` 단계 ID와 모듈 표가 일치하는지, 개인 절대 경로가 없는지 점검하고 변경 요약을 알립니다.

---

## 권장 판정 보고서 형식

```markdown
## Scout 평가: <기술명> (<원본 링크>)
- **검증 수준**: 문서·코드 기준 1차 평가 (실물 미검증) | 실물 벤치마크 완료 (<대상 에셋>)
- **판정**: `Replace` | `Add` | `Hold` | `Reject` — <한 줄 결론>
- **적용 단계**: `<total-3d S2 / total-pixel P2 / total-comfy 등>` (현행: `<기존 모듈명>`)

### 라이선스 · 실행성 게이트
- 코드: `<라이선스 / 출처>`
- 가중치 · 기본 인코더 · 데이터: `<라이선스 / 출처 / 미확인 여부 — 게이티드 401 시 "코드 기본값 확인 / 게이티드 배포 설정 미확인" 분리 표기>`
- 로컬 환경(Windows 11, 16GB VRAM): `<가능 / 조건부 / 불가 / 미확인>`

### 현행 모듈 vs 후보 비교 *(Gate 불합격 시 생략 또는 참고용 1줄 요약 허용)*
| 항목 | 현행 (`<모듈명>`) | 후보 (`<기술명>`) | 비고 |
| :--- | :--- | :--- | :--- |
| I/O · 교환 호환성 | | | |
| 품질 · 기능 | | | |
| 속도 · VRAM/RAM | | | |
| 설치 · 격리 · 유지보수 비용 | | | |
| 대체 범위 | | | `전면` / `특정 조건` / `보완` / `대체 불가` |

### 반영 예정 파일 (`Sync` 승인 시)
- `<Replace/Add: skills/total-3d/README.md, skills/total-3d/SKILL.md 등>`
- `<Reject/Hold: 없음 (선택 기록 위치: docs/dev/ 등)>`
```
