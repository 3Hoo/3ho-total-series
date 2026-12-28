# 타일셋과 타일맵 · Pixel Composer

[제작 기준](../../../../recipes/pixel/tileset.md)에 맞춰 Pixel Composer를 선택했을 때만 사용한다. 노드명·포트는 [설치본](../README.md)에서 확인한다.

- **반복되는 바닥:** (✅ 검증) 노이즈를 색으로 바꾼 뒤 팔레트로 고정한다.
  - `Node_Perlin`(Tile 4=True, Scale 2) → `Node_Colorize`(그라데이션 1) → 팔레트 `Node_Posterize`(2=True, 1=팔레트)
  - 무늬 성격에 따라 `Node_Cellular`, `Node_Noise_*`로 바꿀 수 있다(⚠️).
- **이음매 확인:** (✅) `Node_Offset`(X·Y 0.5)으로 반 칸 밀어 본 결과를 함께 출력한다. 2×2로 이어 붙여 눈으로 본다.
- **반복이 안 되는 그림을 타일로:** `Node_Blend_Edge`(⚠️).
- **오토타일과 타일맵:** `Node_Tile_Tileset`, `Node_Tile_Rule`, `Node_Tile_Render`, `Node_Tile_Tilemap_Export`(⚠️ 전부 미검증). `Node_MK_Tile`은 엔진용 타일셋을 생성한다(⚠️).
- **변형 타일:** 같은 그래프에서 노이즈 시드나 위치만 바꿔 여러 장을 낸다.

## 검사
- `check_sheet(tile, "pixel", 타일w, 타일h, max_colors=...)`
