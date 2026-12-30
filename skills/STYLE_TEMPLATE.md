# [Style Profile] `<style_id>` — <Game / Project Name> Art Direction & Formula Reference

> **기본 위치 안내**: 프로젝트 공통 아트 스타일은 **각 게임 프로젝트 리포 루트의 `ART.md`**([ART.md 양식](total/templates/ART.md))를 기본으로 사용합니다. 진행 상황은 게임 리포의 `.game-asset/<이름>/handoff.md`에서 확인합니다. 이 문서는 패널 번호별 셰이더/수치 매핑 등 세부 6블록 스타일 명세가 필요할 때 참고하는 확장 템플릿입니다.

- **Target medium**: `3D` | `Pixel / HD-2D` | `Motion` | `VFX` | `Mixed`
- **Compiled Visual Reference Sheet (Agents read this single image to inspect `#01..#N`)**:
  `<project_root>/art/style/<style_id>/compiled_sheet.jpg`
- **Auto-Compile Command (run whenever new loose images are added to `<style_id>/raw/`)**:
  ```powershell
  uv run --no-project --with numpy --with pillow python skills/shared/compile_style_sheet.py `
    --style-dir <project_root>/art/style/<style_id>
  ```

---

## 1. Camera, Proportions & Background Contrast Law (`#01..`)
- **Camera & Framing Preset**:
  - Pixel art: view and facing count, native frame/tile dimensions, foot pivot, light direction, linked lossless palette and 1× style PNG
  - VFX: `55deg-arpg` | `sidescroll-ortho` | `tps-action` (`fov`, distance, character dummy `scale`)
  - 3D: Orthographic / perspective turntable framing, silhouette hierarchy (Primary / Secondary / Tertiary ratio)
- **Floor / Background Readability Formula**:
  - Define how the style separates foreground elements from bright or noisy backgrounds (e.g., `NormalBlending` dark smoke/ink underlay `renderOrder: 1`, hollow ring center `vFade: [0.16, 0.58]`, or `M_VFX_Outline_InvertedHull` / `M_Char_Stylized` rim contrast).

---

## 2. Color Temperature 1D LUTs & Value Hierarchy (`#01..`)
- **Desaturated Grayscale Value Targets**:
  - `Core (0.95+) > Primary Form (0.65) > Secondary Detail/Rim (0.35) > Backing Smoke/Shadow (0.10–0.20)`
- **Engine Intensity & Exposure Ceilings**:
  - Unreal Engine HDR Emissive: `Primary Peak <val>` / `Primary <val>` / `Secondary <val>`
  - Built-in Three.js `preview/` / Blender EEVEE: Narrow Core `uIntensity <range>` (`uWhite <= 0.35`), Ring/Ribbon `<range>`, Large Dome `<= 1.0` (`uWhite = 0.0`)
- **Verified 1D LUT Ramp Stops (`vfx_tex.py ramp --stops` / Albedo Palette)**:
  - `Primary_Palette (#01)`: `"#FFFFFF:0.0,#......:0.35,#......:0.70,#......:1.0"`
  - `Aftermath_or_Shadow (#02)`: `"#......:0.0,#......:0.50,#......:1.0"`

---

## 3. Edge, Alpha / Surface & Shader Signature (`#01..`)
- **For VFX**:
  - Alpha erosion softness (`erodeSoft: 0.02` crisp cel/ink vs `0.15` soft smoke)
  - Threshold dissolve edge burn (`edgeWidth: 0.04, edgeGlow: 2.5`)
  - Stepped quantization (`Steps = 0` continuous vs `Steps = 3–4` cel bands) & outline width
- **For 3D Assets**:
  - Albedo delighting strictness (100% flat cel vs subtle baked cavity), bevel width exaggeration, roughness contrast between dielectric paint (`Metallic = 0`) and bare metal (`Curvature > 0.55`).

---

## 4. Timing, Motion & Hit-Response Signature
- **Default Hit / Motion Archetype**: `heavy-violent` (`6f:2f:20f`, `2.8x` overshoot) | `sharp-agile` (`1f:1f:6f`, `1.6x`) | `divine-holy` (`12f:18f:40f`) | `corrupted-dark` (`3f:3f:18f`)
- **Multi-Hit / Secondary Follow-Through Rhythm**:
  - Specify how multi-stage effects or articulated parts transition (e.g., cool setup hit → `4f` smoke pause → warm climax overshoot; or rigid piston damping vs organic overlap).

---

## 5. Resource-to-Screen Transformation Recipes (`#01..#N`)
> Maps numbered panels on `compiled_sheet.jpg` to concrete sample assets (`samples.md`) and shader/geometry formulas.

| Sheet Panel (`#ID`) | Base Sample Assets (`samples/`) | UV / Shader / Geometry Formula & Exact Numbers | Visual Principle (Why It Works) |
|---|---|---|---|
| `#01` <Effect/Part Name> | `SM_*` + `T_*` | `vFade: [...], distortStrength: ..., tiling: [...]` | Explain how the raw sample transforms into the target look in `#01` |
| `#02` <Effect/Part Name> | `SM_*` + `T_*` | `coordMode: ..., edgeWidth: ..., edgeGlow: ...` | Explain the visual mechanism |

---

## 6. Anti-Patterns & Do / Don't Gate Checklist
- [ ] **❌ Don't**: <Common failure mode in this style, e.g., solid center pancake on `SM_VFX_Disc_Ring` without `vFade`, or baked shadows in Albedo>
- [ ] **⭕ Do**: <Mandatory verification check at Stage 2/3/4 gate>
