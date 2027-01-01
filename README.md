# 3ho-total-series

짧은 아이디어에서 게임 에셋을 만들고 필요한 부분만 다시 고치는 제작 도구 모음입니다. 예를 들어 “검붉은 천이 달린 해적 단검을 만들고 싶어”로 시작할 수 있습니다. 에이전트는 기존 자료를 확인하고 **수정하기 쉬운 코드로 먼저 제작**합니다. 직접 만들기 어려운 부분에만 [ComfyUI](skills/total-comfy/SKILL.md) 같은 특화 도구를 선택합니다.

[![심해룡의 향로 제작 계보: 아홉 가지 원화에서 한 안을 골라 세 가지 조형 방법을 비교한 모습](examples/maps/atlas.webp)](examples/README.md)

**[여섯 작품의 제작 계보 보기 →](examples/README.md)** — Meridian 소품 다섯 점과 [SF 부유체 Vesper](examples/maps/vesper.webp)의 분해·제작·검수 과정입니다. 현행 스킬을 정립하기 전의 실험도 포함합니다.

## 시작하기

1. 게임 프로젝트에서 [Total](skills/total/SKILL.md)에 아이디어나 기존 에셋을 전달합니다. 에이전트는 프로젝트 `ART.md`를 확인하고 [작업 공간](skills/README.md#게임-프로젝트의-작업-공간)에 텍스트 컨셉과 파츠·부품별 생성 계획을 기록합니다. 캐릭터·프롭은 이 계획을 사용자와 먼저 논의합니다.
2. 계획 합의 후 참고 이미지와 별도로 **전체와 모든 파츠·부품의 제작용 원화**를 각도별로 만듭니다. 캐릭터는 중립 A/T 포즈, 프롭은 대기 상태로 디자인 전체를 검수받습니다.
3. [한 파츠씩 완성·검수하고 사용자 확인](skills/total/SKILL.md#캐릭터와-프롭의-필수-사용자-확인)을 받은 뒤 다음으로 넘어갑니다. 전부 승인받으면 중립 상태로 조립해 [원화와 대조](skills/total/SKILL.md#정량-검증과-수정-루프)합니다. 요청한 연출만 별도로 만듭니다. 글이나 화면 주석으로 수정할 곳을 알리거나 [조절 입력](skills/total/SKILL.md#artist-controls)을 직접 바꿀 수 있습니다.
4. 새 세션에 에셋 이름을 알려 주면 [진행 지도](skills/total/templates/handoff.md)와 현재 파츠 기록에서 이어갑니다.

[제작 원칙](DIRECTION.md) · [구조와 결정](docs/learn/index.html) · [검증 범위](docs/dev/total-series-roadmap/handoff.md) · [개발 인덱스](docs/dev/INDEX.md)

초기 [두상](research/legacy-models/total-head/showcase/README.md)·[소품](research/legacy-models/total-prop/showcase/README.md)·[전신](research/legacy-models/total-body/showcase/README.md) 실증은 해당 에셋에 한정된 읽기 전용 자료입니다.

## 디렉터리 구성

| 경로 | 구분 | 역할 및 현재 상태 |
|---|---|---|
| [examples/](examples/README.md) | 제작 계보 | 단계별 도판, 방법 비교, 부분 수정과 재검수 사례 |
| [skills/](skills/README.md) | 에셋 제작과 재개 | [Total](skills/total/SKILL.md), 프로젝트용 양식, 매체별 기술 참조 및 독립 도구 |
| [recipes/](recipes/README.md) | 요소별 제작법 | 언제 어느 방법을 쓰고 무엇을 확인할지 설명합니다. 예: [표면 재질](recipes/3d/surface-pbr.md), [픽셀 장비 교체](recipes/pixel/equipment-swap.md) |
| [packages/total-core](packages/total-core/README.md) | 공용 코어 (Tier 1) | Rust GLB 로더·FK·IK, 정준 좌표, 소켓, 기하·UV 처리 |
| [packages/total-retopo](packages/total-retopo/README.md) | Stage 2 리토포 (Tier 1) | 형상별 OpenClare 리토포와 Blender 정적 LOD 감면·[삼각형과 자기교차 진단](packages/total-retopo/README.md#static-mesh-audit) |
| [packages/total-texture](packages/total-texture/README.md) | Stage 3 텍스처 (Tier 1) | GLB 가이드·표면별 역투영과 복원·기하 그래디언트·색상 및 노멀 데칼 |
| [packages/total-lowpoly](packages/total-lowpoly/README.md) | 손맵 GLB 검사 | 재질별 알파·필터 확인과 삼각형별 텍셀 밀도 분포 |
| [packages/total-material](packages/total-material/README.md) | Stage 4 재질·프리뷰 (Tier 1) | 슬롯·표면별 재질, 경량 프리뷰(`total-preview`), 배치별 룩 보정, `M_`/`MI_` 레시피 |
| [packages/total-motion](packages/total-motion/README.md) | Stage 8 모션 (Tier 1) | 클립 출처·리타겟·포즈 연결·스킨 검사·게임 설정 인계 ([설계](docs/dev/total-motion/handoff.md)) |
| [packages/total-pixel](packages/total-pixel/README.md) | 픽셀 · HD-2D 코어 (Tier 1) | 무의존 헤드리스 `FrameSet`, 6종 스타일 문법, Post-Deform HD-2D(DX `-Y`/GL `+Y`), `cardinal16`/`blob47` 오토타일, 9-Slice, 2D 소켓 리그, 결정론적 VFX(7종), Blender 3D-to-Pixel G-Buffer |
| [research/legacy-models](research/legacy-models/README.md) | 레거시 아카이브 (Tier 3) | 초기 부위별 UE 5.9 검증 아카이브(`total-head`, `total-prop`, `total-body`) — 읽기 전용 |
| `research/` | 선행 탐색 (Tier 3) | 선행 탐색 기록 (`character-topo`, `face-head`, `rig-graph-head`) |

## 사전 요구 사항 및 환경 변수

- 제작 환경 기준은 Windows 11, Blender 5.2, 라이브 엔진 검증은 Unreal Engine 5.9입니다. 공용 코어 설치에는 Python 3.12와 Rust 1.94+가 필요합니다. GPU·VRAM 요구량은 선택한 도구와 모델에 따라 달라집니다.

| 환경 변수 | 기본 탐색 경로 (gitignored `.local/` 또는 PATH) | 용도 |
|---|---|---|
| `BLENDER_BIN` / `BLENDER_EXE` | PATH `blender` 또는 OS 표준 설치 경로 | 헤드리스 Blender 5.2 CLI |
| `UE_ROOT` / `UE_EDITOR_EXE` | `.local/UE_5.9` 또는 PATH `UnrealEditor-Cmd` | Unreal Engine 5.9 D3D12/MCP 라이브 검증 |
| `COMFY_URL` / `COMFYUI_DIR` | `http://127.0.0.1:8188` / `.local/ComfyUI` | 로컬 ComfyUI 실행 및 커스텀 노드 브리지 |
| `TOTAL_REFS_DIR` | `.local/refs` 또는 `data/raw/refs` | CC0 벤치마크 입력 메시(`jrpg_chest`, `barramundi`, `rock_07`, Human Base Meshes) |
| `AGENT_SKILLS_DIR` | `skills/` | 선택 외부 서드파티 스킬(`blender-skills`, `unreal-skills` 등) 경로 |

## 빠른 실행 및 검증

1. **공용 코어·텍스처·재질 설치와 에이전트 스킬 링크(선택):**
   ```powershell
   python -m pip install -e packages/total-core -e packages/total-texture -e packages/total-material
   python -m pip install pytest trimesh open3d
   pwsh scripts/link_skills.ps1 -TargetSkillsDir "<YOUR_AGENT_SKILLS_DIR>"
   ```

2. **코어·텍스처·재질 및 공용 스킬 테스트 실행:**
   ```powershell
   python -m pytest -q packages/total-core/tests packages/total-texture/tests packages/total-material/tests
   uv run --project packages/total-pixel --with pytest pytest -q packages/total-pixel/tests
   python -m pytest -q skills/shared/test_probe_env.py skills/shared/test_review_sheet.py skills/total-3d/scripts/test_scripts.py skills/total-comfy/test_run_workflow.py skills/total-comfy/test_describe_workflow.py skills/total-comfy/test_install_nodes.py skills/total-comfy/test_install_models.py
   ```

3. **위성 런타임 플러그인 설치:**
   - ComfyUI 커스텀 노드(`3Hoo/3HoComfyCustomNodes`, `nodes.txt` 자동 설치): `pwsh skills/total-comfy/install_nodes.ps1 -ComfyUI "<COMFYUI_DIR>"`
   - Blender 대화형 뷰포트 리토포(선택): `3Hoo/3ho-blender-extensions`

## GLB에서 검수 시트까지

권리가 확인된 단독 GLB를 사용합니다. 예시는 CC0 에셋 전용이며, 실제 출처에 맞는 사용권을 선언합니다. 무텍스처 메시도 재질 단계부터 바로 열 수 있습니다.

```powershell
total-preview render --mesh part.glb --source-license CC0-1.0 --out bare
total-texture guides --mesh part.glb --source-license CC0-1.0 --out guides
total-texture bake --mesh part.glb --guides guides --images observations --image-license CC0-1.0 --out painted
total-material define --mesh part.glb --textures painted --out material
total-preview render --material material --out check
```

- 전사에는 비반복 UV와 가이드에 정렬된 관측 PNG 10장(`<view_id>.png`)이 필요합니다. `--slot`·`--surface`·`--uv-set`으로 대상을 좁힙니다. 복원 근거가 없어 `textures.json`이 발행되지 않으면 진단 마스크를 확인합니다.
- 외부 맵과 셰이더 설정은 `--spec`으로 지정합니다. [조립·인계](docs/dev/total-material/implementation-spec.md)는 검수한 정의와 원본 GLB가 필요합니다. 프리뷰가 실제 엔진 승인을 대신하지 않습니다.
- [공용 코어](packages/total-core/README.md)는 설치 때 Rust 확장을 빌드합니다. Windows에서는 MSVC 도구가 필요합니다. Windows 일회용 콘솔의 첫 기동이 지연되거나 Canvas의 내장 Python과 충돌하면 설치한 환경에서 `python -I -m total_material.cli`로 실행합니다.

## 운영 불변식

- **소켓 및 파츠 분리**: 정준 좌표(`+Z` 위, `-Y` 정면, `+X` 좌측)와 명시적 `owner/mate` 소켓(가변 짝수 `neck` `N >= 8`, `scalp`, `SOCKET_*`)을 준수하며 분리 파츠를 단일 메시로 병합하지 않습니다.
- **품질 · 라이선스 · 무경로 방어선**: 기본 도형 변형 대역 메시를 3D 검증에 사용하지 않으며, 상용 허용 라이선스(`MIT`/`Apache-2.0`/`BSD`/`CC0`/격리 `GPL-3.0`)와 무개인경로 이식성 규칙을 강제합니다. [모션 가중치 예외](docs/dev/total-motion/functional-spec.md)는 지정한 모델의 로컬 추론에 한정합니다.
