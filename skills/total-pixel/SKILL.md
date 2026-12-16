---
name: total-pixel
description: 게임용 HD-2D 및 클래식 픽셀아트(캐릭터·UI 9-slice·VFX·타일맵·소품)를 ComfyUI(pixel-art-moss), Aseprite(aseprite-mcp), Pixel Composer(pixel-composer-mcp) 3도구와 FrameSet 교환 경계로 제작하고 1×/Nearest·동적 광원 검수까지 완주한다.
---

# 픽셀아트 · HD-2D 제작 파이프라인

[공통 규칙](../COMMON.md)의 출력 루트(`$env:ASSET_PATH`)와 `L1 → L4` 시각 비평 루프를 따르되, 픽셀아트 검수는 반드시 **`../shared/review_sheet.py --resample nearest`**를 사용한다.

## 1. 3도구 역할 경계 & `FrameSet` 교환 계약
| 도구 / 외부 스킬 | 소유 책임 | 금지 경계 |
|---|---|---|
| **ComfyUI** ([total-comfy/workflows/pixel-art-moss.md](../total-comfy/workflows/pixel-art-moss.md)) | 선택적 1× 정지 원화 초안(`pxl8x` + SpriteFusion/Unfaker) | 애니메이션 프레임별 생성, 노말맵, 9-slice 생성 금지 |
| **Aseprite** (`aseprite-mcp`) | 1px 직접 수정(`draw_rows`/`view_sprite`/`lint_sprite`), 파츠 레이어 분리(가려진 뒷면 채움), FBF 키포즈, 비트맵 폰트 조판(`measure_text`/`draw_text`), 태그·9-patch `slices`의 **단일 편집 원본(`.aseprite`)** | 복잡한 GPU 법선·파티클·다중 광원 셰이딩 금지 |
| **Pixel Composer** (`$env:AGENT_SKILLS_DIR/pixel-composer/SKILL.md`) | 코드-퍼스트 절차적 그래프(`GraphBuilder`), 다중 스타일 축(`PixelStyleSpec`), 관절 리깅 포즈 굽기(`armature`), VFX, UI 9-slice 검증(`Node_9Slice`), HD-2D AOV·360° 광원 프리뷰(`bake_hd2d_bundle`) | 유기적 캐릭터 얼굴·손 1px 도트 원화 코딩 금지 |

- **공통 교환 경계 (`FrameSet`)**: 3도구는 같은 `1×` 논리 격자·시간·피벗을 공유하는 `FrameSet`(`base`, `height`, `part_id`, `emit`)으로 인계한다. Aseprite에서 손으로 다듬은 픽셀을 덮어쓰지 않고 스타일과 HD-2D 맵만 결정론적으로 재베이크할 수 있다.

## 2. Step 0 — 스타일 축 · 규격 · 도메인 트랙 확정
1. **용도·엔진·해상도 확정**: 타겟 엔진(기본 **UE 5.9/UE6** — DirectX `-Y` 노말, UMG 정규화 0..1 Margin), `1×` 논리 셀 크기, 발밑 피벗, 시점, 필요한 방향·동작만 정한다. 정적 에셋에 불필요한 걷기·뒷면을 만들지 않는다.
2. **스타일 축 (`PixelStyleSpec`)**: 외곽선(`lineless` / `black` / `fixed_color` / `tinted` / `selective`), 고정·램프 팔레트(무손실 PNG/HEX에서만 추출; JPEG 추출 금지), 디더(애니메이션은 **Ordered Bayer 2·4·8 전용**, 오차 확산 금지).
3. **도메인 트랙 분기**:
   - **캐릭터 (1× 베이스 · 파츠 분할 직후 1회 HITL 게이트, `$env:AGENT_SKILLS_DIR/pixel-composer/references/character-rig.md`)**:
     - **C1 (`rig_bake`)**: `≥32×48`, 회전 `≤±35°` → Aseprite Lineless 파츠 → PC `GraphBuilder.armature()` 포즈 굽기 → Aseprite 1px 교정 → `FrameSet` 잠금 → HD-2D 베이크.
     - **C2 (`drawn` FBF)**: `<32×48` 소형 도트(예: `16×16`~`32×32`), 대변형·망토·스미어·방향 전환(C1 조건 외 기본 트랙) → Aseprite Lineless FBF → `FrameSet` → 스타일·HD-2D 베이크.
     - **C3 (`3d_gbuffer`)**: 강체 회전 무기·메카 → PC 정사영 `Node_3D_Camera` → `FrameSet`.
     - 비대칭 장비·광원·문양이 있으면 단순 좌우 반전을 승인본으로 쓰지 않는다.
   - **UI & 9-Slice (자율 완주)**: 1× 마스터 패치 + `border`(9-slice 절단)와 `content`(텍스트 안전 여백)·`pivot`을 분리한 `*.9slice.json` 납품. Bayer 디더·패턴 패널은 **`mode="repeat"`** + 반복 주기 정수배 센터로 설계(`Scale` 금지). Aseprite `list_slices` + `measure_text`/`draw_text` + PC `Node_9Slice` 4코너 0px 검증(`$env:AGENT_SKILLS_DIR/pixel-composer/references/ui-9slice.md`).
   - **HD-2D VFX (자율 완주)**: PC `GraphBuilder` + `Node_Particle`(`as_legacy_graph()` + `graph.emitter()` 호환) / `Node_Shape` / `hlsl()` → `FrameSet` → `albedo` + 휘도 분리 `emissive` + 볼륨 `normal` + 360° 광원 프리뷰(`$env:AGENT_SKILLS_DIR/pixel-composer/references/vfx.md`).
   - **타일맵 · 소품 (자율 완주)**: 지면·수직면·이음매(`Node_Offset 0.5`)·2×2/3×3 반복 검수 + 바닥 점유면·가림 순서 확정(`$env:AGENT_SKILLS_DIR/pixel-composer/references/tileset.md`).

