# 3ho-total-series — 전체 마일스톤 구현 계획

> 상태: in-progress | 최종 갱신: 2026-12-17 | 기획: [functional-spec.md](functional-spec.md) · E2E 흐름도: [3d-pipeline-flow.md](3d-pipeline-flow.md)

## 접근
[전체 진행 지도](handoff.md)는 시리즈 통합과 의존 관계를 관리한다. Wave 1의 개발 순서는 파츠 재질·조립 룩 → 전사·합성 → 모션 1단계다. 제작 순서와 다른 이유는 기존 번들로 Stage 4를 먼저 검증해 Stage 3의 비교 기준을 확보하기 위해서다.

### Total의 구조와 책임
| 계층 | 책임 |
|---|---|
| 제작과 검수 | `total-3d`가 파츠 프로파일을 정해 하나의 제작 흐름에서 방법을 고른다. `total-board`와 Unreal Canvas는 버전·비교·사람 검수를 연결한다. |
| 공용 코어와 스테이지 패키지 | TotalCore는 좌표·소켓·경로를 공유한다. Stage별 범용 패키지(`packages/total-retopo`, `total-texture`, `total-material`, `total-motion`)는 특정 부위 스키마가 아니라 임의 GLB + 선언적 파츠 프로파일(`head`/`body`/`cloth`/`prop`/`env`)로 동작한다. (기존 `total-{head,body,prop}`은 `research/legacy-models/` Tier 3로 격리) |
| 교체 가능한 방법과 실행 도구 | QuadLoom·Cycles·ModernGL·MotionBricks 등은 개별 방법이다. Blender·Unreal·ComfyUI와 선택 API를 직접 사용할 수도 있다. |

목표는 독립 CLI·API를 조합하는 E2E 프리셋이다. 예를 들어 기존 GLB와 맵을 바로 프리뷰하거나 같은 GLB에 데칼만 합성한 뒤 다시 프리뷰한다. 컨셉부터 검수까지의 분기와 생략 조건은 [실행 카드](3d-pipeline-flow.md)를 따른다.

## 기준 코드 지도
- 공용 코어 및 무경로 해석기: `packages/total-core/total_core/{__init__,paths,sockets,port_quad,geometry,uv_unwrap}.py` + `packages/total-core/vendor/port_quadloom/` (`426` Rust 테스트).
- 내장 프로덕션 스킬 허브: `skills/{README.md,COMMON.md,STYLE_TEMPLATE.md}`, `skills/shared/{probe_env,review_sheet,compile_style_sheet}.py`, `skills/total-board/{SKILL.md,canvas/}`, `skills/total-3d/{SKILL.md,tracks/,modules/,scripts/clash_check.py}`, `skills/total-pixel/{SKILL.md,pixel-composer/}`, `skills/total-vfx/`, `skills/total-comfy/{SKILL.md,samples.md,run_workflow.py,nodes.txt,models.txt,workflows/}`.
- 에이전트 스킬 링크 스크립트: `scripts/{link_skills.ps1,link_skills.sh}`.
- 초기 부위별 검증 아카이브 (Tier 3 `research/legacy-models/`, 읽기 전용):
  - `research/legacy-models/total-head/` (`T5` 졸업, UE 5.9 4/4 케이스 `verified`, [세부 명세](../../../research/legacy-models/total-head/docs/dev/e2e-training/implementation-spec.md))
  - `research/legacy-models/total-prop/` (`T2` 완료, CC0 3종 PBR+가동 검증)
  - `research/legacy-models/total-body/` (`T3` 완료, 가변 짝수 `N >= 8` 소켓 + 6/7파츠 전신 조립 + UE 5.9 3종 `verified`)
- 런타임 플러그인 위성 리포(외부 유지): `3Hoo/3HoComfyCustomNodes`(`skills/total-comfy/nodes.txt` 등록 최신 자동 설치), `3Hoo/3ho-blender-extensions`.

### 기존 기술 기준과 후속 후보
아래는 통합 시 지킬 설계 기준이다. 완료 여부는 작업별 증거를 따른다.

