# Total 시리즈 — 제작 허브와 전체 마일스톤

> 상태: in-progress | 최종 갱신: 2026-12-17
> [기획](functional-spec.md) · [구현 계획·정리 기준](implementation-spec.md) · [3D 흐름도와 실행 카드](3d-pipeline-flow.md)

## 목표
상용 게임용 에셋을 로컬에서 제작하고 Unreal Canvas에서 검수한다. 매체별 라우터가 제작 경로를 고르고, 각 Total 전문 모듈은 공용 코어 위에서 필요한 공정만 실행하도록 설계한다. 같은 공정 안에서 도구를 바꿀 수 있어야 한다.

## 진행 지도
**전체 마일스톤 14개** · 완료 7 / 진행 0 / 예정 3 / 승인 대기 1 / 후보 3. 번호는 작업 순서가 아니다.

| 단계 | 마일스톤 | 상태 · 남은 일 |
|---|---|---|
| 기반 | [T1 공용 코어](tasks/T1.md) · [T2 소품](tasks/T2.md) · [T5 두상](tasks/T5.md) · [T3 신체](tasks/T3.md) · [T10 제작 허브](tasks/T10.md) | ✅ 완료 |
| Wave 1 | [T11 TotalMaterial](../total-material/handoff.md) | ✅ 파츠·조립 룩과 Canvas 검증 완료. UEImport 별도 |
| Wave 1 | [T14 TotalTexture](../total-texture/handoff.md) | ✅ 전사·그래디언트·데칼 노멀·심·가림·얼굴 맵 검증 완료 |
| Wave 1 | [T12 TotalMotion 1단계](../total-motion/handoff.md) | ⏳ **다음**: 공통 클립·출처 → 키포즈 생성 → 양방향 IK → 충돌·UE 재생 |
| Wave 2 | T4 의상·장구류 · [T8 TotalMotion 2단계](../total-motion/handoff.md) | ⏳ 신체 결합·물리 본 / 영상 모캡·보정 |
| 별도 | T6 구조선·패치·소켓 예측 학습 | 🚧 원격 GPU 세션 승인 필요 |
| Wave 3 | T7 환경·절차 배치 → T13 전신 통합 쇼케이스 | 💭 후보. 의상·모션·재질·전사 검증 후 |
| 별도 | T9 픽셀·See-Through 통합 | 💭 후보. 상용 사용권 확인 필요 |

각 모듈의 T 번호는 이 표와 별개다. [의존 관계·완료 근거·최종 문서 인계](implementation-spec.md)를 참조한다.

## 다음 행동
T11·T14의 Stage 3→4 로컬 검증은 완료했다. 다음은 [T12 공통 클립과 사용권 검사](../total-motion/handoff.md)다. 로컬 가중치 검증 전에는 추론하지 않는다.

## 사용자 결정 대기
Wave 1의 설계 결정은 없음. 후속 [상용화 질문](functional-spec.md): UltraTex 생성 분기를 허용할까? 실사 모캡을 상용 출고에 포함할까? See-Through를 채택할까?
