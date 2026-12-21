# 3ho-total-series (`Total` Series E2E Production Hub & Monorepo)

## 목표
- 외부 유료 3D API에 종속되지 않고 로컬 환경(필요 시 선택 API 커넥터 병행)에서 상용 게임(젠레스 존 제로, ZZZ급) 납품 기준의 가동 미드폴리 3D 에셋·경량 머티리얼 프리뷰·리깅·모션·픽셀/VFX까지 엔드투엔드로 생산하는 **`Total` 시리즈 프로덕션 스킬(`skills/total-*`)과 스테이지별 범용 솔버 패키지(`packages/total-core`, `packages/total-texture`, `packages/total-material`, `packages/total-retopo`, `packages/total-motion`)** 를 단일 허브에서 개발·검증한다.
- **최상위 완료 기준은 에이전트와 아티스트가 새 컨셉이나 외부 에셋으로 납품 품질을 얼마나 빠르게 달성하는가다.** 자체 솔버 수, 단위 테스트 통과, 기존 쇼케이스 재현만으로 [제작 파이프라인](docs/dev/total-series-roadmap/3d-pipeline-flow.md) 전체의 완성을 선언하지 않는다.

## 스테이지 아키텍처와 언어 선택
- **에이전트·Unreal Canvas → Python API/CLI → 공용 네이티브 코어·전문 도구** 순으로 연결한다. 각 스테이지는 독립 실행·재실행·교체할 수 있어야 한다. 앞 단계의 특정 생성기를 요구하지 않고, 적합한 외부 결과가 있으면 해당 공정을 건너뛴다. 예를 들어 Stage 4는 Stage 3을 거치지 않은 GLB와 외부 맵도 받는다.

| 기술 | 기본 책임 |
|---|---|
| Rust | 신규 공용 네이티브 코어의 기본 언어. `total-core`의 단일 GLB 로더·메시 표현부터 도입하고, 좌표·위상·UV 처리와 병렬 기하 연산은 실측 병목부터 순차 이전한다. |
| 모던 C++23 | Unreal 네이티브 연동, 검증된 C/C++ 전문 라이브러리 연결, 성능·기능상 이점이 확인된 연산에 쓴다. 엔진 내부는 해당 툴체인의 지원 표준을 따른다. |
| Python | 에이전트용 API·CLI, 단계 조합, Blender·ComfyUI·Canvas·AI 추론 연동, 실험·자동 검수에 쓴다. 직접 호출과 요청 파일은 같은 실행 경로를 사용한다. |
| GPU 셰이더·컴퓨트 | 실시간 재질 프리뷰와 대량 병렬 처리에 쓴다. 계산 가속 효과는 업로드·읽기 비용까지 포함해 판단한다. |

- 같은 기능을 언어별로 중복 구현하지 않는다. Python에서는 얇은 바인딩(예: PyO3)이나 독립 CLI로 호출한다. **라이선스상 격리가 필요한 도구는 프로세스 경계를 유지한다.**
- [스테이지 간 교환](docs/decisions/20261217-stage-centric-packages-and-legacy-model-archive.md)과 Canvas 검수는 표준 GLB가 기본이다. Blender 편집 원본은 `.blend`로 보존하고 FBX·OBJ·USD는 필요한 입력 변환과 Unreal 최종 임포트 경로에서 에셋 성격에 따라 선택 사용한다. 원위상 정보는 선택적으로 보존하되 GLB만으로 소실된 쿼드·심 연결을 추측하거나 무손실을 주장하지 않는다. 폐기한 부위별 스키마를 호환 계층으로 되살리지 않는다.

## 오픈소스 재사용과 직접 구현의 기준
1. **먼저 비교한다.** 새 기법이나 구조가 필요하면 논문과 실제 구현을 조사한다. 후보의 라이선스·전이 의존성·빌드 가능성을 확인하고, 같은 적격 실물과 조건에서 품질·실행 시간·RAM/VRAM을 비교한다. 하단 **전역 아키텍처 및 품질 불변식 (필수 게이트)** 을 통과하지 못한 후보는 채택하지 않는다.
2. **충족하면 재사용한다.** 범용 파싱, 레이 교차, UV 전개, 접선 계산, 이미지 처리, 베이킹은 검증된 구현을 우선한다. 입출력만 다르면 얇은 어댑터로 연결한다. 특정 라이브러리 이름이나 언어 선호만으로 채택하지 않는다.
3. **부족한 부분만 직접 만든다.** 스테이지 공통 계약, 파츠·소켓·슬롯 보존, 아티스트 제어, 품질 판정 등 프로젝트 고유 요구와 실측으로 확인된 기능·품질·성능 격차에 집중한다. 채택·기각 근거와 비교 결과는 해당 기능의 구현 명세에 남긴다.