#### 1. High / Mid-Poly 지오메트리 생성 (`total-3d` Geometry Core)
- **Stage 0–1 (하이폴리 형상 복원)**: `SAM 3 + P-H3` 2-Pass 디라이팅 직교 시트 → `TRELLIS.2 MV` / `Pixal3D MV` → 프로세스 격리 `blender_voxel`(기본, `MeshLib`은 `allow_meshlib=True` 옵트인 게이트) → `Direct3D-V3 1.1` 풀 캐스케이드(`512→1024→1536`).
- **Stage 2 (무마스터 미드폴리 리토폴로지)**:
  - *히어로·가동 모듈(`TotalHead` · `TotalBody` · `TotalCloth` · 히어로 `TotalProp`)*: 마스터 위상 재사용 `0%`, 절차적 쿼드 띠(가변 N-눈/M-입 동심 띠, 가변 짝수 `N >= 8` [기본 `16v`] 목·관절 거싯 링, 양면 두께 분리 심, 2열 크리즈 베벨) + Safe Rust `port-quadloom` `100%` 올쿼드 용접(`max_port_drift < 1e-9`).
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
| [T11 파츠 재질·조립 룩](../total-material/handoff.md) | `packages/total-material/` | AC-10: 실물 멀티라이트 시트·UE 레시피·Canvas |
| [T14 Stage 3 전사](../total-texture/handoff.md) | `packages/total-texture/` | AC-04·12: 맵 품질·가림·심·데칼과 프리뷰 인계 |
| [T12 모션 Phase 1](../total-motion/handoff.md) | `packages/total-motion/` | AC-11 및 AC-07의 Phase 1: 실생성·양방향 IK·관통·UE 재생 |

### T10 허브 통합 변경 범위 (완료)
| 파일/모듈 | 무엇을 | 왜 |
|---|---|---|
| `.gitignore`, `packages/total-core/total_core/paths.py`, `packages/total-core/total_core/__init__.py` | `.local/` 무시 규칙 및 환경변수+리포 상대 공용 경로 해석기 추가 | AC-09 (전 리포 무개인경로 이식성) |
| `skills/{total-board,total-3d,total-pixel,total-vfx,total-comfy,shared}`, `skills/total-board/canvas/`, `scripts/link_skills.{ps1,sh}` | 스킬 허브 통합, `total-board` 및 공용 Unreal Canvas 내장 Script 템플릿 3종, `total-comfy` 개명, `pixel-composer` 내장, `3HoComfyCustomNodes` 자동 설치 | AC-09 (단일 허브 통합 및 감독 UX) |
| `packages/`, `models/{total-head,total-prop,total-body}/`, `models/*/showcase/*.json`, `research/rig-graph-head/` | 모든 개인 절대/상대 경로를 `total_core.paths`/리포 상대 경로로 치환 및 `total-head` `asset.json` SHA-256 재동기화 | AC-09 (코드·JSON·문서 개인 경로 0건) |
| `AGENTS.md`, `README.md`, `models/*/README.md`, `docs/decisions/`, `docs/dev/total-series-roadmap/`, `docs/learn/index.html` | 3단 생태계, `T10`~`T13` 마일스톤, 전역 ADR 및 C4 학습 청사진 동기화 | `3ho-docs-spec` + `3ho-docs-wrapup` |

## 건드리지 않을 곳 (경계)
- 외부 개인 설정 리포(`3ho-pi-settings`)의 워킹트리 파일(본 리포의 `scripts/link_skills.ps1`로 사용자가 원할 때 링크 전환).
- `models/total-head/showcase/*/*.{glb,blend,png}` 및 `models/total-body/showcase/*/*.{glb,blend,png}` 바이너리 에셋 본체(`glb_sha256`/`blend_sha256` 보존).
- `research/` 선행 연구 및 `research/legacy-models/` Tier 3 아카이브(스냅샷·쇼케이스 바이너리 포함). Wave 1은 원본 파일을 수정하지 않으며, `packages/` 코어에 레거시 스키마를 재결합하지 않는다.

## 리스크 / 롤백
모듈 사이에서 해시·파츠·슬롯·좌표·시간축이 어긋나면 다음 공정으로 보내지 않는다. 원본과 이전 승인 버전을 보존하고 실패한 버전만 격리한다. 공용 코어나 기존 일괄 CLI 변경은 Wave 1 범위 밖이다.

