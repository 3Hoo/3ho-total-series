# Total Pixel · HD-2D 파이프라인 (`total-pixel`)

> **파이프라인 Mermaid 정본(SSOT) & 양방향 싱크 규칙**
> 이 파일의 Mermaid 다이어그램과 단계별 모듈 목록이 `total-pixel`의 정본입니다. 단계·분기·레시피·도구 워크플로를 추가, 교체, 삭제할 때는 반드시 **[SKILL.md](SKILL.md)**와 함께 갱신합니다.

- **세션 시작**: 프로젝트 루트의 `ART.md`([ART_TEMPLATE.md](../ART_TEMPLATE.md))를 먼저 읽어 팔레트·PPU·외곽선/디더·기존 에셋 맥락을 확인합니다.
- **공용 진입점**: 컨셉 논의 → 실제 게임 모습 기준 컨셉 아트 완성([COMMON.md §0](../COMMON.md#0-세션-연속성artmd-및-공용-진입점-concept)).
- **공통 교환 경계 (`FrameSet`)**: ComfyUI, Aseprite, Pixel Composer는 같은 논리 격자·시간·피벗을 공유하는 `FrameSet`(`base`, `height`, `part_id`, `emit`)으로 데이터를 주고받습니다.

---

## 1. 전체 Pixel · HD-2D 파이프라인 흐름

실선은 제작·진행 경로, 점선은 중간 진입 또는 원인 단계로 돌아가는 수정 경로입니다.

```mermaid
flowchart TB
  ART["ART · 프로젝트 루트 ART.md 로드<br/>팔레트 · PPU · 외곽선/디더 · 기존 에셋"] --> Concept["Concept · [공용 진입점] 컨셉 확정<br/>컨셉 논의 → 실게임 기준 컨셉 아트 완성"]
  Concept --> P0["P0 · 매체 규격 & 분할 설계 (Spec & Split)<br/>1× 셀 크기 · 피벗 · 시점 · 도메인(C1/C2/C3·UI·VFX·타일) · 레이어/FrameSet 분할"]
  P0 --> P1["P1 · 초안 & 베이스 작화 (Draft & Pixel Art)<br/>선택 ComfyUI 초안 · Aseprite 파츠 레이어/FBF(.aseprite)"]
  ExtAse["기존 .aseprite / FrameSet"] -.-> P2
  ExtAse -.-> P3
  ExtStyle["팔레트 · 스타일만 변경"] -.-> P2
  P1 --> P2["P2 · 스타일 · 리깅 · 애니메이션 · VFX (Style & Motion)<br/>Pixel Composer GraphBuilder / PixelStyleSpec / 9-slice / Aseprite FBF"]
  P2 --> P3["P3 · HD-2D 맵 & 시트 베이크 (Bake Bundle)<br/>1× albedo · DX -Y normal · mask · emissive · *.hd2d.json / *.9slice.json"]
  P3 --> P4["P4 · 시각 확인 · 엔진 적용 & ART.md 갱신 (Review & Engine)<br/>1×/Nearest · 배경 대비 · 360° 광원 확인 → UE 적용"]
  P2 -.->|1px 교정 / 파츠 수정| P1
  P4 -.->|스타일 · 노말 강도 · 타이밍 조정| P2
  P4 -.->|실루엣 · 픽셀 수정| P1
```

---

## 2. 보유 자료별 중간 진입

| 보유한 자료 | 권장 시작 단계 | 먼저 확인할 것 |
| :--- | :--- | :--- |
| 아이디어 · 러프 메모 | `Concept` | `ART.md` 팔레트·PPU·시점, 실게임 배경 대비 |
| 확정 컨셉 아트 | `P0` | `1×` 논리 셀 크기, 발밑 피벗, 도메인(`C1/C2/C3`·UI·VFX·타일), 레이어 분할 |
| 기존 `.aseprite` / `FrameSet` | `P2` (재베이크만 필요 시 `P3`) | 논리 격자, 레이어 이름, 태그·`slices`, 피벗 |
| 팔레트·외곽선·디더만 변경 | `P2` → `P3` | `FrameSet` 원본 보존 여부, `PixelStyleSpec` 축 |

---

## 3. 단계별 레시피 · 도구 · 워크플로 목록 (교체 가능한 모듈 풀)

각 항목은 독립 모듈입니다. 새 도구나 워크플로로 교체·추가·삭제할 때는 이 표와 [SKILL.md](SKILL.md)의 표를 함께 갱신합니다.

| 단계 ID | 스킬 내 레시피 (`pixel-composer/references/`) | 도구 / API | ComfyUI 워크플로 (`total-comfy`) | 선택 보조 도구 |
| :--- | :--- | :--- | :--- | :--- |
| `Concept` | — | `ART.md`, 이미지 생성(선택) | `text-to-image-moss`, `text-to-image-krea2`, `image-edit-qwen` | — |
| `P0` | [pixel-composer/README.md](pixel-composer/README.md), [character-rig.md](pixel-composer/references/character-rig.md), [ui-9slice.md](pixel-composer/references/ui-9slice.md), [vfx.md](pixel-composer/references/vfx.md), [tileset.md](pixel-composer/references/tileset.md), [icon.md](pixel-composer/references/icon.md) | `pixel_composer_mcp.frames` (`FrameSet`, `SliceSpec`) | — | `ART.md` |
| `P1` | [character-rig.md](pixel-composer/references/character-rig.md), [tileset.md](pixel-composer/references/tileset.md), [icon.md](pixel-composer/references/icon.md), [pitfalls.md](pixel-composer/references/pitfalls.md) | `aseprite-mcp` (`draw_rows`, `view_sprite`, `draw_text`) | [`pixel-art-moss`](../total-comfy/workflows/pixel-art-moss.md) *(선택 1× 정지 원화 초안)* | — |
| `P2` | [capabilities.md](pixel-composer/references/capabilities.md), [character-rig.md](pixel-composer/references/character-rig.md), [ui-9slice.md](pixel-composer/references/ui-9slice.md), [vfx.md](pixel-composer/references/vfx.md), [pitfalls.md](pixel-composer/references/pitfalls.md) | `pixel-composer-mcp` (`GraphBuilder`, `PixelStyleSpec`, `armature`, `hlsl()`), `aseprite-mcp` (FBF) | — | [`animation-12-law`](../animation-12-law/SKILL.md) |
| `P3` | [hd2d.md](pixel-composer/references/hd2d.md), [ui-9slice.md](pixel-composer/references/ui-9slice.md) | `pixel_composer_mcp.hd2d` (`bake_hd2d_bundle`, `bake_9slice_bundle`) | — | — |
| `P4` | [hd2d.md](pixel-composer/references/hd2d.md), [pitfalls.md](pixel-composer/references/pitfalls.md) | `check_hd2d`, `check_sheet`, Aseprite `lint_sprite` / `compare_frames` *(선택)* | — | [`review_sheet.py --resample nearest`](../shared/review_sheet.py), [`total-board`](../total-board/SKILL.md), `unreal-skills` |
