# `total-pixel`

Headless, deterministic, commercial-clean native pixel-art engine for Total Series. Uses **`.aseprite`** as the official editable raw asset format (parallel to `.blend` in 3D) via MIT `aseprite-py` with zero desktop binary required, and pairs a built-in **ModernGL GPU GLSL 330** procedural noise/VFX engine with isolated **Blender 5.2** 3D-to-pixel/ribbon VFX baking and optional MIT open-source adapters.

## Capabilities

- **Official `.aseprite` Raw Asset IO** (`total_pixel.aseprite_io`): native MIT binary `.aseprite` read/write (no `aseprite.exe` required for CI/agents; optional `use_cli=True` fallback). Visible layers hold artist-editable art; hidden `_`-prefixed layers (`_Height`, `_PartID`, `_Emit`, `_Normal3D`) preserve HD-2D metadata, tags, durations, pivots, and 9-patch slices across human edits.
- **Live Pixel Composer VFX Bridge** (`total_pixel.pxc_bridge`): portable `PXC_MCP_DIR` hook into MIT Pixel Composer (zero personal paths) for 60f→30f multi-phase VFX (`dnf_hellfire_burst`, `maplestory_starlight_pillar`, `crosscode_frost_spikes`, `metalslug_volumetric_blast`) flowing directly into `FrameSet` → `.aseprite` + HD-2D DX `-Y` bundles.
- **GPU GLSL 330 Noise & VFX Engine** (`total_pixel.gpu_vfx`): headless `moderngl` fallback for CI / no-GUI slash arcs, magma shockwaves, and periodic seamless noise (`voronoi_stone`, `water_caustics`, `fbm_moss`).
- **Canonical `FrameSet` contract** (`total_pixel.frames`): lossless multi-channel frames, `ProjectionSpec` presets (`side_scroll`, `topdown_4way`, `topdown_8way`, `oblique_3_4`, `isometric_2_1`, `hd2d_ortho`), `SliceSpec`, and SHA-256 locking.
- **Vectorized Style Grammar** (`total_pixel.style`): hue-shifted ramps, ordered Bayer dithering (`bayer2`/`4`/`8`, error diffusion rejected), protected outlines (`tinted`/`selective` quantized to 24-step buckets), hard alpha, de-stray, RGB edge bleed, and 6 `STYLE_PRESETS`.
- **Post-Deformation HD-2D Baker** (`total_pixel.hd2d`): `part_id`-clamped Sobel/central tangent normals (UE DX `-Y` / Godot·Unity GL `+Y`), `#8080FF` neutral padding, lighting masks, 360° preview GIF, Paper2D GCD timing, auto-exported raw `.aseprite`, and `*.hd2d.json` bundles.
- **Autotile & UI 9-Slice** (`total_pixel.tileset`, `total_pixel.nine_slice`): `cardinal16` & exact `blob47` autotiles with synchronized gutters, seamlessness scoring, and bit-exact 4-corner 9-slice baking (`scale` & `repeat`) + UMG margins.
- **Modular 2D Socket Rig** (`total_pixel.rig2d`): vectorized 4× Scale2x/EPX RotSprite rotation with auto-padding and channel-locked `owner/mate` socket attachment.
- **CPU Procedural VFX** (`total_pixel.vfx`): PCG64-seeded composable layers (`SlashArcLayer`, `ShockwaveRingLayer`, `MagicCircleLayer`, `ParticleEmitterLayer`, `NoisePlumeLayer`, `LightningBoltLayer`, `HitFlashLayer`).
- **Blender 5.2 3D-to-Pixel & 3D VFX** (`total_pixel.blender_bake`, `total_pixel.blender_vfx`): isolated headless Blender subprocess (`GPL-3.0` boundary) for 4/8-way characters/props and swept 3D ribbon slash / vortex ring VFX with exact basis-projected True 3D DX `-Y` normals.
- **Optional MIT Adapters** (`total_pixel.adapters`): `MaterialMakerAdapter` (`.ptex` CLI + map ingest), `PixelFXAdapter` (`pixelfx`/`spritefx` sheet/JSON ingest), and `PixelComposerAdapter` (`FrameSet` snapshot interchange).
- **Offline QA & Review Board** (`total_pixel.qa`): `check_hd2d`, `check_sheet`, and `render_review_board` (explicitly visualizes `Mask_RGB` without alpha compositing).

## Quickstart

```powershell
# List projection and style presets
uv run --project packages/total-pixel total-pixel list-presets

# Render a GPU GLSL 330 VFX preset -> HD-2D bundle + editable .aseprite raw asset
uv run --project packages/total-pixel total-pixel render-gpu-vfx dnf_inferno_cleave --out runs/dnf_cleave

# Export / import raw .aseprite assets without desktop Aseprite installed
uv run --project packages/total-pixel total-pixel export-aseprite path/to/snap --out asset.aseprite
uv run --project packages/total-pixel total-pixel import-aseprite asset.aseprite --out runs/reimported

# Audit and render review board
uv run --project packages/total-pixel total-pixel check runs/dnf_cleave.hd2d.json
uv run --project packages/total-pixel total-pixel review runs/dnf_cleave.hd2d.json --out runs/review.png --zoom 4

# Run test suite
uv run --project packages/total-pixel --with pytest pytest -v packages/total-pixel/tests
```

## Optional Environment Variables

- `BLENDER_BIN` / `BLENDER_EXE`: headless Blender 5.2 CLI for Track C 3D-to-pixel and 3D VFX baking.
- `MATERIAL_MAKER_BIN` / `MATERIAL_MAKER_EXE`: optional MIT Material Maker CLI for `.ptex` graph exports.
- `ASEPRITE_BIN` / `ASEPRITE_EXE`: optional Aseprite desktop CLI for `use_cli=True` fallback.
- `UE_ROOT` / `UE59_ROOT` / `UE_EDITOR_EXE`: Unreal Engine 5.9+ root for downstream import.
