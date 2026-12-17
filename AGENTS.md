# 3ho-total-series (`Total` Series E2E Production Hub & Monorepo)

## 목표
- 외부 유료 3D API에 종속되지 않고 로컬 환경(필요 시 선택 API 커넥터 병행)에서 상용 게임(젠레스 존 제로, ZZZ급) 납품 기준의 가동 미드폴리 3D 에셋·경량 머티리얼 프리뷰·리깅·모션·픽셀/VFX까지 엔드투엔드로 생산하는 **`Total` 시리즈 프로덕션 스킬(`skills/total-*`)과 헤드리스 기하·베이킹·리깅·모션 솔버(`TotalHead`, `TotalBody`, `TotalCloth`, `TotalProp`, `TotalMaterial`, `TotalMotion`)** 를 단일 허브에서 개발·검증한다.
- 새로운 기법이나 구조가 필요할 때는 논문과 실제 구현 코드를 먼저 탐색·실측한 뒤 설계에 반영한다.

## 리포지토리 구조 및 탐색 등급 (Tier 1 / Tier 3)
- **Tier 1 — 현행 프로덕션 스킬 · 공용 코어 · 솔버 모듈 (적극 개발·검증 대상)**:
  - `skills/`: 매체 공통 제작 이력·검수·게임 적용 관리(`total-board`, 공용 Unreal Canvas 무상태 내장 Script 노드 템플릿 `skills/total-board/canvas/`), 1계층 매체 라우터 및 워크플로 스킬(`total-3d`, `total-pixel`[내장 `pixel-composer/` 포함], `total-vfx`, `total-comfy`), 공용 검수·환경 탐지 스크립트(`skills/shared/`). 개인 에이전트 연결은 `scripts/link_skills.ps1` / `scripts/link_skills.sh`로 수행한다.
  - `packages/total-core/`: 모듈 간 공용 정준 좌표계, 가변 짝수 `owner/mate` 접합 소켓(`neck` `N >= 8` 기본 `16v`, `scalp`, `SOCKET_*`), 무개인경로 해석기(`total_core/paths.py`), Safe Rust `port-quadloom`, 범용 리토포·UV 브리지 공용 패키지.
  - `packages/total-texture/`·`packages/total-material/`: Stage 3 전사·합성, Stage 4 파츠 재질 정의, 조립·PCG 룩 보정과 UE 인계. 자동 검수 시트는 TotalMaterial 내부 백엔드이며 검수 화면은 Unreal Canvas를 쓴다.
  - `models/total-<module>/`: 부위·도메인별 생성 모듈(`total-head`, `total-prop`, `total-body`, 후속 `total-cloth`, `total-motion`). 작업 전 해당 모듈의 `AGENTS.md`(존재 시)와 루트 `docs/dev/INDEX.md`를 먼저 확인한다.
- **Tier 3 — 읽기 전용 선행 연구 보관소 및 런타임 산출물 (임의 탐색·수정 금지)**:
  - `research/{character-topo,face-head,rig-graph-head}/`: 초기 아키텍처 탐색 및 공개 데이터셋 실사 기록이다. 과거 근거 대조가 필요할 때만 읽기 전용으로 열람하며 신규 기능을 추가하지 않는다.
  - `.local/`, `**/data/raw/`, `**/runs/`, `**/target/`: 로컬 런타임 정션, 대용량 원본 데이터, 로컬 실험 산출물, Rust 빌드 캐시다. Git 추적에서 제외한다.

## 문서 역할 경계
- `README.md`: 사람용 3분 온보딩·실행·테스트 사용 설명서(과거 히스토리·진행 로그 누적 금지).
- `docs/learn/`: 시스템 전체 구조와 런타임 흐름을 시각화한 Zero-build C4 HTML 학습 청사진.
- `docs/decisions/`: 모노레포 전역 아키텍처 결정 기록(Nygard 4필드 포맷 + `INDEX.md`).
- `docs/dev/`: 진행 현황, 다음 세션 착수 Handoff, 수용 기준 및 작업 단위 명세(`docs/dev/INDEX.md` 진입).

