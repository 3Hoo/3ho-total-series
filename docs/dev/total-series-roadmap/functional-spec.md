# 3ho-total-series — Total 시리즈 통합 기능 명세

## 문제 / 배경
외부 유료 3D·모션 SaaS API에 종속되지 않고 로컬 단일 워크스테이션(Windows 11, 16GB VRAM급 GPU, Blender 5.2+, 필요 시 원격 24GB+ GPU 학습 연동 및 선택적 API 커넥터 병행)에서 상용 게임(젠레스 존 제로, ZZZ급 아니메 NPR 및 스타일라이즈드 PBR, Unreal Engine 5.9→UE6 1차 타겟) 납품 기준의 에셋을 끝까지 생산해야 한다. 단일 모듈(`TotalHead`) 검증을 넘어 컨셉 확정 → 파츠 분할·조립/PCG 계획 → 파츠별 Stage 1~4(하이폴리·리토포·`BakeForge`/텍스처·오픈소스 경량 UE 머티리얼 프리뷰) → 조립/PCG → 단일 `UEImport` → 리깅·모션(`MotionBricks`·`Kimodo`·`MoCapAnything V2`·`RGBMoCap`) → 픽셀/2D·HD-2D 아트까지 일관된 좌표·소켓·재질·검수 규약으로 묶고, 독립 실행 **Unreal Canvas (MCP)** 로 진행 상황을 시각 감독·검수할 수 있는 단일 허브 명세가 필요하다.

## 영향받는 사용자와 시스템
- **사용자**: 3D/테크니컬 아티스트(TA), 게임 개발자, 자동화 에이전트 Hub(`hdrwf` / `pi`).
- **시스템/모듈**:
  - **1계층 매체 라우터 및 워크플로 스킬 (본 리포 `skills/` 내장)**: `total-board`(매체 공통 Unreal Canvas 보드 및 `canvas/` 내장 템플릿), `total-3d`, `total-pixel`(내장 `pixel-composer/` 포함), `total-vfx`, `total-comfy`, 공용 검수·환경 탐지(`shared/`).
  - **2계층 생성·기하·프리뷰·모션 솔버**: 공용 코어(`total-core`), 경량 Stage 4 프리뷰어(`total-preview`), 도메인 모듈(`TotalHead`, `TotalProp`, `TotalBody`, `TotalCloth`, `TotalHair`, `TotalEnv`, `TotalMotion`).
  - **런타임 위성 플러그인 및 외부 경계**: 위성 리포(`3Hoo/3HoComfyCustomNodes` 핀 설치, `3Hoo/3ho-blender-extensions` 선택 뷰포트 리토포), 로컬 ComfyUI 또는 클라우드 API 커넥터, 독립 실행 **Unreal Canvas (MCP)**, 헤드리스 Blender 5.2, 프로세스 격리 Safe Rust `port-quadloom` CLI, `NVIDIA MotionBricks` / `Kimodo` / `toyxyz RGBMoCap`, `Aseprite` / `Pixel Composer`, Unreal Engine 5.9+ / UE6 에디터.

## 원하는 동작

