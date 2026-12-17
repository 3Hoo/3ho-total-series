# TotalMaterial — 파츠 재질과 조립 룩

> 상태: in-progress | 최종 갱신: 2026-12-17
> [기획](functional-spec.md) · [구현](implementation-spec.md) · [로드맵 T11](../total-series-roadmap/handoff.md)

## 목표
파츠의 재질은 Stage 4에서 확정하고, 조립·PCG의 배치별 보정은 원본과 분리한다. Canvas에서 검수하고 게임용 승인은 UEImport 이후에 한다.

## 진행 지도
[로드맵 T11](../total-series-roadmap/handoff.md) · 구현 4건 완료, 통합 검수 진행 중.

- ✅ [T1 재질 입력·레시피](tasks/T1.md) → [T2 GLB·장면](tasks/T2.md)
- ✅ [T3 자동 검수 시트](tasks/T3.md) → [T4 파츠 재사용·조립 룩](tasks/T4.md)
- 🔄 **현재**: Canvas 직접 실행·10뷰 대조 통과. 실패 전파는 UI 대역으로만 확인했다.
- ⏳ 통합 검수: 실앱에서 실패 시 이전 정상본 유지 확인 → AC-10 판정.
- ⏳ 별도 UEImport: 게임용 재질 생성·라이팅 검수. T11의 완료 조건과 구분한다.

## 다음 행동
검증 보드에서 잘못된 요청과 누락된 산출물이 성공으로 표시되지 않는지 확인한다.

## 사용자 결정 대기
없음.