## 검증 계획
- Wave 1: 아래 마일스톤의 기능별 검증 계획과 As-built를 대조한다. 개별 테스트 통과를 에디터·Canvas 실증으로 간주하지 않는다. Blender·UE 라이브 검증은 순차 실행한다.

### 기반 회귀 검사
- **개인 경로 0건 감사**: 전체 추적·신규 텍스트 파일 대상 정규식 스캔(드라이브 문자, 개인 계정명/로컬 폴더, 개인 에이전트 홈 경로, 절대 파일 URI) `0`건 확인.
- **Rust + 패키지 통합 테스트**: `cargo test` (`426/426`) + `pytest` (`packages/total-core/tests`, `packages/total-texture/tests`, `packages/total-material/tests`). *(레거시 부위별 아카이브 테스트는 `research/legacy-models/` 참조)*
- **이관 스킬 테스트**: `skills/shared/test_{probe_env,review_sheet}.py`, `skills/total-3d/scripts/test_scripts.py`, `skills/total-comfy/test_{run_workflow,describe_workflow,install_nodes,install_models}.py` 전량 통과.
- **문서·청사진**: `check_links.py` 전원 `OK` + `docs/learn/index.html` 헤드리스 브라우저 PNG 스크린샷 시각 검수.

## 작업 분할
로드맵의 T 번호는 시리즈 마일스톤이다. Wave 1의 실행 태스크 번호는 각 기능 폴더 안에서만 유효하다. 교차 참조에는 기능명과 작업 제목을 붙인다.

### 개발·리뷰 배정
일반 구현은 Codex GPT-6.2 Sol(xhigh), 복잡한 설계·수치 문제·고난도 디버깅은 Codex GPT-6.3 Astra(medium/high)를 우선한다. 코드 리뷰는 구현과 분리한 Claude 세션에서 수행한다. 문서 가독성 검토는 코드 리뷰를 대체하지 않는다.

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
상태: done
- 선행: T10 허브 통합. [기능 진행 지도](../total-material/handoff.md) · [구현·검증 계획](../total-material/implementation-spec.md)
- 통합 수락: AC-10 (재질): Prop·Head·Body 파츠 시트와 레시피 2초 미만, 원본 불변·배치 격리, Canvas 대조. 정상 실행 및 [실앱 실패 전파](../total-material/tasks/T5.md) 통과.
<!-- task:T11:end -->

<!-- task:T14:start -->
### T14: TotalTexture — Stage 3 멀티뷰 전사·합성
상태: done
- 선행: T10 허브 통합. [기능 진행 지도](../total-texture/handoff.md) · [구현·검증 계획](../total-texture/implementation-spec.md)
- 통합 수락: AC-12 (전사·합성)·AC-04 (맵 품질): Head·Prop에서 심·가림 결함 0건과 Stage 4 인계.
<!-- task:T14:end -->

<!-- task:T12:start -->
### T12: TotalMotion Phase 1 — 키포즈 생성과 양방향 리타겟
상태: pending
- 선행: T10 허브 통합과 T3 전신 조립. [기능 진행 지도](../total-motion/handoff.md) · [구현·검증 계획](../total-motion/implementation-spec.md)
- 통합 수락: AC-11 (생성·양방향 IK): 실제 SOMA 생성, 54본 왕복·충돌 0건과 UE 5.9 재생. AC-07 (모션 통합)은 Phase 2까지 별도 판정.
<!-- task:T12:end -->

<!-- task:T4:start -->
### T4: `models/total-cloth` — 열린 재단선(Hem) & 양면 두께 심 의상·장구류
상태: pending
- 목표: AC-01, AC-03, AC-05
- 범위: 변형 의상(`soft_garment`) 및 강체 장구(`rigid_armor_acc`) 2모드 — 열린 재단선 띠 + 양면 분리 심 + `port-quadloom` 주름 정렬 올쿼드 + 바디 스킨 전달 및 2차 물리 본 체인
- acceptance: 양면 두께 자기교차 0건, 바디 결합 포즈 관통 0건, `quad_fraction = 1.0`
- 선행: T1, T3
- 사람 확인 필요: 아니오
- plan: `tasks/T4.md` (착수 시 작성)
<!-- task:T4:end -->

