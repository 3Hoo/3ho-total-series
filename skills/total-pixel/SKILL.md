---
name: total-pixel
description: 게임용 HD-2D 및 클래식 픽셀아트(캐릭터·UI 9-slice·VFX·타일맵·아이콘·소품)를 ComfyUI(pixel-art-moss), Aseprite(aseprite-mcp), Pixel Composer(pixel-composer-mcp) 3도구와 FrameSet 교환 경계로 제작하고 1×/Nearest·동적 광원 검수까지 완주한다.
---

# 픽셀아트 · HD-2D 제작 파이프라인

[공통 규칙](../COMMON.md)의 출력 루트(`$env:ASSET_PATH`)와 `L1 → L4` 시각 비평 루프를 따르되, 픽셀아트 검수는 반드시 **`../shared/review_sheet.py --resample nearest`**를 사용한다.

제작·재개 시 [total-board](../total-board/SKILL.md)를 읽고 해당 에셋의 작업 영역에서 원본 `FrameSet`, 파생 맵, 검수 시트를 버전별로 묶는다.

## 1. 내장 가이드 (`pixel-composer/`) 및 3도구 역할
Pixel Composer(`pixel-composer-mcp`)의 상세 절차, 3도구 `FrameSet` 교환 계약(`base`, `height`, `part_id`, `emit`), 인터뷰 항목, `PixelStyleSpec` 스타일 축, Python 코드-퍼스트 빌더(`GraphBuilder`/`frames`/`style`/`hd2d`), `check_sheet`/`check_hd2d` 호출법은 이 스킬에 내장된 **[pixel-composer/README.md](pixel-composer/README.md)**를 따른다(별도 `pixel-composer` 스킬로 중복 분리하지 않음).

- **ComfyUI** ([total-comfy/workflows/pixel-art-moss.md](../total-comfy/workflows/pixel-art-moss.md)): 선택적 1× 정지 원화 초안(`pxl8x` + SpriteFusion/Unfaker)만 담당. 애니메이션 프레임·노말맵·9-slice 생성 금지.
- **Aseprite (`aseprite-mcp`)**: 1px 미세 수정, 파츠 레이어 분리, FBF 작화, 비트맵 텍스트, 태그·9-patch `slices`의 단일 편집 원본(`.aseprite`).
- **Pixel Composer ([pixel-composer/README.md](pixel-composer/README.md))**: 절차적 그래프, 스타일 축 적용, 관절 리깅 포즈 굽기, 2D/HD-2D VFX, 9-slice 검증, HD-2D 다중 AOV·360° 광원 프리뷰 베이크.

## 2. 도메인 트랙 분기 & 내장 레퍼런스
타겟 엔진(기본 **UE 5.9/UE6** — DirectX `-Y` 노말, UMG 정규화 `0..1` Margin), `1×` 논리 셀 크기, 발밑 피벗, 시점, 필요한 방향·동작만 먼저 확정하고(정적 에셋에 불필요한 걷기·뒷면 생성 금지) 해당 레퍼런스를 읽는다.

| 도메인 트랙 | 검수 정책 | 핵심 경계 | 내장 레퍼런스 |
| :--- | :--- | :--- | :--- |
| **캐릭터** (`C1 rig_bake` / `C2 drawn` FBF / `C3 3d_gbuffer`) | 파츠 분할 직후 1회 HITL 게이트 | `≥32×48`·회전 `≤±35°`는 `C1`, 소형/대변형은 `C2`, 강체 무기·메카는 `C3`. 비대칭 장비·광원·문양 시 단순 좌우 반전 승인 금지 | [character-rig.md](pixel-composer/references/character-rig.md) |
| **UI & 9-Slice** | 자율 완주 | `border`·`content`·`pivot` 분리 `*.9slice.json`, Bayer 패턴은 `mode="repeat"` + 반복 주기 정수배(`Scale` 금지), `Node_9Slice` 4코너 0px 검증 | [ui-9slice.md](pixel-composer/references/ui-9slice.md) |
| **HD-2D / 2D VFX** | 자율 완주 | `GraphBuilder` + `Node_Particle`(`as_legacy_graph()` + `graph.emitter()`) / `Node_Shape` / `hlsl()` → `albedo` + 휘도 분리 `emissive` + 볼륨 `normal` | [vfx.md](pixel-composer/references/vfx.md) |
| **타일맵 · 소품 · 아이콘** | 자율 완주 | 지면·수직면·이음매(`Node_Offset 0.5`)·2×2/3×3 반복·가림 순서 검증 | [tileset.md](pixel-composer/references/tileset.md) · [icon.md](pixel-composer/references/icon.md) |
| **공용 기능 지도 · 함정** | 상시 참조 | 968종 노드 조회(`search_nodes`), 경로 공백 제약 및 런타임 함정 | [capabilities.md](pixel-composer/references/capabilities.md) · [pitfalls.md](pixel-composer/references/pitfalls.md) |

## 3. UE 5.9/UE6 HD-2D · 줌 · Subpixel Offset 불변식
- **노말 계산 시점**: 변형·1px 교정 이후, **외곽선·디더 이전**의 `part_id`/높이장에서 탄젠트 노말(UE DirectX `-Y`, `Node_Normal` `Flip X=True, Flip Y=True`)을 계산하고 투명 배경·외곽선은 중립 `#8080FF`(127..128)로 채우며 `mask`에서 외곽선·발광의 동적 수광을 차단한다.
- **1× 네이티브 & Subpixel 대응**: 월드·캐릭터·VFX는 `1×` 네이티브 텍스처 + 사방 `guard_px >= 1`(기본 `2px`) + 투명 RGB 엣지 블리드(`edge_bleed=True`, 하드 알파 `0/255`) + `*.hd2d.json`(`cell_pivot`, `texel_density_ppu`, `sampling_mode`, `camera_subpixel_offset_ready: true`, `mip_policy: "no_mips"`)을 강제한다([hd2d.md](pixel-composer/references/hd2d.md)).

## 4. 자동 검사, 시각 비평 & 납품 묶음
1. **자동 Sanity**: `check_hd2d(manifest)`(`*.hd2d.json`·`*.9slice.json`) + `check_sheet` + Aseprite `lint_sprite`/`compare_frames`/`get_bounds`.
2. **시각 비평 (`L1 → L4`)**: `../shared/review_sheet.py --resample nearest`로 `1×` 원본·Nearest 확대·실제 배경·`Mask_RGB`(A=발광 미합성)·`Normal_DX`·360° 광원 프리뷰·9-slice 확장 조판을 모아 픽셀 사실만 근거로 판독한다.
3. **납품 묶음**: 편집 원본 `.aseprite`, `FrameSet` 스냅샷, 동기화된 1× 무손실 PNG 시트(`albedo`/`normal`/`mask`/`emissive`/선택 `orm`), 기계 판독 매니페스트(`*.hd2d.json` 또는 `*.9slice.json`), 360° 광원 GIF 및 배경 합성 미리보기.

## 실행 예제: Relay Terrace

`samples/relay_terrace.py`는 원본 도안을 포함한 재현 가능한 4방향 샘플이다. Pillow와 Lua 배치 모드를 지원하는 Aseprite 필요. 기존 결과를 바꾸지 않으려면 새 출력 폴더를 지정한다.

```powershell
uv run --with pillow python samples/relay_terrace.py <output-dir> <aseprite-executable>
```

[스타일과 납품 규격](samples/relay-terrace.md)
