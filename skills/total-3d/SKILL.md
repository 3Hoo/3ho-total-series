---
name: total-3d
description: 유저의 요청(텍스트 아이디어~완성 컨셉)으로부터 상용 게임·애니메이션용 3D 에셋(두상·신체·의상·소품·배경·메카)의 파츠 분할·조립/절차적 생성 계획, Stage 1~4 파츠 제작, 경량 머티리얼 프리뷰, 조립/PCG, UE 임포트, 리깅·모션 및 검수 게이트(검수1~5)까지 엔드투엔드로 오케스트레이션하는 3D 라우터 스킬.
---

# 공통 규약 및 진입점
- 공용 용어, 실행 자율성, 공용 시각 비평 루프(`L1→L4`, Max 3 Pass), UE 5.8→UE6 폴더 구조, 재사용 규칙: **[COMMON.md](../COMMON.md)**
- 공용 원자 모듈 인덱스: **[modules/INDEX.md](modules/INDEX.md)** | 재사용 베이스·템플릿: **[samples/INDEX.md](samples/INDEX.md)**
- 제작·재개 시 [total-board](../total-board/SKILL.md)를 읽고 파츠별 입력과 검수본을 해당 에셋의 작업 영역에 연결한다. 단계 구성과 검수1~5는 [3D 스테이지 규약](modules/unreal-canvas-stages.md)을 따른다.
- 산출물 경로: `$env:ASSET_PATH/{asset}/` (기본 `~/.game-assets/{asset}/`) 하위에 `concept/`, `parts/`, `assembly/`, `textures/`, `rig/`, `anim/`, `export/`, `review/`를 두고 결과 파일 자체를 단일 진실로 관리한다(강제 상태 머신 `asset_graph.json` 금지).

---

# 전체 E2E 3D 파이프라인 구조 (Stateless Stage Flow)
> **절대 규칙**: 이 문서는 라우터 전용이며 개별 파츠의 저수준 제작 절차를 복제하지 않는다. **Step 0에서 파츠 분할·조립/PCG 계획과 담당 트랙(`tracks/*.md`)을 확정하고 해당 트랙을 `read`하기 전까지 Blender·ComfyUI·Unreal 제작을 시작하지 않는다.**
> **Unreal Canvas 시각화 원칙**: 파츠 제작(`Stage 1~4`)을 단일 복합 노드로 묶지 않고 **스테이지별 개별 노드**로 펼쳐 배치하며, 각 검수 게이트(`검수1~5`)는 **`Auto Review (reviewer-agent)`** 와 **`Human Review`** 를 독립 토글로 제어한다(두 토글 동시 ON 지원: 자동 검수 통과 후 사람 최종 승인).

1. **컨셉 확정 (`Concept Check`)**:
   - 컨셉 있음 → 즉시 파츠 분할·조립/절차적 계획으로 진입.
   - 컨셉 없음 → 컨셉 논의 후 레퍼런스/컨셉 시트 생성(`MOSS`, `Krea2`, `SnapRef`, `nanobanana3` — Unreal Canvas 커넥터 또는 `total-comfy`에서 **로컬 ComfyUI vs 클라우드 API 선택** 가능).
2. **Step 0 — 파츠 분할 + 조립/구성 계획 (`Part Split & Assembly/PCG Plan`)**:
   - 실척(`m`, `+Z` 상단 / `-Y` 정면 / `+X` 해부학적 좌측 / `Z=0` 접지), 카메라 거리, 목표 스타일(PBR vs 아니메 NPR), 총 삼각형·슬롯 예산을 고정한다.
   - **파츠 종류 매핑**: `head`(`TotalHead`), `body/arm/leg`(`TotalBody`), `cloth`(`TotalCloth`), `accessory/prop`(`TotalProp` → `hard` / `organic` / `hybrid`), `environment/architecture`(`TotalEnv`).
   - 파츠별 **① 담당 트랙**, **② 결합 방식**(소켓 강체 접합 vs 두께 오픈 쉘 vs 독립 소켓 파츠 vs 절차적 PCG/GN), **③ `owner`/`mate` 소켓(`neck` 가변 짝수 `N >= 8` [기본 `16v`], `scalp`, `SOCKET_*`)**, **④ 검수 토글 정책**을 확정한다.
