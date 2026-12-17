# Total 시리즈 — 제작 허브와 전체 마일스톤

> 상태: in-progress | 최종 갱신: 2026-12-17
> [기획](functional-spec.md) · [구현 계획·정리 기준](implementation-spec.md) · [3D 흐름도와 실행 카드](3d-pipeline-flow.md)

## 목표
상용 게임용 에셋을 로컬에서 제작하고 Unreal Canvas에서 검수한다. 매체별 라우터가 제작 경로를 고르고, 각 Total 전문 모듈은 공용 코어 위에서 필요한 공정만 실행하도록 설계한다. 같은 공정 안에서 도구를 바꿀 수 있어야 한다.

## 진행 지도
- ✅ 기반: [T1 Core](tasks/T1.md) · [T2 Prop](tasks/T2.md) · [T5 Head](tasks/T5.md) · [T3 Body](tasks/T3.md) · [T10 허브 통합](tasks/T10.md)
- 🔄 Wave 1: [T11 TotalMaterial](../total-material/handoff.md) — 파츠 정의·배치 보정·Canvas 직접 실행과 시트 비교 통과.
- 🔄 Wave 1: [T14 TotalTexture](../total-texture/handoff.md) — 실물 BaseColor 인계 확인, 그래디언트 구현 중.
- ⏳ Wave 1 대기: [T12 TotalMotion Phase 1](../total-motion/handoff.md)
- ⏳ Wave 2: T4 의상·장구류 → [T8 TotalMotion Phase 2](../total-motion/handoff.md)
- 💭 Wave 3 후보: T7 환경·절차 배치 → T13 통합 쇼케이스
- ⏳ T6 구조 예측 학습은 원격 GPU 승인 후 진행한다. 💭 T9 픽셀·See-Through는 후보 단계다.

## 다음 행동
[TotalTexture T6](../total-texture/tasks/T6.md)의 기하 신호를 검증한다.

## 사용자 결정 대기
Wave 1의 설계 결정은 없음. 후속 [상용화 질문](functional-spec.md): UltraTex 생성 분기를 허용할까? 실사 모캡을 상용 출고에 포함할까? See-Through를 채택할까?
