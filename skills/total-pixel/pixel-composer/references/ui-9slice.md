# UI 및 9-Slice 패널 제작 가이드 · Pixel Composer

[제작 기준](../../../../recipes/pixel/ui-9slice.md)에 맞춰 Pixel Composer를 선택했을 때만 사용한다. 노드명·포트는 [설치본](../README.md)에서 확인한다.

## 제작 흐름 (Pixel Composer + Aseprite + Python 계약)
1. **마스터 패치 생성 & 스타일 적용:**
   - 1× 논리 해상도에서 형태·베벨·코너 장식을 만든 뒤 `apply_style_frameset(fs, style)`로 외곽선·팔레트·Bayer 디더를 적용한다.
   - `SliceSpec(bounds, border, content, pivot=..., mode=...)`에서 원본 캔버스에 여유 테두리가 있어도 `bake_9slice_bundle(image, spec, out_prefix)`가 `bounds`로 크롭한 순수 마스터를 저장하고 `bounds=(0, 0, w, h)`·`source_bounds`·UE UMG 정규화 `unreal_umg_margin` (`L/w, T/h, R/w, B/h`)을 기록한다.
2. **Aseprite 9-patch 슬라이스 왕복 & 텍스트 조판:**
   - `aseprite-mcp`의 `create_slice`, `set_slice_center`, `set_slice_pivot`으로 `.aseprite` 편집 원본에 9-patch를 기록하고, `list_slices` JSON과 `*.9slice.json`을 대조한다(`export_spritesheet`는 `--list-slices`를 전달하지 않으므로 `list_slices`를 기준으로 쓴다).
   - 대화창·버튼 문구 테스트는 `aseprite-mcp`의 `measure_text` + `draw_text`(비트맵 폰트)로 `content` 안전 영역 안에 들어오는지 검증한다.
3. **Pixel Composer `Node_9Slice` 스트레스 검증:**
   - `build_9slice(builder, src, norm_spec, target_size)`는 실측 검증된 `in[2]:Splice = [Right, Top, Left, Bottom]` + `unit=0` (`absolute=True`)으로 변환한다.
   - 최소 크기·원본·홀수 크기·광폭(`240×72`)·세로형(`168×120`)으로 확장해 4코너 비트 일치와 디더/패턴 무결성을 검증한다.

## 검사
- `check_hd2d(".../panel.9slice.json")` (`check_9slice_bundle`): 마스터 크기·하드 알파·`bounds` 정규화·UMG Margin·다중 크기 4코너 0px 일치 검증.
- 눈 검사: `review_sheet.py --resample nearest`로 상태×외곽선 매트릭스와 광폭/세로형 확장본 + 텍스트 조판본을 함께 확인한다.