## 전역 아키텍처 및 품질 불변식 (필수 게이트)
1. **3D 제작 품질 하한선**: 캐릭터·에셋의 최소 기준은 **상용 게임에 납품 가능한 젠레스 존 제로(ZZZ)급 조형·토폴로지·조립 완성도**다. 구·원통·평면 등 기본 도형을 대충 변형한 메시, 임시 대역, 장난감 수준 테스트 씬을 제작하거나 3D 검증·스모크·벤치마크·데모에 사용하는 것은 전면 금지한다(과거 대역 코드는 폐기 취급하며 재실행·증거 인용 금지). 적격 에셋과 용도별 사용권이 확인되기 전에는 3D 검증을 시작하지 않는다.
2. **정준 좌표계 및 파츠 분리**: 모든 3D 모듈은 Blender 정준 좌표계(`+Z` 상단, `-Y` 정면, `+X` 해부학적 좌측, `[-1, 1]³` 정규화 + 실척 메타데이터)를 공유하며, 안구·속눈썹·구강·헤어·의상·무기를 단일 덩어리 메시로 병합하지 않는다.
3. **상용 라이선스 게이트**: 프로덕션 경로와 학습 데이터는 `MIT`, `Apache-2.0`, `BSD`, `CC0`, 또는 프로세스 격리된 `GPL-3.0`(`quadloom.exe` CLI, Blender 헤드리스 스크립트)만 허용한다. `Hunyuan3D` 계열(한국 지역 제외), `NoAI`, 비상용(`NC`), 공식 MMD, `AGPL`, 평가 전용 `BONES` 샘플 데이터는 제외한다. [MotionBricks 예외(OQ-05)](docs/dev/total-series-roadmap/functional-spec.md)는 NVIDIA Open Model Agreement를 준수하고 출처·해시를 검증한 공식 SOMA 가중치의 로컬 추론에만 적용한다. 학습·가중치 재배포·BONES 평가 샘플 및 파생 클립은 예외에 포함하지 않는다.
4. **무개인경로 이식성 불변식**: 추적되는 모든 코드·테스트·쇼케이스 JSON·문서·스킬에 개인 절대 경로(사용자명·드라이브 문자·로컬 설치 경로)나 리포 경계를 벗어나는 개인 상대 경로를 남기지 않는다. 외부 런타임과 참조 자산은 `total_core.paths` 및 표준 환경변수(`BLENDER_BIN`, `UE_ROOT`, `COMFY_URL`, `COMFYUI_DIR`, `TOTAL_REFS_DIR`, `AGENT_SKILLS_DIR`) 또는 gitignored `.local/`로만 해석한다.

## 학습 및 실행 환경
- **로컬 워크스테이션**: Windows 11 + RTX 5070 Ti (16GB VRAM) + 32GB RAM + Blender 5.2 + Rust 1.94+
- **원격 GPU 서버**: Linux + RTX 3090 (24GB VRAM) + 32GB RAM (로컬과 직접 네트워크 비연결, 1회 최대 12시간 세션)

## 연동 리포지토리 생태계 (3단 구조)
- **메인 E2E 허브 (본 리포)**: `3Hoo/3ho-total-series` (`skills/total-*` + `packages/` + `models/` + `docs/`)
- **런타임 플러그인 위성 리포 2종 (자동 설치·선택 컴패니언)**:
  - ComfyUI 커스텀 노드 (`P-H3` 시트 분할, `UltraTexFit`, `MoCapAnything3Ho`): `3Hoo/3HoComfyCustomNodes` (`skills/total-comfy/nodes.txt`로 최신 자동 설치)
  - Blender 뷰포트 대화형 리토포 애드온 (`modular_retopo`, `stroke_retopo`): `3Hoo/3ho-blender-extensions` (수동 뷰포트 작업 시 선택 설치)
- **개인 에이전트 설정**: `3Hoo/3ho-pi-settings` (`scripts/link_skills.ps1`로 본 리포의 `skills/total-*` 연결)