## 3. UE 5.9/UE6 HD-2D · 줌 인/아웃 · Subpixel Offset 불변식
- **노말 생성 시점**: 변형·1px 교정 이후, **외곽선·디더 이전**의 `part_id`/높이장에서 탄젠트 노말(UE DirectX `-Y`, PC `Node_Normal` `Flip X=True, Flip Y=True`)을 계산한다. 투명 배경·외곽선은 중립 `#8080FF`(127..128)로 채우고 `mask`에서 외곽선·발광의 동적 수광을 차단한다.
- **카메라 줌 & Subpixel Offset 대응**: 월드·캐릭터·VFX는 **`1×` 네이티브 텍스처**로 납품하고, 셀 사방 `guard_px >= 1`(기본 `2px`) + 투명 영역 RGB 엣지 블리드(`edge_bleed=True`, 하드 알파 `0/255` 유지) + `*.hd2d.json`의 `cell_pivot`, `texel_density_ppu`, `sampling_mode`(`sharp_bilinear_texel_aa` | `point_nearest`), `camera_subpixel_offset_ready: true`, `mip_policy: "no_mips"`를 강제한다(`$env:AGENT_SKILLS_DIR/pixel-composer/references/hd2d.md`).
- **캐릭터 동적 조명**: 고정 명도 그룹 가독성 위에 제한된 동적 광원·림을 적용한다.

## 4. 자동 검사 & Nearest 시각 비평 게이트
1. **자동 Sanity**: `check_hd2d(manifest)`(`*.hd2d.json`·`*.9slice.json`) + `check_sheet` + Aseprite `lint_sprite`/`compare_frames`/`get_bounds`.
2. **시각 비평 (`L1 → L4`)**: `../shared/review_sheet.py --resample nearest`로 `1×` 원본·Nearest 확대·실제 배경·`Mask_RGB`(A=발광을 투명도로 합성하지 않음)·`Normal_DX`·360° 광원 프리뷰·9-slice 확장 조판을 한 장에 모아 픽셀 사실만 근거로 판독한다.
3. **납품 묶음**: 편집 원본 `.aseprite`, `FrameSet` 스냅샷, 동기화된 1× 무손실 PNG 시트(`albedo`/`normal`/`mask`/`emissive`/선택 `orm`), 기계 판독 매니페스트(`*.hd2d.json` 또는 `*.9slice.json`), 360° 광원 GIF 및 배경 합성 미리보기.

## 실행 예제: Relay Terrace

`samples/relay_terrace.py`는 원본 도안을 포함한 재현 가능한 4방향 샘플이다. Pillow와 Lua 배치 모드를 지원하는 Aseprite 필요. 기존 결과를 바꾸지 않으려면 새 출력 폴더를 지정한다.

```powershell
uv run --with pillow python samples/relay_terrace.py <output-dir> <aseprite-executable>
```

[스타일과 납품 규격](samples/relay-terrace.md)
