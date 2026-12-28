# Total Series Production Skills (`skills/`)

`3ho-total-series`의 메인 에셋 제작 스킬(**`total-3d`**, **`total-pixel`**), 교체 가능한 지원·특화 스킬, 공용 규약·보조 스크립트 모음입니다.

- **공용 진입점**: [제작 코어](COMMON.md#공용-규칙)에 따라 전체와 파츠의 최종 룩 원화·영상, 비교 조건과 허용 오차를 준비합니다. 지원 스킬도 이 기준을 이어받습니다. [요소별 레시피](../recipes/README.md)는 필요한 것만 사용합니다.
- **[Artist Controls](COMMON.md#artist-controls)**: 컨셉에서 조절할 항목을 정하고, 재작업 비용이 큰 미결 선택만 대표 시안으로 확인합니다. 인계 전에는 조절과 복원을 검증합니다.
- **읽는 순서**: 프로젝트 `ART.md`와 공용 코어, 해당 매체 `SKILL.md`로 시작합니다. 요소별 선택표에서 필요한 기법만 열고, 도구를 고른 뒤 실행법을 확인합니다. 전체 흐름과 단계별 모듈은 각 `README.md`에서 찾습니다.

```mermaid
flowchart TB
  ART["프로젝트 ART.md<br/>기존 자료·권리 확인"] --> Concept["전체·파츠별 최종 룩 원화 또는 영상<br/>뷰·시간·허용 오차 고정"]
  Concept --> Parts["파츠별 원화와 특징 확인<br/>작화 · 절차 · 혼합 선택"]
  Parts --> ArtistControls["Artist Controls<br/>세부 조절 범위 설계"]
  ArtistControls --> Plan["파츠별 레시피·도구 선택"]
  Plan --> T3D["total-3d<br/>파츠 조형·조립·가동"]
  Plan --> TPX["total-pixel<br/>작화·레이어·프레임"]
  Plan --> TVFX["total-vfx<br/>효과 레이어·시간 연출"]
  T3D --> Trial["대표 부위 · 원화와 적용본 대조"]
  TPX --> Trial
  TVFX --> Trial
  Trial -.->|입력 누락| Parts
  Trial -->|확인 후 확장| Check["세부 작화·전체 정량 대조<br/>미감 검수"]
  Check -->|오차·피드백| Fix["텍스트·화면 주석 확인<br/>원인 부위만 수정"]
  Fix -->|전체·보호 영역 재측정| Check
  Check -->|필수 기준 충족| Handoff["세부 조절 및 복원 확인"]
  Handoff --> Save["ART.md 갱신<br/>채택 결과 · 다음 작업 기록"]
  Check -.->|재작업이 커질 미결 선택| ArtistControls
```

## 1. 메인 파이프라인 스킬

| 스킬 | 파이프라인 Mermaid (SSOT) | 실행 라우터 | 핵심 범위 |
| :--- | :--- | :--- | :--- |
| **`total-3d`** | [total-3d/README.md](total-3d/README.md) | [total-3d/SKILL.md](total-3d/SKILL.md) | 컨셉 이후 3D 파츠 분할, 형상·위상/UV·텍스처·재질·조립/PCG·UE 임포트·리깅·모션 |
| **`total-pixel`** | [total-pixel/README.md](total-pixel/README.md) | [total-pixel/SKILL.md](total-pixel/SKILL.md) | 컨셉 이후 픽셀/HD-2D 규격·분할(`FrameSet`), 초안/작화, 스타일/리깅/VFX, HD-2D 번들, 엔진 적용 |

## 2. 지원 · 도구 · 특화 스킬

| 스킬 | 경로 | 역할 |
| :--- | :--- | :--- |
| **`total-comfy`** | [total-comfy/SKILL.md](total-comfy/SKILL.md) | 교체 가능한 로컬 ComfyUI 워크플로 카탈로그([samples.md](total-comfy/samples.md)), `run_workflow.py`, 커스텀 노드 설치 |
| **`total-board`** | [total-board/SKILL.md](total-board/SKILL.md) | 선택적 Unreal Canvas 시각화 보드: 후보 비교·버전 계보·내장 Script 템플릿(`total-board/canvas/`) |
| **`total-vfx`** | [total-vfx/SKILL.md](total-vfx/SKILL.md) | Unreal Engine Niagara / Substrate / Sequencer 게임 VFX 특화 파이프라인 |
| **`total-scout`** | [total-scout/SKILL.md](total-scout/SKILL.md) · [README](total-scout/README.md) | 외부 신기술(Git·논문·블로그·문서) 단계 매핑, 라이선스·대체 가능성 비교·검수 및 관련 경로와 실행 계약 갱신 |
| **`animation-12-law`** | [animation-12-law/SKILL.md](animation-12-law/SKILL.md) | 애니메이션 12원칙 기반 타이밍·모션 비평 및 프리셋 참고 |
| **`blender-ucupaint-texturing`** | [blender-ucupaint-texturing/SKILL.md](blender-ucupaint-texturing/SKILL.md) | Blender Ucupaint 레이어 기반 텍스처 페인팅 보조 |

## 3. 공용 규약 · 템플릿 · 보조 스크립트

| 경로 | 역할 |
| :--- | :--- |
| [COMMON.md](COMMON.md) | 모든 매체의 원화 준비·정량 검증·화면 주석·조절 기준 |
| [ART_TEMPLATE.md](ART_TEMPLATE.md) | 각 게임 프로젝트 리포 루트에 둘 `ART.md` 표준 템플릿 |
| [STYLE_TEMPLATE.md](STYLE_TEMPLATE.md) | 세부 6블록 스타일 명세가 필요할 때 쓰는 확장 템플릿 |
| `shared/` | [원화 수치 비교](shared/reference_diff.py) · [비교 시트](shared/review_sheet.py) · [UE 촬영](shared/ue_capture.py) · 환경 탐지와 스타일 시트 컴파일 |

## 도구와 작업 환경

프로젝트 원본과 작업 사본을 분리합니다. 별도 작업실은 `ASSET_PATH`(기본 `~/.game-assets`)에서 찾고, 프로젝트 기록에는 재개 가능한 상대 경로를 씁니다. 엔진 작업에서만 [Unreal 폴더 규약](shared/unreal-layout.md)을 적용합니다. [고정 시점 비교](shared/reference-diff.md)는 원화와 결과를 정렬한 뒤 사용합니다.

| 도구 | 연결 및 용도 |
|---|---|
|comfyui|- [total-comfy](total-comfy/SKILL.md) (본 리포 내장 ComfyUI 워크플로 카탈로그 및 `run_workflow.py`)|
|blender|- [rust-blender-mcp](https://github.com/EL4CTEO/rust-blender-mcp)<br>- [blender-skills](https://github.com/EL4CTEO/blender-skills) (`$env:AGENT_SKILLS_DIR/blender-skills/<skill>/SKILL.md` — Windows 심볼릭 링크이므로 `-Recurse` 검색 금지, 직접 경로 읽기)|
|unreal-canvas|- **Unreal Canvas (단독 `.exe` + MCP, 선택 시각화 보드)**: 사용자가 보드를 선택하거나 기존 보드 작업을 재개할 때 [total-board](total-board/SKILL.md)와 공용 템플릿([total-board/canvas/](total-board/canvas/))으로 보조 활용한다.|
|unreal|- [unreal-mcp](https://dev.epicgames.com/documentation/unreal-engine/unreal-mcp-in-unreal-editor)<br>- [unreal-skills](https://github.com/EpicGames/unreal-engine-skills-for-claude-code-plugin) (`$env:AGENT_SKILLS_DIR/unreal-skills/unreal-mcp/SKILL.md`)|

### Rust Blender MCP 연결

- `session`의 `list`에서 PID를 찾고 `scene`으로 파일과 대상을 확인한다. 여러 세션이 있으면 호출마다 `instance`에 대상 PID를 지정한다.
- 조회에는 전용 도구나 `exec`의 `read_only=true`를 쓴다. 작성 전에는 실행 정책과 편집 가능 여부를 따로 확인한다.
- [환경 탐색기](shared/probe_env.py)는 PATH의 Rust CLI로 브리지 응답만 확인한다. CLI가 PATH에 없어도 에이전트에 등록된 MCP는 연결될 수 있다. 연결된 세션이 없으면 필요에 따라 전용 인스턴스에 사본을 열거나 헤드리스로 일괄 처리한다.

## 에이전트 스킬 디렉터리에 연결하기

개인 에이전트 환경(예: `pi`, Claude Code, Codex 등)에서 이 스킬을 인식하려면 리포 루트에서 아래 스크립트를 1회 실행합니다.

```powershell
pwsh scripts/link_skills.ps1 -TargetSkillsDir "<YOUR_AGENT_SKILLS_DIR>"
```

```bash
bash scripts/link_skills.sh "<YOUR_AGENT_SKILLS_DIR>"
```

링크 설치에서는 **원본 리포에 읽기 권한**이 필요합니다. 먼저 연결된 스킬 파일의 실제 경로를 확인합니다. 예: `python -c "from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve(strict=True))" "<SKILL.md>"`. 이 파일이 있는 디렉터리를 기준으로 `../COMMON.md`, `../../recipes/`, `../../packages/`를 찾습니다. 접근이 차단되면 필요한 원본 읽기 권한을 요청합니다. 외부 스킬은 `AGENT_SKILLS_DIR` 아래에 별도로 연결합니다.

## 프로젝트 리포에 `ART.md` 두기

프로젝트별 아트 스타일과 에셋 작업 이력은 이 `total` 리포가 아니라 **각 게임 프로젝트 리포 루트**에서 관리합니다.

1. [ART_TEMPLATE.md](ART_TEMPLATE.md)를 프로젝트 루트에 `ART.md`로 복사하고 프로젝트 개요·팔레트·카메라 기준·Do/Don't를 간단히 채웁니다.
2. 새 에셋을 시작하거나 이어갈 때 에이전트가 `ART.md`를 먼저 읽고, 진행 결과와 주요 결정을 `ART.md`의 작업 이력 표에 짧게 갱신합니다.
3. 레퍼런스 이미지를 묶은 시트나 1D LUT가 필요하면 프로젝트 내부(예: `art/style/<style_id>/raw/`)에 이미지를 두고 아래 명령을 실행합니다.
   ```powershell
   uv run --no-project --with numpy --with pillow python skills/shared/compile_style_sheet.py `
     --style-dir <project_root>/art/style/<style_id> --init-doc
   ```
