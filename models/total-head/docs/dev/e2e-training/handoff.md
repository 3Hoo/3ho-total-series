# TotalHead & 로컬 Total 시리즈 Handoff

- **상태:** `done` (`M0–M7+` 무마스터 기준선 및 **`T5/T17` 18채널 표정 · 3모드 분리 `Hair` · 단일 CLI · Unreal Engine 5.9 라이브 검증 졸업 완료**)
- **문서:** [기능 명세 (수용 기준 · OQ)](functional-spec.md) · [구현 명세 (ADR · 작업 분해 및 실측 결과)](implementation-spec.md)

## 아키텍처 기준선
로컬 단일 워크스테이션(Windows, **RTX 5070 Ti 16GB VRAM**, 32GB RAM, Blender 5.2)에서 상용 게임 납품 기준의 가동 두상(`TotalHead`)을 생성하며, `TotalBody`·`TotalCloth`·`TotalProp`(`+ HairDeck`)과 접합 소켓(`neck` 16정점, `scalp`) 및 엔진 바인딩 번들(`asset.json`, `bindings.json`, `interfaces.npz`)로 결합한다.

| 파이프라인 세대 | 파일 인계 스키마 | 핵심 구조 및 출고 범위 | 현재 성숙도 |
|---|---|---|---|
| **무마스터 절차적 커브 띠 × 포트 잠금 크로스필드 리토포 (`M7+`, 현행 주력)** (`total_head/retopo_m7/*`, `total_head/hair/*`, `tools/build_head.py`, `total_head/ue59_verify.py`) | `total.head.skin_procedural_m7/1` | **사전 제작 마스터 메시/위상/UV 재사용 `0%`.** Stage-1 하이폴리 커브에서 즉석 생성한 절차적 쿼드 띠($N$개 눈 · $M$개 입 · 0-콧구멍 코 · 목 소켓 칼라 · 귓바퀴 외곽 능선 분리선) + Safe Rust **`port-quadloom`** 올쿼드 채움 + 자동 심 LSCM 코너 UV + `FaceSDF`/`ILM` + 18채널 표정 + `scalp` 3모드 분리 `Hair` + 단일 CLI + 실 UE 5.9 D3D12/MCP 검증 | **졸업 완료 (`T14`–`T17 / Roadmap T5`, `engine_status="verified"`)** |
| **2단계 하이폴리 × 무편향 표면 슬라이딩 리토포 (`M6 / M6.1`, 대조 기준선)** (`tools/extract_m6_stage1_packet.py`, `total_head/retopo_m6/*`) | `total.head.stage1_highpoly_m6/1` | `P-H3` 무참조 2-Pass 2×2 시트 → `TRELLIS.2 MV` → `CuMesh DC-Quad` → ComfyUI 코어 내장 **`Direct3D-V3 1.1` 4뷰 풀 캐스케이드(`512→1024→1536`)** 단일 쉘 하이폴리 위에서 VLM 시맨틱 3D 커브 판독 + 무편향(마스터 형상 복원 편향 `0%`) 표면 슬라이딩 올쿼드 `Skin` + 전면 밀착 올쿼드 파라메트릭 파츠(`Eye_L/R` · `C²` 베지어 `Eyebrow_Eyelash` · `Oral`) 조립 및 4뷰 `2048²` NPR 베이킹·10채널 리그 | **Stage-1·2 로컬 E2E 검증 완료 (`T10`–`T13`)** (`M7`이 무마스터 가변 위상·귀 정밀도로 상위 대체) |
| **직접 구성형 파츠 합성 (`M5`, 단안 SDF 실험선)** (`tools/extract_m5_constructive_packets.py`, `total_head/constructive/*`) | `total.head.constructive_m5/1` | 마스터 부품 변형(Smearing) 및 델로네 분할 극점 전면 폐기. `MoGe-2` 깊이 점구름 기반 **3D 두개골 SDF(`f_cranium = 0`) + 정면 `Valence-3 = 0` 정칙 올쿼드 셸 & 해석적 `grad f` 법선** 위에 **`TotalEye` 3모드(`ellipsoid_uv_decal` / `anime_25d_constructed` / `spherical_globe_3d`)** 와 **`TotalBrow` 정칙 올쿼드 메시**를 부품 재사용 `0%`로 직접 직조·리깅(`.glb` 왕복 완료) | **1차 PoC 완료** (`M6` 멀티뷰 하이폴리 기반이 귀·턱선·콧날 조형 정밀도에서 상위 대체) |
| **고정 5슬롯 인간형 NPR (`M0–M4`)** (`tools/build_head.py`) | `total.head.intent/1` | 승인 마스터(`mint_v1`) 기반 5-DOF 약원근 카메라 · 6채널 가림 마스크 · `SAM 3` 경계 거리장/6대 인상 비율 최적화 → 비이방성 컨투어 고정 솔버 · 가림 제외 `2048²` 알베도 · Embree `±91` 광원 `FaceSDF_Map` · 10채널 아크 리그 `KHR_materials_unlit` `.glb` | **로컬 E2E 출고 완성** (Unreal 에디터 실측 대기) |
| **가변·프롬프트 소켓 스탬핑 (`M4`)** (`tools/eval_m4_compositional_sheet.py`, `assembly/sockets_dynamic.py`) | `total.head.compositional/1` | `Q_max = 16` 가변/사용자 주입 슬롯 쿼리 + 회전 정렬 `6×6` RoI(`SE(2)` 등변) + 화풍 자동 분기(`100%`) → 민무늬 두개골 위 `1/2/3+` 소켓 스탬핑 `.glb` | **대조 기준선** (`M5` 직접 합성 아키텍처가 디자인 보존·정칙 토폴로지에서 상위 대체) |

