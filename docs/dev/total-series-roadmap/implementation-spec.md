# 3ho-total-series — 전체 마일스톤 구현 계획

> 상태: in-progress | 최종 갱신: 2026-12-15 | 기획: [functional-spec.md](functional-spec.md)

## 접근
`TotalHead M0–M7`에서 로컬 E2E로 검증된 무마스터 절차적 쿼드 띠·Safe Rust `port-quadloom`·자동 코너 UV·소켓 잠금 엔진을 `packages/total-core`로 먼저 승격(`T1`)한 뒤, 독립 소품 모듈 `models/total-prop`(`T2`)을 하드서피스(`moving_prop`)·유기체(`organic_prop`)·정적 LOD(`static_prop`) 3종 실사 CC0 하이폴리 기준으로 완주한다. 전체 시리즈 완성 순서는 **`TotalHead` 우선 기준선 유지 및 마감(`T5`)**을 최우선 축으로 두고, `total-core` → `TotalProp`(`T2`) → `TotalBody`(`T3`) → `TotalCloth`(`T4`) → `3D 구조선 예측 신경망`(`T6`) → `TotalHair & TotalEnv`(`T7`) → `TotalMotion`(`T8`: `SkinTokens`·I2V·`MoCapAnything V2`·`Kimodo`·`RGBMoCap`·VLM 조정) → `total-pixel & See-Through`(`T9`: `MOSS`/`Krea2`·`See-Through`·`Aseprite`·`Pixel Composer`) → `2계층 스킬 명명 전환 & Unreal 5.8→UE6 통합 쇼케이스`(`T10`)로 단계 확장한다.

## 기준 코드 지도
- 공용 코어 스캐폴드: `packages/total-core/total_core/__init__.py` (정준 좌표·16정점 목 소켓·상태 상수).
- `TotalHead` 검증 완료 코어(`M0–M7`, `251`개 테스트):
  - Safe Rust 포트 잠금 솔버: `models/total-head/vendor/port_quadloom/` (`T1`에서 `packages/total-core/vendor/port_quadloom/`로 승격).
  - 브리지·절차적 띠·자동 UV: `models/total-head/total_head/retopo_m7/{port_quad_bridge.py, procedural_skin.py, uv_auto.py}`.
  - 출고 쇼케이스: `models/total-head/showcase/` (`styleb_2eye`, `styleb_triclops_elf`, `.blend`/`.glb`/`asset.json`/`bindings.json`).
  - 세부 기록: [models/total-head 구현 명세](../../../models/total-head/docs/dev/e2e-training/implementation-spec.md).
- 외부 로컬 도구·검증 자산 경계(읽기 전용 참조):
  - ComfyUI 워크플로 카탈로그: `~/.pi/agent/skills/comfyui-workflows/samples.md` (`P-H3`, `TRELLIS.2 MV`, `Pixal3D MV`, `Direct3D-V3 1.1`, `UltraTex`, `SkinTokens`, `MoCapAnything V2`, `MOSS`, `Krea2`, `MiniMax H3`).
  - 상용 게임 파이프라인 검수 스크립트: `~/.pi/agent/skills/game-asset-pipeline/shared/review_sheet.py` (`--check-pbr-maps --profile pbr-prop`, `--resample nearest`), `~/.pi/agent/skills/game-asset-pipeline/3d-pipeline/scripts/clash_check.py`.
  - 감사 완료 CC0 소품 하이폴리 입력: `D:\3ho-blender-extensions-refs\smart-mesh-highpoly\models\{jrpg_chest, rock_07}`, `D:\3ho-blender-extensions-refs\auto-retopo-bench\barramundi\fish.glb`.
  - 로컬 모션·픽셀 런타임: `D:\AIProjects\ComfyUI-3D\kimodo`, `D:\AIProjects\toyxyz_RGBMocap`, `D:\MCPS\{aseprite-mcp, pixel-composer-mcp}`.

