# Total Pixel · HD-2D 파이프라인 (`total-pixel`)

> **파이프라인 Mermaid 정본(SSOT) & 양방향 싱크 규칙**
> 이 파일의 Mermaid 다이어그램과 단계별 모듈 목록이 `total-pixel`의 정본입니다. 단계·분기·레시피·도구 워크플로를 추가, 교체, 삭제할 때는 반드시 **[SKILL.md](SKILL.md)**와 함께 갱신합니다.

- **세션 시작**: 프로젝트 루트의 `ART.md`([ART_TEMPLATE.md](../ART_TEMPLATE.md))를 먼저 읽어 팔레트·PPU·시점·외곽선/디더·기존 에셋 맥락을 확인합니다.
- **공용 진입점**: 짧은 의뢰나 기존 자료에서 게임 시점·디자인·분할 기준을 정합니다([공통 규칙](../COMMON.md)). 세부 제작법은 [요소별 레시피](SKILL.md#요소별-레시피)에서 선택합니다.
- **기본 네이티브 코어**: **[`packages/total-pixel`](../../packages/total-pixel/README.md)** (정준 `FrameSet`, `.aseprite` Raw Asset IO, HD-2D DX `-Y`/GL `+Y` 베이크, `blob47` 타일, 9-Slice, 2D 소켓 리그, GPU GLSL 330 노이즈/슬래시, `check_hd2d`/MP4 출력).
- **VFX 권장 1순위 (Pixel Composer 설치 시)**: **[`pxc_bridge.py`](../../packages/total-pixel/total_pixel/pxc_bridge.py)** (MIT `Pixel Composer` 60f→30f 멀티페이즈 파티클/도형/블러 그래프 → `FrameSet` → `.aseprite` + HD-2D 베이크). 무설치/CI/슬래시·심리스 노이즈는 내장 **GPU GLSL 330 (`moderngl`)**과 선택 MIT 어댑터(`Material Maker`/`pixelfx`)를 사용합니다. *(Blender 5.2 Track C는 검증된 3D 캐릭터/소품 `.glb` → 4/8방향 픽셀 + True 3D Normal 전용이며, 2D 픽셀 VFX 리본은 품질 비교 결과 실험용·비권장입니다.)*
- **공식 Raw Asset (편집 원본)**: **`.aseprite`** (3D의 `.blend`와 동일 위상). MIT `aseprite-py` 네이티브 IO로 데스크톱 Aseprite 없이도 가시 아트 레이어 + 숨김 메타 레이어(`_Height`, `_PartID`, `_Emit`, `_Normal3D`)·태그·피벗·9-Patch 슬라이스를 생성하고, 사람이 Aseprite에서 직접 1px 수정·저장한 파일을 무손실 재임포트합니다.

---

## 1. 전체 Pixel · HD-2D 파이프라인 흐름 (4-Track 네이티브 아키텍처)

실선은 제작·진행 경로, 점선은 중간 진입 또는 원인 단계로 돌아가는 수정 경로입니다.

[Artist Controls](../COMMON.md#artist-controls)는 설계·중간 선택·인계에서 반복합니다. 전 방향 작화나 전체 베이크를 시작하기 전에 대표 포즈와 짧은 동작으로 방향을 정합니다. 이미 결정된 부분은 다시 묻지 않고, 중간 진입 시에는 남은 작업에 영향을 주는 선택만 확인합니다.

```mermaid
flowchart TB
  ART["ART · 프로젝트 루트 ART.md 로드<br/>팔레트 · PPU · 시점 · 외곽선/디더 · 기존 에셋"] --> Concept["Concept · [공용 진입점] 컨셉 확정<br/>게임 시점 · 디자인 · 분할 기준"]
  Concept --> ArtistControls["Artist Controls · 조절 범위 설계"]
  ArtistControls --> P0["P0 · 규격 잠금 (ArtProfile)<br/>ProjectionSpec(사이드/탑4/탑8/아이소/HD-2D) · Tier · PixelStyleSpec · 타겟 엔진"]

  ExtAse["기존 .aseprite / FrameSet"] -.-> FS
  ExtStyle["팔레트 · 스타일만 변경"] -.-> P3
  ExtGLB["적격 3D .glb / .blend"] -.-> TC

  P0 --> Silhouette["Artist Controls · 1배율 대표 시안<br/>본작업 전 실루엣·규격 선택"]
  Silhouette -.->|비례·규격 수정| P0
  Silhouette --> P12{"P1/P2 · 도메인 · 4-Track 라우팅<br/>(에셋별 최적 트랙만 선택)"}
  P12 -->|Track A: VFX · 환경 · UI| TA["VFX 1순위: Pixel Composer (pxc_bridge.py · 60f→30f)<br/>무설치/슬래시·노이즈: GPU GLSL 330 · 오토타일(16/47) · 9-Slice"]
  P12 -->|Track B: 2D 모듈러 소켓 리그| TB["Lineless 파츠 + ModularRig2D<br/>owner/mate 소켓 · 4× EPX RotSprite · 파츠 즉시 교체"]
  P12 -->|Track C: 3D-to-Pixel · 캐릭터와 소품| TC["Blender 5.2 헤드리스 격리 CLI<br/>적격 .glb 정사영 4/8방향 · True 3D Normal (2D VFX 비권장)"]
  P12 -->|Track D: AI 초안 · FBF · MIT 어댑터| TD["ComfyUI pixel-art-moss(정지 초안) · Aseprite FBF<br/>선택 MIT 어댑터(Material Maker · pixelfx)"]

  TA --> Sample["Artist Controls · 색면과 핵심 동작 대조"]
  Sample -.->|대표 시안 수정| P12
  Sample --> Expand["선택한 방향으로 세부 작화 · 프레임 확장"]
  Expand --> FS["정준 FrameSet 잠금<br/>base · height · part_id · emit · normal_3d · ms · pivot · source_sha256"]
  TB --> Sample
  TC --> Sample
  TD --> Sample

  FS -.->|공식 Raw Asset 보존 / 인간 1px 교정 왕복| Ase["Raw Asset: .aseprite (MIT aseprite-py)<br/>가시 아트 + 숨김 _Height/_PartID/_Emit/_Normal3D"]
  Ase -.-> FS

  FS --> P3["P3 · 네이티브 Style & 엔진 번들 베이크<br/>1) Post-Deform/Pre-Outline 탄젠트 노말(DX -Y / GL +Y, part_id 클램프)<br/>2) Hue-Shift 팔레트 · Bayer 2/4/8 · 보호 외곽선 · 하드 알파 · RGB 블리드<br/>3) 1× 번들(.hd2d / .tileset / .9slice / .paper2d)"]

  P3 --> P4["P4 · 오프라인 자동 감사 · 시각 검수 · 엔진 적용<br/>check_hd2d / check_sheet / render_review_board(Mask_RGB no-A)<br/>씬 명도·이음새 확인 → UE 5.9+ Subpixel Pan/Zoom · ART.md 갱신"]

  P4 --> Handoff["Artist Controls · 조절과 복원 검증 후 인계"]
  Handoff -.->|작화·레이어 조정| P12
  Handoff -.->|출력·프리셋 조정| P3
  P4 -.->|스타일 · 팔레트 · 노말 강도 재베이크| P3
  P4 -.->|모션 · VFX 타이밍 · 파츠 수정| P12
```

---

## 2. 보유 자료별 중간 진입

| 보유한 자료 | 권장 시작 단계 | 먼저 확인할 것 |
| :--- | :--- | :--- |
| 아이디어 · 러프 메모 | `Concept` | `ART.md` 팔레트·PPU·시점, 실게임 배경 명도 대비 |
| 확정 컨셉 아트 | `P0` | `ProjectionSpec`, 해상도 티어, `PixelStyleSpec`, 타겟 엔진, 트랙(A/B/C/D) |
| 적격 3D `.glb` / `.blend` (사용권 확인) | `P1/P2` (`Track C`) | 정준 좌표, 본 셰이프 제외·오토프레이밍, 방향 수(4/8), `True 3D Normal` 사용 여부 |
| 기존 `.aseprite` / `FrameSet` | `P1/P2` (재베이크만 필요 시 `P3`) | 논리 격자, 레이어 이름, 태그·`slices`, 피벗, `part_id`/`height` 유무 |
| 팔레트·외곽선·디더·엔진 축(DX/GL)만 변경 | `P3` | `FrameSet` 원본 보존 여부, `PixelStyleSpec` / `HD2DSpec` 파라미터 |

---

## 3. 단계별 레시피 · 도구 · 워크플로 목록 (교체 가능한 모듈 풀)

각 항목은 독립 모듈입니다. 새 도구나 워크플로로 교체·추가·삭제할 때는 이 표와 [SKILL.md](SKILL.md)의 표를 함께 갱신합니다.

| 단계 ID | 네이티브 패키지 (`packages/total-pixel`) | 내장 레시피 (`pixel-composer/references/`) | ComfyUI / 외부 도구 | 선택 보조 도구 |
| :--- | :--- | :--- | :--- | :--- |
| `Concept` | — | — | `ART.md`, `text-to-image-moss`, `text-to-image-krea2`, `image-edit-qwen` | — |
| `ArtistControls` | — | [미감 선택과 조절](../COMMON.md#artist-controls) | — | 대표 시안 · 편집 원본 · `ART.md` |
| `P0` | `frames.py` (`PROJECTION_PRESETS`, `FrameSet`, `SliceSpec`), `style.py` (`STYLE_PRESETS`) | [hd2d.md](pixel-composer/references/hd2d.md), [ui-9slice.md](pixel-composer/references/ui-9slice.md), [tileset.md](pixel-composer/references/tileset.md), [icon.md](pixel-composer/references/icon.md) | — | `total-pixel list-presets`, `ART.md` |
| `P1/P2` | `pxc_bridge.py` (**Pixel Composer 60f→30f VFX 1순위**), `gpu_vfx.py` (무설치 GLSL 330/슬래시·심리스 노이즈), `vfx.py`, `tileset.py` (`cardinal16`/`blob47`), `nine_slice.py`, `rig2d.py`, `blender_bake.py` (적격 `.glb` 전용), `aseprite_io.py` (MIT `.aseprite`), `adapters.py` | [vfx.md](pixel-composer/references/vfx.md), [character-rig.md](pixel-composer/references/character-rig.md), [tileset.md](pixel-composer/references/tileset.md), [icon.md](pixel-composer/references/icon.md), [pitfalls.md](pixel-composer/references/pitfalls.md) | `pixel-composer-mcp` (`PXC_MCP_DIR`), [`pixel-art-moss`](../total-comfy/workflows/pixel-art-moss.md) *(선택)*, `Material Maker`/`pixelfx` *(선택 MIT)* | [`animation-12-law`](../animation-12-law/SKILL.md), `video.py` (`export-video` MP4/GIF) |
| `P3` | `style.py` (`apply_style_frameset`), `hd2d.py` (`bake_hd2d_bundle`, `export_paper2d_json`), `tileset.py` (`bake_tileset_bundle`), `nine_slice.py` (`bake_9slice_bundle`) | [hd2d.md](pixel-composer/references/hd2d.md), [ui-9slice.md](pixel-composer/references/ui-9slice.md) | — | `total-pixel bake-hd2d / bake-tileset / bake-9slice` |
| `P4` | `qa.py` (`check_hd2d`, `check_sheet`, `render_review_board`) | [hd2d.md](pixel-composer/references/hd2d.md), [pitfalls.md](pixel-composer/references/pitfalls.md) | `total-pixel check / review` | [`review_sheet.py --resample nearest`](../shared/review_sheet.py), [`total-board`](../total-board/SKILL.md), `unreal-skills` |
