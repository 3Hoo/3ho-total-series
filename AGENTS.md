# 3ho-total-series (`Total` Series E2E Production Hub & Monorepo)

## 목표
[제작과 연구의 판단 기준](DIRECTION.md)

- **목적**: 여러 게임 팀이 상용 게임 납품 수준(ZZZ급)의 3D 에셋·모션·픽셀 아트·VFX를 쉽고 빠르고 저렴하게 만들 수 있도록 스킬과 도구를 제공한다. 고성능 에이전트가 제작을 주도하는 환경을 기본으로 한다.
- **[제작 코어](skills/COMMON.md#공용-규칙)**: 짧은 의뢰를 받으면 에이전트가 권리와 기존 자료를 확인한다. 모든 매체의 본제작 전에 최종 렌더 품질·스타일의 전체 및 파츠별 기준 원화를 갖춘다. 히어로는 파츠별 다방향·근접 뷰, 캐릭터·생물은 중립 A/T 포즈, 시간 기반 효과는 기준 영상·레이어별 시간축을 준비한다.
- **[파츠별 제작표](skills/COMMON.md#파츠별-제작표)**: 2D·3D 모두 메시나 레이어를 만들기 전 디자인 단위별로 원화·작화와 코드의 역할·판정 기준을 정한다. 고유한 선·표정·문양·키포즈는 그리거나 생성·편집하고, 반복·변환·조립·검증은 코드를 우선한다. 원화에서 실제 적용처까지 확인하기 전에 양산하지 않는다.
- **[정량 검증과 수정](skills/COMMON.md#1-정량-검증과-수정-루프)**: 전체와 파츠의 오차를 고정 조건에서 OpenCV 등으로 측정하고, 원인을 수정해 다시 측정한다. VLM 단독 판정과 전체 평균을 근거로 한 국소 결함 묵인을 금한다. 텍스트·화면 주석을 버전·뷰·시간에 연결하고 비대상 영역의 보존을 검증한다.
- **공유 범위**: [공통 규칙](skills/COMMON.md)으로 초기 디자인·프로젝트 아트 기준·분할과 검수 루프를 공유한다. 제작 중 드러난 판단 오류는 [레시피](recipes/README.md)에, 반복되는 정밀 작업과 게임 규칙 위반은 실물 비교 후 도구에 반영한다. 사람이 조절할 값과 반드시 지킬 규칙을 구분한다.
- **[Artist Controls](skills/COMMON.md#artist-controls)**: 원화와 검증 루프가 우선이다. 전체 배율뿐 아니라 디자인을 바꿀 세부 항목을 독립 조절하고, 재작업 비용이 커질 미결 선택만 대표안으로 확인한다. 명시적으로 위임된 범위는 자체 비교하며 인계 전에 기본값·변경 범위·원상복구·수작업 보존을 검증한다.
- **실행 경계**: 각 특화 도구에 독립 준비·실행·검증·실패 시 대안을 문서화한다. [Scout](skills/total-scout/SKILL.md)로 버전·사용권·실행을 재확인하고 해당 경로만 갱신한다.
- **도구 선택**: 로컬 전문 모델은 추가 결제를 줄이거나 품질·작업 효율을 높일 때 활용한다. 외부 유료 API는 필수로 요구하지 않으며 사용자 정책이 허용할 때만 쓴다.
- **성과 기준**: 같은 납품 품질에서 새 에셋의 제작·수정·인계까지 드는 총비용과 시간을 비교한다. 에이전트 사용량과 추가 결제액을 구분하고, 설치·재시도·후처리 및 사람의 개입에 든 시간도 포함한다. 자체 솔버 수, 단위 테스트 통과, 기존 쇼케이스 재현만으로 [제작 파이프라인](docs/dev/total-series-roadmap/3d-pipeline-flow.md) 전체의 완성을 선언하지 않는다.

## 스테이지 아키텍처와 언어 선택
- **에이전트·Unreal Canvas → Python API/CLI → 공용 네이티브 코어·전문 도구** 순으로 연결한다. 각 스테이지는 독립 실행·재실행·교체할 수 있어야 한다. 앞 단계의 특정 생성기를 요구하지 않고, 적합한 외부 결과가 있으면 해당 공정을 건너뛴다. 예를 들어 Stage 4는 Stage 3을 거치지 않은 GLB와 외부 맵도 받는다.

| 기술 | 기본 책임 |
|---|---|
| Rust | 신규 공용 네이티브 코어의 기본 언어. `total-core`의 단일 GLB 로더·메시 표현부터 도입하고, 좌표·위상·UV 처리와 병렬 기하 연산은 실측 병목부터 순차 이전한다. |
| 모던 C++23 | Unreal 네이티브 연동, 검증된 C/C++ 전문 라이브러리 연결, 성능·기능상 이점이 확인된 연산에 쓴다. 엔진 내부는 해당 툴체인의 지원 표준을 따른다. |
| Python | 에이전트용 API·CLI, 단계 조합, Blender·ComfyUI·Canvas·AI 추론 연동, 실험·자동 검수에 쓴다. 직접 호출과 요청 파일은 같은 실행 경로를 사용한다. |
| GPU 셰이더·컴퓨트 | 실시간 재질 프리뷰와 대량 병렬 처리에 쓴다. 계산 가속 효과는 업로드·읽기 비용까지 포함해 판단한다. |

- 같은 기능을 언어별로 중복 구현하지 않는다. Python에서는 얇은 바인딩(예: PyO3)이나 독립 CLI로 호출한다. **라이선스상 격리가 필요한 도구는 프로세스 경계를 유지한다.**
- [스테이지 간 교환](docs/decisions/20261217-stage-centric-packages-and-legacy-model-archive.md)과 Canvas 검수는 표준 GLB가 기본이다. 편집 원본(Raw Asset)은 **3D = `.blend`**, **픽셀아트 = `.aseprite`**(가시 아트 레이어 + 숨김 `_Height`/`_PartID`/`_Emit`/`_Normal3D` 메타 레이어·태그·슬라이스, `packages/total-pixel` MIT `aseprite-py` 네이티브 IO)로 보존하고 FBX·OBJ·USD는 필요한 입력 변환과 Unreal 최종 임포트 경로에서 에셋 성격에 따라 선택 사용한다. 원위상 정보는 선택적으로 보존하되 GLB만으로 소실된 쿼드·심 연결을 추측하거나 무손실을 주장하지 않는다. 폐기한 부위별 스키마를 호환 계층으로 되살리지 않는다.

## 오픈소스 재사용과 직접 구현의 기준
1. **먼저 비교한다.** 새 기법이나 구조가 필요하면 논문과 실제 구현을 조사한다. 후보의 라이선스·전이 의존성·빌드 가능성을 확인하고, 같은 적격 실물과 조건에서 품질·실행 시간·RAM/VRAM을 비교한다. 하단 **전역 아키텍처 및 품질 불변식 (필수 게이트)** 을 통과하지 못한 후보는 채택하지 않는다.
2. **충족하면 재사용한다.** 범용 파싱, 레이 교차, UV 전개, 접선 계산, 이미지 처리, 베이킹은 검증된 구현을 우선한다. 입출력만 다르면 얇은 어댑터로 연결한다. 특정 라이브러리 이름이나 언어 선호만으로 채택하지 않는다.
3. **부족한 부분만 직접 만든다.** 스테이지 공통 계약, 파츠·소켓·슬롯 보존, 아티스트 제어, 품질 판정 등 프로젝트 고유 요구와 실측으로 확인된 기능·품질·성능 격차에 집중한다. 채택·기각 근거와 비교 결과는 해당 기능의 구현 명세에 남긴다.

## 제작 우선순위와 비목표
- **최우선**: 개발 대화를 모르는 에이전트도 짧은 의뢰와 프로젝트 자료에서 출발해 고품질 3D 에셋을 효율적으로 제작·조립·수정할 수 있도록 [3D 스킬](skills/total-3d/SKILL.md)과 지원 도구(ComfyUI 포함)를 함께 검증한다. 개별 에셋은 이 경로를 시험하는 실물이다. 사례 전용 스크립트로만 성공했다면 공용 경로는 미검증이다.
- **작업 단위**: [제작물별 로드맵](docs/dev/total-series-roadmap/handoff.md)에서 한 점을 고르고, 핵심 질문·비교 조건·보존할 부분·인계 기준을 정한다. 납품 가능 여부와 기법·공용 도구의 채택 여부를 따로 기록한다. 제작물의 스타일과 사례는 해당 프로젝트에 남긴다.
- **먼저 증명할 것**: 서로 다른 유형의 새 실물 에셋(캐릭터·하드서피스·하이브리드·건축/환경·자연물·외부 제작 모델)으로 입력 → 공정 선택 → 결과 비교 → 피드백에 따른 부분 수정 → 검수·인계까지 연결한다. 예를 들어 파츠 제작은 형상·위상·UV·텍스처·재질을 거쳐 검수 1까지 확인한다. 검증한 에셋·경로와 미검증 범위를 구분한다.
- **최적화할 것**: 같은 품질에서 최초 실행과 반복 수정 시간을 측정한다. 파일 I/O·데이터 복사·외부 프로세스 기동을 포함해 병목을 찾고, 이미 네이티브로 실행되는 NumPy·Numba·OpenCV·GPU 연산을 언어 통일 목적으로 전면 재작성하지 않는다.
- **필수 안전장치**: 원본을 보호하고 사용권·출처, 자동 계산한 해시, 재현에 필요한 설정을 기록한다. 실패한 결과는 다음 단계에 넘기지 않는다.
- **비목표**: 후보 비교와 채택 이력은 Canvas에서 관리한다. 사용자에게 해시 수기 입력을 요구하거나 솔버마다 버전 폴더 생성·원본 전체 복제·과도한 매니페스트 참조 체인·복잡한 저장 트랜잭션·롤백·마이그레이션을 강제하지 않는다.

## 리포지토리 구조 및 탐색 등급 (Tier 1 / Tier 2 / Tier 3)
- **Tier 1 — 현행 프로덕션 스킬 · 공용 코어 · 솔버 모듈 (적극 개발·검증 대상)**:
  - `skills/`: **메인 파이프라인 스킬(`total-3d`, `total-pixel`[`packages/total-pixel` 네이티브 코어 + 선택 `pixel-composer/` 어댑터])** 과 공용 규약(`COMMON.md`, 프로젝트 루트 `ART.md` 템플릿 `ART_TEMPLATE.md`), 교체 가능한 지원·특화 스킬(`total-comfy`, 선택 시각화 보드 `total-board`[내장 `canvas/`], `total-vfx`, `total-scout`, `animation-12-law`, `blender-ucupaint-texturing`), 선택 보조 스크립트(`shared/`). 각 메인 스킬의 `SKILL.md`는 실행 흐름과 요소별 레시피 선택표, `README.md`는 전체 Mermaid와 단계별 모듈 목록의 정본이다. 단계 ID·분기·상호 링크를 맞추되 상세 목록을 복제하지 않는다. 프로젝트별 아트 스타일과 세션 연속성은 이 리포가 아니라 각 게임 프로젝트 리포 루트의 `ART.md`에서 관리한다. 개인 에이전트 연결은 `scripts/link_skills.ps1` / `scripts/link_skills.sh`로 수행한다.
  - `recipes/`: 매체·요소별 제작 판단과 검수의 정본. 메인 스킬의 `SKILL.md`에만 요소별 선택표를 두고 `README.md`는 그 표로 연결한다. 해당 파츠에 필요한 기법만 읽고, 명령·설치는 선택한 도구에서 확인한다.
  - `packages/`: **스테이지 중심 범용 솔버 패키지** (전 에셋·임의 표준 GLB 대상 — 특정 모델 스키마 비의존, 각각 독립 교체 가능):
    - `packages/total-core/`: 모듈 간 공용 정준 좌표계, 가변 짝수 `owner/mate` 접합 소켓(`neck` `N >= 8` 기본 `16v`, `scalp`, `SOCKET_*`), 무개인경로 해석기(`total_core/paths.py`), Rust GLB 로더·FK·IK, 범용 기하·UV 처리.
    - `packages/total-retopo/`: Stage 2 형상별 리토포·감면(OpenClare 프로세스 격리·Blender 5개 프로파일, VLM 가이드, 소켓 칼라).
    - `packages/total-texture/`·`packages/total-material/`: Stage 3 범용 가이드·역투영·그래디언트·데칼·합성, Stage 4 범용 파츠 재질 정의·경량 UE 동등 프리뷰(`total_preview`)·조립/PCG 룩 보정과 UE 레시피 인계.
    - `packages/total-lowpoly/`: 공용 GLB 로더를 쓰는 손맵 표면 검사(알파 모드·샘플러·텍셀 밀도). 제작법은 `recipes/3d/lowpoly-handpainted.md`에 둔다.
    - `packages/total-motion/`: Stage 8 클립·출처 검증·FK/IK·리타겟·SOMA 교환·인비트위닝·스킨/접지 점검·게임 인계. 특정 부위 스키마에 의존하지 않는다.
    - `packages/total-pixel/`: 픽셀아트·HD-2D 코어(`FrameSet`, `ProjectionSpec`/`PixelStyleSpec`, Post-Deform DX `-Y`/GL `+Y` 노말, `cardinal16`/`blob47` 오토타일, 9-Slice, `ModularRig2D`/RotSprite, **MIT Pixel Composer 60f→30f VFX 브리지(`pxc_bridge.py`)** + 무설치 GPU GLSL 330(`moderngl`) 노이즈/슬래시, 격리 Blender 5.2 적격 `.glb` 3D-to-Pixel G-Buffer, **네이티브 MIT `.aseprite` Raw Asset IO**, `video.py` MP4/GIF 출력, 선택 MIT 어댑터, `check_hd2d`/리뷰 보드).
- **Tier 2 — 설치 보조**: `scripts/`의 개인 환경 연결 도구. 외부 연결 시 원본 리포의 읽기 권한과 상대 링크를 확인한다.
- **Tier 3 — 읽기 전용 선행 연구 · 레거시 부위별 아카이브 및 런타임 산출물 (임의 탐색·수정·스키마 결합 금지)**:
  - `research/legacy-models/{total-head,total-body,total-prop}/`: 초기 부위별 E2E 검증 아카이브다. 핵심 기법(`FaceSDF`, `BakeForge`, UE5 54본·18채널 표정, `ue59_verify`, 순수 `.glb` 픽스처)을 스테이지 `packages/`로 선별 이식할 때만 읽기 전용으로 참고하며, `packages/` 코어나 CLI가 이곳을 `import`하거나 `total.head`/`total.prop`/`total.body` `asset.json`·`bindings.json` 스키마에 결합되어서는 안 된다.
  - `research/{character-topo,face-head,rig-graph-head}/`: 초기 아키텍처 탐색 및 공개 데이터셋 실사 기록이다. 과거 근거 대조가 필요할 때만 읽기 전용으로 열람하며 신규 기능을 추가하지 않는다.
  - `.local/`, `**/data/raw/`, `**/runs/`, `**/target/`: 로컬 런타임 정션, 대용량 원본 데이터, 로컬 실험 산출물, Rust 빌드 캐시다. Git 추적에서 제외한다.

## 빌드와 검증
- 설치·테스트는 [빠른 실행](README.md#빠른-실행-및-검증)과 해당 패키지의 안내를 따른다. 공용 코어 변경 시 해당 패키지에서 `cargo fmt --check`와 `cargo test`를 확인하고, Python 바인딩을 다시 빌드한 환경에서 영향받는 테스트를 실행한다. 수정 범위 밖의 일괄 포맷은 피한다.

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
