# Total Series Production Skills (`skills/`)

`3ho-total-series` 모노레포에 내장된 게임·애니메이션 프로덕션용 엔드투엔드 스킬 세트(**`total-board`**, **`total-3d`**, **`total-pixel`**, **`total-vfx`**, **`total-comfy`**)와 공용 규약·스크립트(**`COMMON.md`**, **`STYLE_TEMPLATE.md`**, **`shared/`**)입니다.

전체 아키텍처와 모듈 관계는 [시리즈 학습 청사진](../docs/learn/index.html)과 [전체 마일스톤 Handoff](../docs/dev/total-series-roadmap/handoff.md)에서 확인합니다.

## 구성

| 경로 | 스킬명 / 역할 | 핵심 범위 |
| :--- | :--- | :--- |
| [total-board/SKILL.md](total-board/SKILL.md) | `total-board` | 매체 공통 Unreal Canvas(단독 `.exe` + MCP) 제작 관리: 자료 출처 → 제작 계보 → 버전별 검수 → 게임 적용·인계, 공용 내장 Script 템플릿(`total-board/canvas/`) |
| [total-3d/SKILL.md](total-3d/SKILL.md) | `total-3d` | 컨셉 → 파츠 분할/조립·PCG 계획 → Stage 1~4(하이폴리·리토포·`BakeForge`·경량 프리뷰) → `UEImport` → 리깅·모션(`MotionBricks`·`Kimodo`·VLM 키잉·`Control Rig`·시뮬레이션·`RGBMoCap`) → 검수1~5 |
| [total-pixel/SKILL.md](total-pixel/SKILL.md) | `total-pixel` | ComfyUI(`pixel-art-moss`) × Aseprite × Pixel Composer(내장 `pixel-composer/` 가이드·레퍼런스 포함) 3도구 `FrameSet` 기반 HD-2D·클래식 픽셀아트 |
| [total-vfx/SKILL.md](total-vfx/SKILL.md) | `total-vfx` | Unreal Engine Niagara / Substrate / Sequencer 게임 VFX 파이프라인 |
| [total-comfy/SKILL.md](total-comfy/SKILL.md) | `total-comfy` | 로컬 ComfyUI 번들 워크플로 카탈로그(`samples.md`), `run_workflow.py`, 위성 커스텀 노드 자동 설치(`nodes.txt`) |
| `shared/` | 공용 스크립트 | `probe_env.py`(환경·워크플로 탐지), `review_sheet.py`(진단 시트·Pre-VLM Sanity), `compile_style_sheet.py` |
| [COMMON.md](COMMON.md) | 공용 규약 | 용어, 자율성/이중 토글 게이트, `L1→L4` 시각 비평 루프, UE 5.8→UE6 폴더 구조, 재사용 규칙 |

## 에이전트 스킬 디렉터리에 연결하기

개인 에이전트 환경(예: `pi`, Claude Code, Codex 등)에서 이 스킬을 바로 인식하려면 리포 루트에서 아래 스크립트를 1회 실행해 디렉터리 링크(Windows Junction / POSIX Symlink)를 생성합니다.

```powershell
pwsh scripts/link_skills.ps1 -TargetSkillsDir "<YOUR_AGENT_SKILLS_DIR>"
```

```bash
bash scripts/link_skills.sh "<YOUR_AGENT_SKILLS_DIR>"
```

링크로 설치한 경우 `../COMMON.md` 등 상대 참조는 링크 대상인 리포 원본 파일 기준으로 해석합니다.

*(선택 외부 스킬 `blender-skills`, `unreal-skills`, `ue5-but-ue6-like`는 `$env:AGENT_SKILLS_DIR` 아래에 별도 설치·연결하여 사용합니다.)*

## 스타일 프로파일 추가

1. 원화/레퍼런스를 `skills/total-3d/style/<style_id>/raw/` 또는 `skills/total-vfx/references/style/<style_id>/raw/`에 배치합니다.
2. 아래 명령으로 시트와 1D LUT를 자동 컴파일합니다.
   ```powershell
   uv run --no-project --with numpy --with pillow python skills/shared/compile_style_sheet.py `
     --style-dir skills/total-3d/style/<style_id> --init-doc
   ```
3. 생성된 문서를 [STYLE_TEMPLATE.md](STYLE_TEMPLATE.md) 기준에 맞게 채웁니다.