### 0. 최우선 기준선 (`TotalHead` 졸업 완료) 및 E2E 파이프라인 · Unreal Canvas 감독 UX
- **정식 E2E 흐름도 · 실행 카드**: [3d-pipeline-flow.md](3d-pipeline-flow.md)
- **`TotalHead` 기준선**: 18채널 절차적 표정(`Viseme_A/I/U/E/O` + `Angry/Sad/Surprised`), `scalp` 소켓 기반 3모드 분리 `Hair` 슬롯(`auto_hairdeck`/`external_glb`/`none`), `allow_meshlib=False` 단일 CLI, Unreal Engine 5.9 (`$env:UE_ROOT`) 실 D3D12/MCP 라이브 검증(`engine_status="verified"`)을 시리즈 기준선으로 유지한다.
- **전체 E2E `3d-pipeline` 단계 흐름 (단일 Stage 1~4 파이프라인 + 파츠 프로파일)**:
  1. **컨셉 확정**(`Concept Yes/No` → 없음 시 논의 + `MOSS`/`Krea2`/`SnapRef`/`Nano Banana 3` 레퍼런스 생성, 로컬 ComfyUI vs API 선택) → **Step 0 Look-Ahead 파츠·부품 분할**(Stage 1~4 + Rig 역산 결정 + 조립/GN·PCG 계획; `LP_export`/`HP_bake_only`/`GN_PCG_instance`; `head`/`body`/`cloth`/`prop(hard/organic/hybrid)`/`env` 프로파일 부여) → **파츠별 단독 Detailed Single/Multiview 이미지 생성**(생성 입력 겸 `검수 1` 비교 정답지).
  2. **파츠별 단일 4단 스테이지(스테이지별 독립 노드, `TotalHead`/`TotalBody` 등 별개 파이프라인 대신 파츠 프로파일로 분기)**:
     - **Stage 1 (`Highpoly / Code`, Splat 제외)**: `TRELLIS.2 MV` 우선, `Pixal3D MV`, `Direct3D-V3 1.1` 정제, 또는 `by blender` 코드·절차적 모델링(`VecShape`는 `MIT` 라이선스이나 단안 정준 각도 틀어짐 정합 해결 전까지 기본 라우팅 보류).
     - **Stage 2 (`Retopology / Optimization`)**: `by blender` 게임용 쿼드+UV 직출 스킵, `port-quadloom` + 프로파일(`head`/`body`/`cloth`/`hero_hard`), `AutoRemesher`/`SQuadGen`(단순 닫힌 파츠), 단계별 `Decimate`(원경 소품·LOD·Nanite).
     - **Stage 3 (`Texture & BakeForge`)**: 공통 기하 맵 `BakeForge`(High→Mid/Low `Normal`·`AO`·`Curvature`·`Position`) 위에 ① **Realistic/PBR**: `UltraTex`(`sheet` 우선, `FLUX.2 Klein` 상용 허가 게이트) 또는 멀티뷰 전사, ② **Stylized/NPR**: **그래디언트 텍스처(AO·Curvature·Z Color Ramp) + 절차적 재질 + 2D 데칼(+ Depth/Normal) 투영 베이크 + `Nano Banana 3`/`P-H3`/`Krea2`/`MOSS` 멀티뷰 전사(Z-buffer × `cos⁴` 역투영 + UV 심 인페인트)** *(얼굴은 `FaceSDF`+`ILM`+Custom Normal 추가)*, ③ **반복 부품**: `Trim / Tileable`.
     - **Stage 4 (`Lightweight UE Material & Render Test`)**: Marmoset 대신 **오픈소스 경량 UE 동등 프리뷰어(`packages/total-preview`)**로 PBR(GGX+DirectX `-Y`+`ORM`+ACES Filmic)과 NPR(`MSM_Unlit`+`FaceSDF`+`ILM`+Outline) 룩뎁을 `< 1s`에 검증하고 `bindings.json`/`M_`/`MI_` 레시피를 생성한다.
  3. **검수 1 (`Auto` = 기준 이미지 대비 전체/확대/회전 비교 & 수정, `Human` = 최종 미감 승인)** → 모든 파츠 완료까지 반복 → **조립(`Assemble`) 또는 절차적 구성(`Blender Geometry Nodes` / `Unreal PCG`)** → **검수 2** → **단일 `UEImport`**(UE 5.9+ 임포트 및 `M_`/`MI_`·충돌체 확정) → **검수 3**.
  4. **애니메이션 분기**:
     - **리깅**(`Pre-ready Bone`: **UE5 표준 54본 + `SOMA-X`/`GEM-X` 양방향 `IKRig`/`IKRetargeter` 기본 내장** / `SkinTokens` / 직접 리깅) → **검수 4**.
     - **모션 라우팅**: 절차적(`ControlRig`/`MotionMatching`) vs 크리처·과격/판타지 동작(모델 Unlit/3-4 렌더 → `MinimaxH3` 로컬/`Higgsfield` API `F2F`/`R2V` → `BiRefNet` → `MoCapAnything V2`) vs 실사 모캡 영상 보유(`RGBMoCap`) vs 일반 Locomotion·키프레임/인비트위닝(**`NVIDIA MotionBricks`** 최우선 도입 + `Kimodo`) + 공통 VLM 12원칙 스트립 보정 → **검수 5** → **최종 정리(`UAF`, `M_`/`MI_`, `DA_`/Prefab, `total-board`)**.
