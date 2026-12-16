# 3ho-total-series — Total 시리즈 통합 기능 명세

## 문제 / 배경
외부 유료 3D·모션 SaaS API 없이 로컬 단일 워크스테이션(Windows 11, 16GB VRAM급 GPU, Blender 5.2+, 필요 시 원격 24GB+ GPU 학습 연동)에서 상용 게임(젠레스 존 제로, ZZZ급 아니메 NPR 및 스타일라이즈드 PBR, Unreal Engine 5.7+/5.8→UE6 1차 타겟) 납품 기준의 에셋을 끝까지 생산해야 한다. 단일 모듈(`TotalHead`) 검증을 넘어 두상·소품·신체·의상·헤어·배경·모션·픽셀/2D 레이어까지 일관된 좌표·소켓·재질·리깅·검수 규약으로 묶는 전체 완성 명세가 필요하다.

## 영향받는 사용자와 시스템
- **사용자**: 3D/테크니컬 아티스트(TA), 게임 개발자, 자동화 에이전트 Hub(`hdrwf`).
- **시스템/모듈**:
  - **1계층 매체 라우터 스킬**(`skills/total-pipeline/` 전환 예정): `total-3d` (현 `3d-pipeline`), `total-pixel` (현 `pixel-art-pipeline`), `total-vfx` (현 `vfx-pipeline`).
  - **2계층 생성·기하·모션 솔버**: 공용 코어(`total-core`) 및 도메인 모듈(`TotalHead`, `TotalProp`, `TotalBody`, `TotalCloth`, `TotalHair`, `TotalEnv`, `TotalMotion`).
  - **외부 런타임 경계**: 로컬 ComfyUI 3D/2D 워크플로, 헤드리스 Blender 5.2, 프로세스 격리 Safe Rust `port-quadloom` CLI, `toyxyz RGBMoCap` / `NVIDIA Kimodo`, `Aseprite` / `Pixel Composer`, Unreal Engine 5.7+ / 5.8→UE6 에디터.

## 원하는 동작

### 0. 최우선 기준선 (`TotalHead` 우선 완결 원칙)
`TotalHead` 무마스터 올쿼드 파이프라인(`M0–M7` 로컬 E2E 검증 완료)을 시리즈의 최우선 기준 모듈로 고정한다. **`TotalHead`의 18채널 절차적 표정(기준 10채널 + `Viseme_A/I/U/E/O` + `Angry/Sad/Surprised`), `scalp` 소켓 기반 3모드 분리 `Hair` 슬롯(`auto_hairdeck` / `external_glb` / `none`, `Skin` 병합 엄금), 원화 1장 → Stage 0–3 상용 클린 단일 CLI 체이닝, 그리고 Unreal Engine 5.9 (`C:\UE\UE_5.9`) 실 D3D12/MCP 라이브 검증(`engine_status="verified"`) 마감**을 시리즈 최우선 완성 축으로 수행한다.

### 1. High / Mid-Poly 지오메트리 생성 (`total-3d` Geometry Core)
- **Stage 0–1 (하이폴리 형상 복원)**:
  - 가림 분리·디라이팅: `SAM 3 + P-H3` 2-Pass로 선화·그림자·돌출 가림을 제거한 직교 4~6뷰 플랫 알베도 시트를 생성한다.
  - 3D 형상 생성 및 단일 외피 정제: `TRELLIS.2 MV` 또는 `Pixal3D MV`(`VecShape` 단안 보조)로 초벌 메시를 생성하고, 프로세스 격리 헤드리스 Blender 5.2 `VOXEL` 리메시(`blender_voxel`, 상용 클린 기본값; 선택적 `MeshLib` `WindingRule` 백엔드는 `allow_meshlib=True` 상용 허가 게이트 뒤에만 활성화)로 내부 잔여 이중벽·미세 터널을 제거한 뒤, ComfyUI 코어 내장 **`Direct3D-V3 1.1` 4뷰 풀 캐스케이드(`512→1024→1536`, `Hi3D` 단안 보조)**로 단일 쉘 하이폴리를 정제한다. 헤어 카드 초안은 `HairDeck`(`TotalHair`)과 연동한다.
