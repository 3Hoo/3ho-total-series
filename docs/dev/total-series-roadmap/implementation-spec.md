# 3ho-total-series — 전체 마일스톤 구현 계획

> 상태: in-progress | 최종 갱신: 2026-12-28 | 기획: [functional-spec.md](functional-spec.md) · E2E 흐름도: [3d-pipeline-flow.md](3d-pipeline-flow.md)

## 접근
[전체 진행 지도](handoff.md)의 최우선 과제는 통합 제작 스킬과 3D 지원 도구가 새 세션에서 실제로 작동하게 하는 것이다. 기술별 마일스톤과 개별 에셋 납품은 별도로 판정한다.

### Total의 구조와 책임
| 계층 | 책임 |
|---|---|
| 제작과 검수 | 매체별 스킬이 디자인·분할·검수를 공유하고 필요한 공정을 선택한다. Canvas는 후보 비교와 사람 검수를 지원한다. |
| 요소별 기법 | 메인 스킬의 요소별 표에서 해당 레시피로 이동한다. 레시피는 제작·복귀 기준을, 도구는 독립 실행법을 관리한다. |
| 공용 코어와 스테이지 패키지 | TotalCore는 좌표·소켓·경로를 공유한다. Stage별 범용 패키지(`packages/total-retopo`, `total-texture`, `total-material`, `total-motion`)는 특정 부위 스키마가 아니라 임의 GLB와 선택적 선언형 프로파일로 동작한다. (기존 `total-{head,body,prop}`은 `research/legacy-models/` Tier 3로 격리) |
| 교체 가능한 방법과 실행 도구 | OpenClare·Cycles·ModernGL·MotionBricks 등은 개별 방법이다. Blender·Unreal·ComfyUI와 선택 API를 직접 사용할 수도 있다. |

목표는 독립 CLI·API를 조합하는 E2E 프리셋이다. 예를 들어 기존 GLB와 맵을 바로 프리뷰하거나 같은 GLB에 데칼만 합성한 뒤 다시 프리뷰한다. 컨셉부터 검수까지의 분기와 생략 조건은 [실행 카드](3d-pipeline-flow.md)를 따른다.

