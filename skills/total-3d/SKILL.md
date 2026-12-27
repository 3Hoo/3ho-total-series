---
name: total-3d
description: 짧은 의뢰·컨셉 아트·기존 3D 자료에서 게임용 에셋을 제작하거나 수정할 때 사용한다. 캐릭터·소품·환경·메카의 파츠별 재사용, Blender 직접·절차 조형과 ComfyUI 생성을 선택하고 조립·게임 시점 검수·인계까지 연결한다.
---

# Total 3D (`total-3d`)

링크 설치 시 이 문서의 실제 경로(`Path(...).resolve(strict=True)`)를 먼저 구해 그 위치에서 상대 링크를 엽니다. 원본 읽기가 차단되면 필요한 권한을 요청합니다.

**짧은 의뢰로 시작할 때**: 실제 카메라에서 먼저 읽혀야 할 특징, 바뀌거나 움직일 부분, 납품 형식과 예산을 확인합니다. 프로젝트 자료에서 답을 찾고, 남은 가정은 짧게 제안합니다. 아래 단계는 필요한 곳부터 진입합니다. [단계도·보유 자료별 진입점](README.md)은 이 문서와 함께 관리합니다.

- 공용 규약(`ART.md`, 공용 진입점, 유연한 점검 원칙, 모듈 관리, UE 폴더 구조, 재사용 규칙): **[COMMON.md](../COMMON.md)**
- 스킬 내 원자 레시피 목록: **[modules/INDEX.md](modules/INDEX.md)** | 재사용 베이스·샘플: **[samples/INDEX.md](samples/INDEX.md)**
- 선택 시각화 보드(다중 후보·파츠 버전 비교가 필요할 때): **[total-board](../total-board/SKILL.md)** · [unreal-canvas-stages.md](modules/unreal-canvas-stages.md)
- 중간 산출물 경로: 프로젝트 내부 경로 또는 `$env:ASSET_PATH/{asset}/` 하위에 결과 파일 자체를 보관하며, 강제 상태 머신(`asset_graph.json`)은 만들지 않습니다.

---

## 파이프라인 실행 흐름 (`README.md` 단계 ID와 1:1 싱크)

### `ART` · 프로젝트 컨텍스트 로드
- 프로젝트 리포 루트의 `ART.md`를 먼저 읽어 아트 방향, 팔레트·명도 위계, 카메라·스케일 기준, 기존 에셋 결정과 진행 중인 작업 메모를 파악합니다. 없으면 [ART_TEMPLATE.md](../ART_TEMPLATE.md)를 바탕으로 짧게 초안을 제안합니다.