### 운영 불변식
- **무공유 파일 계약:** AI 트랙과 기하 트랙은 `allow_pickle=False` NPZ + UTF-8 JSON 원자적 파일 발행으로만 통신한다.
- **인코더 일관성:** 오프라인 토큰 캐시와 라이브 추론(`total_head/intent/predict.py`) 모두 동일한 `dinov2_vitl14_reg4` 인코더를 사용한다.
- **VRAM 예산 세마포어:** 모든 GPU 프로세스는 `total_head/gpu_lease.py`(`active_vram_gib ≤ 14.0 GiB`, 필요 시 `exclusive=True`)를 통해 단일 GPU 위 병렬 학습·추론 메모리를 관리한다.

## 트랙별 소유 경로 (`ADR-03`)

| 트랙 | 소유 경로 |
|---|---|
| **AI Track** | `total_head/contracts.py`, `total_head/gpu_lease.py`, `tools/build_head.py`, `tools/audit_lineage.py`, `tools/extract_sam3_identity_cache.py`, `tools/eval_m4_compositional_sheet.py`, `tools/extract_m5_constructive_packets.py`, `tools/extract_m6_stage1_packet.py`, `tools/eval_m7_procedural_retopo.py`, `total_head/intent/*`, `total_head/retopo_m7/{__init__,port_quad_bridge,procedural_skin,assemble_m7}.py`, `tests/test_intent_model.py`, `tests/test_compositional_m4.py`, `tests/test_m5_perception_contract.py`, `tests/test_m6_stage1_contract.py`, `tests/test_port_quad_m7.py`, `docs/dev/e2e-training/*` |
| **Geometry Track** | `tools/eval_stage1.py`, `tools/eval_rig_texture.py`, `tools/eval_m3_holdout.py`, `tools/eval_same_face_identity.py`, `tools/eval_m5_poc.py`, `tools/eval_m6_stage2_retopo.py`, `total_head/assembly/*`, `total_head/constructive/*`, `total_head/retopo/*`, `total_head/retopo_m6/*`, `total_head/retopo_m7/{uv_auto,rig_and_organs_m7}.py`, `total_head/uv/*`, `total_head/texture/*`, `total_head/rig/*`, `total_head/export_blender.py`, `tests/test_handoff.py`, `tests/test_assembly_solve.py`, `tests/test_rig_texture.py`, `tests/test_m3_critic_sockets.py`, `tests/test_dynamic_sockets_identity.py`, `tests/test_constructive_m5.py`, `tests/test_retopo_m6.py`, `tests/test_uv_rig_m7.py` |

