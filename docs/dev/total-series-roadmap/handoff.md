# 3ho-total-series Handoff (새 세션 진입점)

- **상태**: `ongoing` (`TotalHead M0–M7` 검증 완료 · 모노레포 `packages/` · `models/` · `research/` 재편 완료)
- **문서**: [시리즈 기능 명세](functional-spec.md) · [시리즈 구현 명세 및 차기 Workunit (`T1`~`T6`)](implementation-spec.md) · [전역 ADR](../../decisions/INDEX.md) · [시각 학습 가이드](../../learn/index.html)
- **하위 모듈 Handoff**: [TotalHead 상세 Handoff (`M0–M7`, `251/251` 테스트)](../../../models/total-head/docs/dev/e2e-training/handoff.md)

## 1. 현재 완료된 기준선 요약 (Current Baseline)

1. **`TotalHead` 무마스터 올쿼드 E2E 완성 (`models/total-head/`)**:
   - **Stage 0–1**: `P-H3` 무참조 2-Pass 4뷰 시트 → `TRELLIS.2 MV` → `CuMesh` / `WindingRule` 내부 이중벽 제거 → ComfyUI 코어 내장 **`Direct3D-V3 1.1` 4뷰 풀 캐스케이드(`512→1024→1536`)** 단일 쉘 하이폴리(`~/.pi/agent/skills/comfyui-workflows` 동기화 및 `origin/Trunk` 푸시 완료).
   - **Stage 2–3 (`retopo_m7` + `vendor/port_quadloom`)**: 사전 제작 마스터 메시/위상/UV 참조 `0%`(AST 감사 검증). 절차적 동심 개구부 띠·`16→32` 목 칼라·귓바퀴 첨단 핀 분리 심·2열 크리즈 베벨 + Safe Rust `port-quadloom` 올쿼드 직조(`~22s`) + 자동 심 LSCM 히어로 차트 UV + 가변 N-안구/속눈썹/볼록 구강 + Embree `FaceSDF_Map` + 측지선 10채널 표정 리그.
   - **검증 증거 및 Git 추적 출고 번들**: [models/total-head/showcase/](../../../models/total-head/showcase/README.md) (`m7_zero_master_proof_sheet.png`, `stage1_direct3d_v3_1_1_cascade.png`, `summary_report.json`, `styleb_2eye/{head.blend,head.glb,asset.json,bindings.json,...}`, `styleb_triclops_elf/{head.blend,head.glb,asset.json,bindings.json,...}`) — 표준 2눈(`Skin` `2,316Q`, `P95 = 0.782 mm`, 귀 능선 `max = 0.359 mm`) 및 비정형 3눈+뾰족한 엘프귀(`Skin` `2,525Q`, `P95 = 0.859 mm`, 엘프귀 능선 `max = 0.252 mm`) 모두 `.blend`/`.glb` 62포즈 충돌 `0`건, 16정점 목 소켓 오차 `6.27e-5 mm`, 누적 테스트 **`251 / 251` 통과**.
2. **모노레포 구조 정리 완료**:
   - `packages/total-core/` (공용 정준 좌표·소켓 계약 패키지 스캐폴드)
   - `models/total-head/` (검증 완료 첫 프로덕션 모듈 및 `vendor/port_quadloom` Safe Rust 소스 포함)
   - `research/{character-topo,face-head,rig-graph-head}/` (초기 탐색 및 데이터셋 감사 자산 읽기 전용 분리)

## 2. 다음 세션 즉시 착수 가이드 (Next Actions)

새 세션에서는 사용자 우선순위에 따라 [구현 명세](implementation-spec.md)의 아래 트랙 중 하나를 선택해 즉시 착수한다.

1. **신규 모듈 확장 우선 시 (추천 순서: `T1` → `T2 TotalProp` 또는 `T3 TotalBody`)**:
   - 먼저 **`T1`** 으로 `models/total-head`의 `port-quadloom`·절차적 베벨·자동 UV를 `packages/total-core`로 승격한 뒤, **`T2` (`models/total-prop`, 하드서피스·가동 소품 E2E)** 또는 **`T3` (`models/total-body`, 16정점 목 소켓 결합 올쿼드 바디)** 및 **`T4` (`models/total-cloth`)** 를 구현한다.
2. **`TotalHead` 마감 및 학습 트랙 우선 시 (`T5` / `T6`)**:
   - **`T5`** 원화 1장 → Stage 0–3 단일 CLI 체이닝 및 Unreal 5.7+ 라이브 에디터 `bindings.json` 실측(`engine_status="pending"` 해소), 또는 **`T6`** 하이폴리 3D 구조선·소켓 직접 예측 신경망 학습을 진행한다.
