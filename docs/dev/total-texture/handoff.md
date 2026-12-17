# TotalTexture — Stage 3 멀티뷰 전사·합성

> 상태: in-progress | 최종 갱신: 2026-12-17
> [기획](functional-spec.md) · [구현](implementation-spec.md) · [로드맵 T14 Stage 3 멀티뷰 전사·합성](../total-series-roadmap/handoff.md)

## 목표
UV가 완성된 파츠에 여러 시점의 이미지와 데칼을 입힌다. 보이지 않는 면에 색이 새거나 이음새가 생기지 않도록 검수하고 TotalMaterial에 넘긴다.

## 진행 지도
[로드맵 T14](../total-series-roadmap/handoff.md) · 아래 번호는 TotalTexture 안에서만 쓴다.

- ✅ [T1 직교 카메라](tasks/T1.md) → [T2 가시 표면 가이드](tasks/T2.md) → [T3 UV 역투영](tasks/T3.md)
- ✅ [T4 심 복원·블리드](tasks/T4.md) → [T5 BaseColor 인계](tasks/T5.md) → [T6 기하 그래디언트](tasks/T6.md)
- ✅ [T7 색상 데칼](tasks/T7.md) — 깊이·표면 방향·가림 검사와 슬롯 보존 검증.
- ⏳ 다음: 데칼 노멀을 대상 접선 공간에서 합성하고 기존 재질과 대조한다.
- ⏳ 최종 검수: 심·가림·미복원 영역 0건, 얼굴 맵과 슬롯 보존 확인 → AC-12·AC-04 판정.

## 다음 행동
접선과 방향 부호를 보존할 수 있는지 소품 두 종에서 확인한다. 기존 노멀 슬롯이 없는 두상 피부는 색상만 교체한다.

## 사용자 결정 대기
전사 자체는 없음. 별도 생성 경로에서 UltraTex 상용 허가를 확보할 것인가? [OQ-01 생성 라이선스](functional-spec.md) 참조.