## 제작 우선순위와 비목표
- **먼저 증명할 것**: 서로 다른 유형의 새 실물 에셋(캐릭터·하드서피스·하이브리드·건축/환경·자연물·외부 제작 모델)으로 입력 → 공정 선택 → 결과 비교 → 피드백에 따른 부분 수정 → 검수·인계까지 연결한다. 예를 들어 파츠 제작은 형상·위상·UV·텍스처·재질을 거쳐 검수 1까지 확인한다. 검증한 에셋·경로와 미검증 범위를 구분한다.
- **최적화할 것**: 같은 품질에서 최초 실행과 반복 수정 시간을 측정한다. 파일 I/O·데이터 복사·외부 프로세스 기동을 포함해 병목을 찾고, 이미 네이티브로 실행되는 NumPy·Numba·OpenCV·GPU 연산을 언어 통일 목적으로 전면 재작성하지 않는다.
- **필수 안전장치**: 원본을 보호하고 사용권·출처, 자동 계산한 해시, 재현에 필요한 설정을 기록한다. 실패한 결과는 다음 단계에 넘기지 않는다.
- **비목표**: 후보 비교와 채택 이력은 Canvas에서 관리한다. 사용자에게 해시 수기 입력을 요구하거나 솔버마다 버전 폴더 생성·원본 전체 복제·과도한 매니페스트 참조 체인·복잡한 저장 트랜잭션·롤백·마이그레이션을 강제하지 않는다.

## 리포지토리 구조 및 탐색 등급 (Tier 1 / Tier 3)
- **Tier 1 — 현행 프로덕션 스킬 · 공용 코어 · 솔버 모듈 (적극 개발·검증 대상)**:
  - `skills/`: **메인 파이프라인 스킬(`total-3d`, `total-pixel`[내장 `pixel-composer/` 포함])** 과 공용 규약(`COMMON.md`, 프로젝트 루트 `ART.md` 템플릿 `ART_TEMPLATE.md`), 교체 가능한 지원·특화 스킬(`total-comfy`, 선택 시각화 보드 `total-board`[내장 `canvas/`], `total-vfx`, `total-scout`, `animation-12-law`, `blender-ucupaint-texturing`), 선택 보조 스크립트(`shared/`). 각 메인 스킬은 **`skills/<skill>/README.md`(파이프라인 Mermaid 정본 + 단계별 모듈 목록)와 `SKILL.md`(실행 흐름 + 모듈 목록)를 항상 양방향 싱크**한다. 프로젝트별 아트 스타일과 세션 연속성은 이 리포가 아니라 각 게임 프로젝트 리포 루트의 `ART.md`에서 관리한다. 개인 에이전트 연결은 `scripts/link_skills.ps1` / `scripts/link_skills.sh`로 수행한다.
  - `packages/`: **스테이지 중심 범용 솔버 패키지** (전 에셋·임의 표준 GLB 대상 — 특정 모델 스키마 비의존, 각각 독립 교체 가능):
    - `packages/total-core/`: 모듈 간 공용 정준 좌표계, 가변 짝수 `owner/mate` 접합 소켓(`neck` `N >= 8` 기본 `16v`, `scalp`, `SOCKET_*`), 무개인경로 해석기(`total_core/paths.py`), Rust GLB 로더·FK·IK, 범용 기하·UV 처리.
    - `packages/total-retopo/`: Stage 2 형상별 리토포·감면(OpenClare 프로세스 격리·Blender 5개 프로파일, VLM 가이드, 소켓 칼라).
    - `packages/total-texture/`·`packages/total-material/`: Stage 3 범용 가이드·역투영·그래디언트·데칼·합성, Stage 4 범용 파츠 재질 정의·경량 UE 동등 프리뷰(`total_preview`)·조립/PCG 룩 보정과 UE 레시피 인계.
    - `packages/total-motion/`: Stage 8 클립·출처 검증·FK/IK·리타겟·SOMA 교환·인비트위닝·스킨/접지 점검·게임 인계. 특정 부위 스키마에 의존하지 않는다.