- **Unreal Canvas (독립 실행 + MCP) 감독 UX**:
  - 강제 상태 머신(`asset_graph.json`) 없이 파일 산출물과 Unreal Canvas 내장 **Script / Python 노드(Subscript)**(`# @input`/`# @output`/`# @view`/`# @ask`, `unrealcanvas.log`/`show`/`ask` `waiting` 상태)로 시각화·감독·검수한다.
  - **검수 1~5 이중 토글**: 모든 검수 게이트 노드는 `auto_review`와 `human_review`를 독립 불리언 토글로 제공하며, **둘 다 ON**(자동 검수 통과 후 사람 최종 승인)을 기본 지원한다.

### 1. High / Mid-Poly 지오메트리 생성 (`total-3d` Geometry Core)
- **Stage 0–1 (하이폴리 형상 복원)**: `SAM 3 + P-H3` 2-Pass 디라이팅 직교 시트 → `TRELLIS.2 MV` / `Pixal3D MV` → 프로세스 격리 `blender_voxel`(기본, `MeshLib`은 `allow_meshlib=True` 옵트인 게이트) → `Direct3D-V3 1.1` 풀 캐스케이드(`512→1024→1536`).
- **Stage 2 (무마스터 미드폴리 리토폴로지)**:
  - *히어로·가동 모듈(`TotalHead` · `TotalBody` · `TotalCloth` · 히어로 `TotalProp`)*: 마스터 위상 재사용 `0%`, 절차적 쿼드 띠(가변 N-눈/M-입 동심 띠, 가변 짝수 `N >= 8` [기본 `16v`] 목·관절 거싯 링, 양면 두께 분리 심, 2열 크리즈 베벨) + Safe Rust `port-quadloom` `100%` 올쿼드 용접(`max_port_drift < 1e-9`).
  - *정적 배경·LOD 트랙*: 헤드리스 Blender `Planar + Collapse Decimate` 다중 LOD.
  - *3D 구조선 예측 신경망 (Teacher 증류)*: 게이트 통과 산출물을 Teacher로 경량 3D 구조선·소켓 예측기(`~0.2s`) 학습.

### 2. UV / Texture / Material (`BakeForge` · `UltraTex` · `total-preview` · Unreal 우선 기준)
- **자동 심 코너 UV**: 쿼드·삼각형 공용(`K ∈ {3, 4}`) 자동 심 절개 + Blender 5.2 LSCM + 볼록화 + `STRtree` 0-오버랩 패킹.
- **Stage 3 PBR/NPR 텍스처 & `BakeForge` 베이킹**:
  - `BakeForge`(High→Mid/Low 파츠 격리 Cycles / `LODTailor-Bake-Forger` 베이킹)로 `BaseColor`, `Tangent Normal`, `AO`, `Metallic`, `Roughness`, `ORM` 생성. `UltraTex` 생성 분기(`FLUX.2 Klein base 9B`)는 상용 허가 게이트 뒤로 격리.
  - NPR 아니메 트랙은 `Standard` 뷰, 타원체 Custom Normal, Embree `FaceSDF_Map` + `ILM_Mask_Map` + 1D Ramp/Curve Atlas + `NPR_OutlineNormal` 생성.
- **Stage 4 오픈소스 경량 UE 프리뷰 (`packages/total-preview`)**:
  - Marmoset 없이 오픈소스(`MIT`/`BSD-3-Clause`) 경량 렌더러로 UE5 PBR(DirectX `-Y` Normal + `ORM` + ACES Filmic IBL) 및 UE5 NPR(`MSM_Unlit` + `FaceSDF_Map` + `ILM_Mask_Map` + 방위 스윕) 멀티라이트 프리뷰 시트를 `< 1s`에 생성해 Unreal Canvas 카드에 즉시 표시하고, `UEImport`용 `bindings.json` / `M_`/`MI_` 레시피를 출력한다.

