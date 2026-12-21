---
name: total-pixel
description: 확정된 컨셉 아트(또는 기존 .aseprite/FrameSet)로부터 게임용 HD-2D 및 클래식 픽셀아트(캐릭터·UI 9-slice·VFX·타일맵·아이콘·소품)를 ComfyUI, Aseprite, Pixel Composer 조합으로 제작하는 픽셀 메인 파이프라인 스킬.
---

# Total Pixel · HD-2D (`total-pixel`)

> **파이프라인 Mermaid 정본(SSOT) & 양방향 싱크**
> 전체 흐름도는 **[README.md](README.md)**에 있습니다. 이 `SKILL.md`는 `README.md`의 단계 ID(`ART → Concept → P0 → P1 → P2 → P3 → P4`)를 그대로 따라 진행하며, 단계나 레시피/도구 목록을 바꿀 때는 **`README.md`와 `SKILL.md`를 항상 함께 갱신**합니다.

- 공용 규약(`ART.md`, 공용 진입점, 유연한 점검 원칙, 모듈 관리, 재사용 규칙): **[COMMON.md](../COMMON.md)**
- Pixel Composer 내장 상세 가이드(3도구 `FrameSet` 계약, `GraphBuilder`/`PixelStyleSpec`/`hd2d` API, 인터뷰 참고): **[pixel-composer/README.md](pixel-composer/README.md)** *(별도 스킬로 중복 분리하지 않음)*
- 선택 시각화 보드(다중 후보·버전 비교가 필요할 때): **[total-board](../total-board/SKILL.md)**

---

## 파이프라인 실행 흐름 (`README.md` 단계 ID와 1:1 싱크)

### `ART` · 프로젝트 컨텍스트 로드
- 프로젝트 리포 루트의 `ART.md`를 먼저 읽어 팔레트, 외곽선/디더 스타일, PPU·카메라·라이트 방향, 기존 에셋 메모를 파악합니다. 없으면 [ART_TEMPLATE.md](../ART_TEMPLATE.md)를 바탕으로 짧게 초안을 제안합니다.