## 검증 스냅샷 (`M0–M7+` 졸업 마감, 통합 `274 / 274` `pytest` · `391 / 391` `cargo test` 통과)
- **`T5 / T17` 졸업 마감 — 18채널 표정 · 3모드 분리 `Hair` · 단일 CLI · 라이브 Unreal Engine 5.9 (`5.9.0-61469031`) D3D12 & MCP 검증 (`AC-11`):**
  - **산출물:** [showcase/README.md](../../../showcase/README.md) (`styleb_2eye` `auto_hairdeck`, `styleb_2eye_ext_hair` `external_glb`, `styleb_triclops_elf` `none`, `m7_zero_master_proof_sheet.png`, `summary_report.json`) 및 2차 홀드아웃 `runs/t5_e2e/styleb_holdout2_hairdeck/`.
  - **18채널 표정 & 3모드 분리 `Hair` & 소켓 정합:** 기존 10채널(`extended=False`) 100% 보존 + `extended=True` 18채널(`Viseme_A/I/U/E/O`, `Angry/Sad/Surprised`). `scalp` 소켓 기반 분리 `Hair`(`auto_hairdeck` 닫힌 2-다양체 튜브 `nonmanifold=0, boundary=0, degenerate=0` + `HairGen_*` 본 / `external_glb` `--hair-license` 명시 게이트 / `none`) 전 케이스 `.blend`/`.glb` `81`표정+`6`고개회전(대각선+표정·후경부 칼라 포함) 충돌 `0`건, `SOCKET_Neck`/`SOCKET_Scalp` GLB 정합 **`0.0000 mm`**.
  - **실 UE 5.9 D3D12 + MCP 4종 케이스 전원 `13 / 13` 게이트 통과 (`engine_status="verified"`, `verified_engine="UnrealEngine-5.9.0"`):** `TotalHeadMorphRestorePipeline` 39/41 모프 노드 완전 복원, `SkeletalMeshEditorSubsystem.get_lod_build_settings` `recompute_normals=False`, `FaceSDF_Map`/`ILM_Mask_Map` `sRGB=False` + `TC_MASKS`, `Blink_L`/`Blink_R` 5,546px 분별, `UAnimSequence` `HeadBone_Yaw±30`/`Pitch±18` 실회전(`60k~80k px` 변위, 목 고정), 앞머리-눈썹 전면 깊이 투과(후면 180° 비침 0), 표준 MCP `tools/list` (`4` tools) 라이브 응답 확인.