### 3. Rig / Animation (`TotalMotion` — `MotionBricks` · UE5 54본↔`SOMA-X`/`GEM-X` · `SkinTokens` · `MoCapAnything V2` · `Kimodo` · `RGBMoCap` · VLM 조정)
- **인간형 표준 스켈레톤 및 양방향 리타겟 기본 내장**: `TotalBody` 출고 표준은 **UE5 54본 스켈레톤**을 유지하며, `SOMA-X` 및 `GEM-X` 모션 소스와 손실 없이 왕복할 수 있는 **양방향 `IKRig` / `IKRetargeter` 매핑 프로파일**을 기본 내장한다.
- **오토리깅**: `TotalHead` 18채널 표정 + `HairGen_*`, 강체 소품 단일 `root` 100% Rigid, 유기체/크리처 `SkinTokens`(`use_skeleton=false`, 인간형 `ue5` vs 비인간형 `articulated`).
- **최우선 신규 모션 도입 — `NVIDIA MotionBricks`**: `NVlabs/motionbricks`(코드 `Apache-2.0`, `SOMA` 가중치 `NVIDIA Open Model Agreement` 상용 허용; 동봉 평가 전용 `BONES` 샘플 데이터는 제외) 기반 키프레임·인비트위닝 모션 생성을 1순위로 통합한다.
- **확장 모션 라우트**: `NVIDIA Kimodo`(`Kimodo-SOMA-RP-v1.1`), 비인간형·과격 동작 영상 구동(Unlit/3-4 렌더 → `MinimaxH3` 로컬/`Higgsfield` API → `BiRefNet` → MIT `MoCapAnything V2`), 실사 모캡 `toyxyz RGBMoCap`(상용 허용 `GEM-X`/`SOMA-X` 게이트), VLM 스트립 비평·조정 루프 + `Foot-lock`/`clash_check.py` 0건 + UE `Modular Control Rig`/`UAF`.

### 4. Pixel / 2D Art (`total-pixel` & `See-Through`)
- ComfyUI `MOSS` / `Krea2`(라이선스 게이트), `See-Through` 23+ 레이어 분해(라이선스 실사 `OQ-03`), `Aseprite`(`aseprite-mcp`) × `Pixel Composer`(`pixel-composer-mcp`) `FrameSet` 교환(`Node_3D_Camera` C3 연계, `bake_hd2d_bundle`, `--resample nearest`).