### `Concept` · [공용 진입점] 컨셉 확정
- [COMMON.md §0](../COMMON.md#0-세션-연속성artmd-및-공용-진입점-concept)에 따라 **컨셉 논의 → 실제 게임 화면·배경 기준의 컨셉 아트**를 확보합니다.
- 기존 `.aseprite`, `FrameSet`, 또는 팔레트 변경 작업이면 [README.md §2](README.md#2-보유-자료별-중간-진입)를 참고해 해당 단계(`P2`/`P3`)로 바로 진입합니다.

### `P0` · 매체 규격 & 분할 설계 (Spec & Split)
- 타겟 엔진(기본 **UE 5.9/UE6** — DirectX `-Y` 노말, UMG 정규화 `0..1` Margin), `1×` 논리 셀 크기, 발밑 피벗, 시점, 필요한 방향·동작만 확정합니다(정적 에셋에 불필요한 걷기·뒷면 생성 금지).
- 도메인 트랙과 레이어/`FrameSet`(`base`, `height`, `part_id`, `emit`) 분할을 정합니다:

| 도메인 트랙 | 확인 시점(권장) | 핵심 경계 | 내장 레퍼런스 |
| :--- | :--- | :--- | :--- |
| **캐릭터** (`C1 rig_bake` / `C2 drawn` FBF / `C3 3d_gbuffer`) | 파츠 분할 직후 1회 확인 | `≥32×48`·회전 `≤±35°`는 `C1`, 소형/대변형은 `C2`, 강체 무기·메카는 `C3`. 비대칭 장비·광원·문양 시 단순 좌우 반전 주의 | [character-rig.md](pixel-composer/references/character-rig.md) |
| **UI & 9-Slice** | 자율 완주 기본 | `border`·`content`·`pivot` 분리 `*.9slice.json`, Bayer 패턴은 `mode="repeat"` + 반복 주기 정수배(`Scale` 금지), `Node_9Slice` 4코너 0px 확인 | [ui-9slice.md](pixel-composer/references/ui-9slice.md) |
| **HD-2D / 2D VFX** | 자율 완주 기본 | `GraphBuilder` + `Node_Particle`(`as_legacy_graph()` + `graph.emitter()`) / `Node_Shape` / `hlsl()` → `albedo` + 휘도 분리 `emissive` + 볼륨 `normal` | [vfx.md](pixel-composer/references/vfx.md) |
| **타일맵 · 소품 · 아이콘** | 자율 완주 기본 | 지면·수직면·이음매(`Node_Offset 0.5`)·2×2/3×3 반복·가림 순서 확인 | [tileset.md](pixel-composer/references/tileset.md) · [icon.md](pixel-composer/references/icon.md) |
| **공용 기능 지도 · 함정** | 상시 참조 | 968종 노드 조회(`search_nodes`), 경로 공백 제약 및 런타임 함정 | [capabilities.md](pixel-composer/references/capabilities.md) · [pitfalls.md](pixel-composer/references/pitfalls.md) |

### `P1` · 초안 & 베이스 작화 (Draft & Pixel Art)
- **ComfyUI** ([pixel-art-moss](../total-comfy/workflows/pixel-art-moss.md)): 선택적 `1×` 정지 원화 초안(`pxl8x` + SpriteFusion/Unfaker)만 담당합니다. 애니메이션 프레임·노말맵·9-slice 생성에는 쓰지 않습니다.
- **Aseprite (`aseprite-mcp`)**: 1px 미세 수정, 파츠 레이어 분리, FBF 작화, 비트맵 텍스트, 태그·9-patch `slices`의 단일 편집 원본(`.aseprite`)으로 관리합니다.

### `P2` · 스타일 · 리깅 · 애니메이션 · VFX (Style & Motion)
- **Pixel Composer (`pixel-composer-mcp`)**: 절차적 그래프(`GraphBuilder`), 스타일 축(`PixelStyleSpec`: 외곽선/팔레트/디더), 관절 리깅 포즈 굽기(`armature`), 2D/HD-2D VFX, 9-slice 검증을 수행합니다. Aseprite에서 손으로 다듬은 픽셀은 덮어쓰지 않고 `FrameSet`으로 스타일·맵만 재적용할 수 있습니다.
- 소형/대변형 캐릭터는 Aseprite FBF로 작업합니다.

### `P3` · HD-2D 맵 & 시트 베이크 (Bake Bundle)
- **노말 계산 시점**: 변형·1px 교정 이후, **외곽선·디더 이전**의 `part_id`/높이장에서 탄젠트 노말(UE DirectX `-Y`, `Node_Normal` `Flip X=True, Flip Y=True`)을 계산합니다. 투명 배경·외곽선은 중립 `#8080FF`(127..128)로 채우고 `mask`에서 외곽선·발광의 동적 수광을 차단합니다.
- **1× 네이티브 & Subpixel 대응**: 월드·캐릭터·VFX는 `1×` 네이티브 텍스처 + 사방 `guard_px >= 1`(기본 `2px`) + 투명 RGB 엣지 블리드(`edge_bleed=True`, 하드 알파 `0/255`) + `*.hd2d.json`(`cell_pivot`, `texel_density_ppu`, `sampling_mode`, `camera_subpixel_offset_ready: true`, `mip_policy: "no_mips"`)을 기본 규격으로 유지합니다([hd2d.md](pixel-composer/references/hd2d.md)).

### `P4` · 시각 확인 · 엔진 적용 & `ART.md` 갱신 (Review & Engine)
- **시각 확인**: `../shared/review_sheet.py --resample nearest`로 `1×` 원본·Nearest 확대·실제 배경·`Mask_RGB`(A=발광 미합성)·`Normal_DX`·360° 광원 프리뷰·9-slice 확장 결과를 픽셀 사실 위주로 확인합니다.
- **선택 보조 검사**: 필요 시 `check_hd2d(manifest)`(`*.hd2d.json`·`*.9slice.json`), `check_sheet`, Aseprite `lint_sprite`/`compare_frames`/`get_bounds`를 활용합니다.
- **납품 묶음**: 편집 원본 `.aseprite`, `FrameSet` 스냅샷, 동기화된 1× 무손실 PNG 시트(`albedo`/`normal`/`mask`/`emissive`/선택 `orm`), 매니페스트(`*.hd2d.json` 또는 `*.9slice.json`), 360° 광원 GIF 및 배경 합성 미리보기.
- 마무리 시 프로젝트 루트 `ART.md`의 에셋 작업 이력을 간결히 갱신합니다. (Canvas 보드를 썼다면 채택본을 연결합니다.)

---

## 단계별 레시피 · 도구 · 워크플로 목록 (교체 가능한 모듈 풀)

> 신기술 교체·패치·삭제 시 해당 모듈과 **[README.md](README.md)의 표**를 함께 갱신합니다.

| 단계 ID | 내장 레시피 (`pixel-composer/references/`) | 도구 / API | ComfyUI 워크플로 (`../total-comfy/workflows/`) | 선택 보조 도구 |
| :--- | :--- | :--- | :--- | :--- |
| `Concept` | — | `ART.md`, 이미지 생성(선택) | `text-to-image-moss`, `text-to-image-krea2`, `image-edit-qwen` | — |
| `P0` | [pixel-composer/README.md](pixel-composer/README.md), [character-rig.md](pixel-composer/references/character-rig.md), [ui-9slice.md](pixel-composer/references/ui-9slice.md), [vfx.md](pixel-composer/references/vfx.md), [tileset.md](pixel-composer/references/tileset.md), [icon.md](pixel-composer/references/icon.md) | `pixel_composer_mcp.frames` | — | `ART.md` |
| `P1` | [character-rig.md](pixel-composer/references/character-rig.md), [tileset.md](pixel-composer/references/tileset.md), [icon.md](pixel-composer/references/icon.md), [pitfalls.md](pixel-composer/references/pitfalls.md) | `aseprite-mcp` | [`pixel-art-moss.md`](../total-comfy/workflows/pixel-art-moss.md) *(선택)* | — |
| `P2` | [capabilities.md](pixel-composer/references/capabilities.md), [character-rig.md](pixel-composer/references/character-rig.md), [ui-9slice.md](pixel-composer/references/ui-9slice.md), [vfx.md](pixel-composer/references/vfx.md), [pitfalls.md](pixel-composer/references/pitfalls.md) | `pixel-composer-mcp`, `aseprite-mcp` | — | [`../animation-12-law`](../animation-12-law/SKILL.md) |
| `P3` | [hd2d.md](pixel-composer/references/hd2d.md), [ui-9slice.md](pixel-composer/references/ui-9slice.md) | `pixel_composer_mcp.hd2d` | — | — |
| `P4` | [hd2d.md](pixel-composer/references/hd2d.md), [pitfalls.md](pixel-composer/references/pitfalls.md) | `check_hd2d`, `check_sheet`, Aseprite lint *(선택)* | — | [`../shared/review_sheet.py`](../shared/review_sheet.py), [`../total-board`](../total-board/SKILL.md), `unreal-skills` |

---

## 실행 예제: Relay Terrace

`samples/relay_terrace.py`는 원본 도안을 포함한 재현 가능한 4방향 샘플입니다. Pillow와 Lua 배치 모드를 지원하는 Aseprite 필요. 기존 결과를 바꾸지 않으려면 새 출력 폴더를 지정합니다.

```powershell
uv run --with pillow python samples/relay_terrace.py <output-dir> <aseprite-executable>
```

[스타일과 납품 규격](samples/relay-terrace.md)