### `Concept` · [공용 진입점] 컨셉 확정
- [COMMON.md §0](../COMMON.md#0-세션-연속성artmd-및-공용-진입점-concept)에 따라 게임 시점·디자인·분할 기준을 정합니다. 짧은 의뢰라면 프로젝트 자료를 바탕으로 원화나 직접 시안을 만들고 필요한 부분만 확인합니다.
- 이미 확정된 컨셉 아트나 외부 하이폴리·게임 GLB·리그 같은 중간 산출물이 있으면 [README.md §3](README.md#3-보유-자료별-중간-진입)을 참고해 해당 단계로 바로 진입합니다.

### `ArtistControls` · 미감 선택과 조절
- [공용 판단 기준](../COMMON.md#artist-controls)에 따라 게임 시점에서 중요한 비례·부피·표면 반응과 고정할 소켓·가동 영역을 구분합니다. 중간 진입 시에도 남은 선택을 확인합니다.
- 아래 트랙의 확인 시점은 후보이며, 사용자·프로젝트가 지정한 필수 승인은 생략하지 않습니다. 미결 선택의 재작업 비용이 커지기 직전에만 대표 시안을 보여 주고, 결정이 필요한 후속 작업만 보류합니다.

### `Split` · Step 0 · 파츠 분할 & 제작 계획
- 실척(`m`, Blender 정준 좌표 `+Z` 상단 / `-Y` 정면 / `+X` 해부학적 좌측 / `Z=0` 접지), 카메라 거리, 스타일(PBR vs 아니메 NPR), 대략적 예산을 잡습니다.
- **분할 기준(필요한 것만 분리)**:
  - 함께 읽혀야 하는 유기적 장식은 한 덩어리로 설계합니다. 재질 차이는 맵이나 슬롯으로 표현하고 독립 가동·교체·리깅 경계는 유지합니다.
  - 표정·관절·강체 구동·물리가 다른 파츠 → 독립 메시와 피벗. 접합 규격이 필요한 곳만 `owner/mate` 소켓(`neck` 짝수 `N >= 8`, 기본 `16v`, `SOCKET_*`)
  - 셰이더·블렌드 모드가 다른 부위 → 머티리얼 슬롯 분리(`Opaque`/`Masked`/`Translucent`/`FaceSDF`)
  - 반복 배치/교체 부품 → 마스터 1~3종(`GN`/`PCG` 인스턴스)
  - 실루엣에 영향 없는 미세 요철 → 수식 맵·데칼·트림 또는 베이크 전용 원본(`HP_bake_only`)
  - AI 생성 시 뭉개지거나 내부가 붙는 얇은/복합 구조 → 선분리 또는 직접 모델링
- 파츠마다 **살릴 특징 → 제작법 → 결합 기준 → 확인 방법**을 한 줄로 정합니다. 반복 부품은 공통 단면·경로·재질과 바뀌는 치수만 분리합니다. 필요한 트랙 하나와 현재 공정의 레시피만 읽습니다.

### `S1` · Stage 1 · 형상 (Shape)
- 사용권이 확인된 베이스부터 살펴봅니다. 치수·구동부는 직접 조형, 반복 형상은 곡선·인스턴스·코드, 자유곡면은 직접 조형과 이미지 기반 초벌을 비교합니다. 정리·UV·재조립 비용까지 포함합니다.
- [형상 경로](../total-comfy/samples.md#3d-형상-경로)에서 한 가지로 시작합니다. 빠른 단일뷰는 VecShape, 복잡한 자유곡면이나 일관된 4뷰는 TRELLIS.2를 우선합니다. [실행 지침](../total-comfy/SKILL.md)에 따라 노드·모델·사용권을 확인합니다.
- Blender 직접 조형·외부 GLB는 생성 없이 검수합니다. 실루엣·두께·축·크기·결합면이 틀리면 해당 파츠만 다시 만듭니다. 게임 시점에서 표면 디테일이 부족한 경우에만 사본을 Direct3D-V3 1024로 정제하고 원본과 비교해 채택합니다.
- 산출물: 실척·축·피벗이 정리된 하이폴리/원본 메시(`.blend` 또는 `.glb`).
- **Artist Controls · 형상**: 리토포·UV·정밀 조형 전에 조립한 실루엣과 사선·측면을 원화에 대조합니다. 예를 들어 같은 손잡이에 폭이 다른 코등이를 끼워 옆에서 감싸는 깊이까지 보여 줍니다. 형상을 고치면 이 비교부터 다시 합니다.

### `S2` · Stage 2 · 위상 · UV (Retopo & UV)
- 변형·얇은 셸·하드서피스·유기/혼합·정적 LOD 프로파일에 따라 [`total-retopo`](../../packages/total-retopo/README.md)(OpenClare 프로세스 격리 + Blender) 또는 `total-comfy` `3d-retopo-squadgen`, 직접 리토포, Blender Decimate를 선택합니다. 게임 메시 직출이면 리토포만 생략합니다.
- UV는 `total-core` LSCM, `xatlas`, 또는 심 기반 수동 언랩으로 전개·패킹하고 슬롯·소켓을 확인합니다. 수동 보정이 필요하면 선택 `stroke_retopo` 애드온을 쓸 수 있습니다.

### `S3` · Stage 3 · 텍스처 · 표면 (Texture)
- **Artist Controls · 표면**: 고유 맵을 전부 굽거나 반복 부품에 펼치기 전에 대표 부위에서만 시험합니다. 상감의 깊이처럼 형상까지 바뀌는 선택은 사선과 회전광으로 먼저 비교합니다. 색상처럼 나중에 바꿀 수 있는 값은 노출해 둡니다.
- 정렬된 멀티뷰 전사·복원·그래디언트·데칼은 [`total-texture`](../../packages/total-texture/README.md)로, High→Low 노멀·AO·Curvature 베이크는 Cycles(`baking-pbr.md`)로, 레이어 페인팅은 `blender-ucupaint-texturing`으로 조합합니다.
- NPR 캐릭터는 `FaceSDF`, `ILM`, `1D Ramp` 구성을 검토합니다([shading-npr-anime.md](modules/shading-npr-anime.md)). 기존 맵이 있거나 무텍스처 프리뷰만 볼 때는 건너뜁니다.

### `S4` · Stage 4 · 재질 · 프리뷰 (Material)
- [`total-material`](../../packages/total-material/README.md)(`define` / `preview`)과 `total-preview` CLI로 파츠별 `material.json`, `recipe.json`, 경량 프리뷰 시트를 확인합니다.
- 실루엣 → 명도/재질 가독성 → 기술 위생 순으로 기준 컨셉 아트와 대조하고, 문제가 있는 단계(`S1`~`S4`)로만 돌아가 국소 수정합니다.

### `Assemble` · Stage 5 · 조립 · 절차 배치 (Assemble / PCG)
- 본체와 교체 부품의 실척·로컬 축·피벗·결합면을 먼저 맞춘 뒤 복제합니다. 소켓 접합은 `owner/mate`, 반복 배치는 GN/PCG를 사용합니다. 정지·가동 극단·복귀를 같은 구도로 비교합니다. [구동 방식별 간섭 검사](modules/kinematic-clearance.md)로 전 프레임을 확인합니다.
- 배치별 룩 보정이 필요하면 `total-material calibrate`로 파츠 원본을 유지한 채 배치별 색·거칠기 톤을 맞추어 `handoff.json`과 `recipe.json`을 정리합니다.

### `Engine` · Stage 6 · 엔진 임포트 (Engine Import)
- 조립본과 레시피를 기준으로 Unreal Engine(5.9+ / UE6 대응)에 메시·재질(`M_`/`MI_`, 데이터 맵 `sRGB=False`·`TC_Masks`, DirectX `-Y` 노멀)·소켓·충돌체(`UBX_`/`UCX_`/`PHYS_`)를 임포트합니다.
- 정적 에셋은 실제 엔진 라이팅·카메라에서 확인한 뒤 `Done`으로 이동합니다.

### `Rig` · Stage 7 · 리깅 (Rigging · 가동 시)
- 기존 적격 리그가 있으면 우선 재사용합니다. 없으면 직접 리깅(강체/기계·표정·특수 기믹) 또는 초벌 AI 리그(`3d-rig-skintokens`)를 검토합니다.
- 극단 포즈·관절 변형·장비 간섭을 확인하고 필요하면 `S2` 위상이나 웨이트를 수정합니다.

### `Motion` · Stage 8 · 모션 · 게임 조합 (Motion · 가동 시)
- **Artist Controls · 동작**: 리듬·무게가 미결이면 전체 클립을 정리하기 전에 대표 동작을 정속으로 보여 줍니다. 접촉·가동 한계를 깨는 후보는 에이전트가 먼저 고칩니다.
- 구간·본 영역별로 기존 클립 재사용, 직접 키잉(영상 참고 포함), 허용 범위 내 초안 생성(MotionBricks / Kimodo — 로컬 추론 예외 조건 확인)을 조합합니다.
- GLB 가져오기·검증·FK/IK·리타겟·SOMA 교환·인비트위닝·스킨/접지 점검·인계에는 [`total-motion`](../../packages/total-motion/README.md) CLI를 활용합니다.
- Unreal에서는 클립 재생, `UAF`, `Chooser`, `Pose Search`, 실시간 IK/Control Rig/물리를 필요에 맞게 조합해 실플레이 기준으로 확인합니다.

### `Done` · 납품 & `ART.md` 갱신
- **Artist Controls · 인계**: Blender 모디파이어·노드 입력 또는 UE 재질 인스턴스 등 실제 조절 위치와 재베이크 범위를 남깁니다. 기준값으로 복원하고 형상·UV·소켓·리그와 관련된 검사를 다시 합니다.
- 편집 원본과 맵, [빈 씬에서 재임포트한 교환용 GLB](modules/verification-gate.md#5-2단-익스포트-라운드트립-검증-export-round-trip), 요청한 엔진 파일과 실제 동작 증거를 구분해 넘깁니다. 엔진 전용 셰이더·동작이 GLB에서 빠지면 정지 대체 표현과 차이를 명시합니다. FBX 제출만으로 GLB 검증을 대신하지 않습니다.
- 사용권·출처, 자동 해시와 재현 설정, 같은 구도의 비교 자료를 함께 남깁니다. `ART.md`에 채택 범위·엔진 경로·미검증 항목·수정 위치를 적고 수정 전후 보호할 파츠·맵·가동 범위를 대조합니다.

---

## 요소별 레시피

| 상황 | 먼저 읽을 문서 |
|---|---|
| `S1`~`S4` · 반실사 소품에서 반사선이 깨지거나 재료가 비슷해 보일 때 | [반사·재질·마모](../../recipes/3d/surface-pbr.md) |
| `Split`~`S4` · 매듭에서 늘어지는 천, 얇고 해진 가장자리 | [천의 접힘·직조·마스크](../../recipes/3d/fabric.md) |
| `S1`~`S4` · 밧줄을 감은 손잡이, 꼬임과 반복 디테일 | [감기·매듭](../../recipes/3d/rope.md) |
| `S2` · 감면 전후에 어느 메시가 비싸거나 스스로 겹치는지 확인할 때 | [정적 메시 진단](../../packages/total-retopo/README.md#static-mesh-audit) |

## 단계별 레시피 · `packages` · 워크플로 목록 (교체 가능한 모듈 풀)

> 특정 모델명이나 도구 구현을 본문 규칙에 묶지 않기 위한 슬롯 목록입니다. 신기술 교체·패치·삭제 시 해당 모듈과 **[README.md](README.md)의 표**를 함께 갱신합니다.

| 단계 ID | `packages/*` | 스킬 내 레시피 (`modules/` · `tracks/`) | ComfyUI 워크플로 (`../total-comfy/workflows/`) | 선택 외부 스킬 / 보조 도구 |
| :--- | :--- | :--- | :--- | :--- |
| `Concept` | — | [reference-pack.md](modules/reference-pack.md) | `text-to-image-moss`, `text-to-image-krea2`, `ref-to-image-moss-snapref`, `image-edit-qwen`, `image-edit-ph3`, `image-split-multiview-2x2` | API 이미지 생성(선택), `ART.md` |
| `ArtistControls` | — | [미감 선택과 조절](../COMMON.md#artist-controls) | — | 대표 시안 · 편집 원본 · `ART.md` |
| `Split` | `total-core` | [tracks/*.md](tracks/prop-item.md), [reference-pack.md](modules/reference-pack.md), [kinematic-clearance.md](modules/kinematic-clearance.md) | — | `ART.md` |
| `S1` | `total-core` | [direct-modeling-hygiene.md](modules/direct-modeling-hygiene.md) | [형상 경로](../total-comfy/samples.md#3d-형상-경로) · `3d-gen-vecshape`, `3d-gen-trellis2-visualbruno`, `3d-gen-trellis2-mv-visualbruno` → 선택 정제 `3d-refine-direct3d-v3-visualbruno`, `3d-refine-direct3d-v3-visualbruno-mv` · `3d-hair-hairdeck` | `$env:AGENT_SKILLS_DIR/blender-skills/*` (`blender-hardsurface-modeling`, `blender-geometry-nodes`), Poly Haven CC0 |
| `S2` | `total-core`, [`total-retopo`](../../packages/total-retopo/README.md) | [retopology.md](modules/retopology.md) | `3d-retopo-squadgen` | `blender-retopology-uv`, `blender-game-optimization`, 선택 `stroke_retopo` 애드온 |
| `S3` | `total-core`, [`total-texture`](../../packages/total-texture/README.md) | [baking-pbr.md](modules/baking-pbr.md), [shading-npr-anime.md](modules/shading-npr-anime.md) | `3d-texture-ultratex` *(상용 생성 허가 확인)* | [`../blender-ucupaint-texturing`](../blender-ucupaint-texturing/SKILL.md), `blender-pbr-materials`, `blender-stylized-npr`, `blender-texture-baking` |
| `S4` | `total-core`, [`total-material`](../../packages/total-material/README.md) | [shading-npr-anime.md](modules/shading-npr-anime.md), [unreal-lookdev-and-export.md](modules/unreal-lookdev-and-export.md) | — | `total-preview` CLI |
| `Assemble` | `total-core`, [`total-material`](../../packages/total-material/README.md) | [kinematic-clearance.md](modules/kinematic-clearance.md), [verification-gate.md](modules/verification-gate.md) | — | `blender-geometry-nodes`, [scripts/clash_check.py](scripts/clash_check.py) |
| `Engine` | [`total-material`](../../packages/total-material/README.md) | [unreal-lookdev-and-export.md](modules/unreal-lookdev-and-export.md), [verification-gate.md](modules/verification-gate.md) | — | `$env:AGENT_SKILLS_DIR/unreal-skills/unreal-mcp`, `ue5-but-ue6-like`, `blender-export-pipelines`, `blender-interchange-qa`, [ue_capture.py](../shared/ue_capture.py), [`../total-vfx`](../total-vfx/SKILL.md) |
| `Rig` | `total-core` | [rigging-and-uaf.md](modules/rigging-and-uaf.md), [kinematic-clearance.md](modules/kinematic-clearance.md) | `3d-rig-skintokens` | `blender-character-rigging`, `unreal-mcp` (Control Rig) |
| `Motion` | `total-core`, [`total-motion`](../../packages/total-motion/README.md) | [rigging-and-uaf.md](modules/rigging-and-uaf.md) | `video-gen-minimaxh3`, `video-postprocess` *(목표·참고 영상용)* | [`../animation-12-law`](../animation-12-law/SKILL.md), `blender-animation`, MotionBricks / Kimodo *(허용 예외 범위)* |
| 선택 보조 | — | [unreal-canvas-stages.md](modules/unreal-canvas-stages.md), [verification-gate.md](modules/verification-gate.md), [viewport-timelapse.md](modules/viewport-timelapse.md) | `system-clear-memory` | [`../total-board`](../total-board/SKILL.md), [`../shared/review_sheet.py`](../shared/review_sheet.py), [`../shared/probe_env.py`](../shared/probe_env.py), [scripts/side_by_side.py](scripts/side_by_side.py) |

---

## 도메인 트랙 플레이북 (필요 시 참고)

| 트랙 파일 | 적용 대상 | 권장 확인 시점 | 참고 Sanity 프로파일 |
| :--- | :--- | :--- | :--- |
| **[tracks/prop-item.md](tracks/prop-item.md)** | 정적 소품, 아이템·무기(`SOCKET_*`), 단순 가동 프롭 | 실루엣·결합 깊이·대표 표면 | `pbr-prop` |
| **[tracks/environment.md](tracks/environment.md)** | 배경, 건축 모듈러 키트, Trim/Tileable, 식생, GN/PCG | 그레이박스·대표 Trim 룩뎁 | `env-trim` |
| **[tracks/character-realistic.md](tracks/character-realistic.md)** | 실사/반실사 휴머노이드, 크리처·몬스터 | 분할·실루엣·룩뎁·Stress Pose | `char-realistic` |
| **[tracks/character-anime.md](tracks/character-anime.md)** | 아니메·퍼리 NPR 캐릭터 | 분할·실루엣·SDF/룩뎁·표정/모션 | `char-anime` |
| **[tracks/mecha-vehicle.md](tracks/mecha-vehicle.md)** | 대형 다파츠 메카, 로봇, 차량, 유압 기계 | Blockout·ROM 극단 확인 | `pbr-prop` |

*(리포 내 스킬은 상대 경로로, 선택 외부 서드파티 스킬 `blender-skills` / `unreal-skills` / `ue5-but-ue6-like`는 `$env:AGENT_SKILLS_DIR` 아래에 연결된 경우 직접 경로로 읽어 사용합니다.)*
