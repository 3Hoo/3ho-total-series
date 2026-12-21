# Total 시리즈 — 제작 허브 통합

## 문제 / 배경
아티스트가 한 파츠의 재질이나 동작만 바꾸려 해도 제작 도구마다 입력 규칙과 검수 방식이 달라 앞 단계를 반복해야 한다. 유료 서비스에 의존하지 않고 로컬에서 상용 게임 납품 수준의 에셋을 만들며, 작업을 교체해도 파츠·버전·검수 근거를 잃지 않는 것이 목표다.

## 영향받는 사용자와 시스템
- 사용자: 3D·테크니컬 아티스트, 애니메이터, 게임 개발자와 제작을 보조하는 에이전트.
- 시스템: 매체별 제작 라우터, 파츠·재질·모션 전문 모듈과 공용 코어, Unreal Canvas, Blender, Unreal Engine, ComfyUI와 선택적 외부 커넥터.

## 원하는 동작
- **경로 선택**: [3D 전체 흐름도와 실행 카드](3d-pipeline-flow.md)에 따라 컨셉과 파츠별 기준 이미지를 확정한다. 제작 전에 조립 방식·변형·반복 배치를 고려해 파츠를 나눈다. 기본 프리셋으로 일괄 실행하거나 기존 결과를 받아 필요한 공정만 재실행할 수 있어야 한다.
- **파츠 제작과 검수 1**: 한 제작 흐름 안에서 형상 생성 → 게임용 위상·UV → [텍스처 전사·합성](../total-texture/functional-spec.md) → [파츠 재질 정의와 검수](../total-material/functional-spec.md)를 선택 실행한다. 검수 1로 파츠별 재질 기준을 정하고 동일 버전의 정의와 시트를 보존한다.
- **조립과 검수 2·3**: 조립·절차 배치에서 접합과 간섭을 검사하고 파츠 검수본을 바꾸지 않고 배치별로 전체 룩을 확정한다. 한 번의 게임 임포트 후 재질·라이팅·충돌체를 검증한다.
- **애니메이션과 검수 4·5**: 리깅 후 변형을 확인한다. [동작 제작과 게임 조합](../total-motion/functional-spec.md)은 구간별로 설계한다. 사람·에이전트가 생성 영상을 보며 직접 키잉할 수 있고, 자동 추출은 별도 선택이다. 게임에서 미리 만든 클립과 실시간 반응을 조합해 검수한다.
- **감독**: Unreal Canvas에서 각 검수의 자동 비교와 사람 승인을 독립적으로 켜고 끈다. 둘 다 켜면 기준 이미지 대비 전체·확대·회전 비교와 수정 후 사람이 미감을 승인한다. 검수 생략은 승인이 아니다.
- **픽셀·2D**: 레이어와 프레임을 도구 간에 전달하며 원래 픽셀 경계와 게임에서의 표시 품질을 유지한다.