## 기준 코드 지도
- 공용 코어와 경로 해석: [TotalCore](../../../packages/total-core/README.md)의 GLB 로더·기하·소켓·UV·FK·IK와 `total_core.paths`. Stage 2는 [TotalRetopo](../../../packages/total-retopo/README.md)에서 처리한다.
- 제작 진입: [Total](../../../skills/total/SKILL.md)과 [게임 리포 작업 공간](../../../skills/README.md#게임-프로젝트의-작업-공간). 매체별 기술 참조는 `skills/total/references/`, 양식은 `skills/total/templates/`, 공용 진단은 `skills/shared/`, 도구별 실행은 각 패키지나 독립 스킬에서 관리한다.
- 에이전트 스킬 링크 스크립트: `scripts/{link_skills.ps1,link_skills.sh}`.
- 초기 부위별 검증 아카이브 (Tier 3 `research/legacy-models/`, 읽기 전용):
  - `research/legacy-models/total-head/` (`T5` 졸업, UE 5.9 4/4 케이스 `verified`, [세부 명세](../../../research/legacy-models/total-head/docs/dev/e2e-training/implementation-spec.md))
  - `research/legacy-models/total-prop/` (`T2` 완료, CC0 3종 PBR+가동 검증)
  - `research/legacy-models/total-body/` (`T3` 완료, 가변 짝수 `N >= 8` 소켓 + 6/7파츠 전신 조립 + UE 5.9 3종 `verified`)
- 런타임 플러그인 위성 리포(외부 유지): `3Hoo/3HoComfyCustomNodes`(`skills/total-comfy/nodes.txt` 등록 최신 자동 설치), `3Hoo/3ho-blender-extensions`.

### 기존 기술 기준과 후속 후보
아래는 경로별 참고 기법이다. 권리와 현재 구현을 확인하고 [공정별 선택 기준](3d-pipeline-flow.md)에 따라 생략한다. 적격 기존 베이스나 직접 만든 게임 메시를 쓰면 하이폴리 생성·리토포를 건너뛸 수 있다. 학습과 전용 생성 모델은 선행 조건이 아니다.

#### 1. High / Mid-Poly 지오메트리 생성 (3D 형상)
- **Stage 0–1 (하이폴리)**: 정렬 원화에서 [직접 조형·생성 초벌·베이스 피팅](../../../recipes/3d/highpoly.md)을 선택하고 국소 구조와 표면을 완성한다. 4뷰 추론·체적 복구·생성형 정제는 각각 선택이다. [반복 연산](../../../skills/total-3d/modules/highpoly.md)만 공용화하며 파츠별 단면·대응점·보호 영역은 프로젝트에 둔다.
- **Stage 2 (무마스터 미드폴리 리토폴로지)**:
  - *히어로·가동 파츠*: 마스터 위상 재사용 없이 얼굴·관절 루프와 소켓, 두께 심, 크리즈를 정한다. 분리 실행한 OpenClare의 결과는 올쿼드·소켓·변형 기준을 별도로 검사하고 필요시 직접 보정한다.
  - *정적 배경·LOD 트랙*: 헤드리스 Blender `Planar + Collapse Decimate` 다중 LOD.
  - *3D 구조선 예측 신경망 (Teacher 증류)*: 게이트 통과 산출물을 Teacher로 경량 3D 구조선·소켓 예측기(`~0.2s`) 학습.

#### 2. UV / Texture / Material (`BakeForge` · `UltraTex` · Unreal 우선 기준)
- **자동 심 코너 UV**: 쿼드·삼각형 공용(`K ∈ {3, 4}`) 자동 심 절개 + Blender 5.2 LSCM + 볼록화 + `STRtree` 0-오버랩 패킹.
- **Stage 3 PBR/NPR 텍스처 & `BakeForge` 베이킹**:
  - `BakeForge`(High→Mid/Low 파츠 격리 Cycles / `LODTailor-Bake-Forger` 베이킹)로 `BaseColor`, `Tangent Normal`, `AO`, `Metallic`, `Roughness`, `ORM` 생성. `UltraTex` 생성 분기(`FLUX.2 Klein base 9B`)는 상용 허가 게이트 뒤로 격리.
  - NPR 아니메 트랙은 `Standard` 뷰, 타원체 Custom Normal, Embree `FaceSDF_Map` + `ILM_Mask_Map` + 1D Ramp/Curve Atlas + `NPR_OutlineNormal` 생성.

#### 3. 리깅과 픽셀 제작
- 오토리깅: Head 표정 18채널과 `HairGen_*`, 강체 소품 단일 root 100% Rigid, 유기체·크리처 SkinTokens(`use_skeleton=false`, 인간형 ue5, 비인간형 articulated).
- 픽셀: MOSS·Krea2, See-Through 23+ 레이어는 사용권 게이트 후 검토한다. Aseprite와 Pixel Composer의 FrameSet 교환은 Nearest 기준으로 비교한다.

## 건드릴 곳 (Wave 1)
| 작업 | 신규 소유 경로 | 검증 기준 |
|---|---|---|
| [공통 입력](../total-texture/tasks/T10.md) | `packages/total-core/` | AC-13: GLB 단독·다중 표면·좌표·UV |
| [T11 파츠 재질·조립 룩](../total-material/handoff.md) | `packages/total-material/` | AC-10: 실물 멀티라이트 시트·UE 레시피·Canvas |
| [T14 Stage 3 전사](../total-texture/handoff.md) | `packages/total-texture/` | AC-04·12: 맵 품질·가림·심·데칼과 프리뷰 인계 |
| [T12 모션 1단계](../total-motion/handoff.md) | `packages/total-motion/` | AC-11 생성·양방향 IK·관통·UE 재생과 제어 데이터 전달 |

### T10 허브 통합 변경 범위 (완료)
| 파일/모듈 | 무엇을 | 왜 |
|---|---|---|
| `.gitignore`, `packages/total-core/total_core/paths.py`, `packages/total-core/total_core/__init__.py` | `.local/` 무시 규칙 및 환경변수+리포 상대 공용 경로 해석기 추가 | AC-09 (전 리포 무개인경로 이식성) |
| `skills/{total,total-board,total-3d,total-pixel,total-vfx,total-comfy,shared}`, `skills/total-board/canvas/`, `scripts/link_skills.{ps1,sh}` | 스킬 허브 통합, `total-board` 및 공용 Unreal Canvas 내장 Script 템플릿 3종, `total-comfy` 개명, `pixel-composer` 내장, `3HoComfyCustomNodes` 자동 설치 | AC-09 (단일 허브 통합 및 감독 UX) |
| `packages/`, `models/{total-head,total-prop,total-body}/`, `models/*/showcase/*.json`, `research/rig-graph-head/` | 모든 개인 절대/상대 경로를 `total_core.paths`/리포 상대 경로로 치환 및 `total-head` `asset.json` SHA-256 재동기화 | AC-09 (코드·JSON·문서 개인 경로 0건) |
| `AGENTS.md`, `README.md`, `models/*/README.md`, `docs/decisions/`, `docs/dev/total-series-roadmap/`, `docs/learn/index.html` | 3단 생태계, `T10`~`T13` 마일스톤, 전역 ADR 및 C4 학습 청사진 동기화 | `3ho-docs-spec` + `3ho-docs-wrapup` |

## 건드리지 않을 곳 (경계)
- 외부 개인 설정 리포(`3ho-pi-settings`)의 워킹트리 파일(본 리포의 `scripts/link_skills.ps1`로 사용자가 원할 때 링크 전환).
- `models/total-head/showcase/*/*.{glb,blend,png}` 및 `models/total-body/showcase/*/*.{glb,blend,png}` 바이너리 에셋 본체(`glb_sha256`/`blend_sha256` 보존).
- `research/` 선행 연구 및 `research/legacy-models/` Tier 3 아카이브(스냅샷·쇼케이스 바이너리 포함). Wave 1은 원본 파일을 수정하지 않으며, `packages/` 코어에 레거시 스키마를 재결합하지 않는다.

## 리스크 / 롤백
모듈 사이에서 해시·파츠·슬롯·좌표·시간축이 어긋나면 다음 공정으로 보내지 않는다. 원본과 이전 승인 버전을 보존하고 실패한 버전만 격리한다. 공용 로더와 스테이지 CLI는 변경 대상이다. 아카이브의 일괄 CLI는 수정하지 않는다.

## 검증 계획
- Wave 1: 아래 마일스톤의 기능별 검증 계획과 As-built를 대조한다. 개별 테스트 통과를 에디터·Canvas 실증으로 간주하지 않는다. Blender·UE 라이브 검증은 순차 실행한다.

### 제작 경쟁력 비교 실험

**[Moonwake 조수 나침등 비교 결과](../production-benchmark/tasks/T1.md) · 첫 실험 완료.** [제작 방향](../../../DIRECTION.md)에 따라 두 질문을 분리한다. 같은 고성능 에이전트가 Total을 쓸 때 더 좋은 결과를 내거나 같은 품질에 더 적은 비용으로 도달하는가? 그 차이가 다른 에이전트와 에셋에서도 유지되는가? 기존 마일스톤의 통과 조건을 대체하지 않는다.

[최초 비교 조건과 판정 방법](../production-benchmark/implementation-spec.md#첫-과제와-한도)은 종료한 실험에 한한다. 아래 실물 제작에는 두 조건의 경쟁, 세션 수와 시간 제한을 적용하지 않는다.

### 새 세션에서 제작 흐름 검증

- **입력**: 짧은 의뢰, 게임 프로젝트의 아트 기준, 허용된 원본·공용 자산, 사용 가능한 스킬과 도구만 제공한다. 개발 대화·비공개 정답·특정 제작법을 적은 상세 지시서·이전 제작자의 임시 스크립트는 주지 않는다. 참고 견본과 승인된 재사용 자산을 구분한다.
- **관찰**: 에이전트가 필요한 기준을 스스로 구체화하고 파츠별 재사용·직접 조형·절차 생성·ComfyUI 중 방법을 고르는지 본다. 같은 실물에서 가동·교체·재질 경계를 유지한 조립, 게임 크기 대조, 국소 수정과 재임포트까지 추적한다. 실제 엔진 미검증은 그대로 남긴다. 분해 직후와 파츠 수정 직후 각각 대화 없는 세션에서 `ART.md → handoff.md → part.md`로 다음 행동과 보호 영역을 찾고 실물의 최신 상태를 대조하는지 확인한다.
- **도구 판정**: ComfyUI는 적합한 실제 파츠가 있을 때 워크플로 하나를 골라 입력부터 결과 파일과 조립까지 확인한다. 노드 조회, 모델 준비, 실행, 출력 품질, 사용권을 구분한다. 불필요한 공정을 생략해도 제작은 성공할 수 있지만 실행하지 않은 도구가 검증되는 것은 아니다.
- **개선 순서**: 추가 설명·탐색·재시도·수작업이 필요했던 지점과 시간을 기록한다. 판단이 부족하면 스킬을, 동일 정밀 작업이 반복되면 기존 도구나 얇은 호출 경로를 고친다. 같은 막힘을 새 세션에서 다시 확인한다. 전체 비교 기준은 AC-15 (제작물별 검증과 인계)를 따른다.

#### ComfyUI 혼합 제작 전 확인

- 로컬 `main`에 감사 브랜치 `c24e89d`를 병합했다(`c4aabff`). [실행기](../../../skills/total-comfy/run_workflow.py)의 업로드 없는 `--check-nodes`와 SkinTokens 주소형 결과 수집을 모두 보존했다.
- [Total Comfy](../../../skills/total-comfy/SKILL.md) 테스트 32개·하위 검사 26개와 별도 실행기 모의 서버 테스트가 통과했다. Qwen 프롬프트, SQuadGen·SkinTokens 입력 및 출력 처리와 시작 인자의 업로드 한도(기본 1024 MB, 명시값 우선)를 확인했다. 세 모델의 실추론이나 대용량 전송을 다시 시험한 것은 아니다.
- 워크플로마다 [Linux 검수 기록](../../../skills/total-comfy/references/validation.md)의 실패 조건과 대상 환경의 노드·모델·입력·사용권을 확인한다. 노드 조회와 실제 실행은 별개다. 로컬 생성부터 UE 조립까지 확인한 사례는 [T21 청음기](tasks/T21.md)다.

### 제작물별 검증 계획

[회중시계](tasks/T18.md)는 선행 실증이다. 새 세션에서 처음부터 제작할 첫 대상은 **[유리병](#t19-연금술-유리병)**이며, 다음 대상은 [마도서](#t20-살아-움직이는-마도서)다. 소품별 실험을 전부 끝내는 것보다 새 세션에서 제작 흐름을 검증하는 일이 우선이다. 비교안이 나빠도 원인과 채택 근거가 남으면 유효한 결과다.

1. **준비**: 짧은 의뢰에서 게임 카메라·크기, 핵심 특징, 금지할 표현, 예산과 수정할 부분을 정한다. 프로젝트의 `ART.md`에서 공통 렌더 기준과 이번 제작 집단·지역·용도에 해당하는 사례만 읽는다. 승인된 에셋에서 무엇을 가져올 수 있는지와 사용권을 따로 확인한다.
2. **제작**: 전체·파츠별 최종 원화나 영상과 정량 비교 조건을 고정하고 편집 원본을 보존한다. 같은 원본에서 대조 사본을 만들어 지오메트리·재질·조명·카메라·재생 속도 중 시험할 변수만 바꾼다. 함께 바뀐 조건은 명시한다. 각 소품마다 처음부터 두 벌을 만들 필요는 없다.
3. **검수**: 실제 화면 크기와 확대 컷, 밝고 어두운 배경, 정속 영상과 결함 프레임을 짝짓는다. 원본·내보낸 파일 재임포트·UE 라이브 결과를 구분한다. 조명이나 배경이 다르면 기능 확인에만 사용한다. 미감과 기술 중 하나라도 미달이면 납품 보류다.
4. **인계**: 최초 통과본을 새 세션에 넘겨 한 부분만 수정한다. 편집 원본·GLB·맵·엔진 경로·재현 설정·출처와 자동 해시, 보호 영역의 전후 대조를 남긴다. 작업물과 프로젝트 취향은 에셋 프로젝트에, 검증 범위와 재사용 판단은 해당 작업 문서에 남긴다.
5. **결산**: 의뢰 구체화·설치·제작·검수·인계·수정별 경과 시간, 사람 개입, 에이전트 사용량, 추가 결제, GPU 점유, 실패·재시도를 분리한다. 공용 도구를 처음 만드는 비용과 다음 에셋에 적용하는 비용도 나눈다. 확인할 수 없으면 미측정, 건너뛰면 미실행이다.

| 관찰한 문제 | 첫 대응 | 공용화 판단 |
|---|---|---|
| 미감·형태 판단이 흔들린다 | 승인·반려 사례와 이유를 함께 보여 준다 | 프로젝트 취향은 프로젝트에만 기록한다. 여러 팀에서 재현한 판단법은 스킬에 남긴다. |
| 같은 정밀 작업을 반복한다 | Blender 기본 기능과 기존 스크립트를 먼저 사용한다 | 반복 비용이나 납품 차단이 확인되면 최소 호출 단위부터 만든다. 다른 에셋에서 절감과 품질을 다시 확인한다. |
| 계산이 느리다 | 호출·복사·I/O를 포함해 병목을 잰다 | 기존 네이티브 구현과 비교해 이득이 있을 때만 Rust 등으로 옮긴다. MCP 교체와 연산 개선은 별개다. |
| 새 세션에서 수정할 수 없다 | 누락된 원본·기준·실행 절차를 찾는다 | 같은 입력으로 재검증한다. 이전 대화나 임시 우회가 필요하면 공용 경로는 미검증이다. |

세 점을 마치면 공통 재질을 **그대로 재사용 / 변형 사용 / 사용 안 함**으로 구별하고, 준비 비용을 어느 작업에서 회수했는지 본다. 구조가 다른 세 점의 총시간 차이를 기술의 인과 효과로 보지 않는다. 이득이 불명확하면 같은 원본의 변경 과제만 재비교한다. 추가 생산, Niagara 독립 레이어 검증, 크리처·캐릭터 확장은 결과에 따라 선택한다.

### 기반 회귀 검사
- **개인 경로 0건 감사**: 전체 추적·신규 텍스트 파일 대상 정규식 스캔(드라이브 문자, 개인 계정명/로컬 폴더, 개인 에이전트 홈 경로, 절대 파일 URI) `0`건 확인.
- **Rust + 패키지 통합 테스트**: `cargo test` (공용 코어) + `pytest` (`packages/total-core/tests`, `packages/total-texture/tests`, `packages/total-material/tests`). *(레거시 부위별 아카이브 테스트는 `research/legacy-models/` 참조)*
- **이관 스킬 테스트**: `skills/shared/test_{probe_env,review_sheet}.py`, `skills/total-3d/scripts/test_scripts.py`, `skills/total-comfy/test_{run_workflow,describe_workflow,install_nodes,install_models}.py` 전량 통과.
- **문서·청사진**: `check_links.py` 전원 `OK` + `docs/learn/index.html` 헤드리스 브라우저 PNG 스크린샷 시각 검수.

## 작업 분할
로드맵의 T 번호는 시리즈 마일스톤이다. 기능 폴더의 번호와는 별개다. 예를 들어 로드맵 T20 (마도서)과 TotalMotion T20 (제자리 멀리뛰기)은 다른 작업이다. 교차 참조에는 기능명과 작업 제목을 붙인다.

### 개발·리뷰 배정
일반 구현은 Codex GPT-6.2 Sol(xhigh), 복잡한 설계·수치 문제·고난도 디버깅은 Codex GPT-6.3 Astra(medium/high)를 우선한다. 코드 리뷰는 구현과 분리한 Claude 세션에서 수행한다. 문서 가독성 검토는 코드 리뷰를 대체하지 않는다.

<!-- task:T18:start -->
### T18: 기계식 마법 회중시계
상태: in-progress
- 목표: AC-15 (제작물별 검증과 인계). 얇은 황동 베젤의 하이라이트를 유지하는 가장 단순한 제작법을 고른다.
- 범위: [회중시계 실행 계약](tasks/T18.md). 노멀·베벨·삼각화 방향을 분리해 대조하고, 장식 띠 한 줄을 다음 에셋에서 시험할 수 있게 남긴다. [장식 띠 연구 후보](tasks/T18.md#연구-후보-같은-장식을-무엇으로-표현할까)는 디테일 제작과 실시간 표시를 분리한다.
- 실증: [UE 가동과 각인 비교](tasks/T18.md#간조의-시계--기준-실물과-장식-띠-비교)에서 수식 기반 노멀맵을 기준본에 적용했다. 가동부 검증과 미감 승인, 공용 패키지 수락은 별개다.
- 수락: 게임 크기에서 시각과 마력 신호가 구분되고 뚜껑과 바늘이 간섭 없이 움직인다. UE 확인과 장식 띠만 바꾼 새 세션의 인계 검증, 미감 확인이 필요하다. T16 (렌더링 비용)에는 측정한 범위만 인계한다.
<!-- task:T18:end -->

<!-- task:T19:start -->
### T19: 연금술 유리병
상태: in-progress · [첫 실물과 독립 검수](tasks/T19.md) 완료. 4개 FBX와 UE 조립은 새 세션에서 제작했고 정지 GLB는 허브에서 보완했다. 기울임 연출과 시계와의 시각적 일관성은 긍정 평가를 받았다. 인벤토리 가독성은 승인됐다. 다른 세션이 액색·수위를 수정하고 GLB를 직접 제출했다. [수정본 재임포트와 UE 재로딩](tasks/T19.md#독립-수정-검증--호박빛-조류)은 통과했고 미감 판정은 남아 있다.
- 목표: AC-15 (제작물별 검증과 인계). 유리·액체 경계와 내부 빛에 실제 투명도가 필요한 화면 조건을 찾는다.
- 준비: [새 세션 검증](#새-세션에서-제작-흐름-검증)에 쓸 의뢰와 허용 자료를 고정한다. T18 (회중시계)의 트림은 승인본이 아닌 선택적 비교 견본이다. 시계 납품이나 후속 연구 완료를 기다리지 않는다.
- 비교: 같은 병과 액면에서 불투명 모사와 투명 재질을 대조한 뒤 발광만 켜고 끈다. 밝고 어두운 배경·겹침·기울임에서 경계 소실, 정렬 오류와 UE GPU 시간을 본다. 병 입구의 금속 띠는 기존 트림과 전용 매핑의 이음새·밉 번짐·추가 작업 시간을 따로 비교한다.
- 수락: 사용자가 액면·병의 두께감·마력 중심을 구별한다. 새 세션은 내용물만 교체하고 유리·마개·공용 시트와 시계 외관을 보존한다. 거리별 재질 선택 근거와 재사용 비용을 남긴다.
<!-- task:T19:end -->

<!-- task:T20:start -->
### T20: 살아 움직이는 마도서
상태: in-progress · [Pelagos 검토본과 UE 재생 대조](tasks/T20.md). 마도서의 외형·시리즈 통일성·리듬은 검수를 통과했고 C(휨과 모서리 후행)를 채택했다. [독립 세션의 후행 수정](tasks/T20.md#독립-세션의-후행-수정)과 UE 재로딩을 확인했다. C+는 시험용 사본이다. GPU 변형 비용과 최소 제어 수는 미검증이다.
- 목표: AC-15 (제작물별 검증과 인계). 펼침의 무게와 페이지의 후행 동작에 필요한 최소 제어를 정한다.
- 선행: T19 (유리병)까지의 공용 재질과 변형 허용 범위. 금속 모서리는 공유 후보, 종이와 가죽은 고유 표현으로 비교한다.
- 비교: 같은 타이밍의 강체 묶음과 휘어지는 책장을 먼저 비교하고 정점 마스크 기반의 후행 움직임을 별도로 더한다. 정속·감속 영상, 앵커 이탈·교차·루프 이음, UE 변형 비용과 제어 수를 함께 본다.
- 수락: 사용자가 펼침·멈칫·복귀 리듬을 확인한다. 새 세션은 책장 후행만 수정하고 표지 피벗·이벤트·공유 재질을 보존한다. 세 점을 한 화면에서 비교해 공용화할 도구와 작업별로 남길 요령을 구분한다.
<!-- task:T20:end -->

<!-- task:T21:start -->
### T21: 나선 소라 청음기
상태: in-progress · [Nacre 복원·조립 비교](tasks/T21.md). 소라만 바꿔 Blender와 UE에서 확인했다. 직접 조형 A를 추천하며 미감 승인은 대기 중이다. [CUDA 13 정제 비교](tasks/T21.md#cuda-13-정제-경로-비교)는 원시 출력까지 확인했다.

- 질문: 단일 이미지로 복원한 유기적 파츠가 고정된 장치의 결합부와 실루엣을 유지하는가?
- 비교: 원본 렌더로 초벌 3종을 생성한다. [직접 조형과 초벌 3종](tasks/T21.md#초벌-4종과-정제-효과-분리)의 축 가공 전 면 수를 맞추고 조립 뒤 입구·측면·뒷면과 축 노출을 대조한다. 정제로 되살아난 형상은 감면 전에도 별도 검수한다.
- 판정: 형상과 색 전사 결함을 분리한다. 장치와 교차가 없어도 의도한 결합이 깨지면 최종 대체품으로 채택하지 않는다. 단일 사례로 생성 경로 전체를 기각하거나 비용 절감을 선언하지 않는다.
<!-- task:T21:end -->

<!-- task:T22:start -->
### T22: 제작 경로 분리와 단검 실증
상태: in-progress · [구조와 실물 비교](tasks/T22.md) · Windows·WSL 외부 연결과 단검 3단계 LOD를 확인했다. 정적 메시 진단은 선택 사항이다. 베이크 미감과 기술 비용은 별도 검토한다.
- 목표: AC-16 (제작법 선택과 갱신)과 AC-15 (제작물별 검증과 인계).
- 순서: 원본 리포와 외부 연결에서 3D·픽셀 경로 확인 → 단검의 천·밧줄·금속·코등이·조립·엔진 비교 → 검증된 기법과 도구만 선별한다.
- 기준: 기존 편집본 보호, 같은 시점의 비교와 변경 비용, 설치·점검 경계, 독립 미감 검수. 새 도구나 모델의 채택은 필수 결과가 아니다.
<!-- task:T22:end -->

<!-- task:T23:start -->
### T23: Artist Controls — 미감 선택과 조절
상태: done · [공용 단계와 매체별 분기](tasks/T23.md) · 지침 도입과 독립 세션의 상황별 판단 검증 범위다.
- 목표: AC-17 (미감 선택과 조절). 단계마다 일괄 승인하거나 마지막에만 확인하는 대신, 미결 선택의 수정 비용이 급증하기 전에 대표안을 비교한다.
- 범위: [공통 규칙](../../../skills/total/SKILL.md#artist-controls), 프로젝트 기록 양식, 3D·픽셀 실행 지침과 흐름도. 기존 도구와 원본에서 조정하고 별도 UI·승인 서버를 요구하지 않는다.
- 검증: 스킬·단계도 일치, 선택·보류·위임·복원 상황의 독립 판독. 실제 에셋을 이용한 사용자 조작과 재작업 절감은 별도로 검증한다.
<!-- task:T23:end -->

<!-- task:T24:start -->
### T24: 공용 제작 코어와 저폴리 캐릭터 대조
상태: in-progress · [정량 측정과 실증 범위](tasks/T24.md). 원화 준비·정량 검증은 공통 규칙이며 개별 에셋의 채택과 별개다.
- 목표: AC-18 (최종 원화와 정량 검증), AC-17 (미감 선택과 조절). [제작 코어](../../../skills/total/SKILL.md#공용-규칙)와 전 매체 진입 지침을 맞춘다.
- 구현: [고정 좌표 PNG 비교](../../../skills/shared/reference_diff.py)는 측정만 한다. 프로젝트가 허용 오차·영역·시간축을 결정한다. 캐릭터 전용 추출·피팅 코드는 프로젝트에 둔다.
- 제작 경계: [파츠별 제작표](../../../skills/total/SKILL.md#파츠별-제작표)와 [작화 적용 시험](../../../recipes/artwork-transfer.md)을 3D·픽셀 제작에 연결한다. 고유 작화와 절차 입력을 분리하고 새 디자인 단위와 메시·셀의 실제 대응을 확인한다.
- 인계: [세 문서의 역할과 인계 시험](../../../skills/total/SKILL.md#대화-없이-이어받는-제작-명세)을 [시계 예시](../../../skills/total/examples/low-tide.md)로 설명한다. 승인받은 결정, 제안, 이전 실측을 구분하며 현재 단계에 필요한 근거만 채운다.
- 사용자 확인: [제작 절차](../../../skills/total/SKILL.md#캐릭터와-프롭의-필수-사용자-확인)와 양식에 계획·중립 제작용 원화 전 세트·파츠별 승인 대상을 분리한다. 재개 시 실제 승인 범위와 버전을 대조한다. [새 의뢰와 수정 시나리오](tasks/T24.md#사용자-확인-시나리오)의 실물 완주는 미검증이다.
- 검증: 배달원·고블린·Ink의 국소 측정 한계와 원화 적용 누락을 구분했다. 새 절차의 3D 재작업·독립 2D 실물과 영상 시간축은 미검증이다.
<!-- task:T24:end -->

후속 후보: 게임별 레이어·장비 규칙을 내장한 캐릭터 조정 도구. 로우폴리·애니메 3D, 2~3등신과 256px 이상 픽셀을 각각 실물로 검증한다. 자동 초벌, 부위별 반복 수정, 사람의 직접 조절과 장비 교체 후 보존을 비교한다. AnyHair는 사용권·실행 검토 전 후보에 한정한다.

<!-- task:T1:start -->
### T1: `packages/total-core` 공용 기하·소켓 코어 승격
상태: done (커밋 `d2229fd`)
- 목표: AC-01, AC-02, AC-03
- 범위: `packages/total-core/vendor/port_quadloom/` 승격, `total_core/{__init__,sockets,port_quad,geometry,uv_unwrap}.py` 구현, `total-head` 위임 리팩터링, 단위 테스트
- acceptance: `cargo test` + 통합 `pytest` 무회귀 통과
- 선행: 없음
- 사람 확인 필요: 아니오
- plan: [tasks/T1.md](tasks/T1.md)
<!-- task:T1:end -->

<!-- task:T2:start -->
### T2: `models/total-prop` — 하드서피스·유기체·가동 소품 E2E 파이프라인 구축
상태: done (커밋 `d2229fd`)
- 목표: AC-01, AC-03, AC-04, AC-05, AC-08
- 범위: `models/total-prop/` 패키지, CLI/E2E 평가, CC0 3종(`jrpg_chest`, `barramundi`, `rock_07`) 쇼케이스 및 pytest 스위트
- acceptance: CC0 3종 E2E 전 게이트 통과 + 통합 `pytest` 통과
- 선행: T1
- 사람 확인 필요: 아니오
- plan: [tasks/T2.md](tasks/T2.md)
<!-- task:T2:end -->

<!-- task:T5:start -->
### T5: `TotalHead` 18채널 표정 · 3모드 분리 `Hair` · 단일 CLI · Unreal Engine 5.9 라이브 마감
상태: done (커밋 `2c4ad46` · UE 5.9 4종 13/13 게이트 통과)
- 목표: AC-04, AC-05, AC-06
- 범위: 18채널 표정, `scalp` 3모드 분리 `Hair`, `allow_meshlib=False` 단일 CLI, UE 5.9 D3D12+MCP 라이브 검증
- acceptance: 다중 캐릭터·3모드 `Hair` E2E + UE 5.9 3종 시트 시각 검수 + `interrogate` PASS
- 선행: T1
- 사람 확인 필요: 완료
- plan: [tasks/T5.md](tasks/T5.md)
<!-- task:T5:end -->

<!-- task:T3:start -->
### T3: `models/total-body` — 가변 짝수 소켓(`N >= 8`, 기본 `16v`) · 관절 거싯 올쿼드 바디 & 전신 조립
상태: done (커밋 `652aca0` · UE 5.9 3종 `verified` · 14차 `interrogate` PASS)
- 목표: AC-01, AC-03, AC-04, AC-05, AC-08
- 범위: 가변 짝수 소켓 일반화 + `models/total-body` 클린룸 스컬프트·관절 거싯·비웹핑 손발가락·9-영역 UV·NPR/PBR 베이킹·54본 UE5 스키닝·6/7파츠 전신 조립 & UE 5.9 라이브 검증
- acceptance: 5종 쇼케이스 전원 PASS, `cargo test` `426/426`, 통합 `pytest` `284/284`
- 선행: T1, T5
- 사람 확인 필요: 완료
- plan: [tasks/T3.md](tasks/T3.md)
<!-- task:T3:end -->

<!-- task:T10:start -->
### T10: `skills/total-*` 단일 허브 통합 · Unreal Canvas 스테이지 템플릿 · 전 리포 개인 경로 제로화
상태: done (커밋 `d662696` · `69b781b` 푸시 완료)
- 목표: AC-09 (단일 허브 통합 & 개인 경로 0건 이식성)
- 범위: `skills/{total-board,total-3d,total-pixel,total-vfx,total-comfy,shared}` 이관·개명(`comfyui-workflows` → `total-comfy`, `pixel-composer`를 `total-pixel/pixel-composer/`로 내장), `3Hoo/3HoComfyCustomNodes` 최신 자동 설치(`nodes.txt`), Unreal Canvas 공용 Script 노드 템플릿 3종(`skills/total-board/canvas/`), `packages/total-core/total_core/paths.py` 신설 및 전 리포 개인 경로 0건 치환, 마스터 로드맵·ADR·C4 청사진 갱신
- acceptance: 개인 경로 정규식 감사 `0`건 + `cargo test` + 4패키지 통합 `pytest` + `skills/` `pytest`(`44+6`) + `check_links.py` `OK` + `docs/learn/index.html` 스크린샷 검수
- 선행: T3
- 사람 확인 필요: 완료
- plan: [tasks/T10.md](tasks/T10.md)
<!-- task:T10:end -->

<!-- task:T11:start -->
### T11: TotalMaterial — 파츠 재질 정의와 조립 룩 보정
상태: done (범용화 90ba351)
- 공동 수락: AC-13 (범용 GLB 인계). 선택한 외부 맵과 슬롯별 재질이 프리뷰부터 조립 레시피까지 일치해야 한다.
- 선행: T10 허브 통합. [기능 진행 지도](../total-material/handoff.md) · [구현·검증 계획](../total-material/implementation-spec.md)
- 통합 수락: AC-10 (재질): Prop·Head·Body 파츠 시트와 레시피 2초 미만, 원본 불변·배치 격리, Canvas 대조. 정상 실행 및 [실앱 실패 전파](../total-material/tasks/T5.md) 통과.
<!-- task:T11:end -->

<!-- task:T14:start -->
### T14: TotalTexture — Stage 3 멀티뷰 전사·합성
상태: done (범용화 90ba351)
- 공동 수락: AC-13 (범용 GLB 인계). 무텍스처 실물에서 슬롯·UV를 선택해 전사·복원·그래디언트·데칼을 검증한다.
- 선행: T10 허브 통합. [기능 진행 지도](../total-texture/handoff.md) · [구현·검증 계획](../total-texture/implementation-spec.md)
- 통합 수락: AC-12 (전사·합성)·AC-04 (맵 품질): Head·Prop에서 심·가림 결함 0건과 Stage 4 인계.
<!-- task:T14:end -->

<!-- task:T12:start -->
### T12: TotalMotion 1단계 — 키포즈 생성과 양방향 리타겟
상태: in-progress
- 선행: T10 허브 통합과 T3 전신 조립. [기능 진행 지도](../total-motion/handoff.md) · [구현·검증 계획](../total-motion/implementation-spec.md)
- 통합 수락: AC-11 (생성·양방향 IK). 기존 GLB 재사용과 실제 SOMA 생성, 54본 왕복·충돌 0건, UE 5.9 재생과 게임 제어 데이터 전달을 확인한다. 제작과 런타임 조합은 별도 판정한다.
<!-- task:T12:end -->

<!-- task:T4:start -->
### T4: 의상 프로파일 — 열린 재단선(Hem) & 양면 두께 심 의상·장구류
상태: pending
- 목표: AC-01, AC-03, AC-05
- 범위: 변형 의상(`soft_garment`) 및 강체 장구(`rigid_armor_acc`) 2모드 — 열린 재단선 띠 + 양면 분리 심 + 주름 방향에 맞춘 올쿼드 + 바디 스킨 전달 및 2차 물리 본 체인
- acceptance: 양면 두께 자기교차 0건, 바디 결합 포즈 관통 0건, `quad_fraction = 1.0`
- 선행: T1, T3
- 사람 확인 필요: 아니오
- plan: `tasks/T4.md` (착수 시 작성)
<!-- task:T4:end -->

<!-- task:T8:start -->
### T8: TotalMotion 2단계 — 동작 제작·보정
상태: in-progress
- 실증: [크리처 도약·착지](../total-motion/tasks/T13.md)는 사용자 검수를 통과했다. [보행 중 통신 버튼 조작](../total-motion/tasks/T14.md)은 보행 재사용·손가락 연출을 검수했다. [Kimodo 편집 왕복](../total-motion/tasks/T19.md)은 실제 동작과 편집 제약을 구분한다. MoCapAnything V2는 [인간형](../total-motion/tasks/T11.md)과 [사족보행](../total-motion/tasks/T12.md) 실증 실패로 제외한다.
- 목표: AC-07 (모션 제작)
- 범위: 특수·과격 동작과 크리처는 VLM 키잉·Control Rig·시뮬레이션을 조합한다. 재사용·직접 키잉·기계 구속·Kimodo·실사 RGBMoCap은 구간별로 선택한다. VideoGen은 목표·참고 영상 제작에 독립적으로 쓴다.
- 현재 실증: [제자리 멀리뛰기](../total-motion/tasks/T20.md)에서 에디터 베이크 왕복을 확인했다. 공용 경로와 게임 런타임은 미검증이다. 착지면에 맞춘 실시간 발·골반 조절은 T15 게임 통합의 일부를 선행 대조하며 전체 성능 검증과 구분한다.
- 수락: 영상 기반 직접 키잉을 추출기 없이 검증한다. 특수·과격 동작과 크리처는 키잉만 한 결과, 절차 제어를 더한 결과, 시뮬레이션까지 적용한 결과를 비교한다. 별도로 실사 추출, VLM 스트립 비평과 보정, 전 프레임 충돌 0건, 접지·루프·이벤트 보존을 대조한다.
- 선행: T12 모션 기반. 사람 확인 필요: OQ-02 실사 상용 백엔드와 경로별 사용권.
- plan: [TotalMotion 구현 계획](../total-motion/implementation-spec.md)
<!-- task:T8:end -->

<!-- task:T15:start -->
### T15: TotalMotion 3단계 — 게임 애니메이션 통합
상태: pending
- 목표: AC-14 (게임 조합)
- 범위: Unreal UAF·Chooser·Pose Search, 레이어 마스크·가산·덮어쓰기, Mover와 루트 이동·워핑, Control Rig·물리를 연결한다.
- 수락: UE 실플레이에서 단독·혼합·보정 해제 결과, 전환·이벤트·접지·관통, 이중 이동 방지, 애니메이션 시간과 메모리 예산을 확인한다.
- 선행: T12 모션 기반과 T8 제작 결과. 사람 확인 필요: 대상 기기·부하·성능 예산 확정.
- plan: [TotalMotion 구현 계획](../total-motion/implementation-spec.md)
<!-- task:T15:end -->

<!-- task:T16:start -->
### T16: TotalCore 렌더링 비용 분석
상태: pending
- 목표: 삼각형 수만으로 최적화를 판정하지 않는다. 편집 정점, 파일 정점, 렌더링 속성 조합 수와 UE 빌드 후 정점을 구분한다.
- 범위: 정적·스켈레탈 메시의 LOD별 삼각형 수, UV·노멀·접선·색상·스킨 가중치에 따른 정점 분리, 본 영향 수, 재질·섹션 수와 예상 드로 콜, 정점·인덱스 버퍼 예상 메모리. 원위상 정보가 없으면 원본 정점 수를 추정하지 않는다.
- 수락: 같은 적격 실물·LOD·셰이딩·빌드 설정에서 GLB와 FBX를 비교한다. 속성 추가 순서와 허용 오차를 명시하고 추정치와 UE 실측치(정점 수·버퍼 크기·드로 콜)의 차이를 설명한다. 최적화 전후 외형과 변형 품질을 함께 검수한다.
- 기준 사례: Moss Crown은 편집 정점 9,900개, 위치+UV 12,138개, 노멀 포함 52,276개(GLB)·52,110개(FBX)였다. Blender의 속성별 고유 조합 수이지 UE 실측치가 아니다.
- 선행: 공용 기하 입력과 적격 실물. T12 모션 기반의 선행 조건이 아니다. GLB·FBX 변환은 Blender를 사용하며 별도 네이티브 FBX 파서는 실측 필요성이 있을 때만 재검토한다.
- 계획: 착수 시 구현 범위와 검증용 UE 프로젝트를 확정한다.
<!-- task:T16:end -->

<!-- task:T17:start -->
### T17: TotalRig 리깅과 변형 품질
상태: pending
- 목표: [검수 4](3d-pipeline-flow.md)에서 골격·웨이트·변형 품질을 판정한다. TotalMotion의 클립과 FK·IK 검증으로 스키닝 품질을 대신하지 않는다.
- 범위: 독립 `packages/total-rig` 후보. 기존 적격 리그를 우선 재사용한다. 골격 피팅과 스키닝을 구분하고 SkinTokens 초벌, 직접 제작, 문제 영역 부분 교정을 비교한다. 도구·가중치별 사용권과 실제 지원 조합을 먼저 확인한다.
- 수락: 같은 실물과 ROM으로 가슴·광배의 팔 가중치 누출, 관절 중심, 부피·표면 늘어남, 관통과 파츠 심을 교정 전후 비교한다. 정상 근육 변화까지 억제하지 않는다. 웨이트로 부족한 경우만 보정 셰이프를 평가한다.
- 첫 사례: [TotalMotion 체형 전환](../total-motion/tasks/T5.md)에서 두 원본 리그 모두 팔을 들면 몸통이 부푼다. 동일 체형의 원본과 전환 결과를 대조한다. 몸통 형상은 사람이 판정한다. B 리그의 골반·허벅지는 [69개 렌더 정점의 교정 실험](../total-motion/tasks/T6.md)에서 교차가 없어졌지만 기존 ROM의 표면 변위가 최대 24.24 mm여서 변형 품질을 별도로 평가한다.
- 계획: 착수 시 기능 명세와 실행 작업을 구체화한다. T12를 중단하거나 기존 리그를 덮어쓰지 않는다.
<!-- task:T17:end -->

<!-- task:T6:start -->
### T6: `Total` 시리즈 3D 구조선·패치·소켓 예측 신경망 학습 (원격 GPU)
상태: pending (원격 GPU 세션 승인 대기)
- 목표: AC-01, AC-03
- 범위: 게이트 통과 `TotalHead`/`TotalProp`/`TotalBody`/`TotalCloth` 산출물을 Teacher 공장으로 삼아 하이폴리 표면에서 개구부·관절 링·양면 심·크리즈 베벨선·소켓을 직접 회귀(`~0.2s`)하는 3D 가이드 신경망 학습
- acceptance: VLM 수동 그라운딩 대비 곡선/소켓 오차 동등 이상 + 결정론 솔버 직결 무회귀
- 선행: T1, T2, T3
- 사람 확인 필요: 원격 GPU 학습 세션 승인
- plan: `tasks/T6.md` (착수 시 작성)
<!-- task:T6:end -->

### 후속 후보 마일스톤 (`T7`, `T9`, `T13`, 착수 시 상세 task 구체화)
Wave 3은 스테이지 패키지에 환경 프로파일을 적용한다. 재질·전사(T11·T14)와 의상·모션(T4·T8) 검증을 선행한다.
- **T7 (`TotalEnv` · 비인간형/특수 헤어 · `VecShape` 정준 각도 정합)**: 건축 모듈러·Trim/Tileable·식생·Blender GN/Unreal PCG·다중 LOD 환경 파이프라인(`TotalEnv`), 동물/털/이형 헤어 확장, `VecShape`(`MIT`) 단안 정준 각도(yaw/pitch/roll) 정합 해결 후 Stage 1 옵션 편입.
- **T9 (`total-pixel` & `See-Through` 통합)**: `MOSS`/`Krea2` 초안, `See-Through` 23+ 레이어 분해(OQ-03 라이선스 실사), `Aseprite` × `Pixel Composer` `FrameSet` 교환 + `Node_3D_Camera` C3(`total-3d` 소품 픽셀화 브리지) + `bake_hd2d_bundle`.
- **T13 (`Total` 시리즈 전 모듈 × Unreal Canvas E2E 마스터 쇼케이스)**: `TotalHead + TotalBody + TotalCloth + TotalProp + TotalMaterial + TotalMotion` 전신 결합 Unreal Canvas 감독 워크플로 → Unreal 5.9/UE6 최종 쇼케이스.

## 결정 사항

[제작 경로·기법·실행 도구 분리](../../decisions/20261227-skills-recipes-packages.md)는 전역 결정이다.

### 제작물 단위로 도구를 검증한다
- **Status**: accepted
- **Context**: Moonwake는 상세 브리프와 준비된 UE 환경을 두 조건에 제공했다. 최초 제작과 수정의 시간 차이가 작고 반복 지출의 원인은 분리되지 않았다.
- **Decision**: 도구별 개발을 먼저 끝내지 않고 서로 다른 세 제작물에서 기존 방법을 기준으로 기술 하나씩 대조한다. 기준 모델과 비교 사본, 새 세션의 부분 수정을 구분한다.
- **Consequences**: 바로 쓸 수 있는 제작물과 실제 병목을 얻는 대신 공용 패키지 수락은 별도로 남는다. 세 점에서 유효해도 다른 팀·매체의 비용 절감까지 입증하지 않는다.

### 전문 모듈과 개별 공정의 경계
- **Status**: accepted · 목표 구조. 최종 문서 인계는 아래 As-built 참조.
- **Context**: [Body](../../../research/legacy-models/total-body/total_body/pipeline.py)와 [Prop](../../../research/legacy-models/total-prop/total_prop/pipeline.py)은 여러 공정을 한 번에 실행한다. 프리뷰나 모션을 단일 생성기 안에 두면 이미 만든 입력에도 앞 공정을 강제한다.
- **Decision**: 라우터가 경로를 고르고 각 모듈은 분야별 기능을 독립적으로 제공한다. 기본 프리셋도 공정별 입력과 산출물을 사용한다. 전문 모듈마다 GUI나 모든 외부 도구의 래퍼를 만들지 않는다.
- **Consequences**: 외부 GLB의 Stage 4 단독 실행과 생성기 없는 영상 리타겟이 목표다. 대신 파일 버전·좌표·실척·입력 해시를 대조해야 한다. 기존 일괄 CLI 분리는 후속 검토한다.

### Wave 1 파일 계약과 검증 경계
- **Status**: proposed · [성능 측정·가중치 예외·왕복 보존](functional-spec.md)은 확정, 기술 설계는 실행 검증 전
- **Context**: 두 독립 설계는 별도 CLI·슬롯별 바인딩·선언형 리타겟 프로파일에 수렴했다. 렌더 폴백과 모션 실행 환경은 달랐다. 기존 Head·Prop·Body는 UV와 맵 구성이 다르고, MotionBricks의 30관절은 54본 전체를 표현하지 못한다.
- **Decision**: ModernGL 단일 측정 경로, 가이드와 베이크를 분리한 Stage 3, FP32 ONNX Runtime 어댑터와 UE 프로파일 빌더를 제안한다. 같은 렌더 기준을 유지하려고 EEVEE 자동 대체를 제외하고, 외부 데모 환경 대신 [공식 ONNX 경계](https://github.com/NVlabs/motionbricks/blob/main/docs/onnx_inference.md)를 사용한다. 입력 계보와 해시를 확인하며 파일명 차단만으로 출처를 판정하지 않는다. 세 모듈은 서로 import하지 않고 디스크로 연결한다.
- **Consequences**: 외부 GLB로 프리뷰부터 독립 검증할 수 있다. 대신 OpenGL 지원, Stage 3→4 계약 회귀, 모델의 경계 프레임·끝점 보정 재현, 실제 UE 리타겟 재생 검증이 필요하다. 공용 코어는 두 단계가 공유하고 상호 의존하지 않는다.

### 3ho-total-series E2E 프로덕션 허브 통합 및 Unreal Canvas 무상태 감독 UX (`2026-12-16`)
- **Status**: accepted *(전역 ADR 배출: [20261216-e2e-pipeline-hub-and-unreal-canvas-ux.md](../../decisions/20261216-e2e-pipeline-hub-and-unreal-canvas-ux.md))*
- **Context**: 프로덕션 스킬(`game-asset-pipeline`, `comfyui-workflows`)과 솔버(`3ho-total-series`)의 분산 관리로 팀·외부 공유가 어려웠고, 사용자 새 E2E `3d-pipeline` 플로우차트의 스테이지별 시각화·이중 토글 검수(`검수1~5`), Marmoset 대체 경량 프리뷰어, `MotionBricks` 최우선 도입, 그리고 개인 절대/상대 경로 제로화가 동시에 요구되었다.
- **Decision**: ① `skills/{total-board, total-3d, total-pixel, total-vfx, total-comfy, shared}`를 본 리포로 통합하고 `3Hoo/3HoComfyCustomNodes`(현재 `nodes.txt`에서 버전 고정 없이 설치)와 `3Hoo/3ho-blender-extensions`는 위성 플러그인 리포로 유지, ② Unreal Canvas v1.1+ 내장 Script 노드(`# @input`/`# @view`/`# @ask`)만으로 무상태 스테이지 노드와 `auto_review`/`human_review` 이중 토글 게이트 구현(커스텀 `.tgz` 플러그인 배제), ③ Wave 1은 T11 프리뷰 → T14 전사 → T12 모션 Phase 1 순으로 착수, ④ `total_core.paths` + `.local/` gitignored 정션으로 전 리포 개인 경로 `0`건 달성.
- **Consequences**: 단일 클론으로 전체 에셋 생산 스킬·워크플로·솔버·테스트를 공유할 수 있고 Unreal Canvas 프론트엔드 플러그인 유지보수 부담이 사라진다. 대신 로컬 런타임 경로는 표준 환경변수 또는 `.local/` 정션으로 1회 연결해야 한다.

### T1 + T2 공용 코어(`total-core`) 경계 및 `TotalProp` 파이프라인 계약 (`arena` 비교 채택)
- **Status**: accepted
- **Context**: `T1`·`T2` 경계 확정을 위해 2계열 독립 설계를 비교해 `port-quadloom` CLI 격리 승격, `K ∈ {3, 4}` 공용 Shoelace UV, 파트 적응형 외피 정리, `UltraTex` 상용 가드, `blender_voxel` 기본 승격을 도출했다.
- **Decision**: `packages/total-core`에 공용 솔버·기하·소켓·UV를 단일 배치하고 `models/total-prop`은 `total_head` 직접 import 없이 `total_core`만 소비한다.
- **Consequences**: 전 3D 모듈이 단일 기하·UV 코어를 공유하며, `total_core` 변경 시 전 모듈 통합 테스트로 회귀를 막는다.

### T3 가변 짝수 소켓(`N >= 8`, 기본 `16v`) · 지오데식 분할 올쿼드 바디 · `TotalHead` 전신 조립 계약 (`arena` 비교 채택)
- **Status**: accepted
- **Context**: `human_base_meshes_bundle.blend` 실측 기반 2계열 독립 설계 비교로 중앙 셀 대칭화, 손발가락 물리 지오데식 분할, 경부 $C^2$ 테이퍼, 9-영역 숨김 심 UV, 결정론 `anatomical_loop` + 선택 MIT `skintokens_hybrid` 분리를 확정했다.
- **Decision**: `total-core`/`total-head`/`total-body` 전 계층에서 임의 짝수 `N >= 8` 소켓과 54본 UE5 스키닝·7파츠 전신 조립(`0.0 mm` 목 심 정합)을 표준화한다.
- **Consequences**: 해상도가 다른 헤드·바디·의상이 단일 소켓 규약으로 강체 결합된다.

## As-built

- **Stage 1 베이스 피팅**: [캐릭터 레시피](../../../recipes/3d/character-fit.md)와 [Blender 도구](../../../skills/total-3d/modules/base-fit.md)로 등록된 두 표면의 단면·양방향 거리, 변형량 감소, 가림을 확인한다. [외부 가이드 검토 기준](https://github.com/toyxyz/Anime-Character-AI-Guide/tree/361f11ead9ca8434d776caabcfc38ca27cbf2526)은 배포·상용 허가를 확인하지 못해 코드·베이스·데이터를 편입하지 않았다. Blender 내장 세분화·BVH와 NumPy를 사용한다. Low Tide 밴드의 폭 변경 시험에서 대응 피팅 시 정점 312개를 고정했고, 세분화 후 근접 피팅은 요청 강도 1에서 0.125로 줄여 교차·반전을 피했다. 조수판 가림 16시점과 별도 비인간형 입 파츠의 대응 변형·가림 36시점을 확인했다. 전신 베이스 제공·자동 원화 해석·의상 동작 검증은 포함하지 않는다.

- **Stage 1 하이폴리**: [직접 조형과 생성 초벌](../../../recipes/3d/highpoly.md)는 원화 준비·국소 검수를 공유한다. 조형 코드는 파츠에 남기고, [공용 CLI](../../../skills/total-3d/modules/highpoly.md)는 같은 입력으로 반복하는 연산만 맡는다. 직접 설계한 골장식 하악의 XYZ 장에서 805,682면을 추출했다. 마스크 전사 시 면 방향 반전을 국소 억제해 Blender 비인접 교차가 106쌍에서 0쌍으로 줄었으며 보호 정점 209,890개는 불변이다. 열린 3,955,210면 갑각 초벌은 여섯 방향 체적 복구·재투영 후 1,633,814면, 비인접 교차 0쌍이었다. 고정 직교 4방향(1024²)에서 초벌 실루엣 IoU는 최저 99.93% 이상이다. 원화 재현이나 소실된 눈·입 복원을 뜻하지 않는다. [4뷰 여백 계산](../../../skills/total-comfy/workflows/3d-gen-trellis2-mv-visualbruno.md#뷰별-배율-보존)은 기존 실물 입력의 764px 전처리 설정을 오프라인으로 재현했다. 전체 제작 시간 우위나 자동 미감 판정은 입증하지 않는다.
- **Wave 1 범용 경로**: [TotalTexture T10 공용 GLB 로더](../total-texture/tasks/T10.md)는 실물과 코어 회귀 검증을 통과했다. [T8 범용 통합 검수](../total-material/tasks/T8.md)에서 AC-13 (범용 GLB 인계)을 충족했다. Stage 4 시간 기준은 Python 모듈 CLI에서 검증했다. Windows 임시 실행 파일은 첫 기동이 느릴 수 있다. [아키텍처 결정](../../decisions/20261217-stage-centric-packages-and-legacy-model-archive.md)에 따라 아카이브에서 적격 원본 기하만 복사하고 비교한다. [범용 인계 검수](../total-material/tasks/T8.md)와 새 컨셉 제작 실증은 구별한다.
- **Moss Crown 실증**: Unreal Canvas의 `Moss Crown | Sky-facing moss · cliff study`에서 절차적 하이폴리 → Blender 감면(477,540 → 19,800삼각형) → UV → 이끼·맨바위 각 10뷰 전사 → 하늘 노출로 합성 → 2K PBR → 검수 1까지 확인했다. 절차적 조형은 허용 경로다. 유효 텍셀 2,351,167개 중 2,328,942개 직접 관측, 22,225개 복원, 미복원 0개. 최종 GLB(`ac25cd47d19d` 접두사)의 이끼 마스크 494,283개 지점에서 위쪽 차폐 0건. 이미지 생성·TRELLIS, 게임 임포트와 충돌 정밀도는 이 실증에 포함하지 않는다.
- **Wave 1 재질 실증**: T11의 [재질](../total-material/tasks/T1.md)·[장면](../total-material/tasks/T2.md)·[시트 발행](../total-material/tasks/T3.md)은 로컬 검증과 독립 리뷰를 통과했다. [T4 파츠 정의·배치 보정](../total-material/tasks/T4.md)의 Canvas 직접 실행·10뷰 대조와 [T5 실앱 실패 전파](../total-material/tasks/T5.md)를 통과해 AC-10을 충족했다. 실제 게임 임포트는 미검증이다.
- **Wave 1 텍스처 실증**: T14는 [카메라](../total-texture/tasks/T1.md)·[가이드](../total-texture/tasks/T2.md)·[역투영](../total-texture/tasks/T3.md)을 검증하고 [심 복원](../total-texture/tasks/T4.md)·[BaseColor 인계](../total-texture/tasks/T5.md)를 실물로 대조했다. [기하 그래디언트](../total-texture/tasks/T6.md)와 [색상 데칼](../total-texture/tasks/T7.md)은 실물 3종에서 검증했다. [데칼 노멀](../total-texture/tasks/T8.md)과 [심·가림·얼굴 맵](../total-texture/tasks/T9.md)까지 검증해 AC-04·12를 충족했다.
- **Wave 1 모션**: [T12 모션 1단계](../total-motion/handoff.md)는 [기존 클립과 출처 검사](../total-motion/tasks/T1.md), [게임 설정 파일 인계](../total-motion/tasks/T2.md), [GLB 모션 입력](../total-motion/tasks/T3.md), [FK·사지 IK와 본 대응](../total-motion/tasks/T4.md), [체형 간 리타겟](../total-motion/tasks/T5.md), [SOMA 전신 포즈 연결](../total-motion/tasks/T6.md), [77본 교환과 미편집 복원](../total-motion/tasks/T7.md)을 다룬다. 걷기는 검수 통과, 해머는 기능만 수락했다. [전신 검사](../total-motion/tasks/T8.md)와 UE 걷기 재생·곡선·이벤트 저장을 확인했다. [실제 이벤트 호출과 워핑](../total-motion/tasks/T9.md), [54본·77본 UE 왕복](../total-motion/tasks/T10.md)을 보행에서 실측했다. B 원본 스킨의 골반 교차는 T17에서 다룬다. 독립 GEM-X 예측 입력은 미확보다.
- **`T1` (`packages/total-core`) & `T2` (`models/total-prop`) 완료 (커밋 `d2229fd`)**: 공용 코어 및 `TotalProp` CC0 3종 검증 완료.
- **`T5` (`TotalHead` 졸업 마감) 완료 (커밋 `2c4ad46`)**: 18채널 표정 + 3모드 분리 `Hair` + 단일 CLI + UE 5.9 D3D12+MCP 4종 케이스 `13/13` 게이트 `verified`.
- **`T3` (`models/total-body` & 가변 짝수 소켓) 완료 (커밋 `652aca0`)**: 5종 쇼케이스 전원 PASS, UE 5.9 D3D12+MCP 3종 `verified`, `cargo test` `426/426`, 통합 4패키지 `pytest` `284/284`, 14차 `interrogate` PASS.
- **`T10` (단일 허브 통합 · Unreal Canvas 스테이지 템플릿 · 개인 경로 제로화) 구현 완료**: `skills/{total-board, total-3d, total-pixel, total-vfx, total-comfy, shared}` 통합, Unreal Canvas 내장 Script 노드 3종, `packages/total-core/total_core/paths.py` 신설 및 전 리포 개인 경로 `0`건 치환 완료(검증 결과는 [tasks/T10.md](tasks/T10.md) 기록).

### 최종 문서 인계
- Wave 1 기준점 `7178f48`부터 각 기능의 실행 태스크·As-built·실제 커밋·미커밋 범위·수용 기준별 증거와 제한을 모은다. 마지막 커밋만으로 전체 작업을 판단하지 않는다.
- README와 제작 스킬에는 검증한 프리셋과 단독 호출법만 반영한다. 학습 자료에는 세 계층, 파츠별 공정 교체, Stage 3→4 파일 교환, 카드 7의 구간별 제작·영상 활용·게임 조합과 각 검수를 그린다. 목표와 현재 실행 가능한 경로를 구분한다.
- 전역 ADR에는 리포 전체에 적용되는 모듈 경계와 대안·비용을 남긴다. 링크·인덱스와 실제 학습 화면·다이어그램을 검수한다.
