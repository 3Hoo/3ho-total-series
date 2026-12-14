# 3ho-total-series 구현 명세 및 차기 세션 작업 계획

- **상태**: `ongoing` (`TotalHead M0–M7` 완료 · 모노레포 3구역 구조 재편 완료 · 차기 `T1`~`T6` 착수 대기)
- **기능 명세**: [functional-spec.md](functional-spec.md)
- **`TotalHead` 세부 구현·실측 기록**: [models/total-head 구현 명세](../../../models/total-head/docs/dev/e2e-training/implementation-spec.md)

## 1. 재사용 가능한 검증 완료 핵심 자산 (`models/total-head/` 내 구축 완료)

새 세션에서 다음 모듈(`TotalProp`, `TotalBody`, `TotalCloth`)을 구현할 때 처음부터 다시 짜지 않고 즉시 승격·호출할 수 있는 검증된 코드 진입점이다.

1. **Safe Rust 포트 잠금 올쿼드 솔버 (`port-quadloom`)**:
   - 소스: `models/total-head/vendor/port_quadloom/` (`crates/quadloom-core/src/quad/portlock.rs`, `crates/quadloom-cli/src/main.rs`)
   - 브리지: `models/total-head/total_head/retopo_m7/port_quad_bridge.py` (`solve_port_locked_quads()`)
   - 기능: 열린 경계 루프별 3D 포트 좌표열(`LockedLoop`)의 분할 수·정점 좌표 하드 잠금(`max_port_drift < 1e-9`), 국소 구형 밀도 제어(`SizingSphere`), 내부 특징/능선 심(`seam_edges`, `sharp_edges`) 분할.
2. **절차적 스트립 & 단일 외피 전처리 프리미티브**:
   - 소스: `models/total-head/total_head/retopo_m7/procedural_skin.py`
   - 재사용 함수:
     - `build_crease_bevel_strips()`: 하드서피스 날카로운 크리즈 양측 2열 지지 쿼드 스트립 생성(`TotalProp` 직결, 단위 테스트 검증 완료).
     - `_extract_clean_outer_highpoly()`: MeshLib 일반화 `WindingRule` 오프셋으로 `TRELLIS.2` 등의 내부 잔여 이중벽(Double-shell) 및 미세 터널 제거.
     - `_clip_highpoly_outside_scalar_field()`: 매끄러운 부호 거리장(`φ = 0`) 등위면 선형 보간 절단으로 톱니 없는 열린 경계 추출.
     - `_trace_and_smooth_mesh_seam_chain()`: 얇은 양면 구조(귓바퀴·의상 밑단·날개) 외곽 능선을 따라 `CubicSpline` 정렬 심 체인을 생성해 앞·뒤 면 붕괴 및 자기교차 차단.
3. **무마스터 자동 심 코너 UV 언랩**:
   - 소스: `models/total-head/total_head/retopo_m7/uv_auto.py` (`unwrap_procedural_skin_uv()`)
   - 기능: 임의 연결성 올쿼드 메시 자동 심 절개 + 헤드리스 Blender 5.2 `CONFORMAL` / `MINIMUM_STRETCH` 언랩 + 겹침/오목 쿼드 교정(`new_uv_flips = 0`, `overlaps = 0`).

---

## 2. 다음 세션 착수 가능 Workunits (`T1` ~ `T6`)

<!-- task:T1:start -->
### T1: `packages/total-core` 공용 기하·소켓 코어 승격 (`pending`)
- **목적**: 두 번째 프로덕션 모듈 착수 첫 단계로, `models/total-head` 내부에 있는 범용 리토포·UV·소켓 프리미티브를 `packages/total-core/total_core/`로 승격하고 `models/total-head`가 공용 패키지를 import하도록 리팩터링한다(기존 `251`개 테스트 무회귀 검증).
- **승격 대상**:
  - `vendor/port_quadloom` 및 `port_quad_bridge.py` → `packages/total-core/`
  - 단일 외피 정리(`WindingRule`), `φ = 0` 등위면 절단, `build_crease_bevel_strips`, 스플라인 심 체인 추적, `16`정점/일반 `K`정점 소켓 칼라 빌더, 헤드리스 Blender LSCM Auto-UV 래퍼.
<!-- task:T1:end -->