- **Stage 2 (무마스터 미드폴리 리토폴로지)**:
  - *히어로·가동 모듈 (`TotalHead` · `TotalBody` · `TotalCloth` · 히어로/변형 `TotalProp`)*: 사전 제작 마스터 메시/위상/UV 재사용 `0%` 원칙으로, 의미론적 3D 구조선에서 절차적 쿼드 띠(가변 N-눈/M-입 동심 개구부 띠, 가변 짝수 `N >= 8` [기본 `16`정점] 목·관절 단면 링·거싯, 귓바퀴·의상 밑단 양면 두께 분리 심, 하드서피스 이면각 2열 크리즈 베벨 띠)를 직접 생성하고, 자유 영역은 Safe Rust `port-quadloom` 포트 잠금 크로스필드로 `100%` 올쿼드 용접(`max_port_drift < 1e-9`)한다.
  - *정적 배경 소품·LOD 트랙 (`static_prop` · `TotalEnv`)*: 헤드리스 Blender 단계별 `Planar + Collapse Decimate`로 스무스/Weighted Normal을 보존하며 다중 LOD(`LOD0`/`LOD1`)를 생성한다.
  - *3D 구조선 예측 신경망 (Teacher 증류)*: 게이트를 통과한 Stage 1+2 검증 산출물을 상용 클린 Teacher 데이터로 삼아, 하이폴리 표면에서 개구부·관절 링·양면 심·크리즈·소켓을 직접 회귀하는 경량 3D 예측기(`~0.2s`)를 학습한다.

### 2. UV / Texture / Material (`UltraTex` · `BakeForger` · NPR `FaceSDF` · Unreal 우선 기준)
- **자동 심 코너 UV**: 임의 올쿼드 및 정적 삼각형 메시 모두 자동 심 절개 + 헤드리스 Blender 5.2 `CONFORMAL / MINIMUM_STRETCH` LSCM 언랩 + L-BFGS-B 오목 쿼드 볼록화 + `STRtree` 0-오버랩 히어로 차트 패킹을 적용한다.
- **PBR 트랙 (`TotalProp` · `TotalEnv` · 실사/반실사)**:
  - 파츠 격리 High→Low Cycles 베이킹 및 `LODTailor-Bake-Forger`로 `BaseColor`(베이크 시 `Metallic=0` 임시 해제로 금속 흑화 방지), `Tangent Normal`, `AO`, Emission-Swap `Metallic`, `Roughness`, 채널 패킹 `ORM`을 생성한다(적응형 BVH 도달 거리 및 누락 텍셀 복구 포함).
  - 컨셉 시트 기반 텍스처 투영은 `UltraTex`(`UltraTexFitViews3Ho` 6뷰 직교 시트 `cos⁴` 재투영 + 45° 10뷰 `Albedo`·`ORM`)와 연동하되, `FLUX.2 Klein base 9B` 생성 분기는 상용 허가 확인 전까지 명시적 옵트인 게이트로 차단하고 `premade`/Bake 전용 또는 Cycles 고해상도 베이크를 기본값으로 유지한다.
- **NPR 아니메 트랙 (`TotalHead` · `TotalBody` · `TotalCloth`)**: Standard 뷰 변환, 타원체 Custom Normal 전사, Embree 광원 스윕 `FaceSDF_Map` + `ILM_Mask_Map` + 1D Ramp/Curve Atlas Shadow, 정점 위치 용접 `NPR_OutlineNormal`을 생성한다.
- **엔진 타겟 (Unreal Engine 5.7+ / 5.8→UE6 1차 기준)**: 모든 모듈은 `.blend` + `.glb` + `asset.json` + `bindings.json`(`MSM_Unlit` / `Substrate Slab·Toon`, 절차적 3D 웨더링 HLSL, `Non-Color` `sRGB=False` 보호, 정적 `UBX_/UCX_`·스켈레탈 `PHYS_` 충돌 규약)을 출고한다. Unreal 실에디터 임포트·렌더 검증 전에는 `engine_status="pending"`을 유지한다.

