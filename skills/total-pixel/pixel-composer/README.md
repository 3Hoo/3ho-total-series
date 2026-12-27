# Pixel Composer 제작 가이드 (선택 외부 어댑터)

> **기본 엔진 안내**: 에이전트 주도 프로덕션·CI·자동화의 기본 백엔드는 무의존 헤드리스 네이티브 패키지 **[`packages/total-pixel`](../../../packages/total-pixel/README.md)**입니다. 이 문서는 인간 아티스트가 인터랙티브 노드 그래프로 작업하고 싶을 때 정준 `FrameSet` 경계로 연결하는 **선택 외부 어댑터(`pixel-composer-mcp`)** 참고 가이드입니다.

의도가 담긴 아트는 유저의 정확한 정의, 그 정의의 언어화, 레퍼런스 없이는 나오지 않는다. 그래서 **질문 → 제작 → 유저 피드백**은 생략하지 않는 과정이다.

이 문서는 강제 절차가 아니라 가이드라인이다. 노드와 툴은 선택지일 뿐 정답이 아니다. 절차의 순서도 예시이므로, 필요하면 언제든 앞 단계로 돌아간다.

## 도구 경계 (3도구 파이프라인 기준)
- **ComfyUI (`pixel-art-moss`)**: 초기 1× 정지 원화 초안(선택). 애니메이션 프레임·노말맵·9-slice 생성에는 쓰지 않는다.
- **Aseprite (`aseprite-mcp`)**: 1px 미세 수정(`draw_rows`/`view_sprite`/`lint_sprite`), 파츠 레이어 분리(가려진 뒷면 포함), 대변형 FBF 작화, 비트맵 텍스트(`measure_text`/`draw_text`), 태그·9-patch `slices`의 편집 원본(`.aseprite`).
- **Pixel Composer (`pixel-composer-mcp`)**: 코드-퍼스트 절차적 그래프(`GraphBuilder`), 다중 스타일 변환(`PixelStyleSpec`), 관절 리깅 포즈 굽기(`armature`), VFX 파티클/도형, UI 9-slice 검증(`Node_9Slice`), HD-2D 다중 AOV·동적 조명 프리뷰(`bake_hd2d_bundle`).
- **공통 교환 경계 (`FrameSet`)**: 3도구는 같은 논리 격자·시간·피벗을 공유하는 `FrameSet`(`base`, `height`, `part_id`, `emit`)으로 데이터를 주고받는다. Aseprite에서 손으로 다듬은 픽셀을 덮어쓰지 않고 스타일과 HD-2D 맵만 재베이크할 수 있다.

## 하지 않는 것
- **인터뷰 전에 만들기.** 필수 빈칸과 레퍼런스 없이 제작을 시작하지 않는다. 급한 요청에도 줄일 수 없는 항목만 추려 묻는다.
- **요청에 없는 요소 추가.** 레퍼런스와 확정 사항에 없는 레이어·효과·장식(화면 번쩍임, 잔류 효과, 외곽선 색 등)은 넣기 전에 묻는다.
- **AI로 대충 뽑은 티가 나는 결과.**
  - 픽셀 크기가 섞임, 반 픽셀, 9-slice `Scale`로 늘어진 Bayer 디더 막대
  - 의도하지 않은 안티앨리어싱, 반투명 가장자리
  - 색이 너무 많음, 외곽선이 디더/팔레트에 뭉개져 점선으로 끊김
  - 떠 있는 픽셀, 애니메이션에서 끓는 오차 확산 디더
  - 실제 크기에서 실루엣이 안 읽힘, 빛 방향 불일치, 노말맵 축 반전

  **레퍼런스의 디테일 밀도에 맞추고, 덜어낼 수 있으면 덜어낸다.**

| 이런 생각이 들면 | 실제로는 |
|---|---|
| "급하니까 가정하고 일단 만들자" | 틀린 가정으로 만든 시안은 처음부터 다시 만든다. 질문 2~3개가 더 빠르다 |
| "기본값을 알려줬으니 확인받은 셈" | 유저가 답하지 않은 기본값은 확정이 아니다 |
| "이걸 넣으면 더 멋있겠다" | 요청에 없는 요소는 스타일 이탈이다. 넣고 싶으면 먼저 제안한다 |
| "check_sheet / check_hd2d를 통과했으니 됐다" | 숫자 검사는 위생만 본다. 1× 원본·Nearest 확대·실제 배경·360° 광원 프리뷰를 직접 본다 |
| "이 기능은 없을 테니 다른 방법으로" | `search_nodes`와 `references/capabilities.md`를 먼저 본다. 968개 노드를 로컬에서 즉시 조회할 수 있다 |

## 절차

### 1. 인터뷰
첫 답장은 질문이다. 유저 메시지와 첨부로 답이 안 되는 것만 묻는다.

**공통 필수**
- **용도:** 화면 어디에, 언제 보이나 (월드 HD-2D 스프라이트 / UMG UI / VFX).
- **실제 크기:** `1×` 논리 px 크기, PPU 또는 기준(캐릭터 키 등) 대비 배율, 타겟 엔진(기본 UE 5.9/UE6).
- **스타일 축:** 외곽선(`lineless` / `black` / `fixed_color` / `tinted` / `selective`), 팔레트(고정·램프·색 수 상한), 디더(없음 / Bayer 2·4·8).
- **레퍼런스 & 실제 화면:** 이미지·영상(좋은 점과 싫은 점), 게임 배경 밝기와 대비.
- **출력 규격:** 파일 형식, 프레임 크기, fps, 시트 배치, HD-2D 맵 필요 여부(`albedo`/`normal`/`mask`/`emissive`/`orm`), 저장 위치.