<!-- task:T2:start -->
### T2: `models/total-prop` — 하드서피스·유기체·가동 소품 E2E 파이프라인 구축 (`pending`)
- **목적**: 독립 무기·아이템·상자·배경 프롭을 생성하는 두 번째 `Total` 모듈 완성(가장 빠르게 완주 가능한 차기 추천 트랙).
- **구현 파이프라인**:
  1. **Stage 0–1**: 분리 가동 파츠가 있으면 `SAM 3 + P-H3`로 파츠별 4~6뷰 플랫 시트 분리(단일 소품은 단일 시트) → `TRELLIS.2 / Pixal3D MV + Direct3D-V3 1.1` 하이폴리 + `WindingRule` 내부 이중벽 제거.
  2. **Stage 2 (2분기 리토포)**:
     - *히어로 / 변형 / 서브디비전 소품*: 이면각 크리즈 추출 → `build_crease_bevel_strips`(2열 베벨 + 마이터 코너) + `port-quadloom` `100%` 올쿼드.
     - *정적 배경 소품 / LOD*: 헤드리스 Blender 단계별 `Planar + Collapse Decimate` (스무스/Weighted Normal 보존).
  3. **Stage 3 (PBR 베이킹 & 가동 리깅 분기)**:
     - 자동 심 LSCM UV → ComfyUI `LODTailor-Bake-Forger`(High→Low `Tangent Normal` + `AO`) + `UltraTex`(`texture_source=sheet`, `UltraTexFitViews3Ho` 6뷰 재투영 `Albedo` + `ORM`).
     - 리깅: 연성/유기체 소품(촉수·깃발·채찍)은 `SkinTokens`(`use_skeleton=false`, `bone_names="articulated"`), 경첩/슬라이드 기계 소품(상자·총기·문)은 파츠별 피벗 축 + `1.0` 강체 웨이트 바인딩, 정적 소품은 `SOCKET_*` 그립/접지 정렬 후 `.glb` + `bindings.json` 출고.
<!-- task:T2:end -->

<!-- task:T3:start -->
### T3: `models/total-body` — `16`정점 목 소켓 결합 & 관절 단면 링·거싯 올쿼드 바디 (`pending`)
- **목적**: `TotalHead`의 하단 `16`정점 목 소켓(`neck`)과 `0.0 mm` 오차로 용접·어셈블리되는 무마스터 올쿼드 캐릭터 바디 생성.
- **핵심 구현**: 목 `16`정점 포트 잠금 + 어깨·팔꿈치·손목·골반·무릎·발목·손가락 관절 단면 링 및 굽힘 거싯(Gusset) 절차적 쿼드 띠 + `port-quadloom` 사지·몸통 채움 + 관절 루프/측지선 기반 `UE5` 호환 스킨 가중치 및 스트레스 포즈 무충돌 검증.
<!-- task:T3:end -->

<!-- task:T4:start -->
### T4: `models/total-cloth` — 열린 재단선(Hem) & 양면 두께 심 기반 의상·장구류 (`pending`)
- **목적**: 바디 위에 착용되는 직물 의상(`soft_garment`) 및 강체 갑옷·액세서리(`rigid_armor_acc`) 모듈 구축.
- **핵심 구현**: 목둘레·소매·치맛단 열린 재단선 절차적 쿼드 띠 + 옷감 두께 외곽 능선 앞·뒤 분리 심(귀 자기교차 방지 로직 동일 적용) + `port-quadloom` 주름 정렬 올쿼드 + 바디 스킨 웨이트 전달 및 보조 물리 본 체인.
<!-- task:T4:end -->

<!-- task:T5:start -->
### T5: `TotalHead` 원클릭 CLI 통합 및 Unreal 5.7+ 라이브 검증 (`pending`)
- **목적**:
  1. 원화 1장 입력 → ComfyUI(`P-H3` 2-Pass → `TRELLIS.2 MV` → `Direct3D-V3 1.1`) → `extract_m6_stage1_packet` → `retopo_m7` 출고까지 단일 CLI로 자동 체이닝하고 다중 홀드아웃 캐릭터로 확대 검증한다.
  2. Unreal Engine 5.7+ 라이브 에디터 MCP 연결 환경에서 `bindings.json`(`MSM_Unlit`, `FaceSDF_Map`, `Curve Atlas Shadow`) 임포트·렌더링 실측으로 `engine_status="pending"`을 해소한다.
<!-- task:T5:end -->

<!-- task:T6:start -->
### T6: `Total` 시리즈 3D 구조선·패치·소켓 예측 신경망 학습 (`pending`)
- **목적**: `M6+M7` 검증 통과 에셋을 합성 정답 공장(Teacher)으로 삼아, 하이폴리 표면 위에서 개구부·관절 링·양면 심·크리즈 베벨선·소켓 좌표를 직접 회귀(목표 추론 시간 `~0.2s`)하는 3D 가이드 신경망을 학습해 VLM 커브 그라운딩을 대체한다.
<!-- task:T6:end -->
