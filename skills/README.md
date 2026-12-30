# Total · 게임 에셋 제작

의뢰와 재개는 **[total](total/SKILL.md)** 하나로 시작합니다. 3D·픽셀·모션·VFX가 섞여도 같은 에셋이라면 진행 지도는 하나입니다. 설정·설치·조사는 아래 도구만 사용해도 됩니다.

## 게임 프로젝트의 작업 공간

```text
ART.md                         프로젝트 공통 스타일·규격
.game-asset/
  INDEX.md                     에셋별 상태와 재개 링크
  <이름>/
    handoff.md                 목표·결정·모든 파츠의 마일스톤·다음 행동
    concept.md                 텍스트 컨셉·전체 기준·원본 권리
    artwork/                   전체·방향별 제작용 원화나 영상
    parts/<파츠>/
      part.md                  제작 전략·검수 결과·편집과 복원
      artwork/  source/  review/
    assembly/  review/  delivery/
```

새 작업은 [프로젝트 기준](total/templates/ART.md)과 [목록](total/templates/INDEX.md)을 확인하고 에셋 폴더에 [Handoff](total/templates/handoff.md)와 [컨셉](total/templates/concept.md)을 만듭니다. 분해한 단위마다 [파츠 양식](total/templates/part.md)을 사용합니다. [간조의 시계 작성 예시](total/examples/low-tide.md)에서 설계 의도·결정·실제 근거를 나누고 [이전 대화 없이 재개하는 법](total/SKILL.md#대화-없이-이어받는-제작-명세)을 확인할 수 있습니다. 필요한 폴더만 만들고 양식의 예시 행은 실제 상대 링크로 바꿉니다. 같은 이름의 기존 작업을 덮어쓰지 않습니다.

재개할 때는 **프로젝트 기준 → 에셋 Handoff → 현재 파츠 기록 → 실제 입력·결과**를 봅니다. 상세 판단은 해당 파츠에서만 관리합니다. 원화·코드·작업에 필요한 편집 원본과 근거는 팀원이 접근할 수 있는 프로젝트 저장소나 승인된 아트 저장소에 보존합니다. 대용량 중간물·캐시는 프로젝트 정책에 따라 분리하고, 재개에 필요한 문서까지 일괄 제외하지 않습니다.

아래는 [캐릭터·프롭의 기본 순서](total/SKILL.md#캐릭터와-프롭의-필수-사용자-확인)입니다. 사용자 답변 대기 중에는 다음 단계로 진행하지 않습니다. 파츠별 병렬 제작은 사용자가 멀티세션을 지정한 경우에만 허용합니다.

```mermaid
flowchart TB
  ART["ART.md · 프로젝트 스타일<br/>INDEX.md · 에셋 목록"] --> Resume{"기존 작업인가?"}
  Resume -->|신규| Start["Handoff 생성 · 텍스트 컨셉"]
  Start --> Split["파츠·부품 분리 · 전략과 조절 설계"]
  Split --> Map["모든 파츠 마일스톤을 Handoff에 기록"]
  Resume -->|재개| Read["Handoff · 담당 파츠 · 실물 대조"]
  Read -.->|분해 변경| Split
  Read -.->|기존 승인 범위 확인| Map
  Map --> Plan{"① 사용자와 계획 합의?"}
  Plan -->|수정| Split
  Plan -->|합의| Art["전체 → 모든 파츠·부품의 각도별 중립 제작용 원화"]
  Art --> Design{"② 전 세트 디자인 승인?"}
  Design -->|보완| Art
  Design -->|승인| Trial["현재 파츠 하나만 제작"]
  Trial --> Part["단독 대조 · 정량·미감 검수 · 수정과 재측정"]
  Part --> Confirm{"③ 사용자 승인?"}
  Confirm -->|수정| Trial
  Confirm -->|승인 · 다음 파츠| Trial
  Confirm -->|전부 승인| Assembly["중립 조립 · 전체와 보호 영역 재검수"]
  Assembly -.->|영향받은 부위| Trial
  Assembly -->|연출 요청 시만| Pose["사본에서 자세·동작 적용"] --> Delivery
  Assembly --> Delivery["인계 · 근거와 남은 차이 기록"]
```

## 매체별 참조

필요한 매체의 기술 규칙과 요소별 선택표만 엽니다. [3D](total/references/3d.md) · [픽셀·HD-2D](total/references/pixel.md) · [모션](total/references/motion.md) · [VFX](total/references/vfx.md)

전체 단계별 모듈 카탈로그와 흐름도는 [3D·모션](total-3d/README.md)과 [픽셀](total-pixel/README.md)에 있습니다. 공용 실행 규칙은 통합 스킬, 기법은 [레시피](../recipes/README.md), 실행법은 해당 도구에서만 관리합니다.

## 지원·특화 도구

| 스킬 | 경로 | 역할 |
| :--- | :--- | :--- |
| **`total-comfy`** | [total-comfy/SKILL.md](total-comfy/SKILL.md) | 교체 가능한 로컬 ComfyUI 워크플로 카탈로그([samples.md](total-comfy/samples.md)), `run_workflow.py`, 커스텀 노드 설치 |
| **`total-board`** | [total-board/SKILL.md](total-board/SKILL.md) | 선택적 Unreal Canvas 시각화 보드: 후보 비교·버전 계보·내장 Script 템플릿(`total-board/canvas/`) |
| **`total-scout`** | [total-scout/SKILL.md](total-scout/SKILL.md) · [README](total-scout/README.md) | 외부 신기술(Git·논문·블로그·문서) 단계 매핑, 라이선스·대체 가능성 비교·검수 및 관련 경로와 실행 계약 갱신 |
| **`animation-12-law`** | [animation-12-law/SKILL.md](animation-12-law/SKILL.md) | 애니메이션 12원칙 기반 타이밍·모션 비평 및 프리셋 참고 |
| **`blender-ucupaint-texturing`** | [blender-ucupaint-texturing/SKILL.md](blender-ucupaint-texturing/SKILL.md) | Blender Ucupaint 레이어 기반 텍스처 페인팅 보조 |

## 도구와 작업 환경

[고정 시점 비교](shared/reference-diff.md) · [비교 시트](shared/review_sheet.py) · [Unreal 프로젝트 폴더](shared/unreal-layout.md) · [엔진 촬영](shared/ue_capture.py) · [선택 스타일 명세](STYLE_TEMPLATE.md)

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

기본 연결은 `total`과 독립 도구 `total-board`, `total-comfy`, `total-scout`입니다. 같은 리포의 매체별 링크는 통합 링크 확인 후 정리합니다. 다른 대상이나 일반 폴더는 그대로 둡니다. 링크 환경에서는 원본 리포 읽기 권한이 필요합니다. `Path(skill_file).resolve(strict=True)`로 실제 파일 위치를 확인하고 그 폴더에서 상대 링크를 해석합니다. 외부 스킬은 `AGENT_SKILLS_DIR` 아래에 별도 연결합니다.

## 스타일 시트 만들기

레퍼런스 이미지를 묶은 시트나 1D LUT가 필요하면 프로젝트 내부(예: `art/style/<style_id>/raw/`)에 이미지를 두고 아래 명령을 실행합니다.
```powershell
uv run --no-project --with numpy --with pillow python skills/shared/compile_style_sheet.py `
  --style-dir <project_root>/art/style/<style_id> --init-doc
```
