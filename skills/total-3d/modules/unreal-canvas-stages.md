# Unreal Canvas (Standalone + MCP) 무상태 스테이지 감독 UX

독립 실행(UE Editor 비의존) **Unreal Canvas** 를 MCP로 에이전트(`pi` 등)에 연결해, 전체 3D 파이프라인의 진행 상황 시각화·파츠 스테이지 감독·검수 게이트(`검수1~5`) 승인을 수행하는 표준 규약이다.

## 1. 핵심 설계 원칙
- **무상태(Stateless) 파일 기반 진행**: 강제 상태 머신(`asset_graph.json`)을 두지 않는다. 디스크의 스테이지 산출물(`$env:ASSET_PATH/{asset}/...`)과 캔버스 카드의 최신 결과/로그가 유일한 진실이다.
- **스테이지 단위 분해**: 파츠의 `Stage 1~4`를 하나의 복합 노드로 묶지 않는다. `Stage 1 (Highpoly)` → `Stage 2 (Retopo)` → `Stage 3 (Texture/BakeForge)` → `Stage 4 (Lightweight Preview)` → `검수1` → `Assemble/PCG` → `검수2` → `UEImport` → `검수3` → `Rig` → `검수4` → `Motion` → `검수5` → `Finalize`를 각각 독립 노드로 배치한다.
- **커스텀 플러그인 0개 (내장 Script / Python 노드 활용)**: Unreal Canvas v1.1+ 기본 내장 **Script / Python 노드(Subscript)** 가 `# @input` / `# @output` 핀, `# @view` + `unrealcanvas.show()` 카드 프리뷰, `# @ask` + `unrealcanvas.ask()` 네이티브 **`waiting` 일시정지**, `unrealcanvas.log()` / `unrealcanvas.track()` 트랜스크립트 기록을 모두 순정 지원한다. 별도의 TypeScript `.tgz` 커스텀 노드를 작성·유지하지 않는다.
- **로컬 vs API 커넥터 자연 연동**: 이미지·영상 생성 노드(`MOSS`, `Krea2`, `nanobanana3`, `MinimaxH3`, `Higgsfield`)는 Unreal Canvas의 기본 프로바이더 커넥터(로컬 ComfyUI vs 클라우드 API) 선택에 그대로 위임한다.

## 2. 내장 Script 노드 템플릿 3종 (`../canvas/`)
1. **[stage_marker_node.py](../canvas/stage_marker_node.py) — 에이전트 위임/대기 마커 모드**:
   - 실제 연산 없이 스테이지 이름·입력 경로·요청 지시를 `unrealcanvas.log(...)`로 출력하고 `unrealcanvas.ask("agent_handoff", ...)`로 노드를 `waiting` 상태에 세운다.
   - MCP로 연결된 에이전트가 대기 중인 카드를 확인하고 로컬 `Total*` 솔버나 Blender/ComfyUI 작업을 수행한 뒤 산출물 경로를 응답으로 입력하면 다음 스테이지로 이어진다.
2. **[stage_cli_node.py](../canvas/stage_cli_node.py) — 결정론적 로컬 CLI 직접 실행 모드**:
   - `TotalHead` / `TotalProp` / `TotalBody` / `total-preview` / `review_sheet.py` 같은 헤드리스 CLI를 서브프로세스로 직접 실행하고 생성된 `.glb`·프리뷰 PNG를 `unrealcanvas.show(...)`로 카드 표면에 바로 띄운다.
3. **[review_gate_node.py](../canvas/review_gate_node.py) — 이중 토글 검수 게이트 (`검수1~5`)**:
   - `# @input auto_review: bool = True` 와 `# @input human_review: bool = True` 두 불리언 토글 핀을 독립 노출한다.
   - `auto_review=True`: `skills/shared/review_sheet.py` Sanity / 진단 시트 조판 및 자동 비평(`reviewer-agent` 또는 `unrealcanvas.judge`)을 먼저 실행하고 결과를 카드에 표시한다.
   - `human_review=True`: 자동 검수 결과와 진단 시트를 카드에 띄운 상태에서 `unrealcanvas.ask("human_verdict", options=["Approve", "Feedback"])`로 사람의 최종 승인 또는 수정 피드백을 대기한다. **두 토글을 동시에 ON**으로 두면 자동 검수 통과 후 사람 최종 승인으로 자연스럽게 이어진다.