<!-- task:T8:start -->
### T8: `models/total-motion` Phase 2 — `Kimodo` · AI Video→`MoCapAnything V2` · `RGBMoCap` · VLM 모션 비평 루프
상태: pending
- 목표: AC-07
- 범위: `NVIDIA Kimodo`(`Kimodo-SOMA-RP-v1.1`), 비인간형/과격 동작 영상 구동(`MinimaxH3` 로컬 / `Higgsfield` API 선택 → `BiRefNet` → MIT `MoCapAnything V2`), 실사 모캡 `toyxyz RGBMoCap`(상용 허용 `GEM-X`/`SOMA-X` 게이트, OQ-02 해소), VLM 스트립(`review_sheet.py --strip`)·`animation-12-law` 모션 비평·보정 루프 + 헤드리스 Blender `Foot-lock`/스무딩/루프 Slerp + UE `Modular Control Rig`/`UAF`
- acceptance: 전 트랙 모션 `clash_check.py` `0`건, 접지 미끄러짐 억제, 루프 연속성 통과
- 선행: T12
- 사람 확인 필요: OQ-02 확정 시
- plan: [TotalMotion 구현 계획](../total-motion/implementation-spec.md) (Phase 2 착수 시 구체화)
<!-- task:T8:end -->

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
Wave 3 통합 후보 경로는 `models/total-env/`와 `showcase/`다. 재질·전사(T11·T14)와 의상·모션(T4·T8) 검증을 선행한다.
- **T7 (`TotalEnv` · 비인간형/특수 헤어 · `VecShape` 정준 각도 정합)**: 건축 모듈러·Trim/Tileable·식생·Blender GN/Unreal PCG·다중 LOD 환경 파이프라인(`TotalEnv`), 동물/털/이형 헤어 확장, `VecShape`(`MIT`) 단안 정준 각도(yaw/pitch/roll) 정합 해결 후 Stage 1 옵션 편입.
- **T9 (`total-pixel` & `See-Through` 통합)**: `MOSS`/`Krea2` 초안, `See-Through` 23+ 레이어 분해(OQ-03 라이선스 실사), `Aseprite` × `Pixel Composer` `FrameSet` 교환 + `Node_3D_Camera` C3(`total-3d` 소품 픽셀화 브리지) + `bake_hd2d_bundle`.
- **T13 (`Total` 시리즈 전 모듈 × Unreal Canvas E2E 마스터 쇼케이스)**: `TotalHead + TotalBody + TotalCloth + TotalProp + TotalMaterial + TotalMotion` 전신 결합 Unreal Canvas 감독 워크플로 → Unreal 5.9/UE6 최종 쇼케이스.

## 결정 사항

### 전문 모듈과 개별 공정의 경계
- **Status**: accepted · 목표 구조. 최종 문서 인계는 아래 As-built 참조.
- **Context**: [Body](../../../research/legacy-models/total-body/total_body/pipeline.py)와 [Prop](../../../research/legacy-models/total-prop/total_prop/pipeline.py)은 여러 공정을 한 번에 실행한다. 프리뷰나 모션을 단일 생성기 안에 두면 이미 만든 입력에도 앞 공정을 강제한다.
- **Decision**: 라우터가 경로를 고르고 각 모듈은 분야별 기능을 독립적으로 제공한다. 기본 프리셋도 공정별 입력과 산출물을 사용한다. 전문 모듈마다 GUI나 모든 외부 도구의 래퍼를 만들지 않는다.
- **Consequences**: 기존 번들의 Stage 4 단독 실행과 생성기 없는 영상 리타겟이 목표다. 대신 파일 버전·좌표·실척·입력 해시를 대조해야 한다. 기존 일괄 CLI 분리는 후속 검토한다.

