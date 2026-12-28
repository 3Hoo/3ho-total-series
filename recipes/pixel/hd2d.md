# HD-2D 노말맵 · 동적 라이팅 · UE 5.9/UE6 줌/Subpixel Offset 규약

HD-2D 스프라이트는 3D 동적 광원과 림에 반응하되 1배율 실루엣과 명도 그룹을 지켜야 한다. 캐릭터는 고유 명도 위에 제한된 수광·림만 허용하고, 비대칭 장비·광원은 단순 반전을 금한다(반전 허용 시 셰이더 한 곳에서만 탄젠트 X 부호를 보정).

## 탄젠트 노말 4대 불변식과 채널
1. **변형 후·외곽선/디더 전 계산**: 변형·1px 교정이 끝난 `FrameSet`에서 외곽선·디더 전의 `normal_3d`나 높이장으로 계산한다. 노말 RGB를 회전하면 조명이 뒤집히고, 완성 알베도로 높이를 뽑으면 선·디더가 노이즈로 번진다.
2. **경계 클램프**: `part_id`와 셀 경계를 넘어 차분하지 않는다.
3. **중립 패딩·수광 차단**: 투명 배경(`alpha=0`)과 외곽선 노말은 `#8080FF`(`128, 128, 255`)로 채우고, `mask`(`R=diffuse`, `G=rim`, `B=outline`, `A=emission`)에서 외곽선·발광 수광을 끈다.
4. **축 부호**: UE 5.9+/UE6는 DirectX `-Y`, Godot·Unity는 OpenGL `+Y`로 고정한다.

번들은 sRGB `albedo`(하드 알파 `0/255`)·`emissive`, Linear `normal`·`mask`·선택 `orm`, 360° 광원 프리뷰와 `*.hd2d.json`을 동기 출력한다.

## Subpixel 줌 규약과 실패 복구
Subpixel Offset 이동·자유 줌에서 침범과 검은 헤일로를 막기 위해 `pixel_scale=1`, 셀 가드(`guard_px >= 2`, `cell_pivot = pivot + guard_px`), 투명 인접 RGB 엣지 블리드(`alpha=0` 유지)를 강제한다. 엔진에서 `Normal`/`Mask`/`ORM`은 `sRGB=False`·`NoMipmaps`로 두고 `Point` 또는 `fwidth` Sharp-Bilinear Texel AA를 쓴다. `check_hd2d`로 단위 벡터(`[0.95..1.05]`, `nz > 0`)를 감사하고, `mask`는 `A=emission`을 투명도로 합성하지 말고 RGB만 분리 검수한다. 음영 반전 시 축 부호·회전 순서를, 줌 침범 시 `guard_px`와 블리드를 복구한다. Pixel Composer 노드를 쓸 때만 [Pixel Composer HD-2D 어댑터](../../skills/total-pixel/pixel-composer/references/hd2d.md)를 본다.