- **`M7` 무마스터 절차적 커브 오프셋 띠 × 포트 잠금 크로스필드 리토폴로지 & 가변 $N$-안구 조립 (`AC-10`):**
  - **산출물:** `runs/m7_procedural_eval/{m7_zero_master_proof_sheet.png,summary_report.json,styleb_2eye/*,styleb_triclops_elf/*}`.
  - **마스터 메시/위상/UV 참조 `0%` (`T14`–`T16`):** AST 감사로 사전 제작 마스터(`mint_v1` 등) 무참조 확정. 절차적 개구부 동심 띠·`16→32` 목 소켓 칼라·하드서피스 2열 베벨 규칙과 Safe Rust `port-quadloom`(`LockedLoop` 분할 수·3D 포트 핀 고정 `max_port_drift < 1e-9`)을 1:1 정점 용접해 `100%` 올쿼드 매니폴드(`nonmanifold = 0`, `degenerate = 0`)를 `~22s`(로컬 결정론 실행, 외부 API 미사용) 내에 생성.
  - **표준 2눈 아니메(`styleb_2eye`, `Skin` `2,316Q` / 전 파츠 합계 `5,580Q`):** 외피-하이폴리 표면 거리 **`mean = 0.284 mm`, `P95 = 0.782 mm`(`P95 / D = 0.00355`, `M6` `1.87 mm` 대비 `2.4×` 정밀화)**, 귓바퀴 외곽 능선 분리선 오차 **`mean = 0.142 mm`, `max = 0.359 mm`**(귀 자기교차 `0`), 자동 LSCM UV(`new_uv_flips = 0`, `overlaps = 0`, `TD_front = 0.280 > TD_back = 0.200`), `.blend`/`.glb` 각 `62`포즈 전 구간 충돌 `0`건(`contacts = {}`), 16정점 목 소켓 최대 오차 **`6.27e-5 mm`**.
  - **비정형 3눈 + 뾰족한 엘프귀(`styleb_triclops_elf`, `Skin` `2,525Q` / 전 파츠 합계 `6,909Q`):** 동일 무마스터 코드로 눈 3개(좌·우·이마 중앙 제3안 + 독립 구심 시선 회전 및 `max` 연동 블링크)·콧구멍 `0`개 아니메 코·뾰족한 엘프귀(`귓바퀴 외곽 능선 오차 mean = 0.073 mm, max = 0.252 mm`, 첨단 정점 핀 고정으로 칼끝 보존, 자기교차 `0`)·외피 **`P95 = 0.859 mm`(`P95 / D = 0.00391`)**·`.blend`/`.glb` `62`포즈 충돌 `0`건 통과.
- **`M6 / M6.1` 4뷰 하이폴리 × VLM 커브 판독 + 무편향 리토폴로지 (`AC-09`):**
  - **산출물:** `runs/m6_stage2_eval/{report.json,sheet.png,closeup_3quarter_eye_and_oral_xray.png}`, `runs/m6_vlm_hybrid_vs_quadloom_compare/{arm1_vs_arm2_master_comparison.png,comparison_report.json}`.
  - **Stage-1 하이폴리 정제 & VLM 커브 판독 (`T10`·`T12`):** ComfyUI 코어 내장 `Direct3D-V3 1.1`(`512 → 1024 → 1536` 4뷰 풀 캐스케이드)로 뒷목 단차·후두부 복셀 밴드 잘림을 제거(`7.68M` verts / `15.36M` tris)하고, 좌표 격자 하이폴리 Cavity 렌더 + 정렬된 Pass-1 2D 원화 VLM 판독으로 원화 비례와 일치하는 안검 개구부·날개형 속눈썹·안와 루프를 복원.
  - **Stage-2 토폴로지·밀착도 및 파츠 깊이 (`T11`·`T12`):** 마스터 형상 복원 편향 `0%` · 아티스트 파츠 메시 재사용 `0%`, 5슬롯 합계 `5,466` 올쿼드(`quad_fraction = 1.0`, `Skin` `1,738Q`), 외피-하이폴리 거리 **`P95 / D = 0.00848`(`1.87 mm ≤ 0.015D`)**, `TotalBody` 16정점 목 소켓 최대 오차 **`9.74e-6 mm`(`.glb`)**, 안구·구강 전면 밀착 배치(`3/4` 내측 결막 터널 소멸, 치열을 입술 직후방 `5.20 mm`에 안착, `.blend`/`.glb` 각 `62`포즈 전 구간 충돌 `0`건).
  - **순수 VLM `bmesh` 에이전트 대조 (`T13`, `AidenZhao/QuadLoom` `arXiv:2612.09587`):** 동일 하이폴리에서 `18`라운드 · `157`회 툴 호출(`35m 42.5s`)로 무템플릿 `1,822` 올쿼드 안면 루프를 구축했으나 귀 자기교차(`5`쌍)·후경부 미커버(`93.62%`)·단일 정적 OBJ 출력 한계가 확인되어, VLM 커브 판독 + 결정론적 표면 슬라이딩 하이브리드(Stage-2 솔브·베이킹·검증 `~24s`)의 우위를 확정.