## 수용 기준 (Acceptance Criteria)
- **AC-01 (무마스터 & 위상 무결성)**: 히어로·가동 모듈은 마스터 재사용 `0%`, `quad_fraction = 1.0`, `nonmanifold = 0`, `degenerate = 0`, 얇은 양면 자기교차 `0`건. (검증: AST 감사 + 위상 pytest + `.blend`/`.glb` 실측)
- **AC-02 (공용 코어 승격 & 무회귀)**: `packages/total-core` 공용 프리미티브를 전 모듈이 소비하며 `cargo test`와 통합 `pytest` 전량 무회귀 통과. (검증: `cargo test` + 통합 `pytest`)
- **AC-03 (소켓 하드 잠금)**: 가변 짝수 `neck` (`N >= 8`, 기본 `16v`), `scalp`, `SOCKET_*` 접합 드리프트 `< 0.1 mm`(목표 `0.0 mm`). (검증: `asset.json` vs `.glb` 재임포트 좌표 비교)
- **AC-04 (PBR/NPR 베이킹 & 품질 게이트)**: PBR은 `review_sheet.py --check-pbr-maps`, NPR은 `FaceSDF_Map` 단조성 위반 `0`건 및 가림 오염 `0`건 통과. (검증: `review_sheet.py` CLI exit 0)
- **AC-05 (가동 무충돌 & 2단 라운드트립)**: `.blend`/`.glb` 전 프레임 `clash_check.py --step 1` 신규 충돌 `0`건, 단일 `root`, `scale == (1, 1, 1)`. UE 라이브 검증 전 `engine_status="pending"`. (검증: `clash_check.py` + 라운드트립 테스트)
- **AC-06 (`TotalHead` 18채널·3모드 `Hair`·단일 CLI & UE 5.9 마감)**: 단일 CLI(`allow_meshlib=False`)로 18채널 표정과 3모드 분리 `Hair` 출고 및 UE 5.9 (`$env:UE_ROOT`) D3D12/MCP `engine_status="verified"` 달성. (검증: E2E + UE 5.9 실렌더 & MCP)
- **AC-07 (`TotalMotion` 모션 통합 게이트)**: `MotionBricks`, `Kimodo`, `SkinTokens` + I2V + `MoCapAnything V2`, `RGBMoCap`(상용 허용) 및 VLM 조정 루프가 전 프레임 `clash_check.py` `0`건·접지 안정성·루프 연속성 충족. (검증: 모션 스트립 + `clash_check.py` + `loop_check.py`)
- **AC-08 (`total-pixel` HD-2D & 라이선스/품질 하한)**: `FrameSet`·`check_hd2d`·`--resample nearest` 통과, 3D 기본 도형 대역 전면 금지, 전 상용 경로 `MIT / Apache-2.0 / BSD / CC0 / 프로세스 격리 GPL-3.0` 충족. (검증: 라이선스 감사 + `check_hd2d`)
- **AC-09 (단일 허브 스킬 통합 · Unreal Canvas 템플릿 · 개인 경로 `0`건)**: `skills/{total-3d, total-pixel, total-vfx, total-comfy, shared}`가 본 리포에 통합되고 Unreal Canvas 내장 Script 노드 템플릿 3종과 `scripts/link_skills.ps1`/`.sh`가 동작하며, 전체 추적 코드·테스트·쇼케이스 JSON·문서에서 개인 절대/상대 경로가 `0`건이다. (검증: 정규식 전수 감사 `0`건 + `check_links.py` `OK` + 전 모듈/스킬 `pytest` PASS)
- **AC-10 (Stage 4 오픈소스 경량 UE 프리뷰 `packages/total-preview`)**: UE Editor 기동 없이 오픈소스 경량 렌더러로 PBR(GGX+ACES Filmic)과 NPR(`FaceSDF`+`ILM`) 멀티라이트 시트를 `< 2s` 내 생성하고 `bindings.json`/`M_`/`MI_` 레시피를 출력하며 Unreal Canvas Stage 4 카드와 연동된다. (검증: `TotalProp`/`TotalHead`/`TotalBody` 쇼케이스 번들 실측 렌더 + 단위 테스트)
- **AC-11 (`NVIDIA MotionBricks` & UE5 54본 ↔ `SOMA-X`/`GEM-X` 양방향 IK Rig 기본 내장)**: 상용 클린 `MotionBricks` 키프레임·인비트위닝 CLI가 `SOMA-X` 모션을 생성하고 기본 내장 양방향 `IKRig`/`IKRetargeter` 프로파일로 `TotalBody` UE5 54본 스켈레톤에 무충돌 적용된다. (검증: `MotionBricks` 라이선스 게이트 + 리타겟 라운드트립 + `clash_check.py` `0`건)
- **AC-12 (`packages/total-texture` — Stage 3 멀티뷰 전사 역투영 · Stylized 그래디언트·데칼 `BakeForge` 브리지)**: `Nano Banana 3`·`P-H3`·`Krea2`·`MOSS` 멀티뷰 이미지와 2D 데칼(+ Depth/Normal)을 `Z-buffer × cos⁴` 정면도 가중 역투영 + UV 심 인페인트로 UV 텍스처로 전사하고, `BakeForge` `AO`/`Curvature`/`Position` Color Ramp 그래디언트 베이크와 결합한다(`FLUX.2 Klein` 생성 모델 비의존). (검증: `TotalHead`/`TotalProp` 실측 전사 시트 + UV 엣지 블리드/심 seam 회귀 테스트)

