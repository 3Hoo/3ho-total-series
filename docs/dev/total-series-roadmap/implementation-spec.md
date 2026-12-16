# 3ho-total-series — 전체 마일스톤 구현 계획

> 상태: in-progress | 최종 갱신: 2026-12-16 | 기획: [functional-spec.md](functional-spec.md) · E2E 흐름도: [3d-pipeline-flow.md](3d-pipeline-flow.md)

## 접근
`TotalHead` 졸업(`T5`), `packages/total-core`(`T1`), `models/total-prop`(`T2`), `models/total-body` 전신 조립(`T3`)까지 완료된 기반 위에, 본 모노레포를 **"어떤 게임 에셋이든 E2E로 생산 가능한 단일 허브"** 로 통합(`T10`)한다. 프로덕션 스킬(`skills/{total-3d, total-pixel, total-vfx, total-comfy, shared}`)과 Unreal Canvas 무상태 내장 Script 노드 템플릿(`skills/total-3d/canvas/`)을 리포 내부로 일원화하고, `3Hoo/3HoComfyCustomNodes`(커밋 핀)와 `3Hoo/3ho-blender-extensions`는 런타임 플러그인 위성 리포로 유지한다. 동시에 `packages/total-core/total_core/paths.py`와 gitignored `.local/` 해석기로 전 리포 코드·테스트·쇼케이스 JSON·문서에서 개인 절대/상대 경로를 0건으로 제거한다.

이후 최우선 착수 순서는 사용자 확정 우선순위에 따라 **`T11` (`packages/total-preview` 오픈소스 경량 Stage 4 UE 머티리얼 프리뷰어)** 및 **`T12` (`models/total-motion` Phase 1 — `NVIDIA MotionBricks` + UE5 54본 ↔ `SOMA-X`/`GEM-X` 양방향 `IKRig`/`IKRetargeter` 기본 프로파일)** → **`T4` (`models/total-cloth`)** → **`T8` (`models/total-motion` Phase 2 — `Kimodo`·I2V/`MoCapAnything V2`·`RGBMoCap`·VLM 조정)** → **`T7` (`TotalEnv`·특수 헤어·`VecShape` 정준 각도 정합)** → **`T6` (3D 구조선 예측 신경망)** → **`T9` (`total-pixel` & `See-Through`)** → **`T13` (전 모듈 × Unreal Canvas E2E 마스터 쇼케이스)** 로 전개한다.

## 기준 코드 지도
- 공용 코어 및 무경로 해석기: `packages/total-core/total_core/{__init__,paths,sockets,port_quad,geometry,uv_unwrap}.py` + `packages/total-core/vendor/port_quadloom/` (`426` Rust 테스트).
- 내장 프로덕션 스킬 허브: `skills/{README.md,COMMON.md,STYLE_TEMPLATE.md}`, `skills/shared/{probe_env,review_sheet,compile_style_sheet}.py`, `skills/total-board/{SKILL.md,canvas/}`, `skills/total-3d/{SKILL.md,tracks/,modules/,scripts/clash_check.py}`, `skills/total-pixel/{SKILL.md,pixel-composer/}`, `skills/total-vfx/`, `skills/total-comfy/{SKILL.md,samples.md,run_workflow.py,nodes.txt,models.txt,workflows/}`.
- 에이전트 스킬 링크 스크립트: `scripts/{link_skills.ps1,link_skills.sh}`.
- 검증 완료 프로덕션 모듈:
  - `models/total-head/` (`T5` 졸업, UE 5.9 4/4 케이스 `verified`, [세부 명세](../../../models/total-head/docs/dev/e2e-training/implementation-spec.md))
  - `models/total-prop/` (`T2` 완료, CC0 3종 PBR+가동 검증)
  - `models/total-body/` (`T3` 완료, 가변 짝수 `N >= 8` 소켓 + 6/7파츠 전신 조립 + UE 5.9 3종 `verified`)
- 런타임 플러그인 위성 리포(외부 유지): `3Hoo/3HoComfyCustomNodes`(`skills/total-comfy/nodes.txt` 등록 최신 자동 설치), `3Hoo/3ho-blender-extensions`.

