# 3ho-total-series

상용 게임(ZZZ급 아니메 NPR 및 스타일라이즈드 PBR, Unreal Engine 5.9+ 1차 기준) 투입을 위한 엔드투엔드 에셋 제작 스킬(`skills/total-*`)과 모듈러 3D 기하·베이킹·리깅 솔버 모노레포입니다. 독립 실행 **Unreal Canvas (MCP)** 내장 Script 노드로 스테이지별 진행과 이중 토글 검수(`Auto` + `Human`)를 감독하며 소켓 단위로 조립 가능한 에셋 번들을 출고합니다.

전체 파이프라인 구조는 [시리즈 학습 청사진](docs/learn/index.html)에서, 핵심 설계 결정은 [아키텍처 결정 기록](docs/decisions/INDEX.md)에서 확인합니다. 검증된 출고 번들은 [TotalHead](models/total-head/showcase/README.md), [TotalProp](models/total-prop/showcase/README.md), [TotalBody](models/total-body/showcase/README.md) 쇼케이스에 수록되어 있으며, 전체 마일스톤과 다음 작업은 [개발 Handoff 인덱스](docs/dev/INDEX.md)에서 관리합니다.

![TotalHead Zero-Master Proof Sheet](models/total-head/showcase/m7_zero_master_proof_sheet.png)
*Unreal Engine 5.9 D3D12 라이브 검증을 통과한 18채널 표정 · 3모드 분리 `Hair` · 100% 올쿼드 두상 증명 시트 ([상세 번들 보기](models/total-head/showcase/README.md)).*

## 디렉터리 구성

| 경로 | 구분 | 역할 및 현재 상태 |
|---|---|---|
| [skills/](skills/README.md) | 프로덕션 스킬 | [total-board](skills/total-board/SKILL.md)(매체 공통 제작·검수·게임 적용 관리 및 Unreal Canvas 내장 Script 템플릿 `total-board/canvas/`), `total-3d`, `total-pixel`(내장 `pixel-composer/`), `total-vfx`, `total-comfy`, 공용 검수(`shared/`) |
| [packages/total-core](packages/total-core/README.md) | 공용 코어 | 정준 좌표·가역 `[-1, 1]³` 정규화, 가변 짝수 목(`N >= 8`, 기본 `16v`)·`SOCKET_*` 계약, `total_core.paths`, Safe Rust `port-quadloom`, `blender_voxel`, `K ∈ {3, 4}` LSCM UV |
| [models/total-head](models/total-head/README.md) | 프로덕션 모듈 | **UE 5.9 검증 완료** — 무마스터 올쿼드 외피, 가변 N-안구·구강·`scalp` 3모드 `Hair`, 18채널 표정 리그, 단일 CLI |
| [models/total-prop](models/total-prop/README.md) | 프로덕션 모듈 | **검증 완료** — 하드서피스·유기체·정적 LOD 소품 리토포, 파츠 격리 Cycles PBR(`BakeForge`), 강체/연성 리그 |
| [models/total-body](models/total-body/README.md) | 프로덕션 모듈 | **UE 5.9 검증 완료** — 가변 짝수 목(`16v`/`20v`/`24v`)·6쌍 관절 거싯·54본 UE5 바디, `TotalHead+TotalBody` 6/7파츠 조립 |
| `research/` | 읽기 전용 보관 | 선행 탐색 기록 (`character-topo`, `face-head`, `rig-graph-head`) |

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
   python -m pip install -e models/total-prop --no-deps
   python -m pip install -e models/total-body --no-deps
   cargo build --release --manifest-path packages/total-core/vendor/port_quadloom/Cargo.toml -p quadloom-cli
   pwsh scripts/link_skills.ps1 -TargetSkillsDir "<YOUR_AGENT_SKILLS_DIR>"
   ```

2. **전 모듈·스킬 통합 테스트 실행:**
   ```powershell
   cargo test --manifest-path packages/total-core/vendor/port_quadloom/Cargo.toml
   python -m pytest -q packages/total-core/tests models/total-prop/tests models/total-head/tests models/total-body/tests
   python -m pytest -q skills/shared/test_probe_env.py skills/shared/test_review_sheet.py skills/total-3d/scripts/test_scripts.py skills/total-comfy/test_run_workflow.py skills/total-comfy/test_describe_workflow.py skills/total-comfy/test_install_nodes.py skills/total-comfy/test_install_models.py
   ```

3. **위성 런타임 플러그인 설치:**
   - ComfyUI 커스텀 노드(`3Hoo/3HoComfyCustomNodes`, `nodes.txt` 자동 설치): `pwsh skills/total-comfy/install_nodes.ps1 -ComfyUI "<COMFYUI_DIR>"`
   - Blender 대화형 뷰포트 리토포(선택): `3Hoo/3ho-blender-extensions`

## 운영 불변식

- **소켓 및 파츠 분리**: 정준 좌표(`+Z` 위, `-Y` 정면, `+X` 좌측)와 명시적 `owner/mate` 소켓(가변 짝수 `neck` `N >= 8`, `scalp`, `SOCKET_*`)을 준수하며 분리 파츠를 단일 메시로 병합하지 않습니다.
- **품질 · 라이선스 · 무경로 방어선**: 기본 도형 변형 대역 메시를 3D 검증에 사용하지 않으며, 상용 허용 라이선스(`MIT`/`Apache-2.0`/`BSD`/`CC0`/격리 `GPL-3.0`)와 무개인경로 이식성 규칙을 강제합니다.
