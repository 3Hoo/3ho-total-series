# TotalMotion — 모션 생성·추출과 양방향 리타겟

> 상태: planned | 최종 갱신: 2026-12-16
> [기획](functional-spec.md) · [구현](implementation-spec.md) · [로드맵 T12 모션 Phase 1 · T8 모션 Phase 2](../total-series-roadmap/handoff.md)

## 목표
직접 지정한 포즈와 영상 등 서로 다른 입력에서 얻은 동작을 같은 캐릭터에 적용하고 게임에서 검수한다. 첫 단계는 키포즈 사이의 동작 생성과 양방향 리타겟이다.

## 진행 지도
- ⏳ T12 모션 Phase 1: 공통 클립·출처 검사 → MotionBricks → 54본 양방향 IK → 충돌·UE 재생 검증.
- ⏳ T8 모션 Phase 2: Kimodo·영상 추출·RGBMoCap·공통 보정과 검수. [선택 순서](../total-series-roadmap/3d-pipeline-flow.md) 참조.

## 다음 행동
허브가 첫 작업에서 생성기에 종속되지 않는 클립과 사용권 검사 범위를 확정한다. 로컬 가중치 검증 전에는 추론하지 않는다.

## 사용자 결정 대기
Phase 1은 없음. Phase 2에서 실사 영상 경로를 상용 출고에 포함할 것인가? [OQ-02 상용 백엔드](functional-spec.md) 참조.