## 건드릴 곳 (현재 활성 단위: `T10`)
| 파일/모듈 | 무엇을 | 왜 |
|---|---|---|
| `.gitignore`, `packages/total-core/total_core/paths.py`, `packages/total-core/total_core/__init__.py` | `.local/` 무시 규칙 및 환경변수+리포 상대 공용 경로 해석기 추가 | AC-09 (전 리포 무개인경로 이식성) |
| `skills/{total-board,total-3d,total-pixel,total-vfx,total-comfy,shared}`, `skills/total-board/canvas/`, `scripts/link_skills.{ps1,sh}` | 스킬 허브 통합, `total-board` 및 공용 Unreal Canvas 내장 Script 템플릿 3종, `total-comfy` 개명, `pixel-composer` 내장, `3HoComfyCustomNodes` 자동 설치 | AC-09 (단일 허브 통합 및 감독 UX) |
| `packages/`, `models/{total-head,total-prop,total-body}/`, `models/*/showcase/*.json`, `research/rig-graph-head/` | 모든 개인 절대/상대 경로를 `total_core.paths`/리포 상대 경로로 치환 및 `total-head` `asset.json` SHA-256 재동기화 | AC-09 (코드·JSON·문서 개인 경로 0건) |
| `AGENTS.md`, `README.md`, `models/*/README.md`, `docs/decisions/`, `docs/dev/total-series-roadmap/`, `docs/learn/index.html` | 3단 생태계, `T10`~`T13` 마일스톤, 전역 ADR 및 C4 학습 청사진 동기화 | `3ho-docs-spec` + `3ho-docs-wrapup` |

## 건드리지 않을 곳 (경계)
- 외부 개인 설정 리포(`3ho-pi-settings`)의 워킹트리 파일(본 리포의 `scripts/link_skills.ps1`로 사용자가 원할 때 링크 전환).
- `models/total-head/showcase/*/*.{glb,blend,png}` 및 `models/total-body/showcase/*/*.{glb,blend,png}` 바이너리 에셋 본체(`glb_sha256`/`blend_sha256` 보존).
- `research/` 선행 연구의 알고리즘·실험 코드 구조(단, 추적 파일 내 하드코딩 개인 경로 리터럴만 환경변수로 최소 치환).

## 리스크 / 롤백
- **리스크 1 (`total-head` 쇼케이스 SHA-256 불일치)**: `models/total-head/showcase/*/report.json` 내 개인 경로를 치환하면 `asset.json["sha256"]["report.json"]`이 달라져 `validate_verified_head_bundle`가 실패함 → 치환 직후 각 `asset.json["sha256"]["report.json"]`을 결정론적으로 재계산·동기화하고 통합 `pytest`로 즉시 검증.
- **리스크 2 (`total-core` 무마스터 AST 감사 충돌)**: `packages/total-core/total_core/paths.py`에 금지 토큰(`masters`, `mint_v1` 등)이 포함되면 AST 테스트가 실패함 → `resolve_licensed_artist_dir` / `.local/licensed_refs` 명명 사용.
- **롤백**: 커밋 전 단일 워킹트리 작업이므로 `git checkout -- <path>`로 즉시 복구 가능.

## 검증 계획
- **개인 경로 0건 감사**: 전체 추적·신규 텍스트 파일 대상 정규식 스캔(드라이브 문자, 개인 계정명/로컬 폴더, 개인 에이전트 홈 경로, 절대 파일 URI) `0`건 확인.
- **Rust + 4패키지 통합 테스트**: `cargo test` (`426/426`) + `pytest` (`packages/total-core/tests`, `models/total-prop/tests`, `models/total-head/tests`, `models/total-body/tests`).
- **이관 스킬 테스트**: `skills/shared/test_{probe_env,review_sheet}.py`, `skills/total-3d/scripts/test_scripts.py`, `skills/total-comfy/test_{run_workflow,describe_workflow,install_nodes,install_models}.py` 전량 통과.
- **문서·청사진**: `check_links.py` 전원 `OK` + `docs/learn/index.html` 헤드리스 브라우저 PNG 스크린샷 시각 검수.

## 작업 분할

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
### T11: `packages/total-preview` — Stage 4 오픈소스 경량 UE 머티리얼 & 렌더 프리뷰어 *(최우선 착수 후보 A)*
상태: pending
- 목표: AC-10 (Stage 4 경량 프리뷰 & Unreal Canvas 카드 연동)
- 범위: Marmoset Toolbag 대체 `MIT`/`BSD-3-Clause` 경량 렌더러(`moderngl`/`wgpu-py` + 선택 `F3D`/EEVEE 폴백)로 UE5 PBR(GGX+DirectX `-Y` Normal+`ORM`+ACES Filmic IBL) 및 UE5 NPR(`MSM_Unlit`+`FaceSDF_Map`+`ILM_Mask_Map`+7방위 스윕+Outline) `< 1~2s` 프리뷰 시트 렌더링 + `UEImport`용 `bindings.json`/`M_`/`MI_` 레시피 생성 + Unreal Canvas Stage 4 `stage_cli_node.py` 직결
- acceptance: `TotalProp`(PBR), `TotalHead`(NPR), `TotalBody`(NPR/PBR) 기존 쇼케이스 GLB 대상 `< 2s` 멀티라이트 시트 생성 + 픽셀/컬러스페이스 회귀 테스트 PASS
- 선행: T10
- 사람 확인 필요: 착수 방향 확인
- plan: `tasks/T11.md` (착수 시 작성)
<!-- task:T11:end -->

