# 3ho-total-series

상용 게임(ZZZ급 아니메 NPR 및 스타일라이즈드 PBR, Unreal Engine 5.9+ 1차 기준) 투입을 위한 엔드투엔드 에셋 제작 스킬(`skills/total-*`)과 모듈러 3D 기하·베이킹·리깅 솔버 모노레포입니다. 독립 실행 **Unreal Canvas (MCP)** 내장 Script 노드로 스테이지별 진행과 이중 토글 검수(`Auto` + `Human`)를 감독하며 소켓 단위로 조립 가능한 에셋 번들을 출고합니다.

전체 파이프라인 구조는 [시리즈 학습 청사진](docs/learn/index.html)에서, 핵심 설계 결정은 [아키텍처 결정 기록](docs/decisions/INDEX.md)에서 확인합니다. 검증된 초기 부위별 아카이브는 [TotalHead](research/legacy-models/total-head/showcase/README.md), [TotalProp](research/legacy-models/total-prop/showcase/README.md), [TotalBody](research/legacy-models/total-body/showcase/README.md)에 보존되어 있으며, 전체 마일스톤과 다음 작업은 [개발 Handoff 인덱스](docs/dev/INDEX.md)에서 관리합니다.

![TotalHead Zero-Master Proof Sheet](research/legacy-models/total-head/showcase/m7_zero_master_proof_sheet.png)
*Unreal Engine 5.9 D3D12 라이브 검증을 통과한 18채널 표정 · 3모드 분리 `Hair` · 100% 올쿼드 두상 증명 시트 ([상세 아카이브 보기](research/legacy-models/total-head/showcase/README.md)).*

## 디렉터리 구성

| 경로 | 구분 | 역할 및 현재 상태 |
|---|---|---|
| [skills/](skills/README.md) | 프로덕션 스킬 | [total-board](skills/total-board/SKILL.md)(매체 공통 제작·검수·게임 적용 관리 및 Unreal Canvas 내장 Script 템플릿 `total-board/canvas/`), `total-3d`, `total-pixel`(내장 `pixel-composer/`), `total-vfx`, `total-comfy`, 공용 검수(`shared/`) |
| [packages/total-core](packages/total-core/README.md) | 공용 코어 (Tier 1) | 정준 좌표·가역 `[-1, 1]³` 정규화, 가변 짝수 소켓(`N >= 8`), `total_core.paths`, Safe Rust `port-quadloom`, `blender_voxel`, `K ∈ {3, 4}` LSCM UV |
| `packages/total-texture` | Stage 3 텍스처 (Tier 1) | 가이드 렌더·멀티뷰 역투영·기하 그래디언트·심 횡단 데칼 *(범용 GLB 계약 전환 중)* |
| `packages/total-material` | Stage 4 재질·프리뷰 (Tier 1) | 경량 UE 동등 프리뷰(`total_preview`)·파츠 재질·조립 룩 보정·`M_`/`MI_` 레시피 *(범용 GLB 계약 전환 중)* |
| [research/legacy-models](research/legacy-models/README.md) | 레거시 아카이브 (Tier 3) | 초기 부위별 UE 5.9 검증 아카이브(`total-head`, `total-prop`, `total-body`) — 읽기 전용 |
| `research/` | 선행 탐색 (Tier 3) | 선행 탐색 기록 (`character-topo`, `face-head`, `rig-graph-head`) |

## 사전 요구 사항 및 환경 변수

- Windows 11 또는 Linux, NVIDIA GPU (`≥16 GB VRAM`), **Blender 5.2**, **Python 3.12**, **Rust 1.94+** (`cargo`), 라이브 엔진 검증 시 **Unreal Engine 5.9**

| 환경 변수 | 기본 탐색 경로 (gitignored `.local/` 또는 PATH) | 용도 |
|---|---|---|
| `BLENDER_BIN` / `BLENDER_EXE` | PATH `blender` 또는 OS 표준 설치 경로 | 헤드리스 Blender 5.2 CLI |
| `UE_ROOT` / `UE_EDITOR_EXE` | `.local/UE_5.9` 또는 PATH `UnrealEditor-Cmd` | Unreal Engine 5.9 D3D12/MCP 라이브 검증 |
| `COMFY_URL` / `COMFYUI_DIR` | `http://127.0.0.1:8188` / `.local/ComfyUI` | 로컬 ComfyUI 실행 및 커스텀 노드 브리지 |
| `TOTAL_REFS_DIR` | `.local/refs` 또는 `data/raw/refs` | CC0 벤치마크 입력 메시(`jrpg_chest`, `barramundi`, `rock_07`, Human Base Meshes) |
| `AGENT_SKILLS_DIR` | `skills/` | 선택 외부 서드파티 스킬(`blender-skills`, `unreal-skills` 등) 경로 |

## 빠른 실행 및 검증

1. **공용 패키지 설치, Safe Rust `port-quadloom` 빌드, 에이전트 스킬 링크(선택):**
   ```powershell
   python -m pip install -e packages/total-core --no-deps
   python -m pip install -e packages/total-texture --no-deps
   python -m pip install -e packages/total-material --no-deps
   cargo build --release --manifest-path packages/total-core/vendor/port_quadloom/Cargo.toml -p quadloom-cli
   pwsh scripts/link_skills.ps1 -TargetSkillsDir "<YOUR_AGENT_SKILLS_DIR>"
   ```

2. **전 모듈·스킬 통합 테스트 실행:**
   ```powershell
   cargo test --manifest-path packages/total-core/vendor/port_quadloom/Cargo.toml
   python -m pytest -q packages/total-core/tests packages/total-texture/tests packages/total-material/tests
   python -m pytest -q skills/shared/test_probe_env.py skills/shared/test_review_sheet.py skills/total-3d/scripts/test_scripts.py skills/total-comfy/test_run_workflow.py skills/total-comfy/test_describe_workflow.py skills/total-comfy/test_install_nodes.py skills/total-comfy/test_install_models.py
   ```

3. **위성 런타임 플러그인 설치:**
   - ComfyUI 커스텀 노드(`3Hoo/3HoComfyCustomNodes`, `nodes.txt` 자동 설치): `pwsh skills/total-comfy/install_nodes.ps1 -ComfyUI "<COMFYUI_DIR>"`
   - Blender 대화형 뷰포트 리토포(선택): `3Hoo/3ho-blender-extensions`

## 운영 불변식

- **소켓 및 파츠 분리**: 정준 좌표(`+Z` 위, `-Y` 정면, `+X` 좌측)와 명시적 `owner/mate` 소켓(가변 짝수 `neck` `N >= 8`, `scalp`, `SOCKET_*`)을 준수하며 분리 파츠를 단일 메시로 병합하지 않습니다.
- **품질 · 라이선스 · 무경로 방어선**: 기본 도형 변형 대역 메시를 3D 검증에 사용하지 않으며, 상용 허용 라이선스(`MIT`/`Apache-2.0`/`BSD`/`CC0`/격리 `GPL-3.0`)와 무개인경로 이식성 규칙을 강제합니다.