## 건드릴 곳
| 파일/모듈 | 무엇을 | 왜 |
|---|---|---|
| `docs/dev/INDEX.md`, `docs/dev/total-series-roadmap/{handoff,functional-spec,implementation-spec}.md` | `Total` 시리즈 전체 완성 마일스톤(`T1`~`T10`, 4대 기술 축) 정리 및 진행 상태 동기화 | AC-01~AC-08 전체 로드맵 단일 진입점 |
| `packages/total-core/vendor/port_quadloom/` (이동) | `models/total-head/vendor/port_quadloom/` 승격 | AC-02 (`T1` 공용 Rust 솔버 단일 원본) |
| `packages/total-core/total_core/{__init__,sockets,port_quad,geometry,uv_unwrap}.py` | 포트 잠금 솔버·외피 정리·크리즈 베벨·소켓 칼라·범용 LSCM UV(쿼드/삼각형 공용) 구현 | AC-01, AC-02, AC-03 (`T1`) |
| `models/total-head/total_head/retopo_m7/{port_quad_bridge,procedural_skin,uv_auto}.py` | `total_core` 공용 프리미티브를 import·위임하도록 리팩터링(AST 무마스터·251 테스트 무회귀) | AC-02 (`T1`) |
| `packages/total-core/tests/test_total_core.py` (신규) | 공용 코어 AST·소켓·크리즈·솔버·LSCM UV 단위 테스트 | AC-01, AC-02 (`T1`) |
| `models/total-prop/` (신규) | `contracts`, `comfy_bridge`, `retopo`, `baking_pbr`, `rig_and_export`, CLI/E2E 평가, 테스트, `showcase/` | AC-01, AC-03, AC-04, AC-05, AC-08 (`T2`) |
| `README.md`, `packages/total-core/README.md`, `models/total-head/README.md`, `docs/learn/index.html`, `models/total-head/docs/learn/index.html` | 승격된 `port_quadloom` 경로와 신규 `models/total-prop` 현재 진실 반영 (`3ho-docs-wrapup --diff`) | 문서·경로 동기화 (`check_links.py`) |

## 건드리지 않을 곳 (경계)
- `research/{character-topo,face-head,rig-graph-head}/`: Tier 3 읽기 전용 선행 연구 보관소.
- `models/total-head` 공개 스키마(`total.head.skin_procedural_m7/1`, `total.head.asset_m7/1`, `total.head.bindings_m7/1`) 및 `models/total-head/showcase/` 기존 검증 번들.
- 외부 리포지토리(`~/.pi/agent`, `D:\3ho-blender-extensions`, `D:\AIProjects\toyxyz_RGBMocap`, `D:\MCPS`)의 소스 파일.

## 리스크 / 롤백
- **리스크 1 (`TotalHead` 회귀)**: `procedural_skin.py`/`uv_auto.py` 추출 중 미세 부동소수점·와인딩 변화로 251개 테스트 중 일부가 실패할 위험 → `TotalHead` 래퍼의 기본 파라미터와 연산 순서를 동일하게 유지하고 251개 전체 pytest로 즉시 검증.
- **리스크 2 (다파츠 경첩 소품 교차·AO 흑화)**: `jrpg_chest` 원본 판재의 열린 이음 및 걸쇠-뚜껑 동시 개방 간섭 → 파츠별 적응형 `WindingRule` 단일 외피 정리, 파츠 격리 Cycles 베이킹, `Lock` 선개방→`Lid` 88° 개방 시퀀스 적용 후 `clash_check.py --step 1`로 전 프레임 0교차 강제.
- **롤백**: `T1`·`T2`는 단일 모노레포 워킹트리에서 커밋 전 검증하므로 문제 시 `git checkout`/`git mv`로 즉시 원복 가능.

## 검증 계획
- **T1 (`packages/total-core`)**: `cargo test -p quadloom-core` (`84/84`) + `packages/total-core/tests` + `models/total-head/tests` (`251/251` 무회귀).
- **T2 (`models/total-prop`)**: CC0 실사 하이폴리 3종(`jrpg_chest` `moving_prop`, `barramundi` `organic_prop`, `rock_07` `static_prop`) E2E 실행 → `quad_fraction = 1.0`(히어로 2종), `nonmanifold = 0`, `P95/D <= 0.015`, `review_sheet.py --check-pbr-maps --profile pbr-prop` PASS, `clash_check.py --step 1` 0건, `.glb` 빈 씬 라운드트립 통과, `models/total-prop/showcase/total_prop_proof_sheet.png` 시각 검수.
- **문서·링크**: `check_links.py` 루트/`models/total-head`/`models/total-prop` 전원 OK + `docs/learn/*.html` 헤드리스 스크린샷 검수.

## 작업 분할

