# TotalTexture — Stage 3 전사·합성

> 상태: done | 최종 갱신: 2026-12-18
> [기획](functional-spec.md) · [구현](implementation-spec.md) · [로드맵 T14 TotalTexture](../total-series-roadmap/handoff.md)

## 목표
무텍스처 파츠를 포함한 표준 GLB에 원하는 슬롯과 UV를 골라 색과 디테일을 입히고, 가림과 심을 확인해 재질 단계에 넘긴다.

## 진행 지도
T1~T9는 한정 실물의 기술 검증, T10~T12는 범용 입력 검증이다. AC-13 (범용 GLB 인계)은 재질 검수까지 통과했다.

- ✅ [T1 직교 카메라](tasks/T1.md)
- ✅ [T2 가시 표면 가이드](tasks/T2.md)
- ✅ [T3 UV 역투영](tasks/T3.md)
- ✅ [T4 심 복원·블리드](tasks/T4.md)
- ✅ [T5 BaseColor 인계](tasks/T5.md)
- ✅ [T6 기하 그래디언트](tasks/T6.md)
- ✅ [T7 색상 데칼](tasks/T7.md)
- ✅ [T8 접선 노멀](tasks/T8.md)
- ✅ [T9 심·가림·맵 검수](tasks/T9.md)
- ✅ [T10 공용 GLB 로더](tasks/T10.md) — 단독 실물·다중 슬롯·기본 자세 검증
- ✅ [T11 슬롯별 가이드·전사·복원](tasks/T11.md) — 선택 영역 성공·미복원 차단
- ✅ [T12 그래디언트·데칼·재질 인계](tasks/T12.md) — GLB 단독 합성·미선택 맵 보존
- ✅ [TotalMaterial T8 범용 통합 검수](../total-material/tasks/T8.md) — 선택한 표면·UV·맵 보존

## 다음 행동
[TotalMaterial](../total-material/handoff.md)에서 전사·합성 결과를 다시 열고 표면별 적용 범위와 프리뷰·배치 보정·레시피를 대조한다.

## 사용자 결정 대기
현재 없음. [OQ-01 UltraTex 상용 허가](functional-spec.md)는 별도 생성 경로에만 해당한다.