<!-- task:T12:start -->
### T12: `models/total-motion` Phase 1 — `NVIDIA MotionBricks` 키프레임·인비트위닝 & UE5 54본 ↔ `SOMA-X`/`GEM-X` 양방향 IK Rig 기본 내장 *(최우선 착수 후보 B)*
상태: pending
- 목표: AC-07, AC-11 (`MotionBricks` 최우선 도입 & 양방향 리타겟 기본 프로파일)
- 범위: `NVlabs/motionbricks`(코드 `Apache-2.0`, 상용 허용 `SOMA` 가중치, 평가 전용 `BONES` 샘플 제외 라이선스 가드) 로컬 추론 어댑터 + **UE5 표준 54본 ↔ `SOMA-X` / `GEM-X` 양방향 `IKRig`/`IKRetargeter` 매핑 프로파일** 기본 내장 + `TotalBody` 전신 캐릭터 적용 및 `clash_check.py` 전 프레임 `0`건·UE 5.9 `UAnimSequence` 검증
- acceptance: `MotionBricks` 라이선스 게이트 통과 + 키프레임/인비트위닝 생성 모션이 `TotalBody` 54본에 리타겟되어 `clash_check.py` `0`건 및 UE 5.9 재생 확인
- 선행: T3, T10
- 사람 확인 필요: 착수 방향 확인
- plan: `tasks/T12.md` (착수 시 작성)
<!-- task:T12:end -->

<!-- task:T14:start -->
### T14: `packages/total-texture` — Stage 3 멀티뷰 이미지 전사 역투영 & Stylized 그래디언트·데칼 `BakeForge` 브리지 *(Wave 1 병렬)*
상태: pending
- 목표: AC-04, AC-12 (Stage 3 Stylized/NPR 텍스처 코드 자동화 — `FLUX.2 Klein` 생성 모델 비의존)
- 범위:
  1. **가이드 렌더기**: UV 완료 Mid/Low GLB 대상 6뷰+45°4뷰 Clay / Normal / Depth / Color-ID 렌더 시트 출력
  2. **멀티뷰 역투영 베이커**: `Nano Banana 3` / `P-H3` / `Krea2` / `MOSS` 멀티뷰 이미지(및 2D 데칼+Depth/Normal)를 `Z-buffer` 가시성 × `cos⁴` 정면도 가중치로 UV 맵에 역투영하고 OpenCV/UV 심 인페인트 + 2~4px 엣지 블리드 적용
  3. **Stylized 그래디언트·절차적 `BakeForge` 브리지**: `BakeForge` Cycles `AO`/`Curvature`/`Position(Z)` 맵 → Color Ramp 그래디언트 텍스처 + 데칼 합성 CLI (`TotalHead`/`TotalProp` 검증)
- acceptance: `TotalHead`(NPR)·`TotalProp`(하드/유기체) 대상 멀티뷰 전사 + 그래디언트·데칼 베이크 시트 생성 및 심/가림 아티팩트 0건 회귀 테스트 PASS
- 선행: T10
- 사람 확인 필요: `Nano Banana 3` API vs 로컬 `P-H3` 선택은 런타임 커넥터 위임
- plan: `tasks/T14.md` (착수 시 작성)
<!-- task:T14:end -->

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
- plan: `tasks/T8.md` (착수 시 작성)
<!-- task:T8:end -->

<!-- task:T6:start -->
### T6: `Total` 시리즈 3D 구조선·패치·소켓 예측 신경망 학습 (원격 GPU)
상태: pending
- 목표: AC-01, AC-03
- 범위: 게이트 통과 `TotalHead`/`TotalProp`/`TotalBody`/`TotalCloth` 산출물을 Teacher 공장으로 삼아 하이폴리 표면에서 개구부·관절 링·양면 심·크리즈 베벨선·소켓을 직접 회귀(`~0.2s`)하는 3D 가이드 신경망 학습
- acceptance: VLM 수동 그라운딩 대비 곡선/소켓 오차 동등 이상 + 결정론 솔버 직결 무회귀
- 선행: T1, T2, T3
- 사람 확인 필요: 원격 GPU 학습 세션 승인
- plan: `tasks/T6.md` (착수 시 작성)
<!-- task:T6:end -->