### 3. Rig / Animation (`TotalMotion` — `SkinTokens` · Video 생성 · `MoCapAnything V2` · VLM 조정 · `Kimodo` · `RGBMoCap`)
- **오토리깅 및 기구 바인딩**:
  - `TotalHead`: 측지선 감쇠 18채널 표정·시선 리그(`Blink_L/R`, `JawOpen`, `Smile_L/R`, `BrowUp`, `Look*`, `Viseme_A/I/U/E/O`, `Angry/Sad/Surprised` + `CenterBlink_Fix`) + `Neck = 1.0` 소켓 잠금 + 분리 `Hair` 슬롯 `HairGen_*` 체인(`head` 하위).
  - 강체 소품·경첩·메카: 원점 `(0, 0, 0)` 무웨이트 단일 `root` 본 하위 피벗 본에 `100% Rigid` 바인딩(`SOCKET_*` 그립/장착/접지 소켓, 다리 `IK`, 피스톤 양방향 `DAMPED_TRACK`).
  - 유기체·신규 메시 오토리깅: `SkinTokens`(`use_skeleton=false`, `use_transfer=true`, `use_postprocess=true`)로 자동 스켈레톤·스키닝을 생성하되, 2족 인간형만 `bone_names="ue5"`/`"mixamo"`를 쓰고 **비인간형 크리처·연성 소품은 반드시 `bone_names="articulated"`**로 본 트리와 후속 관절명 임베딩을 보존한다.
- **비인간형·연성 소품 영상 구동 (`I2V → MoCapAnything V2`)**: 리깅된 3D 모델 자체의 `25°~40°` 3/4 Rest 렌더(단색 배경·고정 카메라·`≤301`프레임)를 첫 프레임으로 `video-gen-minimaxh3` I2V 클립을 생성하고, `BiRefNet` 알파 매팅 후 MIT 라이선스 `MoCapAnything V2`(대칭 반전 방지 `front="0,0,1"` 명시)로 회전 키프레임(`.bvh`/`.glb`)을 추출한다. 거대 메카·강체 기믹은 `"Read, not Tracked"` 위상·듀티사이클 독해 키잉을 적용한다.
- **인간형 텍스트·궤적 제어 모션 생성 (`NVIDIA Kimodo`)**: `Kimodo`(`Kimodo-SOMA-RP-v1.1`, 전역 루트 이동 + 국소 관절 2단 키네마틱 모션 디퓨전)로 텍스트 프롬프트·2D 스플라인 경로·웨이포인트·엔드이펙터 키프레임 구속 모션을 생성하고 Unreal Sequencer Guided Animation과 연계한다.
- **실사 영상 마커리스 모캡 (`toyxyz RGBMoCap`)**: 촬영 조건·동작 유형별 다중 백엔드(`FlowHMR`, `ExMR`, 공중 역전 `GVHMR+HTD+FootMR`, 다인 `PromptHMR`, 고정 멀티뷰 `MAMMA`, 근접 2인 `SAM 3.1` 마커)를 운용하되, **상용 납품 경로는 라이선스 게이트로 분리**해 `GEM-X`(NVIDIA Open Model License) / Apache-2.0 `SOMA-X` 및 상용 허용 검출기 조합을 우선 검토하고 비상업 모델(`GVHMR`, `ExMR`, `FlowHMR`, `PromptHMR`, `SMPL-X`)은 권리자 허가 전 상용 출고에서 배제한다.
- **VLM 모션 비평·조정 및 물리 후처리 루프**: 멀티프레임 스트립(`review_sheet.py --strip`)과 12원칙 동작 척추(예비동작→가속→오버슈트→여운)를 VLM이 판독해 접지·실루엣·타이밍 결함을 키프레임으로 보정하고, 헤드리스 Blender `Foot-lock`·Savitzky-Golay 쿼터니언 스무딩·루프 Slerp 블렌딩·`clash_check.py` 전 프레임 신규 충돌 `0`건 게이트를 통과한 뒤 UE `Modular Control Rig`(`RigVM`) / `UAF` Additive 보정과 결합한다.

