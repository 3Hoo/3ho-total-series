# TotalHead

## 목적과 위치
- **TotalHead**는 단일 컨셉 이미지(헤어/의상 가림 포함)에서 **분리된 파츠와 애니메이션 가능한 쿼드 토폴로지, 페이셜 리깅을 갖춘 3D 헤드**를 생성하는 전문 모델이다.
- StdGEN(`third_party/StdGEN`, Apache-2.0)의 의미 분해(Semantic Decomposition) 철학을 참고하되, 향후 `HairDeck`(헤어), `TotalCloth`(의상) 등 별도 전문 생성기와 조립되는 **모듈러 캐릭터 생태계의 첫 번째 헤드 전문 모듈**로 설계한다.
- 스타일 확장(서양 스타일라이즈드, 실사, 특정 게임 화풍 등)을 위해 **LoRA 어댑터** 구조를 모델 내부에 기본 탑재한다.

## 좌표 및 계약
- 모든 3D 좌표는 **Blender 정준 좌표계(`+Z` 위, `-Y` 정면, `+X` 해부학적 왼쪽)**, 정규화 단위 바운딩 박스 `[-1, 1]^3` (`center`, `scale` 기록)를 사용한다.
- 출력 파츠는 단일 덩어리로 병합하지 않는다:
  - `anime_sheet` 아키타입: 쿼드 얼굴 피부(`Skin`), 분리된 다층/곡면 눈(`Eye.L`, `Eye.R`), 눈썹/속눈썹 파츠
  - `stylized_globe` 아키타입: 깊은 안와를 가진 쿼드 얼굴 피부(`Skin`), 분리된 3D 구형 안구(`Eye.L`, `Eye.R`), 눈썹/입 내부
- 표준 제어 채널: `Blink_L`, `Blink_R`, `JawOpen`, `Smile_L`, `Smile_R`, `LookLeft`, `LookRight`, `LookUp`, `LookDown`.

## 데이터 역할과 품질 게이트
- **Stage 1 대량 코퍼스 (`ICT-FaceKit Light MIT`, `Broadside 2037 CC0`, `OpenSourceAvatars CC0`):**
  - `2D 이미지 → 3D 두상 비율·실루엣·눈/입 경계 곡선·표정 매핑` 학습용. 상업·학습 권리가 확인된 CC0/MIT/CC-BY 자산만 사용한다.
  - 공식 MMD, `NoAI` 표기 자산, AGPL `MB-Lab`, 비영리 전용 학술 데이터셋은 학습셋에서 제외한다.
- **Stage 2 마스터 쿼드 아키타입 & 평가 게이트 (`Akane PC CC0`, `ICT/Vitruvian`, `Amarillo CC0`, `Rain CC-BY held-out`):**
  - 최종 출력 토폴로지와 품질 검증은 ZZZ급 상용 게임 납품 기준을 따른다.
  - 기본 도형(구·원통·평면) 변형이나 조잡한 임시 메시로 3D 검증·데모·스모크 테스트를 수행하는 것은 금지한다. 소프트웨어 단위 테스트는 수치 텐서만 사용한다.

## 격리 규칙
- 이 디렉터리(`models/total-head/`) 및 공용 코어(`packages/total-core/`) 경계 안에서만 코드·데이터·실행 결과를 관리한다.
- 보관된 선행 연구 디렉터리(`research/rig-graph-head/`, `research/face-head/`, `research/character-topo/`)의 파일은 읽기 전용으로만 참조하고 수정하지 않는다.

## 향후 로드맵 (TODO)
- **LLM(Agent) 및 사용자 텍스트 기반 3D 결과물 편집 (Text-driven 3D Editing)**: 생성된 멀티파트 3D 헤드·토폴로지·UV·페이셜 리그를 에이전트와 사용자가 자연어 지시로 수정/보정할 수 있는 인터랙티브 편집 파이프라인 구축 (기록 전용).
