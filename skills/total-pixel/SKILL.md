---
name: total-pixel
description: 기준 원화·.aseprite/FrameSet·적격 3D GLB에서 네이티브 코어와 4-Track 라우팅으로 픽셀아트·VFX·오토타일·9-Slice·HD-2D 에셋을 제작·검수하는 픽셀 메인 스킬.
---

# Total Pixel · HD-2D (`total-pixel`)

프로젝트 `ART.md`와 [공용 제작 원칙](../COMMON.md)을 먼저 읽는다. 환경 점검만 필요하면 [도구 연결](../README.md#도구와-작업-환경)이나 [패키지 실행법](../../packages/total-pixel/README.md)만 확인한다.

1. **기준 원화와 파츠 분리**: 목표 1배율·시점·광원 기준으로 전체 룩과 파츠×방향×세부·가림 해제(뒷면 채움) [기준 원화](../COMMON.md#본제작-전-기준-원화)를 확보해 일관성을 맞춘다. 셀을 찍기 전에 표정·손·몸통·장비·모서리·이펙트 층을 실제 파츠로 나누고 [파츠별 제작표](../COMMON.md#파츠별-제작표)에 작화·절차·혼합 역할과 판정 기준을 적는다.
2. **작화/절차 구분과 입력 복원**: 고유한 눈매·문양·핵심 키포즈는 작화로 다루고 반복·변환·소켓 조립·베이크 등은 코드로 처리한다. 레이어를 숨기거나 실제 입력을 바꿔 편집과 복원이 되는지 [작화 연결 시험](../../recipes/artwork-transfer.md)으로 확인한 뒤에만 양산한다.
3. **동일 조건 수치+육안 루프**: 1배율·정속 재생의 동일 조건에서 원화와 전체·국소 [정량 측정](../COMMON.md#1-정량-검증과-수정-루프) 및 육안 대조(실루엣·접점·리듬)를 수행해 원인을 고치고 재측정한다. `.aseprite`↔`FrameSet` 교환 보존이나 감사 수치 통과만으로 원화 대조와 예술 합격을 대체하지 않는다.

[전체 흐름과 모듈](README.md)은 필요할 때만 확인한다. 편집 원본은 **`.aseprite`**(가시 아트 + 숨김 `_Height`/`_PartID`/`_Emit`/`_Normal3D` 메타 레이어·태그·피벗·9-Patch 슬라이스, MIT `aseprite-py` 왕복)로 보존한다. 프로덕션은 MIT·Apache-2.0·BSD·CC0 및 프로세스 격리 `GPL-3.0`(Blender CLI)만 허용하며, `See-Through` 계열(`OQ-03`)은 상용 라이선스 실사 전까지 기본 경로에서 제외한다.

## 요소별 레시피

| 조건 · 제작 대상 | 문서 |
|---|---|
| 고유 눈매·표정·문양·알파 끝선 보존과 복원 검증 | [작화 원본에서 적용 화면까지](../../recipes/artwork-transfer.md) |
| 캐릭터 2D 리그·FBF·3D 투영 분기와 접지·노말 보정 | [캐릭터: 3-트랙 애니메이션 · 리깅 · HD-2D 보정](../../recipes/pixel/character-rig.md) |
| 같은 포즈에서 손에 쥔 무기·소품만 소켓 교체 | [포즈를 유지한 픽셀 장비 교체](../../recipes/pixel/equipment-swap.md) |
| HD-2D 탄젠트 노말·마스크·UE Subpixel 줌 규약 | [HD-2D 노말맵 · 동적 라이팅 · UE 5.9/UE6 줌/Subpixel Offset 규약](../../recipes/pixel/hd2d.md) |
| 전투 판정·페이즈 리듬 기반 스킬 VFX·발광 설계 | [이펙트 (스킬 VFX)](../../recipes/pixel/vfx.md) |
| 심리스 바닥·`cardinal16`/`blob47` 오토타일·거터 | [타일셋과 타일맵](../../recipes/pixel/tileset.md) |
| 가변 UI 9-Slice 마진·디더 반복 채움·텍스트 여백 | [UI 및 9-Slice 패널 제작 가이드](../../recipes/pixel/ui-9slice.md) |
| 소형 아이콘 세트의 1배율 가독성과 광원·외곽선 | [아이템 아이콘](../../recipes/pixel/icon.md) |
| 모션 타이밍 참고만 필요할 때 (AI 영상 제작 제외) | [애니메이션 12원칙](../animation-12-law/SKILL.md) |
| 대화형 그래프 편집으로 Pixel Composer를 쓸 때 | [Pixel Composer 어댑터 안내](pixel-composer/README.md) |

## 단계별 실행 지시

### `ART` · 프로젝트 맥락 로드
루트 `ART.md`에서 팔레트·PPU·시점·외곽선/디더·광원·기존 에셋을 읽고, 없으면 [ART_TEMPLATE.md](../ART_TEMPLATE.md)로 초안을 제안한다.

### `Concept` · 원화·제작표 확정
캐릭터는 겹침을 푼 중립 자세와 게임 방향 1배율 원화를, VFX는 레이어별 시간축 기준을 갖춘다. 방향별 가림·발밑 `pivot`·1배율 핵심 픽셀 군집을 확정하고, 기존 자료 진입도 누락 원화와 보호 셀을 보완한 뒤 [중간 진입](README.md#2-보유-자료별-중간-진입)을 따른다.

### `ArtistControls` · 선택과 위임
[Artist Controls](../COMMON.md#artist-controls)에 따라 조절할 실루엣·색군·타이밍과 보호할 셀·피벗·장비 경계를 구분한다. 고비용 미결 선택에서만 의존 작업을 보류해 대표안으로 묻고, 위임 범위는 원본을 보호한 채 자율 비교한다.

### `P0` · 규격 잠금 (`ArtProfile`)
타겟 엔진(UE 5.9+/UE6 DirectX `-Y`, Godot·Unity OpenGL `+Y`), `1×` 셀 크기, 발밑 `pivot`, 티어(`classic_pixel`/`mid_hd_pixel`/`hd_crisp`), 투영(사이드·탑4/8·오블리크 3/4·아이소 2:1·HD-2D 정사영), 스타일 프리셋, `mirror_safe`(비대칭 장비·광원 시 `False`), 필요 동작을 잠근다. 프리셋과 CLI 계약은 [`packages/total-pixel`](../../packages/total-pixel/README.md)을 따른다.

### `P1/P2` · 4-Track 라우팅 & `FrameSet` 잠금
전체 확장 전에 실게임 배경 1배율과 정속 재생에서 대표 포즈·타일 접합·확장 패널·예비~피크 구간을 먼저 검증하고 파츠·레이어별로 트랙을 조합한다.

- **Track A (절차 VFX·타일·UI)**: 멀티페이즈 VFX(Pixel Composer 연결 시 [`pxc_bridge.py`](../../packages/total-pixel/total_pixel/pxc_bridge.py) 60f→30f, 무설치·슬래시·심리스 노이즈는 GLSL 330 `gpu_vfx.py`), `cardinal16`/`blob47` 타일, 9-Slice를 생성한다.
- **Track B (2D 소켓 리그)**: Lineless 파츠와 `ModularRig2D`의 부모·자식 소켓·RotSprite로 포즈 공유 캐릭터와 교체 장비를 조립한다.
- **Track C (3D-to-Pixel)**: 사용권·조형이 검증된 적격 `.glb`를 격리 Blender 5.2 CLI(`blender_bake`)로 다방향 정사영과 True 3D 카메라 공간 노말로 뽑고, 뭉개진 눈매·장식은 작화로 보정한다(2D VFX 3D 리본 비권장).
- **Track D (작화·1× AI 초안·MIT 어댑터)**: `.aseprite` 키포즈/FBF·1px 마감, 선택 1× 정지 초안([`pixel-art-moss`](../total-comfy/workflows/pixel-art-moss.md)), 외부 MIT 어댑터(`Material Maker`, `pixelfx`/`spritefx`)를 합류시킨다. AI는 정지 1× 초안에만 쓰며 도형·노이즈·팔레트 변환으로 고유 작화를 대신하지 않는다.

디더는 `bayer2`/`4`/`8`/`none`만 쓴다(오차확산 금지). 복원 확인 후 정준 `FrameSet`(`base`·`height`·`part_id`·`emit`·`normal_3d`·`ms`·`pivot`·`source_sha256`)과 `.aseprite`로 잠근다.

### `P3` · 스타일 & 1× 엔진 번들 베이크
탄젠트 노말은 변형·1px 교정 직후, **외곽선·디더 이전**에 `normal_3d`(Track C 우선) 또는 `part_id` 클램프 높이장에서 계산한다(DX `-Y`/GL `+Y`). 투명 배경·외곽선은 `#8080FF`(`128, 128, 255`)로 채우고 `mask`에서 외곽선·발광 수광을 끈다. 하드 알파(`0/255`) → 외톨이 정리 → Bayer 디더·Hue-Shift 양자화 → 보호 외곽선(`tinted`/`selective` 24단계 양자화) → 투명 RGB 블리드(`alpha=0`) 순으로 처리해 `pixel_scale=1` 번들(HD-2D `guard_px>=2`·`cell_pivot`·Paper2D GCD, 타일 동기 `gutter_px=2`, 9-Slice 크롭 마스터·UMG 마진·디더/무늬 `mode="repeat"`)을 굽는다.

### `P4` · 원화 재측정 · 감사 · 엔진 실검증
최종 `.aseprite`와 시트를 1배율·정속 재생에서 원화와 다시 대조하고([차이 측정](../shared/reference_diff.py)), [피드백](../COMMON.md#사람의-피드백) 수정 후 비대상 셀 보존까지 재측정한다. `total-pixel check` 감사와 `total-pixel review`([비교 시트](../shared/review_sheet.py), [total-board](../total-board/SKILL.md) — `Mask_RGB`는 `A=emission` 알파 합성 금지)로 광원 반응을 검수한다. 엔진 적용이 요청된 경우 실제 엔진에서 데이터 맵의 `sRGB=False`, `NoMipmaps`, `Point`/Sharp-Bilinear Texel AA, 줌·명도를 확인한다. 엔진 검증이 빠지면 해당 적용은 미검증으로 남긴다. 마감 시 편집 위치·복원을 확인하고 `ART.md`를 갱신한다.