### 4. Pixel / 2D Art (`total-pixel` & 2.5D 레이어 파이프라인 — `MOSS`/`Krea2` · `See-Through` · `Aseprite` · `Pixel Composer`)
- **원화 및 1× 픽셀 초안**: ComfyUI `MOSS`(`text-to-image-moss`, `ref-to-image-moss-snapref`, `pixel-art-moss` [`pxl8x` + `SpriteFusion` / `PixelArt-Unfaker`])와 `Krea2`(`text-to-image-krea2`, `comfyui-krea2edit` — 상용 배포 시 Krea Community License 확인)로 정지 컨셉 및 1× 도트 초안을 생성한다.
- **2D / 2.5D 가림 레이어 분해 (`See-Through`)**: 단일 2D/아니메 일러스트를 23+ 의미론 RGBA 레이어로 분해하고 가려진 뒷면 디퓨전 인페인팅과 의사 깊이(z-order) `.psd`/파츠 레이어를 생성해 2.5D(Live2D/Spine) 리깅과 `Aseprite` C1(`rig_bake`) 파츠 원료로 연결한다.
- **3도구 `FrameSet` 교환 및 HD-2D 출고 (`Aseprite` × `Pixel Composer`)**:
  - `Aseprite`(`aseprite-mcp`)가 `.aseprite` 단일 1px 편집 원본·C2 FBF 키포즈·비트맵 폰트·9-slice 메타를 소유하고, `Pixel Composer`(`pixel-composer-mcp`)가 코드-퍼스트 `GraphBuilder`·`PixelStyleSpec`(Ordered Bayer 2/4/8 디더)·`armature()` C1 포즈 굽기·`Node_3D_Camera` C3 3D→픽셀 정사영 G-buffer(`total-3d` 소품/무기 연계)·`Node_9Slice`(`mode="repeat"` 4코너 0px 검증)·`bake_hd2d_bundle`을 소유한다.
  - 3도구는 동일한 `1×` 격자·피벗의 `FrameSet`(`base`, `height`, `part_id`, `emit`)으로 데이터를 교환하며, UE DirectX `-Y` 탄젠트 노말·발광·360° 광원 프리뷰·`*.hd2d.json`(Subpixel Offset 대응 `guard_px >= 1`, `edge_bleed=True`, `mip_policy="no_mips"`)을 `review_sheet.py --resample nearest`로 검수해 납품한다.