<!-- task:T1:start -->
### T1: `packages/total-core` 공용 기하·소켓 코어 승격
상태: done (커밋 `d2229fd` · `interrogate` P0/P1/P2 반영 및 재검증 완료)
- 목표: AC-01 (무마스터 & 위상 무결성), AC-02 (공용 코어 승격 & 무회귀), AC-03 (소켓 하드 잠금)
- 범위: `packages/total-core/vendor/port_quadloom/` 승격, `packages/total-core/total_core/{__init__,sockets,port_quad,geometry,uv_unwrap}.py` 구현(`blender_voxel` 기본 승격 + `MeshLib` 상용 옵트인 게이트), `models/total-head/total_head/retopo_m7/` 위임 리팩터링, `packages/total-core/tests/test_total_core.py` 추가
- acceptance: `cargo test -p quadloom-core --lib` (`391/391` 순수 솔버 수학 단위) + 통합 `pytest` (`total-core` 5 + `total-prop` 6 + `total-head` 251 = `262/262` 전량 통과)
- 선행: 없음 (arena 설계 비교 직후 착수)
- 사람 확인 필요: 아니오
- plan: [tasks/T1.md](tasks/T1.md)
<!-- task:T1:end -->

<!-- task:T2:start -->
### T2: `models/total-prop` — 하드서피스·유기체·가동 소품 E2E 파이프라인 구축
상태: done (커밋 `d2229fd` · CC0 3종 E2E·시각 검수·`interrogate` 재검증 완료)
- 목표: AC-01, AC-03, AC-04 (PBR 베이킹), AC-05 (가동 무충돌 & 라운드트립), AC-08 (상용 라이선스 & 품질 하한)
- 범위: `models/total-prop/` 패키지(`contracts`, `comfy_bridge`, `retopo`, `baking_pbr`, `rig_and_export`, `pipeline`), CLI/E2E 평가, CC0 3종(`jrpg_chest`, `barramundi`, `rock_07`) 쇼케이스 및 pytest 스위트
- acceptance: 3종 CC0 E2E 전 게이트 통과(`jrpg_chest` `4323Q` `P95/D=0.00667`, `barramundi` `1473Q` `P95/D=0.00279`, `rock_07` `1798T/LOD1 600T` `P95/D=0.00175/0.00340`; `review_sheet.py --profile pbr-prop` PASS, `.blend`/`.glb` `clash_check.py --step 1` 0건, glTF `occlusionTexture` 포함 라운드트립 PASS) + 통합 `pytest` `262/262` 통과
- 선행: T1 (`packages/total-core` 공용 코어 승격)
- 사람 확인 필요: 아니오 (단, `UltraTex` `FLUX.2 Klein` 생성 분기 상용 실행은 OQ-01 결정 전 기본 비활성)
- plan: [tasks/T2.md](tasks/T2.md)
<!-- task:T2:end -->

<!-- task:T5:start -->
### T5: `TotalHead` 18채널 표정 · 3모드 분리 `Hair` · 단일 CLI · Unreal Engine 5.9 라이브 마감 *(TotalHead 졸업 트랙)*
상태: done (4종 케이스 UE 5.9 D3D12+MCP 13/13 게이트 통과 · 통합 `pytest` `274/274` · `codex.cmd` `interrogate` 완료)
- 목표: AC-04, AC-05, AC-06 (`TotalHead` 18채널·3모드 `Hair`·단일 CLI & UE 5.9 마감)
- 범위: 18채널 절차적 표정(`Viseme_A/I/U/E/O` + `Angry/Sad/Surprised`, 기존 `251` 테스트 10채널 무회귀), `scalp` 소켓 기반 3모드 분리 `Hair` 슬롯(`auto_hairdeck` 매니폴드 정리+`HairGen_*` 체인 / `external_glb` / `none`, 18표정×9머리회전 무관통), `allow_meshlib=False` 단일 CLI(`tools/build_head.py`), Unreal Engine 5.9 (`C:\UE\UE_5.9`) 실 D3D12/MCP 라이브 검증(`MSM_Unlit` `FaceSDF_Map` 7방위 스윕 · 18채널 모프 시트 · 앞머리 눈썹 투과 + 헤어/고개 회전)으로 `engine_status="verified"` (`verified_engine="UnrealEngine-5.9.0"`) 달성
- acceptance: 다중 캐릭터·3모드 `Hair` E2E + UE 5.9 실렌더 3종 시트 시각 검수 통과 + 통합 `pytest` 전량 통과 + `interrogate` 통과
- 선행: `TotalHead M0–M7` 기준선 및 `T1` (`packages/total-core` 커밋 `d2229fd`)
- 사람 확인 필요: 커밋 승인 전 최종 보고
- plan: [tasks/T5.md](tasks/T5.md)
<!-- task:T5:end -->

