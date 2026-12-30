# Pixel Composer 선택 어댑터

[픽셀 제작](../../total/references/pixel.md) 중 노드 그래프 편집이나 파티클 합성이 필요할 때 연결한다. [네이티브 코어](../../../packages/total-pixel/README.md)는 독립적으로 사용할 수 있다. 그래프 편집·익스포트까지 선택 어댑터가 맡는다. `FrameSet` 합류 후 `P3` 스타일·HD-2D·9-Slice와 `P4` 검수는 네이티브 코어가 기준이다. 외부 모듈 단독 실행 시에는 설치본의 규격을 먼저 확인한다.

## 그래프 작업

- [지원 범위](references/capabilities.md)와 [실행 제약](references/pitfalls.md)을 확인한다. 활성 프로젝트와 원본의 저장 상태를 확인하고 작업 사본에서 수정한다.
- `search_nodes`와 `describe_node`로 현재 노드와 포트를 확인한다. 외부 `pixel_composer_mcp`의 예시·Python API는 해당 버전이 설치된 경우에만 사용한다.
- **작업 방식:**
  - **반복·재현·다중 맵 제작(권장):** Python 코드-퍼스트 빌더를 쓴다.
    - `pixel_composer_mcp.builder` (`GraphBuilder`, `BoneSpec`): 이름 기반 포트 연결, 위상 정렬 자동 좌표, 공백 파일 자동 스테이징, `hlsl()`, `ase_layer()`, 2단계 `armature()`, 자동 1/2-pass `compile_and_export()`.
    - `pixel_composer_mcp.frames` (`Frame`, `FrameSet`, `SliceSpec`): Aseprite·Pixel Composer·네이티브 코어 간 프레임 교환과 해시 기록.
    - `pixel_composer_mcp.style` (`PixelStyleSpec`, `OutlineSpec`, `PaletteSpec`, `DitherSpec`, `apply_style_frameset`): 본체 디더/팔레트 우선 → 외곽선 보호 → 선택 RGB 엣지 블리드.
    - `pixel_composer_mcp.hd2d` (`HD2DSpec`, `bake_hd2d_bundle`, `bake_9slice_bundle`, `build_normal`, `build_9slice`): UE 5.9/UE6 DirectX `-Y` 탄젠트 노말·Lighting Mask·ORM·Emissive·360° 광원 프리뷰 GIF·UMG 9-slice 매니페스트.
  - **조회, 작은 수정, 단발 실험:** MCP 툴(`open_project`, `inspect_project`, `set_input`, `set_keyframes`, `add_node`, `connect`, `export`, `search_nodes`, `describe_node`, `check_sheet`, `check_hd2d`)을 쓴다.

## 출력 확인

- 캔버스 크기, 프레임별 지속 시간, 피벗과 레이어 순서를 원본과 대조한다. 가시 레이어와 `height`, `part_id`, `emit`을 같은 시점에 추출하고 사람의 픽셀 수정은 보존한다.
- **자동 검사:**
  - 픽셀 위생·이펙트 규칙: `check_sheet(path, style, frame_w, frame_h, ...)`
  - HD-2D 번들·9-slice 계약: `check_hd2d(manifest_path)` (`*.hd2d.json`의 가드 여백·하드 알파·팔레트·중립 배경 노말·단위 벡터 길이·마스크·`cell_pivot`, `*.9slice.json`의 크롭 마스터·UMG 여백·4코너 비트 일치 검사)
- **눈 검사:** `../../shared/review_sheet.py --resample nearest`(단독 사용 시 `check_sheet`의 `*_contact.png` 병행)로 1× 원본·Nearest 확대·게임 배경·`Mask_RGB`(A=발광을 투명도로 합성하지 않고 RGB 단독 표시)·360° 광원 프리뷰를 나란히 놓고 본다.
- **움직임:** GIF와 프레임 시트를 1배로 확인한다. 직접 보지 못한 부분은 확인하지 못했다고 밝힌다.

세부 노드 설정: [캐릭터](references/character-rig.md) · [VFX](references/vfx.md) · [타일](references/tileset.md) · [아이콘](references/icon.md) · [UI](references/ui-9slice.md) · [HD-2D](references/hd2d.md)
