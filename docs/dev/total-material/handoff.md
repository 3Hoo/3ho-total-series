# TotalMaterial — Stage 4 재질과 조립 룩

> 상태: done | 최종 갱신: 2026-12-18
> [기획](functional-spec.md) · [구현](implementation-spec.md) · [로드맵 T11 TotalMaterial](../total-series-roadmap/handoff.md)

## 목표
외부 GLB만으로도 재질을 정의하고, 전사한 맵이나 외부 맵을 원하는 슬롯에 적용한다. 조립본 보정은 재사용하는 원본에 영향을 주지 않는다.

## 진행 지도
T1~T5는 초기 기술 검증이다. T6~T8은 범용 GLB와 검수 도구를 연결한 결과다.

- ✅ [T1 재질 입력·레시피](tasks/T1.md)
- ✅ [T2 기본 장면](tasks/T2.md)
- ✅ [T3 멀티라이트 시트](tasks/T3.md)
- ✅ [T4 파츠 재사용·배치 보정](tasks/T4.md)
- ✅ [T5 Canvas 실패 전파](tasks/T5.md)
- ✅ 공통 선행: [TotalTexture T10 공용 GLB 로더](../total-texture/tasks/T10.md)
- ✅ [T6 선언형 슬롯 재질·외부 맵](tasks/T6.md)
- ✅ [T7 프리뷰·조립 보정·레시피](tasks/T7.md)
- ✅ [T8 범용 통합 검수·정적 가드](tasks/T8.md) — 모듈 CLI 30회·Canvas 정상 및 실패 검증
- ⏳ 별도 UEImport — 실제 게임 재질 생성·조명 검수

## 다음 행동
검수한 조립본과 재질 레시피를 UEImport에서 실제 게임 조명으로 확인한다. Windows 임시 실행 파일의 첫 기동 지연을 피하려면 모듈 CLI를 사용한다.

## 사용자 결정 대기
없음.