<!-- task:T3:start -->
### T3: `models/total-body` — 가변 짝수 소켓(`N >= 8`, 기본 `16v`) · 관절 단면 링·거싯 올쿼드 바디 & 전신 조립
상태: done (5종 쇼케이스 전원 PASS · UE 5.9 D3D12+MCP 3종 `verified` · 통합 4패키지 `pytest` `283/283` · `cargo test` `426/426`)
- 목표: AC-01, AC-03, AC-04, AC-05, AC-08
- 범위: `total-core`/`total-head` 가변 짝수 소켓(`N >= 8`, 기본 `16v`) 일반화 + `models/total-body` 클린룸 스컬프트 추출·지오데식 분할 관절 거싯/비웹핑 손발가락 올쿼드 리토포·9-영역 숨김 심 UV·NPR/PBR 이중 베이킹·54-본 UE5 스키닝(`anatomical_loop` + 선택적 MIT `skintokens_hybrid`)·65프레임 스트레스 ROM·`TotalHead + TotalBody` 7파츠 전신 조립 & UE 5.9 라이브 검증
- acceptance: `neck` 가변 짝수 `N`(`16v`/`20v`/`24v`) 드리프트 `< 0.1 mm`, `quad_fraction = 1.0`, `P95/D <= 0.015`, 65프레임 자체 교차 `0`건, 전신 조립 `clash_check.py --step 1` `0`건 및 목 심 틈 `0.0000 mm`, UE 5.9 `engine_status="verified"`
- 선행: T1 (`packages/total-core`), T5 (`TotalHead` 졸업)
- 사람 확인 필요: 커밋 승인 전 최종 보고
- plan: [tasks/T3.md](tasks/T3.md)
<!-- task:T3:end -->

<!-- task:T4:start -->
### T4: `models/total-cloth` — 열린 재단선(Hem) & 양면 두께 심 의상·장구류
상태: pending
- 목표: AC-01, AC-03, AC-05
- 범위: 변형 의상(`soft_garment`) 및 강체 장구(`rigid_armor_acc`) 2모드 — 목둘레·소매·치맛단 열린 재단선 띠 + 두께 외곽 능선 양면 분리 심 + `port-quadloom` 주름 정렬 올쿼드 + 바디 스킨 전달 및 2차 물리 본 체인
- acceptance: 양면 두께 자기교차 0건, 바디 결합 포즈 관통 0건, `quad_fraction = 1.0`
- 선행: T1, T3 (`models/total-body`)
- 사람 확인 필요: 아니오
- plan: `tasks/T4.md` (착수 시 작성)
<!-- task:T4:end -->

<!-- task:T6:start -->
### T6: `Total` 시리즈 3D 구조선·패치·소켓 예측 신경망 학습 (원격 GPU / H100)
상태: pending
- 목표: AC-01, AC-03
- 범위: 게이트 통과 `TotalHead`/`TotalProp`/`TotalBody`/`TotalCloth` 산출물을 Teacher 공장으로 삼아 하이폴리 표면에서 개구부·관절 링·양면 심·크리즈 베벨선·소켓을 직접 회귀(`~0.2s`)하는 3D 가이드 신경망 학습
- acceptance: VLM 수동 그라운딩 대비 곡선/소켓 오차 동등 이상 + 결정론 솔버 직결 무회귀
- 선행: T1, T2, T3
- 사람 확인 필요: 원격 GPU 학습 세션 승인
- plan: `tasks/T6.md` (착수 시 작성)
<!-- task:T6:end -->

