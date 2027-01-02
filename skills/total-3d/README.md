# Total 3D 파이프라인 (`total-3d`)

> [통합 제작](../total/SKILL.md)에서 시작합니다. 이 문서는 전체 단계와 도구 목록, [3D 참조](../total/references/3d.md#요소별-레시피)는 요소별 선택표를 담습니다. [모션](../total/references/motion.md) · [실물 검증 범위](../../docs/dev/total-series-roadmap/3d-pipeline-flow.md)

- **시작과 재개**: [Total](../total/SKILL.md)에서 프로젝트 `ART.md`와 에셋 `handoff.md`를 읽고 현재 파츠의 `part.md`와 실물을 대조합니다.
- **공용 진입점**: 본제작 전에 전체와 각 파츠의 최종 룩 원화·비교 조건을 확보하고, [정량 검증 루프](../total/SKILL.md#정량-검증과-수정-루프)로 수정 전후를 확인합니다([공통 규칙](../total/SKILL.md)). 저폴리 손맵·천·밧줄·표면 제작법과 감면 검사는 [요소별 레시피](../total/references/3d.md#요소별-레시피)에서 선택합니다.
- **교환 기준**: 편집 원본은 `.blend`, 단계 간 교환은 표준 GLB(무텍스처·멀티 슬롯 포함), 엔진용 파일은 별도로 보존합니다. [GLB 재임포트](modules/verification-gate.md#5-2단-익스포트-라운드트립-검증-export-round-trip) 후 엔진 전용 셰이더·동작과 정지 대체 표현의 차이를 인계합니다.

---

## 1. 전체 3D 파이프라인 흐름

실선은 제작·분기, 점선은 중간 진입과 국소 수정입니다. 기존 에셋도 [파츠별 제작표](../total/SKILL.md#파츠별-제작표)에서 원화와 작화·절차의 역할을 먼저 확인합니다. `Split`에서는 무엇을 통합하고 어디에 메시·슬롯·UV·마스크 경계를 둘지 정합니다.

[Artist Controls](../total/SKILL.md#artist-controls)는 초기 설계와 인계 사이에 반복합니다. 형상·표면·동작을 뒤늦게 바꾸기 어려운 지점에서 대표 시안으로 먼저 결정합니다. 중간 진입과 게임 메시 직출도 같은 기준을 따릅니다. 도식의 ①~③은 [캐릭터·프롭 제작 시 사용자 답변을 기다리는 지점](../total/SKILL.md#캐릭터와-프롭의-필수-사용자-확인)입니다. 내부 검사는 사용자 승인이 아닙니다.

```mermaid
flowchart TB
  ART["ART · 프로젝트 기준과 Handoff 확인"] --> Concept["Concept · 텍스트 컨셉과 참고 자료"]
  Concept --> ArtistControls["Artist Controls · 조절과 보호 범위"]
  ArtistControls --> Split["Split · 파츠·부품·소켓·슬롯·UV 경계와 전략"]
  Split --> Map["Handoff · 모든 파츠의 마일스톤·의존성 기록"]
  Map --> Plan{"① 사용자와 컨셉·분리·생성 계획 합의?"}
  Plan -->|수정| Split
  Plan -->|합의| PartArt["전체 → 모든 파츠·부품의 각도별 중립 제작용 원화"]
  PartArt --> Parts{"② 전 세트 정합 및 사용자 디자인 승인?"}
  Parts -->|누락·수정| PartArt
  Parts -.->|분해 변경| Split
  Parts -->|승인| Current["현재 파츠 하나"]
  Current --> S1["S1 · Stage 1 · 형상 (Shape)<br/>직접 조형 · 생성 초벌 · 베이스 피팅 → 세부 완성"]
  Current -.-> ExtHigh["기준 확인 · 외부 하이폴리"] -.-> ShapeChoice
  Current -.-> ExtGLB["기준 확인 · 외부 게임용 GLB"] -.-> SurfaceChoice
  Neutral -.->|가동 요청| ExtRig["기준 확인 · 기존 리그 · 클립"] -.-> Rig
  S1 --> ShapeChoice["형상 검증 · 윤곽·비례 오차 측정<br/>미결 비례·깊이를 정밀 작업 전에 선택"]
  ShapeChoice --> S2["S2 · Stage 2 · 위상 · UV (Retopo & UV)<br/>total-retopo · Blender · xatlas/LSCM"]
  ShapeChoice -->|게임 메시 직출 · UV와 슬롯 확인 완료| SurfaceChoice
  S2 --> SurfaceChoice["대표 부위 시험 적용·검증<br/>원화 → 작화·제약 → 적용 결과"]
  SurfaceChoice -.->|작화·입력 누락| Concept
  SurfaceChoice -->|현재 파츠 안에서 확장| S3["S3 · Stage 3 · 텍스처 · 표면 (Texture)<br/>total-texture · Cycles 베이크 · 페인팅"]
  SurfaceChoice -->|기존 맵 또는 무텍스처 확인| S4
  S3 --> S4["S4 · Stage 4 · 재질 · 프리뷰 (Material)<br/>total-material · 경량 프리뷰 · 레시피"]
  ShapeChoice -->|하이폴리만 요청| Single
  S4 --> Single["단독 원화 대조 · 정량·미감 검수 · 수정과 재측정"]
  Single --> Confirm{"③ 현재 파츠 사용자 승인?"}
  Confirm -->|수정| Current
  Confirm -->|승인 · 다음 파츠| Current
  Confirm -->|전부 승인| Assemble["Assemble · Stage 5 · 중립 조립 · 절차 배치 (Assemble / PCG)<br/>소켓 조립 · GN/PCG · 룩 보정"]
  Assemble --> Neutral["중립 조립본 검수 · 원본 보존"]
  Neutral -->|정적 · 엔진 요청| Engine["Engine · Stage 6 · 엔진 임포트 (Engine Import)<br/>UE 메시 · 재질 · 충돌체 · 소켓"]
  Engine --> Handoff["전체·파츠 재측정 및 미감 검수<br/>조절과 복원 검증"]
  Handoff --> Done["Done · 납품 & handoff.md 갱신<br/>요청 범위 검증 · 채택본 기록"]
  Neutral -->|정적 · 파일만| Handoff
  Neutral -->|가동 요청| Rig["Rig · Stage 7 · 리깅 (Rigging · 가동 시)<br/>기존 리그 · 직접 리깅 · 초벌 AI 리그"]
  Rig --> TimingChoice["동작 검증 · 대표 구간 궤적·타이밍 측정"]
  TimingChoice --> Motion["Motion · Stage 8 · 모션 · 게임 조합 (Motion · 가동 시)<br/>재사용 · 직접 키잉 · total-motion · UAF/Chooser"]
  Motion -->|파일만| Handoff
  Motion -->|엔진 요청| Engine
  ShapeChoice -.->|방향 수정| S1
  S4 -.->|형상/위상/표면 국소 수정| S1
  Neutral -.->|파츠 룩/접합 수정| Current
  Engine -.->|재질/충돌 설정 수정| Assemble
  Motion -.->|변형/웨이트 수정| Rig
  Handoff -.->|오차·주석에 따라 형상 수정| Current
  Handoff -.->|가동 구간 수정| Motion
```

## 2. 하위 상세 흐름

### 파츠 제작 (`Split → S1 → S2 → S3 → S4`)

```mermaid
flowchart TB
  Split["Split · 파츠 분리와 전략"] --> Map["전체 마일스톤 기록 · 계획 합의"] --> Art["전체와 모든 파츠·부품의 중립 제작용 원화 승인"]
  Art --> Current["현재 파츠 하나"] --> S1["S1 · 파츠의 형상 전략"]
  Current --> External["현재 파츠 · 외부 초벌 GLB"] --> ShapeCheck["실루엣 · 두께 · 결합면 오차 측정"]
  S1 -->|C · 적합한 베이스가 있을 때| Fit["베이스 피팅 · 단면과 보호 영역 확인"]
  Fit -->|필요 시 세분화·재피팅| Detail
  S1 -->|A| Direct["원화 직접 조형 · 단면과 구조 설계"]
  S1 -->|B| Draft["생성 초벌 · 단일뷰 또는 4뷰"]
  Draft -->|필요 시 체적 복구| Detail["국소 조형 · 선택적 표면 전사"]
  Direct --> Detail
  Detail --> ShapeCheck
  S1 -->|기존 형상 또는 게임 메시 직출| ShapeCheck
  ShapeCheck -.->|비례·두께 미결| ShapeReview["Artist Controls · 현재 파츠 시안 선택"]
  ShapeReview --> ShapeCheck
  ShapeCheck -->|형상·축·비례 불량 · 해당 파츠 재작업| S1
  ShapeCheck -->|국소 특징 부족| Detail
  ShapeCheck -->|생성형 정제 비교 시에만| Refine["별도 후보 · 원본과 비교"]
  Refine --> ShapeCheck
  ShapeCheck -->|그대로 채택| S2["S2 · 위상·UV<br/>변형·얇은 셸·기계·유기·LOD + UV 전개"]
  ShapeCheck -->|게임 메시 직출 · 리토포 생략| Mesh["게임 메시 준비<br/>슬롯 · 소켓 · UV 확인"]
  S2 --> Mesh
  High["베이크용 하이폴리"] --> Bake["노멀 · AO 등 기하 베이크"]
  Mesh --> Trial["대표 부위 시험 적용·검증"]
  Trial -->|현재 파츠의 기하 베이크| Bake
  Bake --> S3["S3 · 텍스처 · 표면<br/>정렬 뷰 전사·그래디언트·데칼·페인팅"]
  Trial -->|직접 작화·전사 확장| S3
  Trial -->|기존 맵 / 무텍스처| S4["S4 · 재질 · 프리뷰<br/>material.json · 프리뷰 · 레시피"]
  S3 --> S4
  ShapeCheck -->|하이폴리만 요청| Single
  S4 --> Single["단독 제작용 원화와 대조 · 수정과 재측정"]
  Single --> Confirm{"현재 파츠 사용자 승인?"}
  Confirm -->|수정| S1
  Confirm -->|승인 · 다음 파츠| Current
  Confirm -->|전부 승인| Assemble["중립 조립·검수"]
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
  Clip --> Timing["동작 검증 · 대표 구간 정속 대조"]
  Timing --> UE["UE 게임 조합<br/>UAF · Chooser · Pose Search · 실시간 IK/물리"]
  UE -.->|실패 구간만 수정| Clip
```

---

## 3. 보유 자료별 중간 진입

기존 입력도 캐릭터·프롭은 계획·중립 제작용 원화 전 세트·개별 승인 근거부터 대조합니다. 아래 진입 지점은 해당 파츠에서 중복 실행하지 않을 기술 공정만 구분합니다. 파츠별 제작법과 인계 절차는 [실행 지침](../total/references/3d.md), 생성 도구를 쓰는 경우 [ComfyUI](../total-comfy/SKILL.md)의 선택한 워크플로 계약을 확인합니다.

| 보유한 자료 | 권장 시작 단계 | 먼저 확인할 것 |
| :--- | :--- | :--- |
| 아이디어 · 러프 메모 | `Concept` | `ART.md` 스타일 기준, 실게임 카메라·배경·스케일 |
| 참고 이미지·컨셉 아트 | `Concept` → `Split` → 계획 합의 → 제작용 원화 승인 | 파츠별 원화·제작법과 검사 기준, 변형·셰이더·반복·베이크 경계와 예산 |
| Blender 직접 조형·외부 초벌 GLB | `S1` | 기준 확보 후 형상 생성 생략. 형상이 맞고 디테일이 부족할 때만 [국소 조형·전사](../../recipes/3d/highpoly.md#공통-마감과-판정) |
| 외부 하이폴리 메시 | `S2` | 분리할 파츠, 변형 부위, 베이크용 원본 보존 |
| 게임용 GLB + UV | `S3` (맵 있으면 `S4`) | 노드·슬롯·표면·UV, 사용권 |
| 채택 파츠 · 조립본 | `Assemble` 또는 `Engine` | 채택 버전·피벗·배치 일치, [구동 방식별 간섭 검사](../../recipes/3d/kinematic-clearance.md) |
| 기존 리그 · 클립 | `Rig` 또는 `Motion` | 기준 자세, 스케일, 본 대응, 이동 루트, 사용권 |

---

## 4. 단계별 레시피 · `packages` · 워크플로 목록 (교체 가능한 모듈 풀)

단계 ID와 분기는 [실행 지침](../total/references/3d.md)과 맞춥니다. 각 행은 필요에 따라 선택할 수 있는 모듈이며 필독 목록이 아닙니다.

| 단계 ID | `packages/*` | 제작법·트랙·실행 보조 | ComfyUI 워크플로 (`../total-comfy/workflows/`) | 선택 외부 스킬 / 보조 도구 |
| :--- | :--- | :--- | :--- | :--- |
| `Concept` | — | [전체 원화](../total/SKILL.md#본제작-전-기준-원화), [reference-pack.md](../../recipes/3d/reference-pack.md) | `text-to-image-moss`, `text-to-image-krea2`, `ref-to-image-moss-snapref`, `image-edit-ph3`(기본), `image-edit-qwen`(대안), `image-split-multiview-2x2` | API 이미지 생성(선택), `ART.md` |
| `ArtistControls` | — | [미감 선택과 조절](../total/SKILL.md#artist-controls) | — | 대표 시안 · 편집 원본 · `part.md` |
| `Split` | `total-core` (좌표·소켓 규약) | [전체 진행 지도](../total/templates/handoff.md), [tracks/*.md](tracks/prop-item.md), [reference-pack.md](../../recipes/3d/reference-pack.md), [kinematic-clearance.md](../../recipes/3d/kinematic-clearance.md) | — | — |
| `S1` | `total-core` · [하이폴리 도구](modules/highpoly.md) · [윤곽·교차 보정](modules/highpoly.md#profile-fit) | [세 조형 경로](../../recipes/3d/highpoly.md) · [피팅 도구](modules/base-fit.md) · [direct-modeling-hygiene.md](../../recipes/3d/direct-modeling-hygiene.md) | [형상 경로](../total-comfy/samples.md#3d-형상-경로) · 단일뷰 `3d-gen-kandinsky3d` · 4뷰 `3d-gen-trellis2-mv-visualbruno` · 별도 정제 비교 `3d-refine-direct3d-v3-visualbruno`, `3d-refine-direct3d-v3-visualbruno-mv` · `3d-hair-hairdeck` | `blender-skills` (`blender-hardsurface-modeling`, `blender-geometry-nodes`), Poly Haven CC0 |
| `S2` | `total-core` (LSCM UV·소켓), [`total-retopo`](../../packages/total-retopo/README.md) | [retopology.md](../../recipes/3d/retopology.md) | `3d-retopo-squadgen` | `blender-skills` (`blender-retopology-uv`, `blender-game-optimization`), 선택 [`stroke_retopo`](modules/stroke-retopo.md) 애드온 |
| `S3` | `total-core`, [`total-texture`](../../packages/total-texture/README.md) | [baking-pbr.md](../../recipes/3d/baking-pbr.md), [shading-npr-anime.md](../../recipes/3d/shading-npr-anime.md) | `3d-texture-ultratex` *(상용 생성 허가 주의)* | [`blender-ucupaint-texturing`](../blender-ucupaint-texturing/SKILL.md), `blender-skills` (`blender-pbr-materials`, `blender-stylized-npr`, `blender-texture-baking`) |
| `S4` | `total-core`, [`total-material`](../../packages/total-material/README.md), [`total-lowpoly`](../../packages/total-lowpoly/README.md) | [shading-npr-anime.md](../../recipes/3d/shading-npr-anime.md), [unreal-lookdev-and-export.md](../../recipes/3d/unreal-lookdev-and-export.md) | — | `total-preview` CLI, [원화 차이 측정](../shared/reference_diff.py) |
| `Assemble` | `total-core`, [`total-material`](../../packages/total-material/README.md) (`calibrate`) | [직접·절차 조립의 접합부 설계와 가동 검사](../../recipes/3d/kinematic-clearance.md#접합부-설계), [verification-gate.md](modules/verification-gate.md) | — | `blender-skills` (`blender-geometry-nodes`), [clash_check.py](scripts/clash_check.py) |
| `Engine` | [`total-material`](../../packages/total-material/README.md) (`recipe`) | [unreal-lookdev-and-export.md](../../recipes/3d/unreal-lookdev-and-export.md), [verification-gate.md](modules/verification-gate.md) | — | `unreal-skills` (`unreal-mcp`), `ue5-but-ue6-like`, `blender-export-pipelines`, `blender-interchange-qa`, [ue_capture.py](../shared/ue_capture.py), [VFX 참조](../total/references/vfx.md) |
| `Rig` | `total-core` | [rigging-and-uaf.md](../../recipes/3d/rigging-and-uaf.md), [kinematic-clearance.md](../../recipes/3d/kinematic-clearance.md) | `3d-rig-skintokens` | `blender-skills` (`blender-character-rigging`), `unreal-skills` (Control Rig) |
| `Motion` | `total-core`, [`total-motion`](../../packages/total-motion/README.md) | [rigging-and-uaf.md](../../recipes/3d/rigging-and-uaf.md) | `video-gen-minimaxh3`, `video-postprocess` *(목표·참고 영상용)* | [`animation-12-law`](../animation-12-law/SKILL.md), `blender-skills` (`blender-animation`), MotionBricks / Kimodo *(허용 예외 범위 내 로컬 추론)* |
| 선택 보조 | — | [unreal-canvas-stages.md](modules/unreal-canvas-stages.md), [verification-gate.md](modules/verification-gate.md), [viewport-timelapse.md](modules/viewport-timelapse.md) | `system-clear-memory` | [`total-board`](../total-board/SKILL.md), [review_sheet.py](../shared/review_sheet.py), [probe_env.py](../shared/probe_env.py), [side_by_side.py](scripts/side_by_side.py) |
