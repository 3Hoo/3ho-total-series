# HD-2D 노말맵 · 동적 라이팅 · UE 5.9/UE6 줌/Subpixel Offset 규약 · Pixel Composer

[제작 기준](../../../../recipes/pixel/hd2d.md)에 맞춰 Pixel Composer를 선택했을 때만 사용한다. 노드명·포트는 [설치본](../README.md)에서 확인한다.

## 1. 탄젠트 노말맵 4대 불변식
1. **Post-Deformation · Pre-Outline/Dither:**
   - 노말맵은 반드시 리깅/변형 및 Aseprite 1px 교정이 끝난 **확정 `FrameSet`**에서, **외곽선과 디더를 넣기 전의 형상/파츠 높이장**으로부터 계산한다.
   - 사전 구운 노말맵 RGB를 `Node_Armature_Bind`로 회전하면 벡터 `(R,G)`가 회전하지 않아 조명이 반대로 맺힌다.
   - 완성 알베도(외곽선·디더 포함)에서 높이를 뽑으면 선과 디더 패턴이 요철 노이즈로 번진다.
2. **파츠 경계 클램프:** `part_id` 채널이 있으면 서로 다른 파츠 경계와 시트 셀 경계를 넘어 차분하지 않는다.
3. **중립 배경·외곽선 패딩:** 투명 배경(`alpha=0`)과 외곽선(`outline mask=255`)의 노말은 검은색이 아니라 **`(128, 128, 255)` (PC `Node_Normal` 출력은 `127, 127, 255` 허용)**으로 고정하고, `mask`에서 외곽선·발광 픽셀의 동적 수광과 림 참여를 끈다.
4. **축 부호 (실측 확정):**
   - **UE 5.9/UE6 (DirectX `-Y`):** `+X right, -Y up, +Z out`. Pixel Composer `Node_Normal`에서는 **`Flip X=True (in[5]), Flip Y=True (in[8]), Normalize=True (in[4]), Solid BG=True (in[10])`**. (`build_normal(b, src, HD2DSpec(target_engine="ue5.9_ue6"))` 사용.)
   - **Godot / Unity (OpenGL `+Y`):** `Flip X=True, Flip Y=False`.
- `Node_Normal`의 `Flip X=False`는 X축이 좌우 반전되므로 쓰지 않는다.

## 2. 번들 채널 계약 (`*.hd2d.json`)
`bake_hd2d_bundle(frameset, out_prefix, style=..., spec=HD2DSpec(...))`가 아래 동기 시트와 매니페스트를 일괄 출력한다.

| 파일 | 색공간 | 포맷 | 용도 |
|---|---|---|---|
| `*_albedo.png` | **sRGB** | RGBA8 | 하드 알파(`0/255`), 본체 팔레트·디더 + 보호된 외곽선, 선택 RGB 엣지 블리드 |
| `*_normal.png` | **Linear (Non-Color)** | RGB8 | DirectX `-Y`(UE) 또는 OpenGL `+Y` 탄젠트 노말, 배경·외곽선 `#8080FF` |
| `*_mask.png` | **Linear (Non-Color)** | RGBA8 | `R=diffuse 수광`, `G=rim 허용`, `B=outline`, `A=emission 강도` (`A`는 투명도가 아님) |
| `*_emissive.png` | **sRGB** | RGB8 | 발광색(비발광 영역 `(0,0,0)`). `mask.a`와 곱해 UE HDR Bloom 구동 |
| `*_orm.png` *(선택)* | **Linear (Non-Color)** | RGB8 | `include_orm=True` 시 `R=AO`, `G=Roughness`, `B=Metallic` |
| `*_lit_preview.gif` | — | GIF | 360° 공전 점광원 + 림 + 발광 검수 프리뷰 |

- **캐릭터 조명 정책:** 고정 명도 그룹 가독성 위에 제한된 동적 광원·림을 적용해 야간·강광원에서도 얼굴과 장비 실루엣이 뭉개지지 않게 유지한다.
- **수평 반전(`mirror_safe`):** 비대칭 장비·광원 스프라이트는 단순 반전하지 않는다. 반전 허용 에셋을 엔진에서 미러링할 때는 셰이더 한 곳에서만 탄젠트 X 부호를 보정한다.

## 3. UE 5.9/UE6 줌 인/아웃 및 뷰포트 Subpixel Offset 규약
카메라를 1px 계단 이동시키지 않고 **격자 스냅 저해상도 렌더타겟 + 카메라-격자 오차 기반 뷰포트 subpixel offset**으로 부드럽게 움직이거나 자유롭게 zoom in/out할 때, 텍스처가 아래 조건을 지켜야 침범·헤일로·반짝임이 없다.

- **1× 네이티브 납품 강제:** 월드·캐릭터·VFX 텍스처는 항상 `pixel_scale=1`로 납품한다(`bake_hd2d_bundle`이 강제).
- **가드 여백 (코어 허용 최솟값 `1px`, 제작 기본 `2px` 이상):** 시트 셀 사방에 투명 가드를 확장해 줌 아웃·샤프 바이리니어 샘플링 시 인접 프레임 침범을 차단한다. 매니페스트는 논리 좌표 `frames[i].pivot`과 패딩 셀 좌표 `frames[i].cell_pivot` (`pivot + guard_px`)을 함께 기록한다.
- **투명 RGB 엣지 블리드 (`edge_bleed=True`, 커스텀 `PixelStyleSpec` 전달 시 명시 필요):** `alpha=0` 인접 픽셀에 가장자리 RGB를 복사(알파 `0` 유지)해 줌/필터링 경계에서 검은 헤일로를 방지한다. `normal`은 `#8080FF` 패딩으로 경계 노말 오염을 방지한다.
- **매니페스트 엔진 메타:** `target_engine: "ue5.9_ue6"`, `texel_density_ppu`, `sampling_mode: "sharp_bilinear_texel_aa" | "point_nearest"`, `camera_subpixel_offset_ready: true`, `mip_policy: "no_mips"`.
- **UE 머티리얼 권장:** Albedo/Normal/Mask 샘플링 시 `Point` 또는 `fwidth` 기반 Sharp-Bilinear Texel AA(UV texel-edge anti-aliasing) 적용, `Normal`/`Mask`/`ORM` 텍스처는 반드시 `sRGB = False` 및 `Mip Gen Settings = NoMipmaps`.

## 4. 검수
1. `check_hd2d(manifest_path)`로 해시·가드·하드 알파·팔레트·중립 배경 노말·단위 벡터 길이(`0.95..1.05`, `nz>0`)·마스크·`cell_pivot`을 검증한다.
2. 시각 검수 시 `*_mask.png`는 `A=emission`을 투명도로 합성하지 말고 **RGB 채널만 추출해** `review_sheet.py --resample nearest`로 판독한다.
3. 360° 광원 프리뷰(`*_lit_preview.gif`)에서 좌·우·상·하 광원 전환 시 음영 방향이 반전되지 않는지 눈으로 확인한다.