3. **파츠별 4단 제작 (`Per-Part Stage 1 → Stage 4`, 스테이지별 독립 노드)**:
   - **Stage 1 (`Highpoly / Splat / Code`)**: 3D 생성 AI(`TRELLIS.2 MV` 우선, `Pixal3D MV`, `Direct3D-V3 1.1` 정제; `VecShape`는 `MIT` 라이선스이나 단안 정준 각도 정합 해결 전까지 기본 라우팅 보류) 또는 Blender 직접/절차적 코드 모델링.
   - **Stage 2 (리토포·최적화)**: [형상별 제작 지침](modules/retopology.md)에 따라 `total-retopo`의 변형·소켓, 얇은 셸, 하드서피스, 유기·혼합 프로파일은 격리된 OpenClare CLI로, 정적 LOD는 Blender Decimate로 처리한다. 게임 메시 직출 시에도 UV·소켓·변형 품질을 확인한다.
   - **Stage 3 (`Texture & BakeForge`)**: `BakeForge` 공정(High→Mid/Low 파츠 격리 Cycles / `LODTailor-Bake-Forger` 맵 베이킹), `UltraTex`(`FLUX.2 Klein` 생성 분기는 상용 허가 게이트), NPR `FaceSDF`+`ILM`, 멀티뷰 텍스처 전사(`nanobanana3`, `Krea2`, `MOSS` — 로컬/API 선택).
   - **Stage 4 (파츠별 머티리얼)**: `total-material define`으로 파츠 재질과 `M_`/`MI_` 레시피를 고정한다. Canvas에서 네이티브 모델과 자동 시트를 대조한다. [검수·버전 규약](modules/unreal-canvas-stages.md)을 따른다.
   - **검수 1 (`Per-Part Review Gate`)**: 자동(`review_sheet.py` + `reviewer-agent`) / 사람 검수 토글에 따라 통과 또는 피드백 반영 루프. 모든 파츠가 완료될 때까지 파츠별 Stage 1~4 반복.
4. **조립 또는 절차적 구성 (`Assemble` vs `Geometry Nodes / Unreal PCG`) → 검수 2**:
   - 일반 에셋은 소켓(`0.0 mm` 드리프트, `clash_check.py` 0건) 기준 조립, 건축·환경·모듈러 에셋은 Blender Geometry Nodes 또는 Unreal PCG 그래프로 구성한다. 두 경로 모두 `total-material calibrate`로 검수 1의 재질을 유지한 채 배치별 색·거칠기를 조정한 후 **검수 2**로 전체 룩을 확정한다.
5. **단일 엔진 임포트 (`UEImport`) → 검수 3**:
   - **검수 2**의 `handoff.json`과 `recipe.json`을 기준으로 Unreal Engine(5.9+ / UE6 대응)에 1회 일괄 임포트하여 `M_`/`MI_` 머티리얼·마스크의 `sRGB=False`/`TC_Masks`·소켓·충돌체(`UBX_`/`UCX_`/`PHYS_`)를 확정하고 **검수 3** 통과.