### 후속 시리즈 완성 후보 마일스톤 (`T7` ~ `T10`, 착수 시 상세 task 구체화)
- **T7 (`TotalEnv` 및 비인간형/특수 헤어 확장)**: 인간형 아니메 헤어 결합·검증은 `T5` (`TotalHead`)로 흡수 완료 예정. 건축 모듈러·Trim/Tileable·식생·PCG·다중 LOD 환경 파이프라인(`TotalEnv`) 및 동물/털/특수 이형 헤어 확장.
- **T8 (`TotalMotion` 통합 — 리깅·모션·VLM 보정)**:
  - `SkinTokens`(`use_skeleton=false`, `bone_names="articulated"`/`"ue5"`) + 3D 3/4 Rest 렌더 기반 `video-gen-minimaxh3` I2V + `BiRefNet` + MIT `MoCapAnything V2`(`front="0,0,1"`) E2E 검증.
  - 인간형 텍스트·경로·키프레임 제어 `NVIDIA Kimodo`(`Kimodo-SOMA-RP-v1.1`) 및 Unreal Sequencer Guided Animation 연동.
  - 실사 영상 마커리스 모캡 `toyxyz RGBMoCap` 상용 허용 백엔드(`GEM-X` / Apache-2.0 `SOMA-X` vs 비상업 백엔드 분리 게이트, OQ-02 해소) 연동.
  - VLM 프레임 스트립(`review_sheet.py --strip`)·`animation-12-law` 기반 모션 비평·키프레임 보정 루프 + 헤드리스 Blender `Foot-lock`/Savitzky-Golay 스무딩/루프 Slerp/`clash_check.py` 0건 + UE `Modular Control Rig`(`RigVM`) / `UAF` Additive 보정.
- **T9 (`total-pixel` & `See-Through` — 픽셀·2D/2.5D 레이어 파이프라인 통합)**:
  - `MOSS`(`pixel-art-moss`, `ref-to-image-moss-snapref`) / `Krea2`(상용 라이선스 게이트 확인) 초안 생성.
  - `See-Through` 2D/2.5D 가림 레이어 분해(23+ 파츠 + 뒷면 인페인팅 + z-order `.psd`, OQ-03 라이선스 실사) → 2.5D 리깅 및 `Aseprite` C1 파츠 공급.
  - `Aseprite`(`aseprite-mcp`) × `Pixel Composer`(`pixel-composer-mcp`) `FrameSet` 교환 + `Node_3D_Camera` C3(`total-3d` 에셋 픽셀화 브리지) + `bake_hd2d_bundle` UE DirectX `-Y` HD-2D 출고 및 `--resample nearest` 자동 검수.
- **T10 (`skills/total-pipeline/` 2계층 명명 일원화 & Unreal 5.8→UE6 통합 쇼케이스)**:
  - `game-asset-pipeline` → `total-pipeline`(`total-3d` / `total-pixel` / `total-vfx`) 일괄 명명 전환 및 `TotalHead + TotalBody + TotalCloth + TotalHair + TotalProp + TotalMotion` 전신 결합 Unreal 5.8→UE6 씬 최종 검수.

## 결정 사항

### 3ho-total-series 전체 완성 마일스톤 4대 축 통합 관리
- **Status**: accepted
- **Context**: `TotalHead M0–M7` 완료 후 `TotalProp`/`TotalBody`/`TotalCloth` 확장과 함께 UV/재질(`UltraTex`·`BakeForger`·Unreal), 리깅/모션(`SkinTokens`·I2V·`MoCapAnything V2`·`Kimodo`·`RGBMoCap`·VLM 조정), 픽셀/2D(`MOSS`/`Krea2`·`See-Through`·`Aseprite`·`Pixel Composer`)까지 여러 세션·리포에 흩어져 있던 목표를 단일 마일스톤 지도로 관리할 필요가 생겼다.
- **Decision**: 리포 루트 `docs/dev/total-series-roadmap/`을 `Total` 시리즈 전체 완성의 단일 진입점(`handoff.md` + `functional-spec.md` + `implementation-spec.md`)으로 삼고, `TotalHead`를 최우선 기준선·마감 축으로 유지하면서 4대 기술 축과 `T1`~`T10` 마일스톤·상용 라이선스 게이트(`OQ-01`~`OQ-03`)를 함께 추적한다.
- **Consequences**: 새 세션에서 3D 지오메트리·재질·모션·픽셀/2D 전체 의존성과 상용 라이선스 경계를 즉시 파악할 수 있다. 대신 외부 리포(`~/.pi/agent`, `toyxyz_RGBMocap`, `D:\MCPS`)의 실제 실행 상태가 바뀔 때 본 로드맵의 상태 배지도 함께 동기화해야 한다.

