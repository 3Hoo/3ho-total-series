# Total Series Production Skills (`skills/`)

`3ho-total-series`의 메인 에셋 제작 스킬(**`total-3d`**, **`total-pixel`**), 교체 가능한 지원·특화 스킬, 공용 규약·보조 스크립트 모음입니다.

- **공용 진입점**: 모든 에셋은 프로젝트 리포 루트의 **`ART.md`**를 읽고, **컨셉 논의 → 실제 게임 모습 기준 컨셉 아트 완성**을 거친 뒤 매체별 메인 스킬로 분기합니다([COMMON.md](COMMON.md)).
- **양방향 싱크 원칙**: 각 메인 스킬의 **`README.md`**(파이프라인 Mermaid 정본 + 단계별 모듈 목록)와 **`SKILL.md`**(실행 흐름 + 모듈 목록)는 항상 함께 갱신합니다.

```mermaid
flowchart TB
  ART["프로젝트 루트 ART.md 로드<br/>스타일 · 기존 에셋 · 작업 메모"] --> Concept["[공용 진입점] 컨셉 확정<br/>컨셉 논의 → 실게임 기준 컨셉 아트 완성"]
  Concept -->|3D 에셋| T3D["메인 스킬 · total-3d<br/>파츠 분할 → 형상 → 위상/UV → 텍스처 → 재질 → 조립 → 엔진 → 리깅/모션"]
  Concept -->|픽셀 · HD-2D| TPX["메인 스킬 · total-pixel<br/>매체 규격/분할 → 초안/작화 → 스타일/모션 → HD-2D 베이크 → 엔진"]
  T3D -.->|단계별 교체 가능 슬롯| Pool["기능 모듈 풀<br/>packages/* · total-comfy · recipes · 지원/외부 스킬"]
  TPX -.->|단계별 교체 가능 슬롯| Pool
  T3D --> Save["ART.md 갱신<br/>채택 결과 · 다음 작업 기록"]
  TPX --> Save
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
| **`total-scout`** | [total-scout/SKILL.md](total-scout/SKILL.md) · [README](total-scout/README.md) | 외부 신기술(Git·논문·블로그·문서) 단계 매핑, 라이선스·대체 가능성 비교·검수 및 모듈 표 양방향 갱신 |
| **`animation-12-law`** | [animation-12-law/SKILL.md](animation-12-law/SKILL.md) | 애니메이션 12원칙 기반 타이밍·모션 비평 및 프리셋 참고 |
| **`blender-ucupaint-texturing`** | [blender-ucupaint-texturing/SKILL.md](blender-ucupaint-texturing/SKILL.md) | Blender Ucupaint 레이어 기반 텍스처 페인팅 보조 |

## 3. 공용 규약 · 템플릿 · 보조 스크립트

| 경로 | 역할 |
| :--- | :--- |
| [COMMON.md](COMMON.md) | `ART.md` 세션 연속성, 공용 진입점, 유연한 점검 원칙, 모듈/싱크 규칙, UE 폴더 구조, 재사용 규칙 |
| [ART_TEMPLATE.md](ART_TEMPLATE.md) | 각 게임 프로젝트 리포 루트에 둘 `ART.md` 표준 템플릿 |
| [STYLE_TEMPLATE.md](STYLE_TEMPLATE.md) | 세부 6블록 스타일 명세가 필요할 때 쓰는 확장 템플릿 |
| `shared/` | 선택 보조 스크립트: `probe_env.py`(환경 탐지), `review_sheet.py`(진단 시트·스트립·Sanity), `compile_style_sheet.py`(레퍼런스 시트 컴파일) |

## 에이전트 스킬 디렉터리에 연결하기

개인 에이전트 환경(예: `pi`, Claude Code, Codex 등)에서 이 스킬을 인식하려면 리포 루트에서 아래 스크립트를 1회 실행합니다.

```powershell
pwsh scripts/link_skills.ps1 -TargetSkillsDir "<YOUR_AGENT_SKILLS_DIR>"
```

```bash
bash scripts/link_skills.sh "<YOUR_AGENT_SKILLS_DIR>"
```

링크로 설치한 경우 `../COMMON.md` 등 상대 참조는 링크 대상인 리포 원본 파일 기준으로 해석합니다. *(선택 외부 스킬 `blender-skills`, `unreal-skills`, `ue5-but-ue6-like`는 `$env:AGENT_SKILLS_DIR` 아래에 별도 설치·연결합니다.)*

## 프로젝트 리포에 `ART.md` 두기

프로젝트별 아트 스타일과 에셋 작업 이력은 이 `total` 리포가 아니라 **각 게임 프로젝트 리포 루트**에서 관리합니다.

1. [ART_TEMPLATE.md](ART_TEMPLATE.md)를 프로젝트 루트에 `ART.md`로 복사하고 프로젝트 개요·팔레트·카메라 기준·Do/Don't를 간단히 채웁니다.
2. 새 에셋을 시작하거나 이어갈 때 에이전트가 `ART.md`를 먼저 읽고, 진행 결과와 주요 결정을 `ART.md`의 작업 이력 표에 짧게 갱신합니다.
3. 레퍼런스 이미지를 묶은 시트나 1D LUT가 필요하면 프로젝트 내부(예: `art/style/<style_id>/raw/`)에 이미지를 두고 아래 명령을 실행합니다.
   ```powershell
   uv run --no-project --with numpy --with pillow python skills/shared/compile_style_sheet.py `
     --style-dir <project_root>/art/style/<style_id> --init-doc
   ```
