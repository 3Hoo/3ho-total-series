# Total Pixel · HD-2D 파이프라인 (`total-pixel`)

> [통합 제작](../total/SKILL.md)에서 시작합니다. 이 문서는 전체 단계와 도구 목록, [픽셀 참조](../total/references/pixel.md#요소별-레시피)는 요소별 선택표를 담습니다.

- **시작과 재개**: [Total](../total/SKILL.md)에서 프로젝트 `ART.md`와 에셋 `handoff.md`를 읽고 현재 파츠의 `part.md`와 실물을 대조합니다.
- **공용 진입점**: 본제작 전에 전체와 각 파츠의 최종 룩 원화·비교 조건을 확보하고, [정량 검증 루프](../total/SKILL.md#정량-검증과-수정-루프)로 수정 전후를 확인합니다([공통 규칙](../total/SKILL.md)). 세부 제작법은 [요소별 레시피](../total/references/pixel.md#요소별-레시피)에서 선택합니다.
- **기본 네이티브 코어**: **[`packages/total-pixel`](../../packages/total-pixel/README.md)** (정준 `FrameSet`, `.aseprite` Raw Asset IO, HD-2D DX `-Y`/GL `+Y` 베이크, `blob47` 타일, 9-Slice, 2D 소켓 리그, GPU GLSL 330 노이즈/슬래시, `check_hd2d`/MP4 출력).
- **그래프 기반 VFX (Pixel Composer 선택 시)**: **[`pxc_bridge.py`](../../packages/total-pixel/total_pixel/pxc_bridge.py)** (MIT `Pixel Composer` 60f→30f 멀티페이즈 파티클/도형/블러 그래프 → `FrameSet` → `.aseprite` + HD-2D 베이크). 무설치/CI/슬래시·심리스 노이즈는 내장 **GPU GLSL 330 (`moderngl`)**과 선택 MIT 어댑터(`Material Maker`/`pixelfx`)를 사용합니다. *(Blender 5.2 Track C는 검증된 3D 캐릭터/소품 `.glb` → 4/8방향 픽셀 + True 3D Normal 전용이며, 2D 픽셀 VFX 리본은 품질 비교 결과 실험용·비권장입니다.)*
- **공식 Raw Asset (편집 원본)**: **`.aseprite`** (3D의 `.blend`와 동일 위상). MIT `aseprite-py` 네이티브 IO로 데스크톱 Aseprite 없이도 가시 아트 레이어 + 숨김 메타 레이어(`_Height`, `_PartID`, `_Emit`, `_Normal3D`)·태그·피벗·9-Patch 슬라이스를 생성하고, 사람이 Aseprite에서 직접 1px 수정·저장한 파일을 무손실 재임포트합니다.

---

## 1. 전체 Pixel · HD-2D 파이프라인 흐름 (4-Track 네이티브 아키텍처)

실선은 제작·진행 경로, 점선은 중간 진입 또는 원인 단계로 돌아가는 수정 경로입니다. 기존 에셋이나 팔레트 변경도 [파츠별 제작표](../total/SKILL.md#파츠별-제작표)에서 방향별 작화·절차·검사 기준과 보호 셀을 먼저 확인합니다.

[Artist Controls](../total/SKILL.md#artist-controls)는 설계·중간 선택·인계에서 반복합니다. 캐릭터·프롭은 전 방향의 중립 제작용 원화를 모두 승인받은 뒤 현재 파츠의 대표 셀부터 검증합니다. 연출은 전 파츠 승인과 중립 조립·검수 후 요청한 경우에만 짧은 구간부터 시험합니다. 아래 ①~③은 [캐릭터·프롭 제작 시 필수 사용자 확인](../total/SKILL.md#캐릭터와-프롭의-필수-사용자-확인)입니다. 독립 UI·VFX 등은 해당 매체의 검수 범위를 따릅니다.

```mermaid
flowchart TB
  ART["ART · 프로젝트 기준과 Handoff 확인"] --> Concept["Concept · 텍스트 컨셉과 참고 자료"]
  Concept --> ArtistControls["Artist Controls · 조절과 보호 범위"]
  ArtistControls --> Split["Split · 셀·레이어·피벗·가림 경계와 전략"]
  Split --> Map["Handoff · 모든 파츠의 마일스톤·의존성 기록"]
  Map --> Plan{"① 사용자와 컨셉·분리·생성 계획 합의?"}
  Plan -->|수정| Split
  Plan -->|합의| PartArt["전체 → 모든 파츠·부품의 각도별 중립 제작용 원화"]
  PartArt --> Parts{"② 전 세트 정합 및 사용자 디자인 승인?"}
  Parts -->|누락·수정| PartArt
  Parts -.->|분해 변경| Split
  Parts -->|승인| Current["현재 파츠 하나"]
  Current --> P0["P0 · 규격 잠금 (ArtProfile)<br/>ProjectionSpec(사이드/탑4/탑8/아이소/HD-2D) · Tier · PixelStyleSpec · 타겟 엔진"]
  Current -.-> ExtAse["기존 .aseprite / FrameSet"] -.-> Sample
  Current -.-> ExtStyle["팔레트 · 스타일만 변경"] -.-> Sample
  Current -.-> ExtGLB["적격 3D .glb / .blend"] -.-> TC

  P0 --> Silhouette["형태 검증 · 1배율 대표 시안<br/>원화와 실루엣·피벗 오차 측정"]
  Silhouette -.->|비례·규격 수정| P0
  Silhouette --> P12{"P1/P2 · 도메인 · 4-Track 라우팅<br/>파츠·레이어별로 조합"}
  P12 -->|Track A: VFX · 환경 · UI| TA["그래프 선택 시: Pixel Composer (pxc_bridge.py · 60f→30f)<br/>무설치/슬래시·노이즈: GPU GLSL 330 · 오토타일(16/47) · 9-Slice"]
  P12 -->|Track B: 2D 모듈러 소켓 리그| TB["Lineless 파츠 + ModularRig2D<br/>owner/mate 소켓 · 4× EPX RotSprite · 파츠 즉시 교체"]
  P12 -->|Track C: 3D-to-Pixel · 캐릭터와 소품| TC["Blender 5.2 헤드리스 격리 CLI<br/>적격 .glb 정사영 4/8방향 · True 3D Normal (2D VFX 비권장)"]
  P12 -->|Track D: AI 초안 · FBF · MIT 어댑터| TD["기존 작화 편집 · Aseprite FBF · 신규 초안<br/>선택 MIT 어댑터(Material Maker · pixelfx)"]

  TA --> Sample["대표 셀 · 작화와 적용 결과 대조<br/>내부 특징·핵심 동작 측정"]
  Sample -.->|대표 시안 수정| P12
  Sample -.->|작화·입력 누락| Concept
  Sample -->|적용 확인| Expand["변경 범위 내 작화 · 프레임 확장"]
  Expand --> Single["현재 파츠 단독 대조 · 정량·미감 검수 · 수정과 재측정"]
  Single --> Confirm{"③ 현재 파츠 사용자 승인?"}
  Confirm -->|수정| Current
  Confirm -->|승인 · 다음 파츠| Current
  Confirm -->|전부 승인| Combine["중립 조립·검수 · 연출은 요청 시에만 별도 제작"]
  Combine --> FS["정준 FrameSet 잠금<br/>base · height · part_id · emit · normal_3d · ms · pivot · source_sha256"]
  TB --> Sample
  TC --> Sample
  TD --> Sample

  FS -.->|공식 Raw Asset 보존 / 인간 1px 교정 왕복| Ase["Raw Asset: .aseprite (MIT aseprite-py)<br/>가시 아트 + 숨김 _Height/_PartID/_Emit/_Normal3D"]
  Ase -.-> FS

  FS --> P3["P3 · 네이티브 Style & 엔진 번들 베이크<br/>1) Post-Deform/Pre-Outline 탄젠트 노말(DX -Y / GL +Y, part_id 클램프)<br/>2) Hue-Shift 팔레트 · Bayer 2/4/8 · 보호 외곽선 · 하드 알파 · RGB 블리드<br/>3) 1× 번들(.hd2d / .tileset / .9slice / .paper2d)"]

  P3 --> P4["P4 · 원화 재측정 · 자동 감사 · 시각 검수 · 엔진 적용<br/>check_hd2d / check_sheet / render_review_board(Mask_RGB no-A)<br/>씬 명도·이음새 확인 → 요청 시 UE Subpixel Pan/Zoom"]

  P4 --> Handoff["Artist Controls · 조절과 복원 검증 후 인계<br/>handoff.md 최종 갱신"]
  Handoff -.->|작화·레이어 조정| P12
  Handoff -.->|출력·프리셋 조정| P3
  P4 -.->|스타일 · 팔레트 · 노말 강도 재베이크| P3
  P4 -.->|모션 · VFX 타이밍 · 파츠 수정| P12
```

---

## 2. 보유 자료별 중간 진입

기존 작업은 에셋 Handoff에서 전체 지도와 파츠별 원화 정합을 먼저 확인합니다. 누락된 기준만 보완하고 검증된 공정은 반복하지 않습니다.

| 보유한 자료 | 권장 시작 단계 | 먼저 확인할 것 |
| :--- | :--- | :--- |
| 아이디어 · 러프 메모 | `Concept` | `ART.md` 팔레트·PPU·시점, 실게임 배경 명도 대비 |
| 확정 컨셉 아트 | `Concept` 확인 후 `Split` | 파츠별 전략과 전체 마일스톤 기록 → 세부 원화 정합 → `P0` 규격 확인 |
| 적격 3D `.glb` / `.blend` (사용권 확인) | `P1/P2` (`Track C`) | 정준 좌표, 본 셰이프 제외·오토프레이밍, 방향 수(4/8), `True 3D Normal` 사용 여부 |
| 기존 `.aseprite` / `FrameSet` | `P1/P2` (재베이크만 필요 시 `P3`) | 논리 격자, 레이어 이름, 태그·`slices`, 피벗, `part_id`/`height` 유무 |
| 팔레트·외곽선·디더·엔진 축(DX/GL)만 변경 | 대표 셀 검증 후 `P3` | `FrameSet` 원본 보존 여부, `PixelStyleSpec` / `HD2DSpec` 파라미터 |

---

## 3. 단계별 레시피 · 도구 · 워크플로 목록 (교체 가능한 모듈 풀)

단계 ID와 분기는 [실행 지침](../total/references/pixel.md)과 맞춥니다. 각 행은 필요에 따라 선택할 수 있는 모듈이며 필독 목록이 아닙니다.

| 단계 ID | 네이티브 패키지 (`packages/total-pixel`) | 제작법과 선택 어댑터 주의점 | ComfyUI / 외부 도구 | 선택 보조 도구 |
| :--- | :--- | :--- | :--- | :--- |
| `Concept` | — | [전체 원화](../total/SKILL.md#본제작-전-기준-원화) | `ART.md`, `text-to-image-moss`, `text-to-image-krea2`, `image-edit-ph3`(기본), `image-edit-qwen`(대안) | — |
| `ArtistControls` | — | [미감 선택과 조절](../total/SKILL.md#artist-controls) | — | 대표 시안 · 편집 원본 · `part.md` |
| `Split` | — | [전체 진행 지도](../total/templates/handoff.md) · [파츠별 전략](../total/templates/part.md) | — | 셀·레이어·소켓 의존성 |
| `P0` | `frames.py` (`PROJECTION_PRESETS`, `FrameSet`, `SliceSpec`), `style.py` (`STYLE_PRESETS`) | [hd2d.md](../../recipes/pixel/hd2d.md), [ui-9slice.md](../../recipes/pixel/ui-9slice.md), [tileset.md](../../recipes/pixel/tileset.md), [icon.md](../../recipes/pixel/icon.md) | — | `total-pixel list-presets`, `ART.md` |
| `P1/P2` | `pxc_bridge.py` (**Pixel Composer 선택 시 60f→30f**), `gpu_vfx.py` (무설치 GLSL 330/슬래시·심리스 노이즈), `vfx.py`, `tileset.py` (`cardinal16`/`blob47`), `nine_slice.py`, `rig2d.py`, `blender_bake.py` (적격 `.glb` 전용), `aseprite_io.py` (MIT `.aseprite`), `adapters.py` | [vfx.md](../../recipes/pixel/vfx.md), [character-rig.md](../../recipes/pixel/character-rig.md), [tileset.md](../../recipes/pixel/tileset.md), [icon.md](../../recipes/pixel/icon.md), [pitfalls.md](pixel-composer/references/pitfalls.md) | `pixel-composer-mcp` (`PXC_MCP_DIR`), [`pixel-art-moss`](../total-comfy/workflows/pixel-art-moss.md) *(선택)*, `Material Maker`/`pixelfx` *(선택 MIT)* | `video.py` (`export-video` MP4/GIF) |
| `P3` | `style.py` (`apply_style_frameset`), `hd2d.py` (`bake_hd2d_bundle`, `export_paper2d_json`), `tileset.py` (`bake_tileset_bundle`), `nine_slice.py` (`bake_9slice_bundle`) | [hd2d.md](../../recipes/pixel/hd2d.md), [ui-9slice.md](../../recipes/pixel/ui-9slice.md) | — | `total-pixel bake-hd2d / bake-tileset / bake-9slice` |
| `P4` | `qa.py` (`check_hd2d`, `check_sheet`, `render_review_board`) | [hd2d.md](../../recipes/pixel/hd2d.md), [pitfalls.md](pixel-composer/references/pitfalls.md) | `total-pixel check / review` | [`review_sheet.py --resample nearest`](../shared/review_sheet.py), [`total-board`](../total-board/SKILL.md), `unreal-skills`, [원화 차이 측정](../shared/reference_diff.py) |

## 실행 예제

### 1. 멀티스타일 종합 증명 (`multistyle_proof.py` — 6종 VFX · `blob47` 타일/9-Slice · Track B 소켓 리그 · Track C Blender 5.2)
```powershell
uv run --project packages/total-pixel python packages/total-pixel/examples/multistyle_proof.py `
  --out packages/total-pixel/runs/phase2_proof `
  --char-glb <eligible_character.glb> --prop-glb <eligible_prop.glb>
```
*(Blender 없이 빠른 2D/VFX/타일/리그만 실행하려면 `--skip-blender`를 붙입니다.)*

### 2. Relay Terrace (4방향 기본 샘플)
`samples/relay_terrace.py`는 원본 도안을 포함한 재현 가능한 4방향 샘플입니다(Pillow + Lua 배치 Aseprite 필요).
```powershell
uv run --with pillow python skills/total-pixel/samples/relay_terrace.py <output-dir> <aseprite-executable>
```
[스타일과 납품 규격](samples/relay-terrace.md)
