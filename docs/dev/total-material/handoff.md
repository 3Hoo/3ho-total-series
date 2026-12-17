# TotalMaterial — 파츠 재질과 조립 룩

> 상태: in-progress | 최종 갱신: 2026-12-17
> [기획](functional-spec.md) · [구현](implementation-spec.md) · [로드맵 T11](../total-series-roadmap/handoff.md)

## 목표
파츠의 재질은 Stage 4에서 확정하고, 조립·PCG의 배치별 보정은 원본과 분리한다. Canvas에서 검수하고 게임용 승인은 UEImport 이후에 한다.

## 진행 지도
- ✅ [T1 재질](tasks/T1.md) · [T2 장면](tasks/T2.md) · [T3 시트](tasks/T3.md) — 입력·레시피·자동 시트 기준선.
- ✅ [T4 파츠 정의와 조립 룩](tasks/T4.md) — 배치 격리·Canvas 직접 실행·10뷰 대조 통과.
- 🚧 실제 게임용 머티리얼과 라이팅 검수는 별도 UEImport 범위다.

## 다음 행동
UEImport 연동 시 조립본의 인계 해시와 실제 게임용 재질을 대조한다.

## 사용자 결정 대기
없음.