### 후속 후보 마일스톤 (`T7`, `T9`, `T13`, 착수 시 상세 task 구체화)
- **T7 (`TotalEnv` · 비인간형/특수 헤어 · `VecShape` 정준 각도 정합)**: 건축 모듈러·Trim/Tileable·식생·Blender GN/Unreal PCG·다중 LOD 환경 파이프라인(`TotalEnv`), 동물/털/이형 헤어 확장, `VecShape`(`MIT`) 단안 정준 각도(yaw/pitch/roll) 정합 해결 후 Stage 1 옵션 편입.
- **T9 (`total-pixel` & `See-Through` 통합)**: `MOSS`/`Krea2` 초안, `See-Through` 23+ 레이어 분해(OQ-03 라이선스 실사), `Aseprite` × `Pixel Composer` `FrameSet` 교환 + `Node_3D_Camera` C3(`total-3d` 소품 픽셀화 브리지) + `bake_hd2d_bundle`.
- **T13 (`Total` 시리즈 전 모듈 × Unreal Canvas E2E 마스터 쇼케이스)**: `TotalHead + TotalBody + TotalCloth + TotalProp + TotalPreview + TotalMotion` 전신 결합 Unreal Canvas 감독 워크플로 → Unreal 5.9/UE6 최종 쇼케이스.

## 결정 사항

### 3ho-total-series E2E 프로덕션 허브 통합 및 Unreal Canvas 무상태 감독 UX (`2026-12-16`)
- **Status**: accepted *(전역 ADR 배출: [20261216-e2e-pipeline-hub-and-unreal-canvas-ux.md](../../decisions/20261216-e2e-pipeline-hub-and-unreal-canvas-ux.md))*
- **Context**: 프로덕션 스킬(`game-asset-pipeline`, `comfyui-workflows`)과 솔버(`3ho-total-series`)의 분산 관리로 팀·외부 공유가 어려웠고, 사용자 새 E2E `3d-pipeline` 플로우차트의 스테이지별 시각화·이중 토글 검수(`검수1~5`), Marmoset 대체 경량 프리뷰어, `MotionBricks` 최우선 도입, 그리고 개인 절대/상대 경로 제로화가 동시에 요구되었다.
- **Decision**: ① `skills/{total-3d, total-pixel, total-vfx, total-comfy, shared}`를 본 리포로 통합하고 `3Hoo/3HoComfyCustomNodes`(커밋 핀)와 `3Hoo/3ho-blender-extensions`는 위성 플러그인 리포로 유지, ② Unreal Canvas v1.1+ 내장 Script 노드(`# @input`/`# @view`/`# @ask`)만으로 무상태 스테이지 노드와 `auto_review`/`human_review` 이중 토글 게이트 구현(커스텀 `.tgz` 플러그인 배제), ③ `T11`(`packages/total-preview`)과 `T12`(`NVIDIA MotionBricks` + UE5 54본↔`SOMA-X`/`GEM-X` 양방향 IK Rig)를 최우선 신규 트랙으로 편성, ④ `total_core.paths` + `.local/` gitignored 정션으로 전 리포 개인 경로 `0`건 달성.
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
- **`T1` (`packages/total-core`) & `T2` (`models/total-prop`) 완료 (커밋 `d2229fd`)**: 공용 코어 및 `TotalProp` CC0 3종 검증 완료.
- **`T5` (`TotalHead` 졸업 마감) 완료 (커밋 `2c4ad46`)**: 18채널 표정 + 3모드 분리 `Hair` + 단일 CLI + UE 5.9 D3D12+MCP 4종 케이스 `13/13` 게이트 `verified`.
- **`T3` (`models/total-body` & 가변 짝수 소켓) 완료 (커밋 `652aca0`)**: 5종 쇼케이스 전원 PASS, UE 5.9 D3D12+MCP 3종 `verified`, `cargo test` `426/426`, 통합 4패키지 `pytest` `284/284`, 14차 `interrogate` PASS.
- **`T10` (단일 허브 통합 · Unreal Canvas 스테이지 템플릿 · 개인 경로 제로화) 구현 완료**: `skills/{total-3d, total-pixel, total-vfx, total-comfy, shared}` 통합, Unreal Canvas 내장 Script 노드 3종, `packages/total-core/total_core/paths.py` 신설 및 전 리포 개인 경로 `0`건 치환 완료(검증 결과는 [tasks/T10.md](tasks/T10.md) 기록).