## 수용 기준 (Acceptance Criteria)
- **AC-01 (무마스터 & 위상 무결성)**: 히어로·가동 모듈은 사전 제작 마스터 연결망 재사용 `0%`로 `quad_fraction = 1.0`, `nonmanifold = 0`, `degenerate = 0`, 얇은 양면 구조 자기교차 `0`건을 충족한다(정적 배경 소품·LOD 트랙만 명시적 삼각형 `Decimate` 허용). (검증: AST 마스터 토큰 감사 + 위상 감사 pytest + `.blend`/`.glb` 실측)
- **AC-02 (공용 코어 승격 & 무회귀)**: `port-quadloom`, 단일 외피 정리(`blender_voxel` 기본값 + `MeshLib` 상용 옵트인 게이트), 절차적 크리즈 베벨/소켓 칼라, 자동 LSCM UV가 `packages/total-core`로 승격되고 `models/total-head`가 이를 소비하면서도 기존 `TotalHead` 전체 회귀 테스트(`251`건)와 `quadloom-core` Rust 솔버 알고리즘 단위 테스트가 무회귀 통과한다(단, 3D 조형·위상 품질 증거는 전량 실사 감사 에셋 E2E에서만 인용). (검증: `cargo test` + 통합 `pytest`)
- **AC-03 (소켓 하드 잠금)**: 모듈 간 접합 소켓(`neck` 가변 짝수 `N >= 8` 링 [인간형 기본 프리셋 `16`정점, `N -> 2N` 스텝업 칼라], `SOCKET_Ground`, `SOCKET_Grip`, `SOCKET_Hinge_*` 등)은 리토폴로지 및 전 가동 포즈에서 드리프트 `< 0.1 mm`(목표 `0.0 mm`)를 보장한다. (검증: `asset.json` 소켓 좌표 vs `.glb` 재임포트 좌표 비교)
- **AC-04 (PBR/NPR 베이킹 & 품질 게이트)**: PBR 트랙(`TotalProp` 등)은 파츠 격리 베이킹 후 `review_sheet.py --check-pbr-maps --profile pbr-prop`를 통과하고, NPR 트랙(`TotalHead` 등)은 `FaceSDF_Map` 단조성 위반 `0`건과 가림 오염 `0`건을 통과한다. (검증: `review_sheet.py` CLI exit 0 + 자동 감사 리포트)
- **AC-05 (가동 무충돌 & 2단 라운드트립)**: `.blend` 재열기 및 빈 씬 `.glb` 재임포트 후 필수 가동 포즈/액션 전 프레임에서 `clash_check.py` 기준 신규 타 본 교차 `0`건, 단일 `root` 본, `scale == (1, 1, 1)`을 충족한다. Unreal 실에디터 임포트 전에는 `engine_status="pending"`을 유지한다. (검증: `clash_check.py --step 1` exit 0 + `.glb` 라운드트립 테스트)
- **AC-06 (`TotalHead` 18채널·3모드 `Hair`·단일 CLI & UE 5.9 마감)**: `TotalHead`가 18채널 절차적 표정과 3모드 분리 `Hair` 슬롯(`auto_hairdeck` / `external_glb` / `none`)을 단일 CLI(`allow_meshlib=False`)로 출고하고, Unreal Engine 5.9 (`C:\UE\UE_5.9`) 실 D3D12 에디터에서 7방위 `FaceSDF_Map` 스윕·18채널 모프 시트·헤어+앞머리 눈썹 투과+고개 회전 렌더 검증으로 `engine_status="verified"` (`verified_engine="UnrealEngine-5.9.0"`)를 달성한다. (검증: 다중 캐릭터/모드 E2E 실행 + UE 5.9 실렌더 & MCP 실측)
- **AC-07 (`TotalMotion` 모션 통합 게이트)**: `SkinTokens` + I2V + `MoCapAnything V2`, `Kimodo`, `RGBMoCap`(상용 허용 백엔드) 및 VLM 조정 후처리 루프가 전 프레임 `clash_check.py` `0`건, 접지 미끄러짐 억제, 루프 이음새 연속성을 충족한다. (검증: 모션 스트립 시트 + `clash_check.py` + `loop_check.py`)
- **AC-08 (`total-pixel` HD-2D & 라이선스/품질 하한)**: `total-pixel` 출고물은 `FrameSet` 계약·`check_hd2d`·`--resample nearest` 검수를 통과하며, 전 시리즈의 3D 검증에 기본 도형 변형 대역 메시를 금지하고 모든 상용 출고 경로는 `MIT / Apache-2.0 / BSD / CC0 / 프로세스 격리 GPL-3.0` 라이선스 게이트를 충족한다. (검증: 라이선스 매니페스트 감사 + `check_hd2d` + 시각 시트 검수)

## 범위 밖 (Non-goals)
- **NG-01 (외부 유료 SaaS 의존)**: Meshy·Tripo·Rodin 등 외부 유료 클라우드 3D/모션 API를 프로덕션 필수 경로에 편입하지 않는다.
- **NG-02 (기본 도형 변형 대역 검증)**: 구·원통·큐브·평면을 대충 변형한 장난감 수준 테스트 메시를 3D 검증·스모크·벤치마크·쇼케이스에 사용하지 않는다.
- **NG-03 (비상용·지역 제한 자산 무단 혼입)**: `Hunyuan3D` 계열(한국 제외), `NoAI`, `NC`, 공식 MMD, `AGPL`, 허가 없는 `SMPL-X`/`FLUX.2 Klein base 9B`/`Krea` 비상용 산출물을 상용 출고 경로에 무단 포함하지 않는다.