## 수용 기준 (Acceptance Criteria)
- **AC-01 (무마스터 & 위상 무결성)**: 히어로·가동 모듈은 마스터 재사용 `0%`, `quad_fraction = 1.0`, `nonmanifold = 0`, `degenerate = 0`, 얇은 양면 자기교차 `0`건. (검증: AST 감사 + 위상 pytest + `.blend`/`.glb` 실측)
- **AC-02 (공용 코어 승격 & 무회귀)**: `packages/total-core` 공용 프리미티브를 전 모듈이 소비하며 `cargo test`와 통합 `pytest` 전량 무회귀 통과. (검증: `cargo test` + 통합 `pytest`)
- **AC-03 (소켓 하드 잠금)**: 가변 짝수 `neck` (`N >= 8`, 기본 `16v`), `scalp`, `SOCKET_*` 접합 드리프트 `< 0.1 mm`(목표 `0.0 mm`). (검증: `asset.json` vs `.glb` 재임포트 좌표 비교)
- **AC-04 (PBR/NPR 베이킹 & 품질 게이트)**: PBR은 `review_sheet.py --check-pbr-maps`, NPR은 `FaceSDF_Map` 단조성 위반 `0`건 및 가림 오염 `0`건 통과. (검증: `review_sheet.py` CLI exit 0 및 좌우 스윕·가림 검사)
- **AC-05 (가동 무충돌 & 2단 라운드트립)**: `.blend`/`.glb` 전 프레임 `clash_check.py --step 1` 신규 충돌 `0`건, 단일 `root`, `scale == (1, 1, 1)`. UE 라이브 검증 전 `engine_status="pending"`. (검증: `clash_check.py` + 라운드트립 테스트)
- **AC-06 (`TotalHead` 18채널·3모드 `Hair`·단일 CLI & UE 5.9 마감)**: 단일 CLI(`allow_meshlib=False`)로 18채널 표정과 3모드 분리 `Hair` 출고 및 UE 5.9 (`$env:UE_ROOT`) D3D12/MCP `engine_status="verified"` 달성. (검증: E2E + UE 5.9 실렌더 & MCP)
- **AC-07 (TotalMotion 모션 제작)**: 클립 재사용·직접 키잉·MotionBricks·Kimodo와 VLM 보정을 검증한다. 목표·참고 영상을 보며 직접 키잉하는 경로는 추출기 없이 검증한다. 특수·과격 동작과 크리처는 VLM 키잉·Control Rig 절차 제어·보조 시뮬레이션을 단계별로 비교한다. 상용 허용 RGBMoCap은 별도로 검증한다. 리그가 필요할 때만 SkinTokens를 사용한다. 경로별·복합 동작의 스트립을 비교하고 전 프레임 충돌 0건, 접지 안정성·지정 루프 연속성·이벤트 보존을 확인한다.
- **AC-08 (`total-pixel` HD-2D & 라이선스/품질 하한)**: `FrameSet`·`check_hd2d`·`--resample nearest` 통과, 3D 기본 도형 대역 전면 금지, 전 상용 경로 `MIT / Apache-2.0 / BSD / CC0 / 프로세스 격리 GPL-3.0` 충족(가중치 예외는 OQ-05·OQ-07에 명시한 로컬 추론만 허용). (검증: 라이선스 감사 + `check_hd2d`)
- **AC-09 (단일 허브 스킬 통합 · Unreal Canvas 템플릿 · 개인 경로 `0`건)**: `skills/{total-board, total-3d, total-pixel, total-vfx, total-comfy, shared}`가 본 리포에 통합되고 Unreal Canvas 내장 Script 노드 템플릿 3종과 `scripts/link_skills.ps1`/`.sh`가 동작하며, 전체 추적 코드·테스트·쇼케이스 JSON·문서에서 개인 절대/상대 경로가 `0`건이다. (검증: 정규식 전수 감사 `0`건 + `check_links.py` `OK` + 전 모듈/스킬 `pytest` PASS)
- **AC-10 (파츠 재질과 조립 룩)**: [재질 수용 기준](../total-material/functional-spec.md)에 따라 에디터 없이 PBR·NPR 파츠 시트와 UE 레시피를 2초 미만에 만들고 Canvas에 표시한다. 조립용 보정은 원본·다른 배치에 영향을 주지 않아야 한다.
- **AC-11 (`NVIDIA MotionBricks` & UE5 54본 ↔ `SOMA-X`/`GEM-X` 양방향 IK Rig 기본 내장)**: 상용 클린 `MotionBricks` 키프레임·인비트위닝 CLI가 `SOMA-X` 모션을 생성하고 기본 내장 양방향 `IKRig`/`IKRetargeter` 프로파일로 `TotalBody` UE5 54본 스켈레톤에 무충돌 적용된다. 기존 GLB 재사용과 UE의 이동·곡선·이벤트·워프 구간 전달도 검증한다. (검증: `MotionBricks` 라이선스 게이트 + 리타겟 라운드트립 + `clash_check.py` `0`건)
- **AC-12 (Stage 3 전사·그래디언트·데칼)**: 상용 사용권이 확인된 멀티뷰 이미지와 데칼을 원본 UV에 입히고 기하 맵 기반 그래디언트와 합성한다. FLUX.2 Klein 없이 재현하고 [전사 수용 기준](../total-texture/functional-spec.md)에 따라 Head·Prop의 심·가림·블리드를 검사한다.

