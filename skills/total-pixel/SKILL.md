---
name: total-pixel
description: 짧은 픽셀아트 의뢰·컨셉 아트·기존 .aseprite/FrameSet/적격 3D GLB에서 시작해 네이티브 헤드리스 엔진(packages/total-pixel)과 4-Track 라우팅(절차 코드·2D 소켓 리그·Blender 3D-to-Pixel G-Buffer·선택 AI 초안/Aseprite FBF)으로 다중 스타일 픽셀아트·VFX·오토타일·9-Slice·HD-2D 에셋을 제작하는 픽셀 메인 파이프라인 스킬.
---

# Total Pixel · HD-2D (`total-pixel`)

링크 설치 시 이 문서의 실제 경로(`Path(...).resolve(strict=True)`)를 먼저 구해 그 위치에서 상대 링크를 엽니다. 원본 읽기가 차단되면 필요한 권한을 요청합니다.

> **파이프라인 Mermaid 정본(SSOT) & 양방향 싱크**
> 전체 흐름도는 **[README.md](README.md)**에 있습니다. 이 `SKILL.md`는 `README.md`의 단계 ID(`ART → Concept → ArtistControls → P0 → P1/P2 → P3 → P4`)를 그대로 따라 진행하며, 단계나 레시피/도구 목록을 바꿀 때는 **`README.md`와 `SKILL.md`를 항상 함께 갱신**합니다.

- **기본 네이티브 코어**: **[`packages/total-pixel`](../../packages/total-pixel/README.md)** *(정준 `FrameSet`, MIT `.aseprite` Raw Asset IO, HD-2D DX `-Y`/GL `+Y` 베이크, `blob47` 타일, 9-Slice, `ModularRig2D`, `check_hd2d`, MP4/GIF 출력)*
- **VFX 권장 1순위 (Pixel Composer 설치 시)**: **[`pxc_bridge.py`](../../packages/total-pixel/total_pixel/pxc_bridge.py)** — `PXC_MCP_DIR` 환경변수로 로컬 MIT `Pixel Composer`를 연결해 60f→30f 멀티페이즈 VFX(`Telegraph → Bang → Peak → Hold → Decay → Smoke`)를 뽑고 네이티브 `.aseprite` + HD-2D 번들로 마감합니다. *(2D 픽셀 VFX에서 Blender 3D 리본은 품질 비교 결과 비권장·실험용입니다.)*
- **공식 Raw Asset (편집 원본)**: **`.aseprite`** *(3D의 `.blend`와 동일 위상)*. 모든 베이크 번들이 기본적으로 `.aseprite`(가시 아트 레이어 + 숨김 `_Height`/`_PartID`/`_Emit`/`_Normal3D` 메타 레이어·태그·피벗·9-Patch 슬라이스)를 MIT `aseprite-py`로 자동 생성하며, 인간이 Aseprite에서 직접 수정·저장한 파일은 `import_aseprite_to_frameset`으로 무손실 재임포트합니다.
- 공용 규약(`ART.md`, 공용 진입점, 유연한 점검 원칙, 모듈 관리, 재사용 규칙): **[COMMON.md](../COMMON.md)**
- 선택 외부 어댑터 안내(`pixel-composer-mcp` — 인간 아티스트의 인터랙티브 그래프 작업이 필요할 때만 `FrameSet`으로 연결): **[pixel-composer/README.md](pixel-composer/README.md)**
- 선택 시각화 보드(다중 후보·버전 비교가 필요할 때): **[total-board](../total-board/SKILL.md)**

> **라이선스 게이트 (`OQ-03`)**: `See-Through` 계열 모델은 상용 가중치 라이선스 실사 완료 전까지 프로덕션 기본 경로에서 제외합니다.

---

## 파이프라인 실행 흐름 (`README.md` 단계 ID와 1:1 싱크)

### `ART` · 프로젝트 컨텍스트 로드
- 프로젝트 리포 루트의 `ART.md`를 먼저 읽어 팔레트, 시점, 외곽선/디더 스타일, PPU·카메라·라이트 방향, 기존 에셋 메모를 파악합니다. 없으면 [ART_TEMPLATE.md](../ART_TEMPLATE.md)를 바탕으로 짧게 초안을 제안합니다.