**참고 문서**
- 공용 기능 지도 · 함정: [`references/capabilities.md`](references/capabilities.md) · [`references/pitfalls.md`](references/pitfalls.md)
- HD-2D 노말맵·라이팅·카메라 줌/subpixel offset: [`references/hd2d.md`](references/hd2d.md)
- UI 및 9-slice 패널: [`references/ui-9slice.md`](references/ui-9slice.md)
- 캐릭터(리깅·FBF·3D 3-트랙): [`references/character-rig.md`](references/character-rig.md)
- 이펙트(VFX): [`references/vfx.md`](references/vfx.md)
- 아이템 아이콘: [`references/icon.md`](references/icon.md)
- 타일셋·타일맵: [`references/tileset.md`](references/tileset.md)

### 2. 확정 사항 메모
- 답을 받으면 크기·스타일 축·팔레트·타이밍·HD-2D 맵·레퍼런스 요점을 5~10줄 메모로 정리해 보여준다.
- 시안을 보여줄 때마다 메모와 대조한 결과를 함께 말한다.

### 3. 코드-퍼스트 빌드 & 빠른 시안
- 실루엣·타이밍·스케일이 보이는 거친 버전을 먼저 만든다. 세부는 그다음이다.
- **노드 탐색:** `search_nodes(query, category?)`, `describe_node(node_type)`는 `PXC_SOURCE` 없이도 설치된 로컬 스키마(968종)로 즉시 조회한다.
- **작업 방식:**
  - **반복·재현·다중 맵 제작(권장):** Python 코드-퍼스트 빌더를 쓴다.
    - `pixel_composer_mcp.builder` (`GraphBuilder`, `BoneSpec`): 이름 기반 포트 연결, 위상 정렬 자동 좌표, 공백 파일 자동 스테이징, `hlsl()`, `ase_layer()`, 2단계 `armature()`, 자동 1/2-pass `compile_and_export()`.
    - `pixel_composer_mcp.frames` (`Frame`, `FrameSet`, `SliceSpec`): 3도구 간 손실 없는 정준 프레임 교환 및 해시 잠금.
    - `pixel_composer_mcp.style` (`PixelStyleSpec`, `OutlineSpec`, `PaletteSpec`, `DitherSpec`, `apply_style_frameset`): 본체 디더/팔레트 우선 → 외곽선 보호 → 선택 RGB 엣지 블리드.
    - `pixel_composer_mcp.hd2d` (`HD2DSpec`, `bake_hd2d_bundle`, `bake_9slice_bundle`, `build_normal`, `build_9slice`): UE 5.9/UE6 DirectX `-Y` 탄젠트 노말·Lighting Mask·ORM·Emissive·360° 광원 프리뷰 GIF·UMG 9-slice 매니페스트.
    - 완성 예시: 리포의 `examples/hd2d-vertical-slice` 및 `examples/elemental-rise`.
  - **조회, 작은 수정, 단발 실험:** MCP 툴(`open_project`, `inspect_project`, `set_input`, `set_keyframes`, `add_node`, `connect`, `export`, `search_nodes`, `describe_node`, `check_sheet`, `check_hd2d`)을 쓴다.
- 경로 공백 제약과 런타임 함정은 `references/pitfalls.md`를 따른다.

### 4. 검사
- **자동 검사:**
  - 픽셀 위생·이펙트 규칙: `check_sheet(path, style, frame_w, frame_h, ...)`
  - HD-2D 번들·9-slice 계약: `check_hd2d(manifest_path)` (`*.hd2d.json`의 가드 여백·하드 알파·팔레트·중립 배경 노말·단위 벡터 길이·마스크·`cell_pivot`, `*.9slice.json`의 크롭 마스터·UMG 여백·4코너 비트 일치 검사)
- **눈 검사:** `../../shared/review_sheet.py --resample nearest`(단독 사용 시 `check_sheet`의 `*_contact.png` 병행)로 1× 원본·Nearest 확대·게임 배경·`Mask_RGB`(A=발광을 투명도로 합성하지 않고 RGB 단독 표시)·360° 광원 프리뷰를 나란히 놓고 본다.
- **움직임:** GIF와 프레임 시트를 1배로 확인한다. 직접 보지 못한 부분은 확인하지 못했다고 밝힌다.

### 5. 보여주기와 피드백
- **보여줄 것:** 결과 파일, 1×/Nearest 확대 진단 시트, 메모 대조 결과, 조정 가능한 항목.
- **피드백 반영:** "더 무겁게", "탁하다", "라이팅이 납작하다" 같은 피드백은 형태·커브·팔레트·`normal_strength`·타이밍 수치 변경으로 옮긴다.

### 6. 개선 루프
작업을 마친 뒤 새 함정, 검증된 노드, 더 나은 조합을 정리해 스킬 개선점으로 알린다.
