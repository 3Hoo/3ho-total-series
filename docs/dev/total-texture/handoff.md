# TotalTexture — Stage 3 멀티뷰 전사·합성

> 상태: in-progress | 최종 갱신: 2026-12-17
> [기획](functional-spec.md) · [구현](implementation-spec.md) · [로드맵 T14 Stage 3 멀티뷰 전사·합성](../total-series-roadmap/handoff.md)

## 목표
UV가 완성된 파츠에 여러 시점의 이미지와 데칼을 입힌다. 보이지 않는 면에 색이 새거나 이음새가 생기지 않도록 검수하고 프리뷰에 넘긴다.

## 진행 지도
- ✅ [T1 직교 카메라](tasks/T1.md) — 10뷰 실물 좌표 왕복과 독립 리뷰 통과.
- ✅ [T2 가이드와 가시 표면](tasks/T2.md) — 실물 3종·독립 재리뷰 통과.
- ✅ [T3 UV 역투영](tasks/T3.md) — 가림과 영가중치 대조, 독립 리뷰 통과.
- ✅ [T4 심 복원](tasks/T4.md) — 실물 상수색과 분리 성분 대조, 독립 재리뷰 통과.
- ✅ [T5 BaseColor 인계](tasks/T5.md) — 실물 CLI 교체 검사와 독립 리뷰 통과.
- 🔄 [T6 기하 그래디언트](tasks/T6.md) — AO·곡률·높이 램프. 이후 데칼·최종 검수.

## 다음 행동
기하 신호를 각 슬롯의 UV에 맞추고 램프 적용 전후를 [TotalMaterial](../total-material/handoff.md)에서 확인한다.

## 사용자 결정 대기
전사 자체는 없음. 별도 생성 경로에서 UltraTex 상용 허가를 확보할 것인가? [OQ-01 생성 라이선스](functional-spec.md) 참조.
