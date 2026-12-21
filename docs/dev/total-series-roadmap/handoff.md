# Total 시리즈 — 제작 허브와 전체 마일스톤

> 상태: in-progress | 최종 갱신: 2026-12-21
> [기획](functional-spec.md) · [구현·최종 문서 인계](implementation-spec.md) · [3D 흐름과 실행 카드](3d-pipeline-flow.md)

## 목표
새 게임 에셋에 필요한 공정만 선택하고, 중간 결과를 교체·수정해 Unreal Canvas에서 검수한다. 부위별 실증은 기술 근거이며 범용 제작 경로의 완료 증거는 아니다.

## 진행 지도
17개 · 완료 7 / 진행 2 / 예정 4 / 승인 대기 1 / 후보 3. 아래는 통합 마일스톤이며 기능별 작업 번호와 구분한다.

- ✅ [T1 공용 기하·소켓](tasks/T1.md)
- ✅ [T2 소품 실증](tasks/T2.md)
- ✅ [T5 두상 실증](tasks/T5.md)
- ✅ [T3 신체·전신 조립 실증](tasks/T3.md)
- ✅ [T10 제작 허브 통합](tasks/T10.md)
- ✅ [T14 TotalTexture](../total-texture/handoff.md) — 단독 GLB 가이드·전사·합성
- ✅ [T11 TotalMaterial](../total-material/handoff.md) — 슬롯별 룩·조립·Canvas 인계
- 🔄 [T12 TotalMotion 1단계](../total-motion/handoff.md) — UE 실측 완료, 별도 GEM-X 입력 미확보
- ⏳ T4 의상·장구류 — 신체 결합과 물리 본
- 🔄 [T8 TotalMotion 2단계](../total-motion/handoff.md) ← 지금 여기: [Kimodo 공식 UI](../total-motion/tasks/T19.md) 편집 제약 보존 확인
- ⏳ [T15 TotalMotion 3단계](../total-motion/handoff.md) — 게임 내 클립·절차 조합과 성능 검증
- ⏳ [T16 TotalCore 렌더링 비용 분석](implementation-spec.md#t16-totalcore-렌더링-비용-분석) — 정점 분리 원인과 UE 빌드 비용 대조
- ⏳ [T17 TotalRig](implementation-spec.md#t17-totalrig-리깅과-변형-품질) — 기존 리그·SkinTokens·직접 리깅과 검수 4
- 🚧 T6 구조선·패치·소켓 예측 학습 — 원격 GPU 승인 대기
- 💭 T7 환경·절차 배치
- 💭 T13 전신 통합 쇼케이스
- 💭 T9 픽셀·See-Through 통합

## 다음 행동
- MoCapAnything은 [인간형](../total-motion/tasks/T11.md)·[사족보행](../total-motion/tasks/T12.md) 개념 검증 실패로 종료했다. [크리처 도약·착지](../total-motion/tasks/T13.md)는 연출 검수를 통과했다. [보행 중 헬멧 조작](../total-motion/tasks/T14.md)도 검수를 통과했다.
- [Kimodo 검증](../total-motion/tasks/T16.md)은 OQ-07의 로컬 추론 예외를 적용한다. 보행은 경로·포즈 기반 초안과 보정본을 비교한다. [스윙과 이동 후보](../total-motion/tasks/T17.md) 검증에서는 무기 구속과 타깃 스킨 보정이 필요했다. 달리기는 원본 리듬을 유지한다. 공식 UI 편집본은 월드 자세와 원본 방향을 함께 대조한 뒤 사용한다.
- 1단계 GEM-X는 승인된 기존 동작 대기 중이다. 가슴·광배 스키닝과 B 리그의 골반 교정은 T17 대상이다.

## 사용자 결정 대기
모션 1단계의 현재 필수 검수는 없다. 별도 학습 실행과 [상용화 질문](functional-spec.md)(UltraTex·실사 모캡·See-Through)은 해당 분기 전에 결정한다.
