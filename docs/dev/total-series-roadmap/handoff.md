# Total 시리즈 — 제작 허브와 전체 마일스톤

> 상태: in-progress | 최종 갱신: 2026-12-17
> [기획](functional-spec.md) · [구현 계획·정리 기준](implementation-spec.md) · [3D 흐름도와 실행 카드](3d-pipeline-flow.md)

## 목표
상용 게임용 에셋을 로컬에서 제작하고 Unreal Canvas에서 검수한다. 매체별 라우터가 제작 경로를 고르고, 각 Total 전문 모듈은 공용 코어 위에서 필요한 공정만 실행하도록 설계한다. 같은 공정 안에서 도구를 바꿀 수 있어야 한다.

## 진행 지도
**전체 마일스톤 14개** · 완료 7 / 진행 0 / 예정 3 / 승인 대기 1 / 후보 3. 번호는 작업 순서가 아니다.

| 단계 | 마일스톤 | 상태 · 남은 일 |
|---|---|---|
| 기반 | [T1 공용 코어](tasks/T1.md) · [T2 소품](tasks/T2.md) · [T5 두상](tasks/T5.md) · [T3 신체](tasks/T3.md) · [T10 제작 허브](tasks/T10.md) | ✅ 완료 |
| Wave 1 | [T11 TotalMaterial](../total-material/handoff.md) | 🔄 **우선 정리**: 내부 프리뷰·레시피 엔진 완료, 로더/계약에서 레거시 Head/Prop/Body 강결합 제거 필요 (임의 무텍스처·멀티슬롯 GLB 1급 지원) |
| Wave 1 | [T14 TotalTexture](../total-texture/handoff.md) | 🔄 **우선 정리**: 내부 역투영·그래디언트·데칼 코어 완료, 로더에서 `asset.json`/`bindings.json`·Head/Prop 스키마 의존 제거 필요 |
| Wave 1 | [T12 TotalMotion 1단계](../total-motion/handoff.md) | ⏳ **다음**: `packages/total-motion/` (스테이지 패키지) — 공통 클립·출처 → 키포즈 생성 → 양방향 IK → 충돌·UE 재생 |
| Wave 2 | T4 의상·장구류 · [T8 TotalMotion 2단계](../total-motion/handoff.md) | ⏳ 신체 결합·물리 본 / 영상 모캡·보정 |
| 별도 | T6 구조선·패치·소켓 예측 학습 | 🚧 원격 GPU 세션 승인 필요 |
| Wave 3 | T7 환경·절차 배치 → T13 전신 통합 쇼케이스 | 💭 후보. 의상·모션·재질·전사 검증 후 |
| 별도 | T9 픽셀·See-Through 통합 | 💭 후보. 상용 사용권 확인 필요 |

각 모듈의 T 번호는 이 표와 별개다. [의존 관계·완료 근거·최종 문서 인계](implementation-spec.md)를 참조한다.

## 아키텍처 전환 (`2026-12-17`)
- **스테이지 중심 `packages/` 단일화**: `packages/total-core`, `packages/total-texture`, `packages/total-material`, 후속 `packages/total-retopo`, `packages/total-motion` 구조로 고정 ([20261217-stage-centric-packages-and-legacy-model-archive.md](../../decisions/20261217-stage-centric-packages-and-legacy-model-archive.md)).
- **레거시 `models/total-{head,body,prop}` Tier 3 격리**: `research/legacy-models/`로 이동(읽기 전용 아카이브). `packages/` 코어·CLI는 `total.head`/`total.prop`/`total.body` 스키마·파츠명 화이트리스트·`asset.json`/`bindings.json` 필수 의존 없이 **임의의 표준 GLB(무텍스처·멀티슬롯 포함)** 를 1급 입력으로 받아야 한다(`AGENTS.md` 불변식 5).

## 다음 행동
1. **우선 리팩터링 (`T11` + `T14`)**: `packages/total-texture`와 `packages/total-material`의 로더·계약·CLI에서 `research/legacy-models` 번들 강결합(`_SCHEMAS`, `_HEAD_PARTS`, `asset.json`/`bindings.json` 필수, `baseColorTexture`·단일 프리미티브 제한)을 걷어내고 임의 무텍스처·멀티슬롯 GLB E2E 테스트로 검증한다.
2. 이어서 [T12 `packages/total-motion` Phase 1](../total-motion/handoff.md) (`MotionBricks` + UE5 54본 ↔ `SOMA-X`/`GEM-X` 양방향 IK Rig)을 구현한다.

## 사용자 결정 대기
Wave 1의 설계 결정은 없음. 후속 [상용화 질문](functional-spec.md): UltraTex 생성 분기를 허용할까? 실사 모캡을 상용 출고에 포함할까? See-Through를 채택할까?
