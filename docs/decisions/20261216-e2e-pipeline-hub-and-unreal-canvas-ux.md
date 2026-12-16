# 3ho-total-series E2E 프로덕션 허브 통합, Unreal Canvas 무상태 감독 UX 및 무개인경로 이식성

- **Status**: accepted
- **Context**: `Total` 시리즈의 기하 솔버(`3ho-total-series`), 게임 에셋 파이프라인 스킬(`game-asset-pipeline`), ComfyUI 워크플로(`comfyui-workflows`)가 여러 리포지토리에 분산되어 팀·외부 공유와 전체 파이프라인 파악이 어려웠다. 또한 컨셉→파츠 분할→Stage 1~4→조립/PCG→UE 임포트→리깅·모션→검수1~5의 엔드투엔드 흐름을 사람이 시각적으로 감독·검수할 UI/UX가 필요했고, 코드·문서·쇼케이스 매니페스트 곳곳에 로컬 드라이브 및 개인 홈 경로가 섞여 있었다.
  - *기각한 대안 1*: `3HoComfyCustomNodes`와 `3ho-blender-extensions`까지 모노레포 하위 폴더로 병합 — ComfyUI는 `ComfyUI/custom_nodes/<repo>`에 패키지 루트(`__init__.py`)를 직접 `git clone`해야 하고, Blender 뷰포트 애드온은 `GPL-3.0` `.zip` 배포 수명주기가 달라 코어 `MIT/Apache-2.0` 라이브러리와 경계가 충돌한다.
  - *기각한 대안 2*: Unreal Canvas용 TypeScript 커스텀 노드 플러그인(`.tgz`)과 강제 `asset_graph.json` 상태 머신 구축 — Unreal Canvas v1.1+ 내장 Script/Python 노드가 `# @input`/`# @output`/`# @view`/`# @ask`(`waiting` 일시정지)·`unrealcanvas.show()`·`unrealcanvas.judge()`를 이미 순정 지원하며, 강제 상태 머신은 에이전트 자율성과 디스크 산출물 단일 진실 원칙을 저해한다.
- **Decision**:
  1. **3단 생태계 통합**: `3ho-total-series`를 팀·외부 공유 단일 허브로 승격해 `skills/{total-board, total-3d, total-pixel, total-vfx, total-comfy, shared}`를 본 리포 내부에 내장하고(`scripts/link_skills.ps1`/`.sh`로 개인 에이전트에 연결), `3Hoo/3HoComfyCustomNodes`(`skills/total-comfy/nodes.txt` 자동 설치·최신 추적)와 `3Hoo/3ho-blender-extensions`는 전용 런타임 플러그인 위성 리포로 분리 유지한다.
  2. **Unreal Canvas (독립 실행 + MCP) 무상태 스테이지 감독 UX**: 매체 공통 제작 보드(`skills/total-board/`)와 공용 내장 Script 노드 템플릿(`skills/total-board/canvas/`)으로 `Stage 1~4`, `Assemble/PCG`, `UEImport`, `Rig`, `Motion`, `검수1~5`를 스테이지별 개별 노드로 구성하고, 모든 검수 게이트에 `auto_review` + `human_review` 독립 토글(동시 ON 지원)을 둔다. 이미지/영상 생성은 Unreal Canvas 커넥터와 연동해 로컬 ComfyUI vs 클라우드 API를 선택한다.
  3. **최우선 후속 축 확정**: Stage 4 경량 머티리얼 프리뷰(`packages/total-preview`, Marmoset 대체 오픈소스 UE 동등 룩뎁)와 `NVIDIA MotionBricks` 키프레임·인비트위닝 및 UE5 54본 ↔ `SOMA-X`/`GEM-X` 양방향 IK Rig 기본 내장(`T11`, `T12`)을 최우선 신규 트랙으로 승격한다.
  4. **전 리포 무개인경로 불변식**: 모든 추적 코드·테스트·쇼케이스 JSON·문서에서 개인 절대/상대 경로와 하드코딩 드라이브 경로를 제거하고 `packages/total-core/total_core/paths.py`(환경변수 + gitignored `.local/` 해석)로 일원화한다.
- **Consequences**:
  - **쉬워진 점**: 팀원·외부 기여자가 `3ho-total-series` 단일 클론으로 에이전트 스킬·ComfyUI 워크플로·기하 솔버·검수 스크립트를 모두 확보하며, 커스텀 플러그인 유지보수 없이 Unreal Canvas로 전 스테이지를 시각 감독·검수할 수 있다.
  - **감수한 트레이드오프 및 제약**: 개인 PC에서 로컬 런타임(UE 5.9, ComfyUI, CC0 벤치마크 원본)을 실행할 때는 환경변수(`BLENDER_BIN`, `UE_ROOT`, `COMFYUI_DIR`, `TOTAL_REFS_DIR`)를 지정하거나 gitignored `.local/` 정션을 1회 구성해야 하며, `3Hoo/3HoComfyCustomNodes`는 `skills/total-comfy/nodes.txt`에서 최신 브랜치를 추적하므로 노드 업데이트 시 `install_nodes.ps1 -Update`로 동기화한다.