### `Concept` · [공용 진입점] 컨셉 확정
- [COMMON.md §0](../COMMON.md#0-세션-연속성artmd-및-공용-진입점-concept)에 따라 게임 시점·디자인·분할 기준을 정합니다. 짧은 의뢰라면 프로젝트 자료를 바탕으로 원화나 직접 시안을 만들고 필요한 부분만 확인합니다.
- 기존 `.aseprite`, `FrameSet`, 적격 3D `.glb`/`.blend`, 또는 팔레트 변경 작업이면 [README.md §2](README.md#2-보유-자료별-중간-진입)를 참고해 해당 단계(`P1/P2` 또는 `P3`)로 바로 진입합니다.

### `ArtistControls` · 미감 선택과 조절
- [공용 판단 기준](../COMMON.md#artist-controls)에 따라 조절할 실루엣·색상군·타이밍과 고정할 셀·피벗·장비 경계를 구분합니다. 중간 진입 시에도 다시 그릴 범위가 커지는 선택을 찾습니다.

### `P0` · 규격 잠금 (`ArtProfile`: Projection · Tier · Style · Engine)
- 타겟 엔진(기본 **UE 5.9+/UE6** DirectX `-Y`, Godot/Unity OpenGL `+Y`), `1×` 논리 셀 크기, 발밑 피벗, 해상도 티어(`classic_pixel` / `mid_hd_pixel` / `hd_crisp`), 시점·방향 수, `mirror_safe`(비대칭 장비·광원 시 `False`), 필요한 동작만 확정합니다.
- `uv run --project packages/total-pixel total-pixel list-presets`로 내장 프리셋을 확인합니다:
  - **`PROJECTION_PRESETS`**: `side_scroll`, `topdown_4way`, `topdown_8way`, `oblique_3_4`, `isometric_2_1`, `hd2d_ortho`
  - **`STYLE_PRESETS`**: `crosscode_16bit`, `maplestory_sd`, `dnf_action`, `octopath_hd2d`, `celeste_crisp`, `metal_slug_shaded`

### `P1/P2` · 4-Track 라우팅 & 정준 `FrameSet` 잠금
- **Artist Controls · 실루엣**: 전 방향·전 프레임을 찍기 전에 대표 포즈를 실제 게임 배경의 1배율과 정수배 확대로 보여 줍니다. 예를 들어 발 피벗과 무기를 고정하고 머리 폭만 바꿔 비교합니다. 방향이 미결이면 위임받지 않은 한 본작화를 보류하고, 수정 시 대표 포즈부터 다시 봅니다.
- **Artist Controls · 전개**: 대표 색면과 핵심 포즈의 정속 재생에서 명암·타이밍을 확인한 뒤 세부 작화와 중간 프레임으로 확장합니다. 타일은 작은 접합 샘플, UI는 늘린 한 장, VFX는 예비·피크·소멸 구간을 먼저 봅니다. 이미 정한 항목은 재질문하지 않습니다.

에셋 유형과 목표 게임 아트 문법에 맞는 **최소 비용·최고 품질 트랙**만 선택해 정준 `FrameSet`(`base`, `height`, `part_id`, `emit`, `normal_3d`, `ms`, `pivot`, `source_sha256`)으로 합류시킵니다.

| 트랙 | 최적 적용 대상 (예시 게임 스타일) | 핵심 모듈 / 도구 | 핵심 이점 · 주의 |
| :--- | :--- | :--- | :--- |
| **Track A** *(VFX · 환경 · UI)* | **멀티페이즈 스킬 VFX** (`Telegraph→Bang→Smoke`), `cardinal16`/`blob47` 오토타일, 9-Slice, 슬래시·심리스 노이즈 | **1순위: `pxc_bridge.py`** (Pixel Composer MIT 60f→30f) / 무설치·CI·슬래시·노이즈: `gpu_vfx.py` (`moderngl` GLSL 330), `tileset.py`, `nine_slice.py` | Pixel Composer의 유기적 파티클·타이밍 연출 + 네이티브 HD-2D/DX `-Y`/`.aseprite` 자동 마감 (`inner_part_edges=False` 권장) |
| **Track B** *(2D 소켓 리그)* | 장비·헤어 교체, 다층 캐릭터 | [픽셀 장비 교체](../../recipes/pixel/equipment-swap.md) | 포즈를 공유하는 교체 부품 |
| **Track C** *(3D-to-Pixel — 캐릭터/소품)* | 크로스코드형 4/8방향 일관 캐릭터, 곡면 소품(HD-2D), 회전 무기·메카 | `total_pixel.blender_bake` (Blender 5.2 헤드리스 격리 CLI, `GPL-3.0` 프로세스 경계) | 다방향 실루엣 일관성 + **True 3D 카메라 공간 노말**(높이 근사보다 곡면·잠금쇠 입체감 압도). **2D 픽셀 VFX 리본(`blender_vfx.py`)은 품질 비교 결과 비권장(실험용)** |
| **Track D** *(AI 초안 / FBF / MIT 어댑터)* | 특수 2D 키포즈, 초상화, 소형 도트(`16~32px`), 인간 1px 외과 수술 마감, 외부 노드/프리셋 재사용 | `aseprite_io.py` (MIT 네이티브 `.aseprite`), ComfyUI [`pixel-art-moss`](../total-comfy/workflows/pixel-art-moss.md) *(선택 1× 정지 초안)*, `adapters.py` (`Material Maker`, `pixelfx`/`spritefx`) | AI 초안은 정지 1× 전용. 외부 MIT 툴과 `.aseprite` 인간 수정본 모두 `FrameSet`으로 무손실 합류 |

- **VFX 다중 스타일 전략**: 단일 이펙트 프리셋에 묶지 말고, 해상도·프레임 타이밍(예비/피크/히트스톱/소멸)·실루엣 레이어 조합·램프·외곽선·디더(`bayer2`/`4`/`8`/`none`, **오차확산 금지**)를 목표 게임 문법에 맞게 설계합니다(`packages/total-pixel/examples/multistyle_proof.py` 참조).

### `P3` · 네이티브 Style & 엔진 번들 베이크
- **노말 계산 불변식 (`Post-Deformation · Pre-Outline/Dither`)**:
  - 변형 및 1px 교정 이후, **외곽선·디더 이전**의 `normal_3d`(Track C 우선) 또는 `part_id` 클램프 높이장에서 탄젠트 노말을 계산합니다.
  - **UE 5.9+/UE6**: DirectX `-Y` (`ny = -dh/dy`) / **Godot·Unity**: OpenGL `+Y` (`ny = +dh/dy`). 투명 배경과 외곽선은 중립 **`#8080FF`**(`128, 128, 255`)로 고정하고 `mask`에서 외곽선·발광의 동적 수광을 차단합니다.
- **스타일 패스 순서**: 하드 알파 → 선택 `de_stray` → 본체 Bayer 디더 & Hue-Shift 팔레트 양자화 → **보호 외곽선 후처리**(`tinted`/`selective`는 24단계 양자화로 색상 폭발 방지) → 투명 RGB 엣지 블리드(`alpha=0` 유지).
- **엔진 번들 출력 (`pixel_scale=1` 강제)**:
  - 캐릭터/VFX/소품: `bake_hd2d_bundle(..., guard_px>=2)` → `*_albedo/normal/mask/emissive/(orm).png` + `*_lit_preview.gif` + `*.hd2d.json`(`cell_pivot`, `texel_density_ppu`, `sampling_mode`, `camera_subpixel_offset_ready: true`, `mip_policy: "no_mips"`) + `*.paper2d.json`(정확 GCD `fps`/`frame_run`).
  - 타일셋: `bake_tileset_bundle(..., gutter_px=2)` → 전 채널 동기 2px 외삽 거터 + `*.tileset.json`.
  - UI 9-Slice: `bake_9slice_bundle(...)` → 크롭 마스터(`bounds: [0,0,w,h]`), 정규화 UMG 마진(`0..1`), 디더/무늬 UI는 **`mode="repeat"`** 필수, 5종 스트레스 4코너 0px 일치 검증 + `*.9slice.json`.

### `P4` · 오프라인 무결성 감사 · 시각 검수 · 엔진 적용 & `ART.md` 갱신
- **자동 감사 (`total-pixel check <manifest>`)**: SHA-256, 하드 알파, 가드 여백 침범 `0`, `cell_pivot`, 배경/외곽선 `#8080FF`, 노말 단위 벡터 길이(`[0.95..1.05]`, `nz > 0`), 본체 팔레트 상한, 타일 동기 거터, 9-slice 4코너 0px, Paper2D GCD 검증.
- **시각 검수 (`total-pixel review <manifest> --out review.png --zoom 4`)**: `1×` 원본·Nearest 확대·다크/라이트 배경·`Mask_RGB`(주의: **`A=emission`이므로 절대 알파 합성 금지**)·`Mask_Emit`·`Normal_DX/GL`·4각도 광원 프리뷰를 직접 눈으로 대조합니다. 필요 시 `../shared/review_sheet.py --resample nearest`를 병행합니다.
- **UE 5.9+/UE6 적용 체크**: `Normal`/`Mask`/`ORM`은 `sRGB = False`, `Mip Gen Settings = NoMipmaps`, `Point` 또는 `fwidth` 기반 Sharp-Bilinear Texel AA 적용. 마무리 시 프로젝트 루트 `ART.md`를 간결히 갱신합니다.
- **Artist Controls · 인계**: 실제로 분리해 둔 색상군·레이어·프레임 길이 등의 편집 위치와 재출력 범위를 알려 줍니다. 대표 선택지와 복원본을 1배율로 확인하고 피벗·외곽선·장비 겹침·수작업 픽셀·보조 맵을 대조합니다. 변경 후 영향받은 번들은 다시 검증합니다.

---

## 요소별 레시피

| 상황 | 먼저 읽을 문서 |
|---|---|
| `P1/P2` · 같은 포즈에서 손에 든 장비만 바꿀 때 | [소켓·레이어·교체 검수](../../recipes/pixel/equipment-swap.md) |

## 단계별 레시피 · 도구 · 워크플로 목록 (교체 가능한 모듈 풀)

> 신기술 교체·패치·삭제 시 해당 모듈과 **[README.md](README.md)의 표**를 함께 갱신합니다.

| 단계 ID | 네이티브 패키지 (`packages/total-pixel`) | 내장 레시피 (`pixel-composer/references/`) | ComfyUI / 외부 도구 | 선택 보조 도구 |
| :--- | :--- | :--- | :--- | :--- |
| `Concept` | — | — | `ART.md`, `text-to-image-moss`, `text-to-image-krea2`, `image-edit-qwen` | — |
| `ArtistControls` | — | [미감 선택과 조절](../COMMON.md#artist-controls) | — | 대표 시안 · 편집 원본 · `ART.md` |
| `P0` | `frames.py` (`PROJECTION_PRESETS`, `FrameSet`, `SliceSpec`), `style.py` (`STYLE_PRESETS`) | [hd2d.md](pixel-composer/references/hd2d.md), [ui-9slice.md](pixel-composer/references/ui-9slice.md), [tileset.md](pixel-composer/references/tileset.md), [icon.md](pixel-composer/references/icon.md) | — | `total-pixel list-presets`, `ART.md` |
| `P1/P2` | `pxc_bridge.py` (**Pixel Composer 60f→30f VFX 1순위**), `gpu_vfx.py` (무설치 GLSL 330/슬래시·심리스 노이즈), `vfx.py`, `tileset.py` (`cardinal16`/`blob47`), `nine_slice.py`, `rig2d.py`, `blender_bake.py` (적격 `.glb` 전용), `aseprite_io.py` (MIT `.aseprite`), `adapters.py` | [vfx.md](pixel-composer/references/vfx.md), [character-rig.md](pixel-composer/references/character-rig.md), [tileset.md](pixel-composer/references/tileset.md), [icon.md](pixel-composer/references/icon.md), [pitfalls.md](pixel-composer/references/pitfalls.md) | `pixel-composer-mcp` (`PXC_MCP_DIR`), [`pixel-art-moss`](../total-comfy/workflows/pixel-art-moss.md) *(선택)*, `Material Maker`/`pixelfx` *(선택 MIT)* | [`animation-12-law`](../animation-12-law/SKILL.md), `video.py` (`export-video` MP4/GIF) |
| `P3` | `style.py` (`apply_style_frameset`), `hd2d.py` (`bake_hd2d_bundle`, `export_paper2d_json`), `tileset.py` (`bake_tileset_bundle`), `nine_slice.py` (`bake_9slice_bundle`) | [hd2d.md](pixel-composer/references/hd2d.md), [ui-9slice.md](pixel-composer/references/ui-9slice.md) | — | `total-pixel bake-hd2d / bake-tileset / bake-9slice` |
| `P4` | `qa.py` (`check_hd2d`, `check_sheet`, `render_review_board`) | [hd2d.md](pixel-composer/references/hd2d.md), [pitfalls.md](pixel-composer/references/pitfalls.md) | `total-pixel check / review` | [`review_sheet.py --resample nearest`](../shared/review_sheet.py), [`total-board`](../total-board/SKILL.md), `unreal-skills` |

---

## 실행 예제

### 1. 멀티스타일 종합 증명 (`multistyle_proof.py` — 6종 VFX · `blob47` 타일/9-Slice · Track B 소켓 리그 · Track C Blender 5.2)
```powershell
uv run --project packages/total-pixel python packages/total-pixel/examples/multistyle_proof.py `
  --out packages/total-pixel/runs/phase2_proof `
  --char-glb <eligible_character.glb> --prop-glb <eligible_prop.glb>
```
*(Blender 없이 빠른 2D/VFX/타일/리그만 실행하려면 `--skip-blender`를 붙입니다.)*

### 2. Relay Terrace (4방향 기본 샘플)
`samples/relay_terrace.py`는 원본 도안을 포함한 재현 가능한 4방향 샘플입니다(Pillow + Lua 배치 Aseprite 필요).
```powershell
uv run --with pillow python samples/relay_terrace.py <output-dir> <aseprite-executable>
```
[스타일과 납품 규격](samples/relay-terrace.md)