### T1 + T2 공용 코어(`total-core`) 경계 및 `TotalProp` 파이프라인 계약 (`arena` 비교 채택)
- **Status**: accepted
- **Context**: `T1` (`packages/total-core` 승격)과 `T2` (`models/total-prop` 신규 모듈) 경계 확정을 위해 서로 다른 두 계열 모델(`OpenAI gpt-6.2-sol xhigh` via `codex.cmd` 및 `Antigravity` 독립 세션; 참고로 `claude.exe -p --permission-mode plan`은 Windows 비대화형 파이프에서 5분 이상 무응답으로 취소)에 동일한 중립 브리프를 전달해 독립 설계를 비교했다. 두 설계안은 핵심 구조(`vendor/port_quadloom` CLI 격리 승격, `total_core.{sockets,port_quad,geometry,uv_unwrap}` 분리, `total_head` 어댑터 유지, `total_prop` 파츠 격리 베이킹 및 `Lock` 선개방→`Lid` 88° 개방)에서 수렴했고, 다음 사각지대를 공동으로 드러냈다:
  1. `models/total-head/tests/test_uv_rig_m7.py:242`(`test_zero_external_topology`)가 `uv_auto.py`의 import allowlist와 상대 import 금지를 강제한다.
  2. 기존 `uv_auto.py`의 `signs.mean(1)` UV 면적 공식은 쿼드(`K=4`)에는 정확하지만 삼각형(`K=3`)에서는 2배 오차를 내며, 닫힌 메시(`rock_07`, `barramundi`)에 심이 비어 있으면 LSCM이 실패한다.
  3. `jrpg_chest`는 `Body`(73컴포넌트)·`Lid`(28컴포넌트)·`Lock`(10.3mm)·`Handle`(13.5mm)·`EnamelInlay`(8-tri)로 구성되어 고정 `voxel_size=0.0065`나 단일 컴포넌트 강제 시 얇은 부품이 소실된다.
  4. `UltraTex` 카탈로그의 `premade` 프리셋도 45° Pass 2에서 `FLUX.2 Klein base 9B` 생성을 실행하므로 상용 가드는 명시적 옵트인 전 전 생성 분기를 차단해야 하며, `MeshLib` pip 휠의 비상용 약관에 대비해 프로세스 격리 헤드리스 Blender `VOXEL` 리메시 백엔드 옵션도 함께 열어 두어야 한다.
- **Decision**:
  1. `models/total-head/vendor/port_quadloom/`을 `packages/total-core/vendor/port_quadloom/`으로 단일 이전하고 `quadloom.exe` 프로세스 CLI 경계를 유지한다(PyO3 인프로세스 바인딩 기각).
  2. `packages/total-core/total_core/`에 `sockets.py`, `port_quad.py`, `geometry.py`(MeshLib `WindingRule` + 프로세스 격리 Blender `voxel` 백엔드 선택, 파트 적응형 `voxel_size`, 이면각 크리즈 추출, `build_crease_bevel_strips`, 위상 감사), `uv_unwrap.py`(Shoelace 면적 기반 `K ∈ {3,4}` 공용 LSCM 언랩·닫힌 쉘 자동 심 절개·`K=4` 전용 L-BFGS-B 볼록화·`STRtree` 0-오버랩 패킹)를 구축한다.
  3. `models/total-head/total_head/retopo_m7/`은 기존 6개 `.py` 파일과 공개 API를 유지하며 절대 import로 `total_core`에 위임하고, `test_uv_rig_m7.py`의 allowlist에 `"total_core"`만 최소 추가한다(동일 무마스터 AST 감사를 `packages/total-core/tests`에도 적용).
  4. `models/total-prop/`은 `total_head`를 전혀 import하지 않고 `total_core`만 소비하며, `jrpg_chest`(`moving_prop`), `barramundi`(`organic_prop`), `rock_07`(`static_prop`) 3종 CC0 실사 하이폴리를 파츠 분리·격리 Cycles 베이킹·충돌 0건 시퀀스·2단 `.blend`/`.glb` 라운드트립으로 검증한다.