6. **애니메이션 분기 (`Animation Needed?`)**:
   - **리깅 (`Rigging`) → 검수 4**:
     - 기존 적격 리그를 우선 사용한다. 직접 리깅하거나 필요하면 SkinTokens(인간형 `ue5` / 비인간형 `articulated`)를 검토한다. 54본 ↔ SOMA-X/GEM-X 양방향 IK는 인간형 인계 목표이지 모든 리그의 전제 조건이 아니다.
   - **동작 제작과 게임 조합 → 검수 5** ([제작·검수 지침](modules/rigging-and-uaf.md)):
     - **지원 CLI**: 승인된 GLB 동작 가져오기(`total-motion import-glb`), 클립·출처 검사(`validate`), 게임 설정 파일 인계(`handoff`), 월드 자세 평가(`fk`)·사지 목표 제어(`ik`)·양방향 본 대응표(`map`)와 동명·동일 부모 계층의 체형 간 전환(`retarget`)을 제공한다.
     - **SOMA 교환**: `to-soma`로 77본에 투영하고, 편집한 결과는 `from-soma`로 역변환한다. `restore-soma`는 `to-soma --preserve`로 잔차를 보존한 미편집 쌍에만 사용한다. 파생본 승인과 원래 계층·시간축 검사를 생략하지 않는다.
     - **포즈 연결**: 고정 루트·골반 이동의 적격 클립은 `total-motion inbetween`으로 두 키포즈 사이를 실생성한다. `--plant-feet`은 양 끝의 발목·발가락 자세가 같고 양발을 계속 고정할 때만 쓴다. 예측 접지와 실제 스킨의 교차·미끄러짐을 따로 검사한다. 검수를 통과하지 않은 후보는 인계하지 않는다.
     - **전신 검사**: 승인 클립과 같은 리그의 GLB로 `total-motion audit --clip clip.json --mesh body.glb --rules rules.json --catalog approved.json --out inspection`을 실행한다. `rules.json`에 실제 지지 구간과 게임 이동량을 지정하고 발바닥 이동·스킨 교차·루프 경계를 확인한다. 종료 코드가 0이 아니거나 보고서의 `passed`가 참이 아니면 인계하지 않는다.
     - **제약**: 이동 루트와 그 직계 자식인 골반(`--anchor`)을 구분한다. 이름 대응이나 모델 실행 진단을 SOMA 전신 리타겟으로 간주하지 않는다. 파생 클립은 별도 승인 후 사용한다. 아래는 제작 기준이며 자동 연동은 계획 단계다.
     - 구간·본 영역별로 기존 동작 재사용, 직접 키잉, 기계 구속을 조합한다. 포즈 연결은 MotionBricks, 텍스트·경로 초안은 Kimodo 후보이며 사용권과 구현 상태를 먼저 확인한다. 연출 기준은 원본에 둔다. 리타겟 후 관통은 체형·본 대응을 점검한 뒤 접촉 구간만 고친다. [Kimodo 편집·재생성](../../docs/dev/total-motion/tasks/T19.md)에서는 동작과 제약을 따로 대조하고 원본을 덮어쓰지 않는다.
     - **VideoGen 목표·참고**: 인간형을 포함한 모든 트랙에서 사람·에이전트가 영상을 보고 직접 키를 잡을 수 있다. 자동 추적·매팅·모캡은 필요 없다.
     - **특수·과격 동작과 크리처**: VLM 키잉으로 주요 자세와 접촉 시각을 정하고 Control Rig로 접지·관절을 제어한다. 꼬리·장비 반동은 시뮬레이션으로 보완한다. 커스텀 리그 제작에 MoCapAnything을 사용하지 않는다.
     - **실사 추출**: 권리와 백엔드가 승인된 RGBMoCap만 검토한다. MotionBricks의 공식 SOMA 로컬 추론 예외는 다른 모델에 적용하지 않는다.
     - 클립을 보정·검수한 뒤 UE에서 클립 선택과 실시간 반응을 조합한다. Motion Matching(Pose Search)은 기존 동작 검색이다. 게임에서 최종 포즈·이동·전환·이벤트·성능을 확인한다.
   - **마무리 (`Finalize`)**: 스트립·관통 검증과 **검수 5** 통과 후 UAF, 재질, 데이터 에셋·프리팹을 패키징한다.

---

# Step 0 도메인 트랙 분류표 (`tracks/*.md` 필수 로드)