## 범위 밖 (Non-goals)
- **NG-01 (외부 유료 SaaS 필수 의존)**: 유료 클라우드 API를 프로덕션 필수 경로로 강제하지 않는다(선택 API 커넥터는 사용자 정책에 따른 옵트인).
- **NG-02 (기본 도형 변형 대역 검증)**: 구·원통·큐브·평면 대역 메시의 3D 검증·벤치마크·쇼케이스 사용 금지.
- **NG-03 (비상용·지역 제한 자산 무단 혼입)**: `Hunyuan3D`(한국 제외), `NoAI`, `NC`, 공식 MMD, `AGPL`, 허가 없는 `SMPL-X`/`FLUX.2 Klein base 9B`/`Krea` 비상용 산출물 및 `MotionBricks` 평가 전용 `BONES` 샘플 데이터의 상용 출고 혼입 금지.
- **NG-04 (Unreal Canvas 커스텀 `.tgz` 플러그인 및 강제 상태 머신)**: Unreal Canvas 내장 Script 노드로 해결 가능한 스테이지 감독에 별도 프론트엔드 플러그인이나 강제 `asset_graph.json` 상태 머신을 도입하지 않는다.

## 제약 / 전제
- **정준 좌표계 및 파츠 분리**: Blender 정준 좌표(`+Z` 상단, `-Y` 정면, `+X` 해부학적 좌측) + 실척/가역 `[-1, 1]³` 메타데이터 + 파츠 분리(`AGENTS.md`).
- **프로세스 격리**: `port-quadloom`(`GPL-3.0-or-later`)과 헤드리스 Blender(`GPL-3.0`)는 서브프로세스 CLI 경계로 호출한다.
- **경로 이식성**: 모든 코드·테스트·문서는 `total_core.paths` 및 표준 환경변수(`BLENDER_BIN`, `UE_ROOT`, `COMFY_URL`, `COMFYUI_DIR`, `TOTAL_REFS_DIR`, `AGENT_SKILLS_DIR`)로만 외부 런타임을 참조하며 개인 절대/상대 경로를 남기지 않는다.
- **로컬 하드웨어 기준**: Windows 11 + RTX 5070 Ti (16GB VRAM) + 32GB RAM + Blender 5.2 + Rust 1.94+ (`AGENTS.md`).

## 미해결 질문
- **OQ-01 (`UltraTex` 상용 생성 라이선스 경계)**: `UltraTex` `FLUX.2 Klein base 9B` 생성 분기의 별도 상용 허가 확보 여부 vs `BakeForge` Cycles/`premade` 전용 기본 유지 (open, 사용자 확인, 의존: 상용 자동 텍스처링 범위).
- **OQ-02 (`RGBMoCap` 상용 백엔드 범위)**: `toyxyz RGBMoCap` 상용 납품에서 `GEM-X`/`SOMA-X` 조합 1차 채택 여부 vs `MotionBricks`/`Kimodo` 중심 운용 (open, 사용자 확인, 의존: `T8 TotalMotion` Phase 2).
- **OQ-03 (`See-Through` 가중치 라이선스 및 `total-pixel` C1 연계)**: `See-Through` 모델 약관 실사 후 정식 편입 여부 (open, 조사 후 사용자 확인, 의존: `T9 total-pixel`).

## 변경 이력
- `2026-12-15`: `Total` 시리즈 전체 완성 마일스톤 4대 기술 축 통합(`AC-01~08`, `NG-01~03`, `OQ-01~03`).
- `2026-12-15` (`T5` 범위 확정): `TotalHead` 18채널 표정·3모드 분리 `Hair`·UE 5.9 D3D12/MCP 라이브 검증 편입.
- `2026-12-15` (`T3` 소켓 일반화): 목 소켓 기본 `16v` 호환 유지 + 가변 짝수 `N >= 8` 일반화.
- `2026-12-16` (E2E 허브 통합 & 파이프라인 재정렬): 사용자 최신 E2E `3d-pipeline` 흐름, 독립 실행 Unreal Canvas (MCP) 무상태 Script 노드 감독 UX 및 이중 토글 검수 게이트(`검수1~5`), `skills/{total-3d, total-pixel, total-vfx, total-comfy, shared}` 단일 허브 통합, Stage 4 오픈소스 경량 프리뷰어(`packages/total-preview`), `NVIDIA MotionBricks` 최우선 도입 + UE5 54본 ↔ `SOMA-X`/`GEM-X` 양방향 IK Rig 기본 내장, `VecShape` 정준 각도 게이트, `BakeForge` 공정 정의, 전 리포 무개인경로 이식성(`AC-09~11`, `NG-04`)을 정식 반영.