- **Consequences**: `TotalHead`·`TotalProp`뿐 아니라 향후 `TotalBody`·`TotalCloth`도 단일 `total_core` 소켓·올쿼드·삼각형/쿼드 공용 UV 엔진을 무중복으로 공유하며, 상용 배포 시 `MeshLib` 대체 백엔드(`blender_voxel`) 전환 경로가 확보된다. 대신 `total_core` 변경 시 `packages/total-core/tests`, `models/total-head/tests`(`251`건), `models/total-prop/tests`를 함께 회귀 검증해야 한다.

### T3 가변 짝수 소켓(`N >= 8`, 기본 `16v`) · 지오데식 분할 올쿼드 바디 · `TotalHead` 전신 조립 계약 (`arena` 비교 채택)
- **Status**: accepted
- **Context**: `T3` (`models/total-body`) 아키텍처와 가변 짝수 소켓 일반화를 위해 서로 다른 두 공급자(`OpenAI gpt-6.2-sol high` via `codex.cmd` 및 `Antigravity` `research` 서브에이전트)에 독립 설계를 의뢰하고 CC0 Blender Studio Human Base Meshes v1.4.1 실측치와 대조했다. 두 설계는 다음 핵심 사각지대를 공동으로 드러냈다:
  1. `total_core/geometry.py:764`의 `build_step_up_socket_collar`는 `n_base % 4 == 2`(`N = 10, 14, 18, 22`)일 때 `n_units`가 홀수가 되어 중앙 유닛 `u_mid = n_units // 2`의 `mirror_x` 대칭화를 누락한다.
  2. `human_base_meshes_bundle.blend`의 3종 바디(`GEO-body_female_stylized`, `GEO-body_male_stylized`, `GEO-body_female_realistic`)는 `matrix_world`에 갤러리 X 오프셋(`+0.636m`, `-0.270m`, `-1.340m`)이 있고 `materials=[]`이며, 손/발가락 간격이 `3.48 mm`/`1.21 mm`로 `6.5 mm` 전역 복셀 시 벙어리장갑/오리발로 융합된다. 또한 `~68°` A-포즈에서 손이 골반 옆에 근접해 무한 평면 절단 시 골반이 오염된다.
  3. `TotalHead styleb_2eye`(목 반경 `25.4 mm`)와 `GEO-body_female_stylized`(목 반경 `40.8 mm`)를 `scale == (1, 1, 1)`로 강체 접합하려면 상단 `55 mm` 경부에 $C^2$ 반경 테이퍼가 필요하고, 단일 목 개구부만 있는 바디는 `auto_seam_edges`가 이분할을 건너뛰어 LSCM이 붕괴하므로 9-영역 숨김 심 그래프가 필수다.
  4. `SkinTokens`(`MIT`)의 `voxel_skin(196)`(`8.7 mm`)은 손가락 간 웨이트 번짐과 목 링 이탈을 유발하므로 결정론 지오데식·에르미트 스키닝(`anatomical_loop`, `neck_01 = 1.0` 고정)을 기본 출고 백엔드로 두고 `skintokens_hybrid`를 선택 어댑터로 제공한다.
- **Decision**:
  1. `total_core.sockets`와 `models/total-head`에서 기본 `16`정점 프리셋과 기존 쇼케이스 번들은 무회귀 유지하면서 임의 짝수 `N >= 8` 소켓 검증·리샘플링·매니페스트 해석과 `build_step_up_socket_collar` 중앙 셀 대칭·`direction` 지원, `build_joint_gusset_quad_band`, `build_all_quad_disk_cap`을 공용 코어에 추가한다.
  2. `models/total-body`는 `total_head`/`total_prop`을 직접 import하지 않고 `total_core`만 소비하며, 오브젝트 로컬 클린룸 삼각화 스컬프트 추출 → 지오데식 사지/손발가락 격리 → 목 `N -> 2N` 칼라 + 6쌍 관절 거싯 + 비웹핑 8-포트 손발가락 + `port-quadloom` 몸통/사지 채움 → 9-영역 숨김 심 LSCM UV → NPR/PBR Cycles 베이킹 → 54-본 UE5 스키닝 & 65프레임 스트레스 ROM → 7파츠 `TotalHead + TotalBody` 전신 조립(`Head.Skin` `"neck"` → `"neck_01"` 리매핑) & UE 5.9 라이브 검증을 수행한다.