- **AC-13 (범용 GLB 인계)**: 사용권이 확인된 실물의 사본에서 부속 문서와 내장 이미지를 제외한다. 임의 이름의 여러 노드·메시·슬롯, 한 메시의 여러 프리미티브와 복수 UV를 유지한 채 가이드 → 전사·복원 → 그래디언트 → 데칼 → 재질 정의 → 프리뷰 → 배치 보정 → 레시피까지 연결한다. 전사를 생략한 직접 입력, 대상 외 보존, 사용자 해시 입력 없는 재실행도 확인한다. 생산자 스키마 의존과 개인 경로는 0건이어야 한다.

- **AC-14 (TotalMotion 게임 조합)**: [3단계 게임 조합 기준](../total-motion/functional-spec.md)에 따라 UE 실플레이에서 클립 단독·절차 단독·혼합의 전환과 보정 해제를 검증한다. 이중 이동·포즈 튐·이벤트 누락·중복·신규 관통 0건과 대상별 시간·메모리 예산 준수를 확인한다.

## 범위 밖 (Non-goals)
- **NG-01 (외부 유료 SaaS 필수 의존)**: 유료 클라우드 API를 프로덕션 필수 경로로 강제하지 않는다(선택 API 커넥터는 사용자 정책에 따른 옵트인).
- **NG-02 (기본 도형 변형 대역 검증)**: 구·원통·큐브·평면 대역 메시의 3D 검증·벤치마크·쇼케이스 사용 금지.
- **NG-03 (비상용·지역 제한 자산 무단 혼입)**: `Hunyuan3D`(한국 제외), `NoAI`, `NC`, 공식 MMD, `AGPL`, 허가 없는 `SMPL-X`/`FLUX.2 Klein base 9B`/`Krea` 비상용 산출물 및 `MotionBricks` 평가 전용 `BONES` 샘플 데이터의 상용 출고 혼입 금지.
- **NG-04 (Unreal Canvas 커스텀 `.tgz` 플러그인 및 강제 상태 머신)**: Unreal Canvas 내장 Script 노드로 해결 가능한 스테이지 감독에 별도 프론트엔드 플러그인이나 강제 `asset_graph.json` 상태 머신을 도입하지 않는다.

## 제약 / 전제
- **정준 좌표계 및 파츠 분리**: Blender 정준 좌표(`+Z` 상단, `-Y` 정면, `+X` 해부학적 좌측) + 실척/가역 `[-1, 1]³` 메타데이터 + 파츠 분리(`AGENTS.md`).
- **프로세스 격리**: `port-quadloom`(`GPL-3.0-or-later`)과 헤드리스 Blender(`GPL-3.0`)는 서브프로세스 CLI 경계로 호출한다.
- **경로 이식성**: 모든 코드·테스트·문서는 `total_core.paths` 및 표준 환경변수(`BLENDER_BIN`, `UE_ROOT`, `COMFY_URL`, `COMFYUI_DIR`, `TOTAL_REFS_DIR`, `AGENT_SKILLS_DIR`)로만 외부 런타임을 참조하며 개인 절대/상대 경로를 남기지 않는다.
- **로컬 하드웨어 기준**: Windows 11 + RTX 5070 Ti (16GB VRAM) + 32GB RAM + Blender 5.2 + Rust 1.94+ (`AGENTS.md`).

