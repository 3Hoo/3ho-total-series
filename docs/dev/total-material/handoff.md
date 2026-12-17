# TotalMaterial — 파츠 재질과 조립 룩

> 상태: done | 최종 갱신: 2026-12-17
> [기획](functional-spec.md) · [구현](implementation-spec.md) · [로드맵 T11](../total-series-roadmap/handoff.md)

## 목표
파츠의 재질은 Stage 4에서 확정하고, 조립·PCG의 배치별 보정은 원본과 분리한다. Canvas에서 검수하고 게임용 승인은 UEImport 이후에 한다.

## 진행 지도
[로드맵 T11](../total-series-roadmap/handoff.md) · AC-10 통과.

- ✅ [T1 재질 입력·레시피](tasks/T1.md) → [T2 GLB·장면](tasks/T2.md)
- ✅ [T3 자동 검수 시트](tasks/T3.md) → [T4 파츠 재사용·조립 룩](tasks/T4.md)
- ✅ [T5 Canvas 실패 전파](tasks/T5.md) — 요청 오류·주 산출물 누락 모두 성공 버전 미발행.
- ⏳ 별도 UEImport: 게임용 재질 생성·라이팅 검수. T11의 완료 조건과 구분한다.

## 다음 행동
조립본의 인계 파일과 검수 시트를 UEImport에 전달한다. 엔진 승인은 실제 게임 조명에서 별도로 판정한다.

## 사용자 결정 대기
없음.