## 제약 / 전제
- **정준 좌표계 및 파츠 분리**: Blender 정준 좌표(`+Z` 상단, `-Y` 정면, `+X` 해부학적 좌측)를 전 모듈이 공유한다. 내부 Stage-1·신경망 패킷(`TotalHead` 등)은 `[-1, 1]³` 정규화 + 실척 `m` 메타데이터를 사용하며, 엔진 직납 소품(`TotalProp`)은 씬 단위(`unit_settings.scale_length`)를 적용한 실척 미터(`1 unit = 1.0 m`)로 `.blend`/`.glb`를 출고하되 가역 `[-1, 1]³` 변환(`unit_cube_center_m`, `unit_cube_half_extent_m`, `within_unit_cube`)을 `asset.json["canonical_frame"]`에 함께 기록한다. 안구·속눈썹·구강·헤어·의상·가동 소품 파츠를 단일 메시로 병합하지 않는다(`AGENTS.md`).
- **프로세스 격리**: `port-quadloom`(`GPL-3.0-or-later`)과 헤드리스 Blender(`GPL-3.0`)는 서브프로세스 CLI 경계로 호출한다.
- **로컬 하드웨어 기준**: Windows 11 + RTX 5070 Ti (16GB VRAM) + 32GB RAM + Blender 5.2 + Rust 1.94+ (`AGENTS.md`).

## 미해결 질문
- **OQ-01 (`UltraTex` 상용 생성 라이선스 경계)**: `UltraTex`의 `FLUX.2 Klein base 9B` 생성 분기에 대한 상용 허가를 별도 확보할지, 아니면 상용 출고에서는 `premade`/Bake 전용 및 헤드리스 Cycles/`BakeForger` PBR 경로를 기본 표준으로 유지할지 확정 필요 (open, 사용자 확인, 의존: `T2` 이후 `UltraTex` 상용 자동화 범위).
- **OQ-02 (`RGBMoCap` 상용 백엔드 범위)**: `toyxyz RGBMoCap` 기반 실사 모캡의 상용 납품에서 `GEM-X` + 상용 허용 검출기 조합을 1차 표준으로 채택할지, 아니면 상용 인간형은 `NVIDIA Kimodo` + 직접 촬영/수동 리타겟 중심으로 운용할지 확정 필요 (open, 사용자 확인, 의존: `T8 TotalMotion`).
- **OQ-03 (`See-Through` 가중치 라이선스 및 `total-pixel` C1 연계)**: `See-Through` 모델 코드·가중치의 상용 이용 약관을 실사한 뒤 `total-pixel` C1(`rig_bake`) 자동 파츠 분해에 정식 편입할지 연구·프로토타입 전용으로 격리할지 확정 필요 (open, 조사 후 사용자 확인, 의존: `T9 total-pixel`).

## 변경 이력
- `2026-12-15`: `Total` 시리즈 전체 완성 마일스톤(① `TotalHead` 우선 완결 축, ② High/Mid-Poly, ③ UV/Texture/Material[`UltraTex`·`BakeForger`·Unreal 우선], ④ Rig/Animation[`SkinTokens`·Video I2V·`MoCapAnything V2`·VLM 조정·`Kimodo`·`RGBMoCap`], ⑤ Pixel/2D Art[`MOSS`/`Krea2`·`See-Through`·`Aseprite`·`Pixel Composer`])을 `3ho-docs-spec` 정식 ID 체계(`AC-01~08`, `NG-01~03`, `OQ-01~03`)로 통합 반영.
- `2026-12-15` (T5 범위 확정): 사용자 승인에 따라 `TotalHead` (`T5`)에 18채널 표정(`Viseme_A/I/U/E/O` + `Angry/Sad/Surprised`), `scalp` 소켓 기반 3모드 분리 `Hair` 슬롯(`auto_hairdeck` / `external_glb` / `none`), 그리고 Unreal Engine 5.9 (`C:\UE\UE_5.9`) 실 D3D12/MCP 라이브 검증을 편입하고, `T7`을 `TotalEnv` 및 비인간형/특수 헤어 확장으로 축소.
- `2026-12-15` (T3 소켓 일반화): 사용자 확인에 따라 `TotalHead`/`TotalBody` 목 소켓의 기본 인간형 프리셋은 `16`정점으로 호환 유지하되 `total-core`·`total-head`·`total-body` 전역 소켓 계약을 임의 짝수 `N >= 8`(`16v`, `20v`, `24v` 등)으로 일반화.