## 미해결 질문
- **OQ-01 (`UltraTex` 상용 생성 라이선스 경계)**: `UltraTex` `FLUX.2 Klein base 9B` 생성 분기의 별도 상용 허가 확보 여부 vs `BakeForge` Cycles/`premade` 전용 기본 유지 (open, 사용자 확인, 의존: 상용 자동 텍스처링 범위).
- **OQ-02 (`RGBMoCap` 상용 백엔드 범위)**: 실사 추출에 `GEM-X`/`SOMA-X`를 채택할지, 실사 추출을 보류하고 VLM 키잉·절차 제어 등 비추출 경로를 운용할지 (open, 사용자 확인, 의존: `T8 TotalMotion` 2단계).
- **OQ-03 (`See-Through` 가중치 라이선스 및 `total-pixel` C1 연계)**: `See-Through` 모델 약관 실사 후 정식 편입 여부 (open, 조사 후 사용자 확인, 의존: `T9 total-pixel`).
- **OQ-04 (프리뷰 측정)**: resolved · 1024px 시트 한 벌을 새 CLI 시작부터 파일 저장·종료까지 측정한다. 2초 미만 필수, 1초 미만 최적화 목표다.
- **OQ-05 (MotionBricks 가중치 예외)**: resolved · [NVIDIA의 모델 사용 조건](https://github.com/NVlabs/motionbricks#license)을 준수하고 출처와 해시를 검증한 공식 SOMA 가중치의 로컬 추론에만 예외를 둔다. 훈련·가중치 재배포·다른 모델에는 적용하지 않는다. BONES 평가 샘플과 그 파생 클립은 제외한다.
- **OQ-06 (왕복 보존)**: resolved · 공통 체인의 오차를 측정하고, 직접 표현할 수 없는 원본 채널·잔차는 별도 파일로 보존한다. 30관절 클립 단독이 아닌 원본과 대응하는 번들 단위로 복원한다.
- **OQ-07 (Kimodo 로컬 추론)**: resolved · [공식 Kimodo-SOMA-RP-v1.2와 기본 LLM2Vec 인코더의 Meta-Llama-3-8B-Instruct](../total-motion/tasks/T15.md)에 로컬 추론 예외를 허용한다. 약관 준수·접근 승인·출처와 해시 확인은 필수다. 학습·재배포·제3자 변환본·BONES 평가 샘플과 파생 동작은 제외한다.

## 변경 이력
- 2026-12-20: Kimodo와 Llama 3의 로컬 추론 예외(OQ-07)를 확정했다. MotionBricks 예외(OQ-05)는 그대로 유지한다.
- 2026-12-18: 모션 제작과 런타임 조합을 분리하고 VideoGen의 목표·참고 영상 용도를 추가했다. 게임 통합은 AC-14 (게임 조합)로 별도 검증한다.
- 2026-12-18: AC-13 (범용 GLB 인계)을 추가했다. 부위별 실증과 범용 경로의 수락을 구분한다.
- `2026-12-17`: Stage 4의 파츠 재질, 조립별 룩, 검수 3의 엔진 승인을 분리했다.
- `2026-12-16`: 도메인 전문 모듈·교체 가능한 방법·Stage별 독립 실행을 공통 설계 원칙으로 확정했다. 기존 일괄 CLI의 전면 분리는 Wave 1에 포함하지 않는다.
- `2026-12-16` (E2E 허브 통합 & 파이프라인 재정렬): 사용자 최신 E2E `3d-pipeline` 흐름, 독립 실행 Unreal Canvas (MCP) 무상태 Script 노드 감독 UX 및 이중 토글 검수 게이트(`검수1~5`), `skills/{total-board, total-3d, total-pixel, total-vfx, total-comfy, shared}` 단일 허브 통합, Stage 4 오픈소스 경량 프리뷰어(`packages/total-preview`), `NVIDIA MotionBricks` 최우선 도입 + UE5 54본 ↔ `SOMA-X`/`GEM-X` 양방향 IK Rig 기본 내장, `VecShape` 정준 각도 게이트, `BakeForge` 공정 정의, 전 리포 무개인경로 이식성(`AC-09~11`, `NG-04`)을 정식 반영.
- `2026-12-16`: AC-12 (멀티뷰 전사·그래디언트·데칼)를 Wave 1에 연결하고 OQ-04~06 (성능 측정·가중치 예외·왕복 보존)을 등록했다. 사용자 승인으로 세 결정을 확정했다. OQ-05는 AC-08의 범위를 공식 SOMA 가중치 로컬 추론에 한해 조정한다.
- `2026-12-15`: `Total` 시리즈 전체 완성 마일스톤 4대 기술 축 통합(`AC-01~08`, `NG-01~03`, `OQ-01~03`).
- `2026-12-15` (`T5` 범위 확정): `TotalHead` 18채널 표정·3모드 분리 `Hair`·UE 5.9 D3D12/MCP 라이브 검증 편입.
- `2026-12-15` (`T3` 소켓 일반화): 목 소켓 기본 `16v` 호환 유지 + 가변 짝수 `N >= 8` 일반화.
