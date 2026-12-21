# Total 3D 파이프라인 (`total-3d`)

> **파이프라인 Mermaid 정본(SSOT) & 양방향 싱크 규칙**
> 이 파일의 Mermaid 다이어그램과 단계별 모듈 목록이 `total-3d`의 정본입니다. 단계·분기·레시피·`packages/*`를 추가, 교체, 삭제할 때는 반드시 **[SKILL.md](SKILL.md)**와 함께 갱신합니다. (로드맵 검증 현황·세부 실행 카드는 [3d-pipeline-flow.md](../../docs/dev/total-series-roadmap/3d-pipeline-flow.md) 참고.)

- **세션 시작**: 프로젝트 루트의 `ART.md`([ART_TEMPLATE.md](../ART_TEMPLATE.md))를 먼저 읽어 아트 스타일과 기존 에셋 맥락을 확인합니다.
- **공용 진입점**: 컨셉 논의 → 실제 게임 모습 기준 컨셉 아트 완성([COMMON.md §0](../COMMON.md#0-세션-연속성artmd-및-공용-진입점-concept)).
- **교환 기준**: 단계 간에는 표준 GLB(무텍스처·멀티 슬롯 포함), Blender 편집 원본은 `.blend`로 보존합니다.

---

## 1. 전체 3D 파이프라인 흐름

실선은 제작·분기, 점선은 원인이 있는 단계로 돌아가는 국소 수정 경로입니다. 중간 산출물이 있으면 해당 단계로 바로 진입합니다.

```mermaid
flowchart TB
  ART["ART · 프로젝트 루트 ART.md 로드<br/>스타일 · 기존 에셋 · 작업 메모"] --> Concept["Concept · [공용 진입점] 컨셉 확정<br/>컨셉 논의 → 실게임 기준 컨셉 아트 완성"]
  Concept --> Split["Split · Step 0 · 파츠 분할 & 제작 계획<br/>3D 파츠 분리 · 소켓 · 슬롯 · 접근법 결정"]
  Split --> S1["S1 · Stage 1 · 형상 (Shape)<br/>Blender 직접/절차 조형 · AI 3D · 외부 메시"]
  ExtHigh["외부 하이폴리"] -.-> S2
  ExtGLB["외부 게임용 GLB"] -.-> S3
  ExtGLB -.-> S4
  ExtRig["기존 리그 · 클립"] -.-> Rig
  S1 --> S2["S2 · Stage 2 · 위상 · UV (Retopo & UV)<br/>total-retopo · Blender · xatlas/LSCM"]
  S1 -->|게임 메시 직출| S3
  S2 --> S3["S3 · Stage 3 · 텍스처 · 표면 (Texture)<br/>total-texture · Cycles 베이크 · 페인팅"]
  S2 -->|기존 맵 또는 무텍스처| S4
  S3 --> S4["S4 · Stage 4 · 재질 · 프리뷰 (Material)<br/>total-material · 경량 프리뷰 · 레시피"]
  S4 --> Assemble["Assemble · Stage 5 · 조립 · 절차 배치 (Assemble / PCG)<br/>소켓 조립 · GN/PCG · 룩 보정"]
  Assemble --> Engine["Engine · Stage 6 · 엔진 임포트 (Engine Import)<br/>UE 메시 · 재질 · 충돌체 · 소켓"]
  Engine -->|정적| Done["Done · 납품 & ART.md 갱신<br/>실게임 확인 · 채택본 기록"]
  Engine -->|가동| Rig["Rig · Stage 7 · 리깅 (Rigging · 가동 시)<br/>기존 리그 · 직접 리깅 · 초벌 AI 리그"]
  Rig --> Motion["Motion · Stage 8 · 모션 · 게임 조합 (Motion · 가동 시)<br/>재사용 · 직접 키잉 · total-motion · UAF/Chooser"]
  Motion --> Done
  S4 -.->|형상/위상/표면 국소 수정| S1
  Assemble -.->|파츠 룩/접합 수정| S4
  Engine -.->|재질/충돌 설정 수정| Assemble
  Motion -.->|변형/웨이트 수정| Rig
```

## 2. 하위 상세 흐름

### 파츠 제작 (`Split → S1 → S2 → S3 → S4`)

```mermaid
flowchart TB
  Split["Split · 파츠 분할 & 단독 기준 이미지<br/>게임 메시 / 베이크 전용(HP) / 반복 마스터"] --> S1["S1 · 형상<br/>직접·절차 조형 / AI 3D / 혼합"]
  S1 --> S2["S2 · 위상·UV<br/>변형·얇은 셸·기계·유기·LOD + UV 전개"]
  S1 -->|게임 메시 직출| Mesh["게임 메시 준비<br/>슬롯 · 소켓 · UV 확인"]
  S2 --> Mesh
  High["베이크용 하이폴리"] --> Bake["노멀 · AO 등 기하 베이크"]
  Mesh -->|베이크 시| Bake
  Bake --> S3["S3 · 텍스처 · 표면<br/>정렬 뷰 전사·그래디언트·데칼·페인팅"]
  Mesh -->|표면 제작| S3
  Mesh -->|기존 맵 / 무텍스처| S4["S4 · 재질 · 프리뷰<br/>material.json · 프리뷰 · 레시피"]
  S3 --> S4
  S4 -.->|필요 시 원인 단계만 재작업| S1
```

### 모션 · 게임 조합 (`Motion`)

```mermaid
flowchart TB
  Plan["구간 · 본 영역별 계획<br/>루트 이동 주체 · 접촉 · 이벤트"] --> Reuse["기존 클립 재사용 · 리타겟"]
  Plan --> Key["직접 키잉<br/>Blender · Sequencer · 영상 참고"]
  Plan --> Draft["초안 생성 (선택)<br/>Kimodo · MotionBricks · VLM 키잉"]
  Reuse --> Clip["클립 후보 & 변환<br/>total-motion (import / map / retarget / inbetween)"]
  Key --> Clip
  Draft --> Clip
  Clip --> UE["UE 게임 조합<br/>UAF · Chooser · Pose Search · 실시간 IK/물리"]
  UE -.->|실패 구간만 수정| Clip
```

---

## 3. 보유 자료별 중간 진입

| 보유한 자료 | 권장 시작 단계 | 먼저 확인할 것 |
| :--- | :--- | :--- |
| 아이디어 · 러프 메모 | `Concept` | `ART.md` 스타일 기준, 실게임 카메라·배경·스케일 |
| 확정 컨셉 아트 | `Split` | 파츠 분리 기준(변형·셰이더·반복·베이크 전용), 예산 |
| 외부 하이폴리 메시 | `S2` | 분리할 파츠, 변형 부위, 베이크용 원본 보존 |
| 게임용 GLB + UV | `S3` (맵 있으면 `S4`) | 노드·슬롯·표면·UV, 사용권 |
| 채택 파츠 · 조립본 | `Assemble` 또는 `Engine` | 채택 버전과 소켓·배치·레시피 일치 |
| 기존 리그 · 클립 | `Rig` 또는 `Motion` | 기준 자세, 스케일, 본 대응, 이동 루트, 사용권 |

---

## 4. 단계별 레시피 · `packages` · 워크플로 목록 (교체 가능한 모듈 풀)

각 항목은 독립 모듈입니다. 신기술 도입·교체·삭제 시 해당 모듈을 수정하고 이 표와 [SKILL.md](SKILL.md)의 표를 함께 갱신합니다.

| 단계 ID | `packages/*` | 스킬 내 레시피 (`modules/` · `tracks/`) | ComfyUI 워크플로 (`total-comfy`) | 선택 외부 스킬 / 보조 도구 |
| :--- | :--- | :--- | :--- | :--- |
| `Concept` | — | [reference-pack.md](modules/reference-pack.md) | `text-to-image-moss`, `text-to-image-krea2`, `ref-to-image-moss-snapref`, `image-edit-qwen`, `image-edit-ph3`, `image-split-multiview-2x2` | API 이미지 생성(선택), `ART.md` |
| `Split` | `total-core` (좌표·소켓 규약) | [tracks/*.md](tracks/prop-item.md), [reference-pack.md](modules/reference-pack.md), [kinematic-clearance.md](modules/kinematic-clearance.md) | — | `ART.md` 작업 이력 |
| `S1` | `total-core` | [direct-modeling-hygiene.md](modules/direct-modeling-hygiene.md) | `3d-gen-trellis2`, `3d-gen-trellis2-mv`, `3d-gen-pixal3d`, `3d-gen-pixal3d-mv`, `3d-gen-vecshape`, `3d-refine-direct3d-v3`, `3d-refine-direct3d-v3-mv`, `3d-refine-hi3d`, `3d-hair-hairdeck` | `blender-skills` (`blender-hardsurface-modeling`, `blender-geometry-nodes`), Poly Haven CC0 |
| `S2` | `total-core` (LSCM UV·소켓), [`total-retopo`](../../packages/total-retopo/README.md) | [retopology.md](modules/retopology.md) | `3d-retopo-squadgen` | `blender-skills` (`blender-retopology-uv`, `blender-game-optimization`), 선택 `stroke_retopo` 애드온 |
| `S3` | `total-core`, [`total-texture`](../../packages/total-texture/README.md) | [baking-pbr.md](modules/baking-pbr.md), [shading-npr-anime.md](modules/shading-npr-anime.md) | `3d-texture-ultratex` *(상용 생성 허가 주의)* | [`blender-ucupaint-texturing`](../blender-ucupaint-texturing/SKILL.md), `blender-skills` (`blender-pbr-materials`, `blender-stylized-npr`, `blender-texture-baking`) |
| `S4` | `total-core`, [`total-material`](../../packages/total-material/README.md) | [shading-npr-anime.md](modules/shading-npr-anime.md), [unreal-lookdev-and-export.md](modules/unreal-lookdev-and-export.md) | — | `total-preview` CLI (경량 프리뷰) |
| `Assemble` | `total-core`, [`total-material`](../../packages/total-material/README.md) (`calibrate`) | [kinematic-clearance.md](modules/kinematic-clearance.md), [verification-gate.md](modules/verification-gate.md) | — | `blender-skills` (`blender-geometry-nodes`), [clash_check.py](scripts/clash_check.py) |
| `Engine` | [`total-material`](../../packages/total-material/README.md) (`recipe`) | [unreal-lookdev-and-export.md](modules/unreal-lookdev-and-export.md), [verification-gate.md](modules/verification-gate.md) | — | `unreal-skills` (`unreal-mcp`), `ue5-but-ue6-like`, `blender-export-pipelines`, [`total-vfx`](../total-vfx/SKILL.md) |
| `Rig` | `total-core` | [rigging-and-uaf.md](modules/rigging-and-uaf.md), [kinematic-clearance.md](modules/kinematic-clearance.md) | `3d-rig-skintokens` | `blender-skills` (`blender-character-rigging`), `unreal-skills` (Control Rig) |
| `Motion` | `total-core`, [`total-motion`](../../packages/total-motion/README.md) | [rigging-and-uaf.md](modules/rigging-and-uaf.md) | `video-gen-minimaxh3`, `video-postprocess` *(목표·참고 영상용)* | [`animation-12-law`](../animation-12-law/SKILL.md), `blender-skills` (`blender-animation`), MotionBricks / Kimodo *(허용 예외 범위 내 로컬 추론)* |
| 선택 보조 | — | [unreal-canvas-stages.md](modules/unreal-canvas-stages.md), [verification-gate.md](modules/verification-gate.md), [viewport-timelapse.md](modules/viewport-timelapse.md) | `system-clear-memory` | [`total-board`](../total-board/SKILL.md), [review_sheet.py](../shared/review_sheet.py), [probe_env.py](../shared/probe_env.py), [side_by_side.py](scripts/side_by_side.py) |