- **`M5` 무변형 직접 구성형 파츠 합성 PoC (`AC-08`, `runs/m5_poc_eval/{report.json,sheet.png}`, 구강 제외 7패킷 · 14안 검증):**
  - **아티스트 눈·속눈썹·눈썹 정점/면 재사용 `0`개 (`quad_fraction = 1.0`).**
  - **정면 토폴로지 & 셰이딩 깨짐 제거:** 정면 비정칙 극점(`Valence-3`) 합계 **`M4` `1,724`개 → `M5` `0`개**(`Valence-≥7`: `14 → 0`), 1-링 법선 평활도 편차(`normal_laplacian_p95_deg`) **`M4` `15.91° → M5 2.13°` (`-86.6%`)**.
  - **원화 고유 속눈썹·눈썹 디자인 보존 (`1024²` 가시 실루엣 `IoU` 평균):** 속눈썹 **`M4` `0.295 → M5 0.798`**(`vipe_1509` `0.958`, `vipe_2603` `0.971`), 눈썹 **`M4` `0.099 → M5 0.802`**(`vipe_1509` 데칼 `0.947`, `vipe_2603` 2줄 분할 눈썹 `0.800`, `vipe_2517` 고아치 눈썹 `0.932`).
  - **3모드 아트 스타일 스윕 및 `.glb` `136`포즈 왕복:** 동일 캐릭터(`vipe_1509`) 위 `ellipsoid_uv_decal` / `anime_25d_constructed` / `spherical_globe_3d` 3모드와 안대 분할 눈썹(`vipe_2603`), `-35°` 3/4 뷰(`vipe_2517`), 반실사 구형(`ict_0000`), `90°` 세로 삼안(`triclops`) 전원 `nonmanifold = 0`, `degenerate = 0`, 16정점 목 소켓 `neck_max = 0.0`, 개별 눈 깜빡임 타 눈 누출 `0.0`, 감김 시 광학부 노출 픽셀 `0` 통과.
- **`M4` 동일 얼굴 눈꼬리 각도 학습 및 동적 소켓 기준선 (`AC-06~07`):**
  - 신경망 `SAM 3` 거리장+6대 인상 비율 손실(`runs/m4_h1_sam3_identity_loss/summary.json`)로 `29`개 미학습 패밀리 눈꼬리 각도 오차 `14.61° → 4.79°`(`-67.2%`); 화풍 서브타입 자동 분류 정확도 `100.0%`(`147` 뷰).
- **`M0–M3` NPR 외관·소켓 기준선 (`AC-01~05`):**
  - 가림 픽셀 오염 `0`, Embree `±91` 광원 `FaceSDF_Map` 단조성 위반 `0`, `TotalBody` 16정점 목 링 결합 오차 `3.94e-6 mm`, 아티스트 헤어(`76,184` tris) 침범 쌍 `0`.

## 졸업 상태 및 다음 시리즈 트랙
- **`TotalHead` 단독 모듈 졸업 완료 (`T5 / T17`):** 18채널 절차적 표정, 3모드 분리 `Hair`, `allow_meshlib=False` 단일 CLI(`tools/build_head.py`), 실 UE 5.9 D3D12 + MCP 13/13 게이트 검증 완료([tasks/T5.md](../../../../../docs/dev/total-series-roadmap/tasks/T5.md)).
- **다음 트랙:** 리포 루트 로드맵의 **`T3` (`models/total-body` 16정점 목 소켓 결합 올쿼드 바디)** 로 이행한다([total-series-roadmap/handoff.md](../../../../../docs/dev/total-series-roadmap/handoff.md)).
