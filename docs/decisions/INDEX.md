# Architecture Decision Records

- [20261231-production-approvals.md](20261231-production-approvals.md) — 캐릭터·프롭의 계획 합의, 제작용 원화와 파츠별 사용자 승인

- [20261229-asset-handoff.md](20261229-asset-handoff.md) — 단일 제작 진입점과 게임 리포의 에셋별 Handoff

- [20261229-production-reading-scope.md](20261229-production-reading-scope.md) — 제작 진입과 참조 범위: 실행 흐름과 기법 선택, 단계별 기술 목록의 정본 분리

- [20261228-reference-driven-production.md](20261228-reference-driven-production.md) — 최종 원화와 정량 검증: 모든 매체에 공통인 제작 전 기준과 부분 수정·재검증

- [20261227-skills-recipes-packages.md](20261227-skills-recipes-packages.md) — 제작 경로·기법·실행 도구 분리: 프로젝트 코드 우선과 실물 검증 후 공용화

- [20261214-total-series-monorepo-and-port-locked-engine.md](20261214-total-series-monorepo-and-port-locked-engine.md) 3ho-total-series 모노레포 통합 및 2단계 하이폴리 × 무마스터 포트 잠금 리토폴로지 표준화 — `packages/total-core` · `models/total-*` · `research/` 3구역 구조와 Stage 0–3 공통 파이프라인 확정
- [20261216-e2e-pipeline-hub-and-unreal-canvas-ux.md](20261216-e2e-pipeline-hub-and-unreal-canvas-ux.md) E2E 프로덕션 허브 통합, Unreal Canvas 무상태 감독 UX 및 무개인경로 이식성 — `skills/total-*` 내장, 위성 플러그인 2종 분리 유지, 내장 Script 노드 스테이지·이중 토글 검수 게이트 및 `total_core.paths` 무경로 계약 확정
- [20261217-stage-centric-packages-and-legacy-model-archive.md](20261217-stage-centric-packages-and-legacy-model-archive.md) 스테이지 중심 `packages/` 구조 전환 및 레거시 `models/total-*` Tier 3 격리 — 범용 `.glb` 1급 입력 불변식(`AGENTS.md` #5) 확정