- **Tier 3 — 읽기 전용 선행 연구 · 레거시 부위별 아카이브 및 런타임 산출물 (임의 탐색·수정·스키마 결합 금지)**:
  - `research/legacy-models/{total-head,total-body,total-prop}/`: 초기 부위별 E2E 검증 아카이브다. 핵심 기법(`FaceSDF`, `BakeForge`, UE5 54본·18채널 표정, `ue59_verify`, 순수 `.glb` 픽스처)을 스테이지 `packages/`로 선별 이식할 때만 읽기 전용으로 참고하며, `packages/` 코어나 CLI가 이곳을 `import`하거나 `total.head`/`total.prop`/`total.body` `asset.json`·`bindings.json` 스키마에 결합되어서는 안 된다.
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
3. **상용 라이선스 게이트**
   - 프로덕션 경로와 학습 데이터는 `MIT`, `Apache-2.0`, `BSD`, `CC0`, 또는 프로세스 격리된 `GPL-3.0`(OpenClare CLI, Blender 헤드리스 스크립트)만 허용한다.
   - `Hunyuan3D` 계열(한국 지역 제외), `NoAI`, 비상용(`NC`), 공식 MMD, `AGPL`, 평가 전용 `BONES` 샘플 데이터는 제외한다.
   - [MotionBricks 예외(OQ-05)](docs/dev/total-series-roadmap/functional-spec.md)는 NVIDIA Open Model Agreement를 준수하고 출처·해시를 검증한 공식 SOMA 가중치의 로컬 추론에만 적용한다.
   - [Kimodo 예외(OQ-07)](docs/dev/total-series-roadmap/functional-spec.md)는 공식 Kimodo-SOMA-RP-v1.2와 기본 LLM2Vec 인코더의 Meta-Llama-3-8B-Instruct 가중치에 한해 각 약관·접근 권한과 출처·해시를 확인한 뒤 로컬 추론만 허용한다.
   - 프로젝트 예외는 외부 약관 동의나 접근 승인을 대신하지 않는다. 두 예외 모두 학습·가중치 재배포·BONES 평가 샘플 및 파생 클립은 포함하지 않는다.
4. **무개인경로 이식성 불변식**: 추적되는 모든 코드·테스트·쇼케이스 JSON·문서·스킬에 개인 절대 경로(사용자명·드라이브 문자·로컬 설치 경로)나 리포 경계를 벗어나는 개인 상대 경로를 남기지 않는다. 외부 런타임과 참조 자산은 `total_core.paths` 및 표준 환경변수(`BLENDER_BIN`, `UE_ROOT`, `COMFY_URL`, `COMFYUI_DIR`, `TOTAL_REFS_DIR`, `AGENT_SKILLS_DIR`) 또는 gitignored `.local/`로만 해석한다.
5. **스테이지 패키지 범용 입력 불변식**: 모든 Tier 1 `packages/total-*` 패키지는 `asset.json`/`bindings.json`이 없는 임의의 표준 `.glb`(Stage 2 리토포/코드 모델링 직후의 무텍스처·멀티 머티리얼 슬롯 메시 포함)를 1급 입력으로 처리해야 한다. 코어 로더·계약·CLI에 `total.head.*` / `total.prop.*` / `total.body.*` 스키마나 파츠명 화이트리스트를 하드코딩하지 않는다.

## 학습 및 실행 환경
- **로컬 워크스테이션**: Windows 11 + RTX 5070 Ti (16GB VRAM) + 32GB RAM + Blender 5.2 + Rust 1.94+ + MSVC C++23(VS 2022) / CMake 3.29+
- **원격 GPU 서버**: Linux + RTX 3090 (24GB VRAM) + 32GB RAM (로컬과 직접 네트워크 비연결, 1회 최대 12시간 세션)

## 연동 리포지토리 생태계 (3단 구조)
- **메인 E2E 허브 (본 리포)**: `3Hoo/3ho-total-series` (`skills/total-*` + `packages/` + `docs/`)
- **런타임 플러그인 위성 리포 2종 (자동 설치·선택 컴패니언)**:
  - ComfyUI 커스텀 노드 (`P-H3` 시트 분할, `UltraTexFit`, `MoCapAnything3Ho`): `3Hoo/3HoComfyCustomNodes` (`skills/total-comfy/nodes.txt`로 최신 자동 설치)
  - Blender 뷰포트 대화형 리토포 애드온 (`modular_retopo`, `stroke_retopo`): `3Hoo/3ho-blender-extensions` (수동 뷰포트 작업 시 선택 설치)
- **개인 에이전트 설정**: `3Hoo/3ho-pi-settings` (`scripts/link_skills.ps1`로 본 리포의 `skills/total-*` 연결)