### Wave 1 파일 계약과 검증 경계
- **Status**: proposed · [성능 측정·가중치 예외·왕복 보존](functional-spec.md)은 확정, 기술 설계는 실행 검증 전
- **Context**: 두 독립 설계는 별도 CLI·슬롯별 바인딩·선언형 리타겟 프로파일에 수렴했다. 렌더 폴백과 모션 실행 환경은 달랐다. 기존 Head·Prop·Body는 UV와 맵 구성이 다르고, MotionBricks의 30관절은 54본 전체를 표현하지 못한다.
- **Decision**: ModernGL 단일 측정 경로, 가이드와 베이크를 분리한 Stage 3, FP32 ONNX Runtime 어댑터와 UE 프로파일 빌더를 제안한다. 같은 렌더 기준을 유지하려고 EEVEE 자동 대체를 제외하고, 외부 데모 환경 대신 [공식 ONNX 경계](https://github.com/NVlabs/motionbricks/blob/main/docs/onnx_inference.md)를 사용한다. 입력 계보와 해시를 확인하며 파일명 차단만으로 출처를 판정하지 않는다. 세 모듈은 서로 import하지 않고 디스크로 연결한다.
- **Consequences**: 기존 번들로 프리뷰부터 독립 검증할 수 있다. 대신 OpenGL 지원, Stage 3→4 계약 회귀, 모델의 경계 프레임·끝점 보정 재현, 실제 UE 리타겟 재생 검증이 필요하다. 공용 코어·타 모듈 수정은 별도 검토한다.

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
- **Wave 1**: T11의 [재질](../total-material/tasks/T1.md)·[장면](../total-material/tasks/T2.md)·[시트 발행](../total-material/tasks/T3.md)은 로컬 검증과 독립 리뷰를 통과했다. [T4 파츠 정의·배치 보정](../total-material/tasks/T4.md)의 Canvas 직접 실행·10뷰 대조와 [T5 실앱 실패 전파](../total-material/tasks/T5.md)를 통과해 AC-10을 충족했다. 실제 게임 임포트는 미검증이다. T14는 [카메라](../total-texture/tasks/T1.md)·[가이드](../total-texture/tasks/T2.md)·[역투영](../total-texture/tasks/T3.md)을 검증하고 [심 복원](../total-texture/tasks/T4.md)·[BaseColor 인계](../total-texture/tasks/T5.md)를 실물로 대조했다. [기하 그래디언트](../total-texture/tasks/T6.md)와 [색상 데칼](../total-texture/tasks/T7.md)은 실물 3종에서 검증했다. [데칼 노멀](../total-texture/tasks/T8.md)과 [심·가림·얼굴 맵](../total-texture/tasks/T9.md)까지 검증해 AC-04·12를 충족했다. T12는 대기 중이다.
- **`T1` (`packages/total-core`) & `T2` (`models/total-prop`) 완료 (커밋 `d2229fd`)**: 공용 코어 및 `TotalProp` CC0 3종 검증 완료.
- **`T5` (`TotalHead` 졸업 마감) 완료 (커밋 `2c4ad46`)**: 18채널 표정 + 3모드 분리 `Hair` + 단일 CLI + UE 5.9 D3D12+MCP 4종 케이스 `13/13` 게이트 `verified`.
- **`T3` (`models/total-body` & 가변 짝수 소켓) 완료 (커밋 `652aca0`)**: 5종 쇼케이스 전원 PASS, UE 5.9 D3D12+MCP 3종 `verified`, `cargo test` `426/426`, 통합 4패키지 `pytest` `284/284`, 14차 `interrogate` PASS.
- **`T10` (단일 허브 통합 · Unreal Canvas 스테이지 템플릿 · 개인 경로 제로화) 구현 완료**: `skills/{total-board, total-3d, total-pixel, total-vfx, total-comfy, shared}` 통합, Unreal Canvas 내장 Script 노드 3종, `packages/total-core/total_core/paths.py` 신설 및 전 리포 개인 경로 `0`건 치환 완료(검증 결과는 [tasks/T10.md](tasks/T10.md) 기록).

### 최종 문서 인계
- Wave 1 기준점 `7178f48`부터 각 기능의 실행 태스크·As-built·실제 커밋·미커밋 범위·수용 기준별 증거와 제한을 모은다. 마지막 커밋만으로 전체 작업을 판단하지 않는다.
- README와 제작 스킬에는 검증한 프리셋과 단독 호출법만 반영한다. 학습 자료에는 세 계층, 파츠별 공정 교체, Stage 3→4 파일 교환, 카드 7의 모션 분기와 공통 검수를 그린다. 목표와 현재 실행 가능한 경로를 구분한다.
- 전역 ADR에는 리포 전체에 적용되는 모듈 경계와 대안·비용을 남긴다. 링크·인덱스와 실제 학습 화면·다이어그램을 검수한다.