| 트랙 파일 | 적용 대상 | 기본 검수 정책 (`검수1~5` 토글 기본값) | Sanity 프로파일 |
| :--- | :--- | :--- | :--- |
| **[tracks/prop-item.md](tracks/prop-item.md)** | 정적 소품, 아이템·무기(`SOCKET_*`), 단순 가동 프롭(상자·문·레버) | `Auto=ON, Human=OFF` (최종 검수만 선택 ON) | `pbr-prop` |
| **[tracks/environment.md](tracks/environment.md)** | 배경, 건축 모듈러 키트, Trim/Tileable, 식생, GN/PCG | `Auto=ON`, 그레이박스·대표 Trim·PCG 단계 `Human=ON` | `env-trim` |
| **[tracks/character-realistic.md](tracks/character-realistic.md)** | 실사/반실사 휴머노이드 캐릭터, 크리처·몬스터 | `Auto=ON + Human=ON` (스컬프→Stage 4 룩뎁→Stress Pose) | `char-realistic` |
| **[tracks/character-anime.md](tracks/character-anime.md)** | ZZZ급 아니메·퍼리 NPR 캐릭터 (`TotalHead`+`TotalBody`+`TotalCloth`) | `Auto=ON + Human=ON` (분해표→헤드/실루엣→SDF/룩뎁→표정/모션) | `char-anime` |
| **[tracks/mecha-vehicle.md](tracks/mecha-vehicle.md)** | 대형 다파츠 메카, 로봇, 차량, 유압/다관절 기계 조립체 | Blockout `Human=ON`, 이후 `Auto=ON` | `pbr-prop` |

---

# 내장 및 선택 외부 스킬 위임 (중복 구현 금지)
> 리포 내 공용 스킬(`skills/total-*`, `skills/shared/`)은 상대 경로로 참조한다. 선택 외부 서드파티 스킬(`blender-skills`, `unreal-skills`, `animation-12-law`, `ue5-but-ue6-like`)은 `$env:AGENT_SKILLS_DIR` 아래에 링크된 경우 직접 경로로 읽어 사용한다.

| 단계 | 경로 | 담당 범위 |
| :--- | :--- | :--- |
| 로컬 ComfyUI 워크플로 | **[../total-comfy/SKILL.md](../total-comfy/SKILL.md)** (`image-edit-*`, `3d-gen-*`, `3d-refine-*`, `3d-retopo-squadgen`, `3d-texture-ultratex`, `3d-rig-skintokens`, `video-gen-minimaxh3`) | 중립 포즈·Lineless 6뷰, AI 하이폴리, SQuadGen, UltraTex, SkinTokens, 로컬 I2V |
| 공용 검수 · 환경 탐지 | **[../shared/review_sheet.py](../shared/review_sheet.py)** · **[../shared/probe_env.py](../shared/probe_env.py)** · **[scripts/clash_check.py](scripts/clash_check.py)** | Pre-VLM 맵/클립 Sanity, 진단 시트·스트립 조판, 전 프레임 BVHTree Clash 검사 |
| 로컬 Total 스테이지 패키지 | `packages/total-core`, `packages/total-retopo`, `packages/total-texture`, `packages/total-material`, `packages/total-motion` | 공용 GLB·기하, 리토포, 표면 전사·합성, 재질 프리뷰·조립 룩, 클립·리타겟·전신 검증 |
| 선택 외부 Blender 스킬 | `$env:AGENT_SKILLS_DIR/blender-skills/<skill>/SKILL.md` (`blender-hardsurface-modeling`, `blender-retopology-uv`, `blender-pbr-materials`, `blender-stylized-npr`, `blender-texture-baking`, `blender-geometry-nodes`, `blender-character-rigging`, `blender-animation`, `blender-asset-qa`, `blender-game-optimization`, `blender-export-pipelines`), `blender-ucupaint-texturing/SKILL.md` | 모디파이어 스택, PBR/NPR 셰이더, Cycles 베이크, GN, QA, 익스포트 |
| 선택 외부 Unreal·모션 스킬 | `$env:AGENT_SKILLS_DIR/unreal-skills/unreal-mcp/SKILL.md`, `ue5-but-ue6-like/SKILL.md`, `animation-12-law/SKILL.md` | `Substrate`, `Modular Control Rig`, `UAF`, `DA_`/Prefab 조립, 12원칙 모션 비평 |
