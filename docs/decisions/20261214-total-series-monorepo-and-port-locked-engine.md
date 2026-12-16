# 3ho-total-series 모노레포 통합 및 2단계 하이폴리 × 무마스터 포트 잠금 리토폴로지 표준화

- **Status**: accepted
- **Context**: 캐릭터 두상(`TotalHead`), 신체(`TotalBody`), 의상·장구류(`TotalCloth`), 독립 무기·소품(`TotalProp`)을 개별 리포지토리나 고정 마스터 변형·순수 자기회귀 메시 생성(`Mesh AR`)으로 개발할 경우 다음 한계가 발생했다.
  - 모듈 간 접합 소켓(`neck` 16정점, `scalp`, `SOCKET_*`)과 솔버(`port-quadloom`) 버전 동기화 비용이 급증한다.
  - 고정 마스터 연결망은 가변 해부학(삼안, 엘프귀)·의상·하드서피스로 일반화되지 않는다.
  - 순수 토큰 생성 모델은 합법적 상용 올쿼드 학습 데이터의 절대량 부족과 비다양체·소켓 오차 한계에 부딪혔다.
- **Decision**:
  1. **단일 모노레포 3구역 구조 채택 (`3ho-total-series`)**: 공용 좌표·소켓·리토포 코어는 `packages/total-core/`에, 프로덕션 생성 모듈은 `models/total-<part>/`에, 선행 탐색·데이터 실사 자산은 읽기 전용 `research/`에 배치해 소켓과 솔버 변경을 단일 커밋·단일 테스트로 원자적 검증한다.
  2. **전 모듈 공통 4단 파이프라인 표준화**:
     - **Stage 0**: `SAM 3 + P-H3` 기반 가림 분리 및 디라이팅 멀티뷰 플랫 알베도 시트 생성
     - **Stage 1**: `TRELLIS.2 / Pixal3D MV` + 내부 이중벽 제거(`WindingRule`) + `Direct3D-V3 1.1` 풀 캐스케이드(`512→1024→1536`) 단일 외피 하이폴리 생성
     - **Stage 2**: 의미론적 3D 구조선 추출(VLM 그라운딩 또는 3D 구조선 예측기) + 절차적 쿼드 띠(개구부 동심 링, 관절 단면 링·거싯, 귓바퀴·재단선 양면 분리 심, 하드서피스 2열 베벨 띠) + 포트 잠금 Safe Rust 크로스필드(`port-quadloom`) 100% 올쿼드 용접 *(정적 배경 소품·LOD에 한해 Blender 단계별 `Decimate` 분기 허용)*
     - **Stage 3**: 분리 가동 파츠 조립, 자동 심 LSCM 코너 UV, 재질 베이킹(캐릭터 NPR `FaceSDF`/알베도 · 소품 PBR `BakeForger` Normal/AO + `UltraTex` Albedo/ORM), 가동 리그 및 엔진 바인딩(`bindings.json`) 출고
  3. **상위 스킬과의 2계층 명명 분리**: 에이전트 오케스트레이션 스킬(`skills/`)은 매체 단위 `kebab-case`(`total-3d`, `total-pixel`, `total-vfx`, `total-comfy`)로, 본 리포의 3D 생성 엔진은 부위 단위 `PascalCase`(예: `TotalHead`, `TotalBody`, `TotalCloth`, `TotalProp` 등)로 구분한다.
- **Consequences**:
  - **쉬워진 점**: `TotalHead`에서 검증된 `port-quadloom` 포트 하드 잠금(`0.0 mm` 접합)과 절차적 스트립·자동 UV 엔진을 코드 복제 없이 `TotalProp`·`TotalBody`·`TotalCloth`에 재사용할 수 있으며, 62포즈 무충돌 게이트를 통과한 산출물을 학습용 `3D 구조선·소켓 예측 모델`의 상업 클린 합성 학습 데이터(Teacher)로 직결할 수 있다.
  - **감수한 트레이드오프 및 제약**: `research/` 및 `**/runs/`·`**/data/`의 대용량 바이너리가 Git 인덱스를 오염시키지 않도록 `.gitignore`와 Tier 3 읽기 전용 경계를 엄격히 유지해야 하며, `port-quadloom`(`GPL-3.0-or-later`)과 헤드리스 Blender는 서브프로세스 CLI 경계로 격리 호출해야 한다.