- **Consequences**: `16v`/`20v`/`24v` 등 다양한 해상도의 `TotalHead`·`TotalBody`·`TotalCloth`가 단일 `total-core` 소켓 규약으로 오차 `0.0 mm` 강체 결합되며, `T4 TotalCloth`가 54-본 UE5 스켈레톤·지오데식 분할 바디 위에서 즉시 착수할 수 있다.

## As-built
- **`T1` (`packages/total-core`) & `T2` (`models/total-prop`) 완료 (커밋 `d2229fd`)**: `port-quadloom` 단일 승격, 프로세스 격리 `blender_voxel` 기본 외피 정리(`MeshLib`은 `allow_meshlib=True` 상용 옵트인 게이트로 격리), `TotalHead` 무회귀 위임(`251/251`), `TotalProp` CC0 3종(`jrpg_chest`, `barramundi`, `rock_07`) E2E 출고 및 쇼케이스(`models/total-prop/showcase/total_prop_proof_sheet.png`), 통합 `pytest` **`262/262`** 통과.
- **`T5` (`TotalHead` 졸업 마감) 완료**:
  - 18채널 절차적 표정(`Viseme_A/I/U/E/O` + `Angry/Sad/Surprised`, `extended=False` 10채널 계약 보존), `scalp` 소켓 기반 3모드 분리 `Hair` 슬롯(`auto_hairdeck` 닫힌 2-다양체 튜브 + `HairGen_*` 본 체인 / `external_glb` `--hair-license` 명시 게이트 / `none`), `allow_meshlib=False` 단일 CLI(`tools/build_head.py`), `SOCKET_Neck`/`SOCKET_Scalp` GLB 정합 `0.0000 mm`.
  - 실 **Unreal Engine 5.9 (`5.9.0-61469031`, D3D12 RTX 5070 Ti + MCP `tools/list`)** 4종 케이스(`styleb_2eye` `auto_hairdeck`, `styleb_2eye_ext_hair` `external_glb` 단일 CLI, `styleb_triclops_elf` `none` 19모프, `styleb_holdout2_hairdeck` 2차 홀드아웃 `auto_hairdeck`) 전원 **13/13 게이트 통과**(`engine_status="verified"`, `verified_engine="UnrealEngine-5.9.0"`).
  - 검증: `cargo test -p quadloom-core --lib` **`391/391`**, 통합 3패키지 `pytest` **`274/274`**, `codex.cmd`(`gpt-6.2-sol`) 2회 독립 읽기 전용 `interrogate`로 High 결함 0건 및 전 항목 해소 확인.
- **`T3` (`models/total-body` & 가변 짝수 소켓 일반화) 완료**:
  - `packages/total-core` 및 `models/total-head`에 기본 `16v` 무회귀 + 임의 짝수 `N >= 8` 소켓 검증·리샘플링·매니페스트 엄격 해석, 범위별 상용 라이선스 게이트(`production_core` / `asset_source` / `any`), 가역 `[-1, 1]³` 정규화 메타데이터, 관절 다이아몬드 거싯·올쿼드 디스크 캡 추가.
  - `models/total-body/` 신규 구축: 클린룸 삼각화 스컬프트(`Multires L2` 보존), 정확한 물리 지오데식 볼 5손가락/5발가락 검출, 6쌍 양측 다이아몬드 거싯, 벡터화 차원 정규화 Möller-Trumbore 언폴드, `_TB_VID` 위상 정점 ID 보존, 54-본 UE5 스키닝(`anatomical_loop` + MIT `ComfyUI-SkinTokens` `voxel_skin` 경로 검증 어댑터), `MAT_Head_Skin` ↔ `Skin.png` 표준 glTF 2.0 바인딩, `clash_check.py --check-same-bone` + 전삼각형 비인접 보조 검증, UE 5.9 D3D12(`RTX 5070 Ti` RHI 로그 보존)+MCP 라이브 검증.
  - 5종 쇼케이스(`female_stylized_npr16` `5,572Q` `UE5.9=verified`, `male_stylized_npr20` `5,470Q`, `assembled_male_20v` `6`파츠 `20v` `0.0 mm`, `female_realistic_pbr24` `5,986Q` `UE5.9=verified`, `assembled_styleb_female` `7`파츠 `62`본 `18`모프 `0.0 mm` `UE5.9=verified` `4,206 px`) 전원 PASS, `cargo test` **`426/426`**, 통합 4패키지 `pytest` **`283/283`** 통과.
