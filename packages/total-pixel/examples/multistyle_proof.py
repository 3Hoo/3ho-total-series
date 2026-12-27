"""Multi-style Phase 2 proof generator for packages/total-pixel.

Suites:
  A) 6-style procedural VFX matrix (CrossCode, MapleStory, DNF, Octopath HD-2D, Celeste, Metal Slug)
  B) Environment & UI (blob47 autotiles + resolved islands + repeat/scale 9-slice frames)
  C) Track B MapleStory-style modular 2D socket rig with live hair/weapon swap & RotSprite
  D) Track C headless Blender 5.2 3D-to-pixel G-Buffer on eligible repo GLBs

Usage:
  uv run --project packages/total-pixel python packages/total-pixel/examples/multistyle_proof.py \
    --out packages/total-pixel/runs/phase2_proof \
    --char-glb path/to/character.glb --prop-glb path/to/prop.glb
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import time
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from total_pixel.blender_bake import BlenderBakeSpec, run_blender_pixel_bake
from total_pixel.frames import Frame, FrameSet, PROJECTION_PRESETS, SliceSpec
from total_pixel.hd2d import HD2DSpec, bake_hd2d_bundle, derive_volume_height, shade_with_light
from total_pixel.nine_slice import bake_9slice_bundle, compose_9slice
from total_pixel.qa import check_hd2d, check_sheet
from total_pixel.rig2d import ModularRig2D, PartSpec, RigNode, RigPose
from total_pixel.style import (
    DitherSpec,
    OutlineSpec,
    PaletteSpec,
    PixelStyleSpec,
    STYLE_PRESETS,
    apply_style_frameset,
)
from total_pixel.tileset import (
    bake_tileset_bundle,
    build_autotile_sheet,
    make_offset_preview,
    resolve_autotile_grid,
)
from total_pixel.vfx import (
    HitFlashLayer,
    LightningBoltLayer,
    MagicCircleLayer,
    NoisePlumeLayer,
    ParticleEmitterLayer,
    ShockwaveRingLayer,
    SlashArcLayer,
    VFXSpec,
    compose_vfx_frameset,
)


def _composite_bg(rgba: np.ndarray, bg_rgb: tuple[int, int, int]) -> Image.Image:
    h, w = rgba.shape[:2]
    bg = Image.new("RGBA", (w, h), (*bg_rgb, 255))
    bg.alpha_composite(Image.fromarray(rgba, mode="RGBA"))
    return bg.convert("RGB")


def _fit_nearest(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    iw, ih = img.size
    if iw == 0 or ih == 0:
        return Image.new("RGB", (target_w, target_h), (20, 22, 30))
    scale = max(1, min(target_w // iw, target_h // ih))
    if scale >= 1 and iw * scale <= target_w and ih * scale <= target_h:
        resized = img.resize((iw * scale, ih * scale), Image.Resampling.NEAREST)
    else:
        ratio = min(target_w / iw, target_h / ih)
        resized = img.resize((max(1, int(iw * ratio)), max(1, int(ih * ratio))), Image.Resampling.NEAREST)
    canvas = Image.new("RGB", (target_w, target_h), (22, 24, 34))
    ox = (target_w - resized.width) // 2
    oy = (target_h - resized.height) // 2
    canvas.paste(resized, (ox, oy))
    return canvas


def _checker_bg(rgba: np.ndarray, c1: tuple[int, int, int], c2: tuple[int, int, int], cell: int = 8) -> Image.Image:
    h, w = rgba.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    pat = ((xx // cell) + (yy // cell)) % 2 == 0
    bg = np.where(pat[:, :, None], np.array(c1, dtype=np.uint8), np.array(c2, dtype=np.uint8))
    bg_rgba = np.concatenate([bg, np.full((h, w, 1), 255, dtype=np.uint8)], axis=-1)
    im = Image.fromarray(bg_rgba, mode="RGBA")
    im.alpha_composite(Image.fromarray(rgba, mode="RGBA"))
    return im.convert("RGB")


# ---------------------------------------------------------------------------
# Suite A: 6-Style Procedural VFX Matrix
# ---------------------------------------------------------------------------

def _vfx_specs() -> list[dict[str, Any]]:
    return [
        {
            "id": "crosscode_volt_slash",
            "label": "CrossCode 16-bit\nVolt Slash (64x64)",
            "style": STYLE_PRESETS["crosscode_16bit"],
            "spec": VFXSpec(
                width=64, height=64, frames=8, ms=60, pivot=(32, 34), seed=101,
                projection=PROJECTION_PRESETS["topdown_4way"],
                hit_frames=(2,), anticipation_end=1, peak_frame=2, dissolve_start=6,
            ),
            "layers": [
                SlashArcLayer(
                    start_deg=-155, end_deg=55, radius=21, thickness=9, aspect_y=0.72,
                    t_start=0.05, t_end=0.88,
                    ramp=((28, 72, 92), (76, 206, 212), (242, 240, 218), (255, 234, 158)),
                ),
                LightningBoltLayer(
                    start=(14, 18), end=(52, 46), segments=8, jitter=4.5, thickness=1.4, forks=2,
                    t_start=0.14, t_end=0.68, reseed_every=1,
                    ramp=((42, 134, 148), (112, 232, 214), (255, 248, 216)),
                ),
                HitFlashLayer(
                    flash_frames=(2,), radius=16, points=4,
                    ramp=((112, 232, 214), (255, 234, 158), (255, 255, 245)),
                ),
                ParticleEmitterLayer(
                    mode="burst", count=14, speed_min=20, speed_max=44, gravity=25, radius_px=1.6, streak=3.5,
                    t_start=0.18, t_end=0.98,
                    ramp=((76, 178, 188), (112, 232, 214), (255, 234, 158)),
                ),
            ],
            "beats": [1, 2, 4, 5],
            "normal_strength": 2.0,
        },
        {
            "id": "maplestory_arcane_burst",
            "label": "MapleStory SD\nArcane Burst (96x96)",
            "style": STYLE_PRESETS["maplestory_sd"],
            "spec": VFXSpec(
                width=96, height=96, frames=10, ms=60, pivot=(48, 66), seed=202,
                projection=PROJECTION_PRESETS["side_scroll"],
                hit_frames=(4, 5), anticipation_end=3, peak_frame=4, dissolve_start=7,
            ),
            "layers": [
                MagicCircleLayer(
                    radius=34, sides=6, aspect_y=0.40, spin_deg=140,
                    t_start=0.0, t_end=0.92,
                    ramp=((77, 139, 230), (110, 240, 255), (255, 250, 242)),
                ),
                ParticleEmitterLayer(
                    mode="gather", count=22, speed_min=36, speed_max=68, gravity=0, radius_px=2.4, streak=3.0,
                    center_offset=(0, -14), t_start=0.0, t_end=0.42,
                    ramp=((240, 108, 155), (110, 240, 255), (255, 250, 242)),
                ),
                NoisePlumeLayer(
                    shape="pillar", scale=9.0, advect_xy=(0.0, -4.5), radius=24, plume_height=56,
                    center_offset=(0, 2), t_start=0.34, t_end=0.96,
                    ramp=((77, 139, 230), (240, 108, 155), (255, 212, 92), (255, 250, 242)),
                ),
                ShockwaveRingLayer(
                    r_start=8, r_end=42, thickness_start=8, thickness_end=2, aspect_y=0.38,
                    t_start=0.38, t_end=0.95,
                    ramp=((110, 240, 255), (240, 108, 155), (255, 250, 242)),
                ),
                HitFlashLayer(
                    flash_frames=(4,), radius=28, points=4, center_offset=(0, -22),
                    ramp=((240, 108, 155), (255, 212, 92), (255, 255, 255)),
                ),
                ParticleEmitterLayer(
                    mode="stream", count=26, speed_min=30, speed_max=68, gravity=-12, radius_px=2.5,
                    t_start=0.36, t_end=1.0,
                    ramp=((88, 196, 125), (255, 212, 92), (110, 240, 255), (255, 250, 242)),
                ),
            ],
            "beats": [1, 4, 6, 8],
            "normal_strength": 1.8,
        },
        {
            "id": "dnf_crimson_cleave",
            "label": "DNF Action\nCrimson Cleave (128x96)",
            "style": STYLE_PRESETS["dnf_action"],
            "spec": VFXSpec(
                width=128, height=96, frames=8, ms=50, pivot=(64, 52), seed=303,
                projection=PROJECTION_PRESETS["side_scroll"],
                hit_frames=(2, 3), anticipation_end=1, peak_frame=2, dissolve_start=6,
            ),
            "layers": [
                SlashArcLayer(
                    start_deg=-168, end_deg=38, radius=46, thickness=19, aspect_y=0.68,
                    center_offset=(-2, -2), t_start=0.05, t_end=0.86,
                    ramp=((92, 18, 34), (217, 60, 50), (255, 155, 46), (255, 252, 232)),
                ),
                SlashArcLayer(
                    start_deg=-152, end_deg=28, radius=32, thickness=10, aspect_y=0.62,
                    center_offset=(6, 4), t_start=0.14, t_end=0.82,
                    ramp=((124, 77, 204), (255, 118, 208), (255, 252, 232)),
                ),
                ShockwaveRingLayer(
                    r_start=10, r_end=56, thickness_start=12, thickness_end=2, aspect_y=0.30,
                    spikes=10, spike_amp=0.36, center_offset=(4, 24), t_start=0.20, t_end=0.95,
                    ramp=((124, 77, 204), (217, 60, 50), (255, 155, 46), (255, 252, 232)),
                ),
                HitFlashLayer(
                    flash_frames=(2,), radius=36, points=4, center_offset=(16, 4),
                    ramp=((217, 60, 50), (255, 155, 46), (255, 252, 232)),
                ),
                ParticleEmitterLayer(
                    mode="debris", count=28, speed_min=32, speed_max=76, gravity=125, radius_px=2.8, streak=5.5,
                    ground_y=84, center_offset=(8, 18), t_start=0.22, t_end=1.0,
                    ramp=((58, 42, 66), (186, 52, 42), (255, 155, 46), (255, 252, 232)),
                ),
            ],
            "beats": [1, 2, 4, 5],
            "normal_strength": 2.2,
        },
        {
            "id": "octopath_ember_pillar",
            "label": "Octopath HD-2D\nEmber Pillar (64x80)",
            "style": STYLE_PRESETS["octopath_hd2d"],
            "spec": VFXSpec(
                width=64, height=80, frames=10, ms=70, pivot=(32, 64), seed=404,
                projection=PROJECTION_PRESETS["hd2d_ortho"],
                hit_frames=(3, 4), anticipation_end=2, peak_frame=4, dissolve_start=7,
            ),
            "layers": [
                NoisePlumeLayer(
                    shape="pillar", scale=8.5, advect_xy=(0.8, -3.6), radius=19, plume_height=56,
                    t_start=0.04, t_end=0.98,
                    ramp=((34, 24, 26), (140, 56, 50), (196, 108, 48), (255, 166, 74), (250, 232, 186)),
                ),
                NoisePlumeLayer(
                    shape="cone", scale=6.5, advect_xy=(-0.6, -2.8), radius=14, plume_height=38,
                    t_start=0.14, t_end=0.88,
                    ramp=((86, 32, 26), (206, 98, 36), (255, 188, 86), (255, 244, 206)),
                    part_id=18,
                ),
                ShockwaveRingLayer(
                    r_start=5, r_end=25, thickness_start=5, thickness_end=1.5, aspect_y=0.35,
                    t_start=0.22, t_end=0.82,
                    ramp=((140, 56, 50), (255, 166, 74), (250, 232, 186)),
                ),
                ParticleEmitterLayer(
                    mode="stream", count=20, speed_min=18, speed_max=48, gravity=-14, radius_px=1.6, streak=2.0,
                    t_start=0.12, t_end=1.0,
                    ramp=((168, 84, 42), (255, 166, 74), (250, 232, 186)),
                ),
            ],
            "beats": [1, 4, 6, 8],
            "normal_strength": 2.8,
        },
        {
            "id": "celeste_crystal_dash",
            "label": "Celeste Crisp\nCrystal Dash (48x48)",
            "style": STYLE_PRESETS["celeste_crisp"],
            "spec": VFXSpec(
                width=48, height=48, frames=8, ms=55, pivot=(24, 24), seed=505,
                projection=PROJECTION_PRESETS["side_scroll"],
                hit_frames=(1,), anticipation_end=0, peak_frame=1, dissolve_start=5,
            ),
            "layers": [
                ShockwaveRingLayer(
                    r_start=4, r_end=21, thickness_start=6, thickness_end=1.8, aspect_y=1.0,
                    t_start=0.0, t_end=0.92,
                    ramp=((111, 91, 158), (65, 166, 184), (96, 255, 224)),
                ),
                HitFlashLayer(
                    flash_frames=(1,), radius=18, points=4,
                    ramp=((232, 74, 95), (96, 255, 224), (255, 242, 180)),
                ),
                ParticleEmitterLayer(
                    mode="burst", count=14, speed_min=18, speed_max=38, gravity=0, radius_px=1.8,
                    t_start=0.08, t_end=0.92,
                    ramp=((232, 74, 95), (96, 255, 224), (255, 242, 180)),
                ),
            ],
            "beats": [0, 1, 3, 5],
            "normal_strength": 1.4,
        },
        {
            "id": "metalslug_grenade_blast",
            "label": "Metal Slug Shaded\nGrenade Blast (80x80)",
            "style": STYLE_PRESETS["metal_slug_shaded"],
            "spec": VFXSpec(
                width=80, height=80, frames=10, ms=65, pivot=(40, 62), seed=606,
                projection=PROJECTION_PRESETS["side_scroll"],
                hit_frames=(2,), anticipation_end=1, peak_frame=3, dissolve_start=7,
            ),
            "layers": [
                NoisePlumeLayer(
                    shape="radial", scale=8.0, advect_xy=(0.0, -3.2), radius=34, center_offset=(0, -10),
                    t_start=0.05, t_end=0.98,
                    ramp=((52, 54, 48), (110, 108, 92), (199, 98, 44), (255, 198, 72), (255, 248, 210)),
                ),
                NoisePlumeLayer(
                    shape="cone", scale=6.0, advect_xy=(0.0, -4.0), radius=24, plume_height=46,
                    center_offset=(0, 4), t_start=0.10, t_end=0.90,
                    ramp=((94, 42, 28), (199, 98, 44), (255, 198, 72), (255, 248, 210)),
                    part_id=20,
                ),
                ShockwaveRingLayer(
                    r_start=8, r_end=36, thickness_start=9, thickness_end=2, aspect_y=0.28,
                    spikes=8, spike_amp=0.24, center_offset=(0, 6), t_start=0.12, t_end=0.80,
                    ramp=((107, 116, 125), (217, 180, 74), (255, 248, 210)),
                ),
                HitFlashLayer(
                    flash_frames=(2,), radius=28, points=8, center_offset=(0, -8),
                    ramp=((199, 98, 44), (255, 198, 72), (255, 248, 210)),
                ),
                ParticleEmitterLayer(
                    mode="debris", count=30, speed_min=24, speed_max=66, gravity=135, radius_px=2.6, streak=3.2,
                    ground_y=70, t_start=0.16, t_end=1.0,
                    ramp=((52, 50, 44), (166, 140, 100), (199, 98, 44), (255, 198, 72)),
                ),
            ],
            "beats": [1, 2, 4, 8],
            "normal_strength": 2.4,
        },
    ]


def run_suite_a(out_dir: Path) -> dict[str, Any]:
    vfx_dir = out_dir / "vfx"
    vfx_dir.mkdir(parents=True, exist_ok=True)
    specs = _vfx_specs()
    results: dict[str, Any] = {}

    tile_w, tile_h = 152, 120
    label_w = 188
    pad = 8
    cols = 6  # 4 beats + Normal_DX + Mask_Emit
    board_w = label_w + cols * (tile_w + pad) + pad
    board_h = 34 + len(specs) * (tile_h + pad) + pad
    board = Image.new("RGB", (board_w, board_h), (15, 17, 23))
    draw = ImageDraw.Draw(board)
    headers = ["Early", "Peak / Hit", "Active", "Dissolve", "Normal DX (Peak)", "Emit (Peak)"]
    for ci, htxt in enumerate(headers):
        draw.text((label_w + ci * (tile_w + pad) + 4, 10), htxt, fill=(225, 230, 242))

    for ri, cfg in enumerate(specs):
        t0 = time.perf_counter()
        fs = compose_vfx_frameset(cfg["spec"], cfg["layers"])
        bake_res = bake_hd2d_bundle(
            fs,
            vfx_dir / cfg["id"],
            style=cfg["style"],
            spec=HD2DSpec(target_engine="ue5.9_ue6", guard_px=2, normal_strength=cfg["normal_strength"]),
            render_preview=True,
            preview_steps=16,
            preview_scale=2,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        mp = Path(bake_res["manifest_path"])
        qa_rep = check_hd2d(mp)
        m = bake_res["manifest"]
        sheet_rep = check_sheet(
            vfx_dir / m["files"]["albedo"],
            m["cell_size"][0], m["cell_size"][1], len(fs.frames),
            max_colors=128,
        )
        results[cfg["id"]] = {
            "elapsed_ms": round(elapsed_ms, 1),
            "check_hd2d": qa_rep,
            "check_sheet": sheet_rep,
            "manifest": str(mp.relative_to(out_dir)),
        }

        alb_sheet = np.asarray(Image.open(vfx_dir / m["files"]["albedo"]).convert("RGBA"))
        norm_sheet = np.asarray(Image.open(vfx_dir / m["files"]["normal"]).convert("RGB"))
        mask_sheet = np.asarray(Image.open(vfx_dir / m["files"]["mask"]).convert("RGBA"))

        ry = 34 + ri * (tile_h + pad)
        draw.multiline_text((10, ry + 30), cfg["label"], fill=(225, 230, 242))
        st_info = f"out={cfg['style'].outline.mode}\ndith={cfg['style'].dither.mode}\n{elapsed_ms:.0f}ms ok={qa_rep['ok']}"
        draw.multiline_text((10, ry + 68), st_info, fill=(148, 212, 180) if qa_rep["ok"] else (255, 110, 110))

        for ci, fi in enumerate(cfg["beats"]):
            cx, cy, cw, ch = m["frames"][fi]["cell_rect"]
            cell = alb_sheet[cy : cy + ch, cx : cx + cw]
            # Show peak frame over bright checkerboard to prove readability on light backgrounds too
            if ci == 1:
                vis = _checker_bg(cell, (38, 42, 56), (52, 58, 76), cell=6)
            else:
                vis = _composite_bg(cell, (22, 24, 34))
            board.paste(_fit_nearest(vis, tile_w, tile_h), (label_w + ci * (tile_w + pad), ry))

        pfi = cfg["beats"][1]
        cx, cy, cw, ch = m["frames"][pfi]["cell_rect"]
        norm_im = Image.fromarray(norm_sheet[cy : cy + ch, cx : cx + cw], mode="RGB")
        emit_im = Image.fromarray(mask_sheet[cy : cy + ch, cx : cx + cw, 3], mode="L").convert("RGB")
        board.paste(_fit_nearest(norm_im, tile_w, tile_h), (label_w + 4 * (tile_w + pad), ry))
        board.paste(_fit_nearest(emit_im, tile_w, tile_h), (label_w + 5 * (tile_w + pad), ry))

    board_path = out_dir / "vfx_6style_matrix.png"
    board.save(board_path)
    return {"board": str(board_path.relative_to(out_dir)), "assets": results}


# ---------------------------------------------------------------------------
# Suite B: Environment (blob47 Autotile + Resolved Island) & UI 9-Slice
# ---------------------------------------------------------------------------

def _render_island_map(fs: FrameSet, grid: np.ndarray, water_rgb: tuple[int, int, int]) -> Image.Image:
    idx_grid = resolve_autotile_grid(grid, "blob47")
    gh, gw = grid.shape
    ts = fs.width
    canvas = np.empty((gh * ts, gw * ts, 3), dtype=np.uint8)
    canvas[...] = water_rgb
    # Add subtle horizontal water ripples
    for y in range(0, gh * ts, 4):
        if (y // 4) % 2 == 0:
            canvas[y, ::16] = np.clip(np.array(water_rgb) + 26, 0, 255)
    for y in range(gh):
        for x in range(gw):
            ti = int(idx_grid[y, x])
            if ti >= 0:
                tile = fs.frames[ti].base[:, :, :3]
                canvas[y * ts : (y + 1) * ts, x * ts : (x + 1) * ts] = tile
    return Image.fromarray(canvas, mode="RGB")


def _make_styled_dialog_panel(style_name: str, dither_mode: str = "checker") -> np.ndarray:
    w, h = 40, 40
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    if style_name == "crosscode_16bit":
        outer = (32, 34, 52, 255)
        rim_hi = (112, 232, 214, 255)
        rim_lo = (48, 128, 138, 255)
        c1, c2 = (36, 62, 82, 255), (44, 78, 102, 255)
        rivet = (255, 234, 158, 255)
    else:
        outer = (26, 20, 24, 255)
        rim_hi = (232, 194, 112, 255)
        rim_lo = (128, 84, 42, 255)
        c1, c2 = (44, 34, 38, 255), (58, 44, 48, 255)
        rivet = (250, 232, 186, 255)

    arr[:, :] = c1
    if dither_mode == "checker":
        for y in range(8, h - 8):
            for x in range(8, w - 8):
                if (x + y) % 2 == 0:
                    arr[y, x] = c2
    arr[:1, :] = outer; arr[-1:, :] = outer; arr[:, :1] = outer; arr[:, -1:] = outer
    arr[1:3, 1:-1] = rim_hi; arr[-3:-1, 1:-1] = rim_lo
    arr[1:-1, 1:3] = rim_hi; arr[1:-1, -3:-1] = rim_lo
    arr[3:4, 3:-3] = outer; arr[-4:-3, 3:-3] = outer; arr[3:-3, 3:4] = outer; arr[3:-3, -4:-3] = outer
    for cy, cx in ((3, 3), (3, w - 7), (h - 7, 3), (h - 7, w - 7)):
        arr[cy : cy + 4, cx : cx + 4] = rim_lo
        arr[cy + 1 : cy + 3, cx + 1 : cx + 3] = rivet
    return arr


def run_suite_b(out_dir: Path) -> dict[str, Any]:
    env_dir = out_dir / "env_ui"
    env_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, Any] = {}

    island_grid = np.array(
        [
            [0, 1, 1, 1, 0, 0, 0, 1, 1, 0],
            [1, 1, 1, 1, 1, 0, 1, 1, 1, 1],
            [1, 1, 0, 1, 1, 1, 1, 1, 1, 1],
            [1, 1, 1, 1, 1, 1, 1, 0, 1, 1],
            [0, 1, 1, 1, 0, 1, 1, 1, 1, 0],
            [0, 0, 1, 1, 0, 0, 1, 1, 0, 0],
        ],
        dtype=np.uint8,
    )

    configs = [
        ("crosscode_terrace", "crosscode_16bit", "#5b8d69", 0.35, (42, 92, 108), 11),
        ("octopath_slate", "octopath_hd2d", "#6c7682", 0.25, (28, 30, 42), 23),
    ]

    board = Image.new("RGB", (980, 620), (16, 18, 24))
    draw = ImageDraw.Draw(board)

    for ri, (name, st_name, hex_col, wall_r, water_rgb, seed) in enumerate(configs):
        t0 = time.perf_counter()
        ramp = PaletteSpec.build_hue_shifted_ramp(hex_col, steps=5)
        fs = build_autotile_sheet(16, ramp, layout="blob47", style=None, seed=seed, wall_front_ratio=wall_r)
        ts_res = bake_tileset_bundle(
            fs, env_dir / name, layout="blob47", style=STYLE_PRESETS[st_name],
            spec=HD2DSpec(target_engine="ue5.9_ue6", include_orm=True), gutter_px=2,
        )
        ts_qa = check_hd2d(ts_res["manifest_path"])

        island = _render_island_map(fs, island_grid, water_rgb).resize((320, 192), Image.Resampling.NEAREST)
        norm_im = Image.open(env_dir / ts_res["manifest"]["files"]["normal"]).convert("RGB")
        norm_z = norm_im.resize((norm_im.width * 2, norm_im.height * 2), Image.Resampling.NEAREST)

        # 9-slice repeat-mode panel
        panel_rgba = _make_styled_dialog_panel(st_name, dither_mode="checker")
        ns_spec = SliceSpec(
            bounds=(0, 0, 40, 40), border=(8, 8, 8, 8), content=(10, 10, 10, 10),
            mode="repeat", repeat_period=(2, 2),
        )
        ns_res = bake_9slice_bundle(panel_rgba, ns_spec, env_dir / f"{name}_dialog")
        ns_qa = check_hd2d(ns_res["manifest_path"])
        wide_comp = compose_9slice(panel_rgba, ns_spec, (240, 72))
        tall_comp = compose_9slice(panel_rgba, ns_spec, (128, 112))
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        results[name] = {
            "elapsed_ms": round(elapsed_ms, 1),
            "tileset_qa": ts_qa,
            "9slice_qa": ns_qa,
        }

        yo = 14 + ri * 304
        draw.text((16, yo), f"{name} ({st_name}) — blob47 island + normal + 9-slice repeat (ok={ts_qa['ok'] and ns_qa['ok']}, {elapsed_ms:.0f}ms)", fill=(230, 234, 244))
        board.paste(island, (16, yo + 18))
        board.paste(norm_z.resize((280, 192), Image.Resampling.NEAREST), (350, yo + 18))
        wide_vis = _composite_bg(wide_comp, (20, 22, 30))
        tall_vis = _composite_bg(tall_comp, (20, 22, 30))
        board.paste(wide_vis, (648, yo + 18))
        board.paste(tall_vis, (648, yo + 102))

        # Half-offset seam preview of full interior tile
        off = Image.fromarray(make_offset_preview(fs.frames[-1].base[:, :, :3]), mode="RGB").resize((64, 64), Image.Resampling.NEAREST)
        draw.text((796, yo + 102), "Seam 0.5\nOffset", fill=(210, 214, 224))
        board.paste(off, (796, yo + 134))

    board_path = out_dir / "env_ui_matrix.png"
    board.save(board_path)
    return {"board": str(board_path.relative_to(out_dir)), "assets": results}


# ---------------------------------------------------------------------------
# Suite C: Track B MapleStory-Style Modular 2D Socket Rig & Live Part Swap
# ---------------------------------------------------------------------------

def _px_canvas(w: int, h: int) -> tuple[np.ndarray, np.ndarray, ImageDraw.ImageDraw]:
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    im = Image.fromarray(rgba, mode="RGBA")
    draw = ImageDraw.Draw(im)
    return rgba, np.zeros((h, w), dtype=np.uint8), draw


def _finalize_part(im: Image.Image, part_id_val: int) -> tuple[np.ndarray, np.ndarray]:
    arr = np.asarray(im, dtype=np.uint8).copy()
    alpha = arr[:, :, 3] >= 128
    arr[:, :, 3] = np.where(alpha, 255, 0)
    hmap = derive_volume_height(alpha)
    return arr, hmap


def _build_sd_parts() -> dict[str, PartSpec]:
    parts: dict[str, PartSpec] = {}

    # 1) Torso (16x16)
    im = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((3, 2, 12, 14), radius=2, fill=(58, 108, 186, 255))
    d.rectangle((4, 3, 7, 13), fill=(88, 144, 224, 255))  # highlight side
    d.rectangle((3, 10, 12, 12), fill=(96, 62, 46, 255))  # belt
    d.rectangle((7, 10, 9, 12), fill=(245, 194, 66, 255))  # buckle
    d.polygon([(5, 2), (10, 2), (8, 6)], fill=(245, 240, 232, 255))  # collar
    arr, hm = _finalize_part(im, 1)
    parts["torso"] = PartSpec(
        "torso", arr, pivot=(8, 13), height=hm, part_id_value=1, z_order=20,
        sockets={"neck": (8, 2), "sh_l": (4, 4), "sh_r": (12, 4), "hip_l": (6, 13), "hip_r": (10, 13), "back": (6, 4)},
    )

    # 2) SD Head (18x16)
    im = Image.new("RGBA", (18, 16), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((2, 1, 15, 14), fill=(242, 194, 157, 255))
    d.ellipse((2, 1, 10, 10), fill=(252, 216, 186, 255))
    # Expressive SD anime eyes
    d.rectangle((5, 7, 7, 10), fill=(36, 24, 38, 255))
    d.rectangle((10, 7, 12, 10), fill=(36, 24, 38, 255))
    d.rectangle((5, 7, 6, 8), fill=(255, 250, 242, 255))
    d.rectangle((10, 7, 11, 8), fill=(255, 250, 242, 255))
    d.rectangle((6, 9, 7, 10), fill=(96, 198, 255, 255))
    d.rectangle((11, 9, 12, 10), fill=(96, 198, 255, 255))
    # Blush & tiny smile
    d.rectangle((3, 10, 4, 10), fill=(240, 128, 148, 255))
    d.rectangle((13, 10, 14, 10), fill=(240, 128, 148, 255))
    d.line((8, 12, 9, 12), fill=(172, 102, 86, 255))
    arr, hm = _finalize_part(im, 2)
    parts["head"] = PartSpec(
        "head", arr, pivot=(9, 13), height=hm, part_id_value=2, z_order=30,
        sockets={"neck": (9, 13), "hair": (9, 7)},
    )

    # 3) Hair variants (22x18) — rounded anime SD crown with framing side bangs
    for h_name, c_dark, c_mid, c_hi in (
        ("hair_blue", (38, 72, 152, 255), (77, 139, 230, 255), (144, 214, 255, 255)),
        ("hair_crimson", (128, 32, 56, 255), (218, 66, 98, 255), (255, 168, 186, 255)),
    ):
        im = Image.new("RGBA", (22, 18), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.ellipse((2, 2, 19, 13), fill=c_mid)
        d.ellipse((3, 2, 18, 9), fill=c_mid)
        d.polygon([(3, 8), (1, 15), (5, 13)], fill=c_dark)
        d.polygon([(18, 8), (21, 15), (17, 13)], fill=c_dark)
        d.polygon([(3, 6), (8, 5), (7, 10), (4, 9)], fill=c_mid)
        d.polygon([(14, 5), (18, 6), (17, 10), (13, 9)], fill=c_dark)
        d.polygon([(8, 5), (12, 5), (11, 9), (9, 8)], fill=c_mid)
        d.ellipse((5, 3, 15, 6), fill=c_hi)
        arr, hm = _finalize_part(im, 3)
        parts[h_name] = PartSpec(h_name, arr, pivot=(11, 10), height=hm, part_id_value=3, z_order=35, sockets={"hair": (11, 10)})

    # 4) Cape (16x18)
    im = Image.new("RGBA", (16, 18), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.polygon([(6, 1), (12, 1), (15, 16), (2, 15)], fill=(198, 58, 92, 255))
    d.polygon([(6, 1), (9, 1), (6, 15), (2, 15)], fill=(240, 108, 155, 255))
    arr, hm = _finalize_part(im, 4)
    parts["cape"] = PartSpec("cape", arr, pivot=(9, 2), height=hm, part_id_value=4, z_order=5, sockets={"back": (9, 2)})

    # 5) Limbs
    for l_name, z_ord in (("leg_l", 12), ("leg_r", 15)):
        im = Image.new("RGBA", (6, 10), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle((1, 0, 4, 5), fill=(72, 76, 104, 255))
        d.rectangle((1, 5, 5, 8), fill=(116, 72, 52, 255))
        d.rectangle((1, 5, 3, 6), fill=(168, 112, 82, 255))
        arr, hm = _finalize_part(im, 5)
        parts[l_name] = PartSpec(l_name, arr, pivot=(3, 1), height=hm, part_id_value=5, z_order=z_ord, sockets={"hip": (3, 1)})

    for a_name, z_ord in (("arm_l", 10), ("arm_r", 40)):
        im = Image.new("RGBA", (6, 11), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle((1, 0, 4, 6), fill=(88, 144, 224, 255))
        d.rectangle((1, 6, 4, 9), fill=(242, 194, 157, 255))
        arr, hm = _finalize_part(im, 6)
        parts[a_name] = PartSpec(a_name, arr, pivot=(2, 1), height=hm, part_id_value=6, z_order=z_ord, sockets={"sh": (2, 1), "hand": (3, 8)})

    # 6) Weapons (swappable)
    im = Image.new("RGBA", (8, 22), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.polygon([(3, 0), (5, 0), (5, 14), (3, 14)], fill=(198, 212, 228, 255))
    d.line((3, 1, 3, 13), fill=(255, 250, 242, 255))
    d.rectangle((1, 14, 6, 16), fill=(245, 194, 66, 255))
    d.rectangle((3, 16, 4, 20), fill=(96, 62, 46, 255))
    arr, hm = _finalize_part(im, 7)
    parts["sword_steel"] = PartSpec("sword_steel", arr, pivot=(4, 18), height=hm, part_id_value=7, z_order=45, sockets={"grip": (4, 18)})

    im = Image.new("RGBA", (10, 26), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.polygon([(4, 0), (6, 2), (8, 14), (5, 17), (2, 14), (3, 3)], fill=(255, 118, 42, 255))
    d.polygon([(4, 2), (6, 4), (6, 13), (4, 13)], fill=(255, 242, 164, 255))
    d.rectangle((1, 17, 8, 19), fill=(245, 194, 66, 255))
    d.rectangle((4, 19, 5, 24), fill=(68, 42, 56, 255))
    arr, hm = _finalize_part(im, 7)
    em_arr = np.where((arr[:, :, 0] > 230) & (arr[:, :, 1] > 180) & (arr[:, :, 3] > 0), 220, 0).astype(np.uint8)
    parts["sword_flame"] = PartSpec("sword_flame", arr, pivot=(5, 21), height=hm, emit=em_arr, part_id_value=7, z_order=45, sockets={"grip": (5, 21)})
    return parts


def run_suite_c(out_dir: Path) -> dict[str, Any]:
    rig_dir = out_dir / "rig2d"
    rig_dir.mkdir(parents=True, exist_ok=True)
    parts = _build_sd_parts()
    rig = ModularRig2D(
        parts=parts,
        nodes=[
            RigNode("torso", "torso"),
            RigNode("cape", "cape", "torso", "back", "back"),
            RigNode("leg_l", "leg_l", "torso", "hip_l", "hip"),
            RigNode("leg_r", "leg_r", "torso", "hip_r", "hip"),
            RigNode("arm_l", "arm_l", "torso", "sh_l", "sh"),
            RigNode("head", "head", "torso", "neck", "neck"),
            RigNode("hair", "hair_blue", "head", "hair", "hair"),
            RigNode("arm_r", "arm_r", "torso", "sh_r", "sh"),
            RigNode("weapon", "sword_steel", "arm_r", "hand", "grip"),
        ],
    )
    poses = [
        RigPose(root_offset=(0, 0), angles_deg={"cape": 10, "arm_r": -15, "weapon": -10, "leg_l": 4, "leg_r": -4}, ms=120),
        RigPose(root_offset=(0, 1), angles_deg={"cape": 16, "arm_r": -28, "weapon": -18, "torso": -4, "head": 4}, ms=120),
        RigPose(root_offset=(0, -1), angles_deg={"cape": 24, "arm_r": -58, "weapon": -32, "torso": -8, "head": 6, "leg_l": 12, "leg_r": -10}, ms=80),
        RigPose(root_offset=(1, 0), angles_deg={"cape": 32, "arm_r": 22, "weapon": 48, "torso": 8, "head": -4, "leg_l": -14, "leg_r": 12}, ms=60),
        RigPose(root_offset=(2, 1), angles_deg={"cape": 22, "arm_r": 46, "weapon": 64, "torso": 10, "head": -6, "leg_l": -10, "leg_r": 10}, ms=100),
        RigPose(root_offset=(0, 0), angles_deg={"cape": 12, "arm_r": 8, "weapon": 12, "torso": 2, "leg_l": 0, "leg_r": 0}, ms=120),
    ]

    style = STYLE_PRESETS["maplestory_sd"]
    spec = HD2DSpec(target_engine="ue5.9_ue6", guard_px=2, normal_strength=2.2)

    t0 = time.perf_counter()
    fs_a = rig.render_frameset(poses, 52, 64, pivot=(26, 46), tags={"idle_slash": (0, 5)}, projection=PROJECTION_PRESETS["side_scroll"])
    res_a = bake_hd2d_bundle(fs_a, rig_dir / "adventurer_blue_steel", style=style, spec=spec, render_preview=True, preview_steps=16, preview_scale=3)
    qa_a = check_hd2d(res_a["manifest_path"])

    # Live socket part swap without touching rig hierarchy or poses!
    rig.swap_part("hair", parts["hair_crimson"])
    rig.swap_part("weapon", parts["sword_flame"])
    fs_b = rig.render_frameset(poses, 52, 64, pivot=(26, 46), tags={"idle_slash": (0, 5)}, projection=PROJECTION_PRESETS["side_scroll"])
    res_b = bake_hd2d_bundle(fs_b, rig_dir / "adventurer_crimson_flame", style=style, spec=spec, render_preview=True, preview_steps=16, preview_scale=3)
    qa_b = check_hd2d(res_b["manifest_path"])
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    # Render side-by-side comparison board
    z = 3
    m_a, m_b = res_a["manifest"], res_b["manifest"]
    cw, ch = m_a["cell_size"]
    alb_a = np.asarray(Image.open(rig_dir / m_a["files"]["albedo"]).convert("RGBA"))
    alb_b = np.asarray(Image.open(rig_dir / m_b["files"]["albedo"]).convert("RGBA"))
    norm_b = np.asarray(Image.open(rig_dir / m_b["files"]["normal"]).convert("RGB"))
    mask_b = np.asarray(Image.open(rig_dir / m_b["files"]["mask"]).convert("RGBA"))

    pad = 10
    bw = pad * 7 + cw * z * 6
    bh = pad * 5 + 3 * (ch * z + 16)
    board = Image.new("RGB", (bw, bh), (16, 18, 24))
    draw = ImageDraw.Draw(board)

    def paste_row(arr: np.ndarray, row_idx: int, title: str, is_rgba: bool = True) -> None:
        ry = pad + row_idx * (ch * z + 16 + pad)
        draw.text((pad, ry), title, fill=(228, 232, 242))
        for fi in range(6):
            cx, cy, _, _ = m_a["frames"][fi]["cell_rect"]
            cell = arr[cy : cy + ch, cx : cx + cw]
            im = _checker_bg(cell, (38, 42, 56), (52, 58, 76), cell=6) if is_rgba else Image.fromarray(cell, mode="RGB")
            board.paste(im.resize((cw * z, ch * z), Image.Resampling.NEAREST), (pad + fi * (cw * z + pad), ry + 16))

    paste_row(alb_a, 0, f"Variant A: Blue Hair + Steel Sword (ok={qa_a['ok']})")
    paste_row(alb_b, 1, f"Variant B: Swapped Crimson Hair + Flame Sword (ok={qa_b['ok']}, {elapsed_ms:.0f}ms total)")

    ry2 = pad + 2 * (ch * z + 16 + pad)
    draw.text((pad, ry2), "Variant B Normal_DX (f0,f3) | Mask_RGB no-A (f3) | Emit (f3) | Relit L / R (f3)", fill=(228, 232, 242))
    extras: list[Image.Image] = []
    cx0, cy0, _, _ = m_b["frames"][0]["cell_rect"]
    cx3, cy3, _, _ = m_b["frames"][3]["cell_rect"]
    extras.append(Image.fromarray(norm_b[cy0 : cy0 + ch, cx0 : cx0 + cw], mode="RGB"))
    extras.append(Image.fromarray(norm_b[cy3 : cy3 + ch, cx3 : cx3 + cw], mode="RGB"))
    extras.append(Image.fromarray(mask_b[cy3 : cy3 + ch, cx3 : cx3 + cw, :3], mode="RGB"))
    extras.append(Image.fromarray(mask_b[cy3 : cy3 + ch, cx3 : cx3 + cw, 3], mode="L").convert("RGB"))
    em_b = np.asarray(Image.open(rig_dir / m_b["files"]["emissive"]).convert("RGB"))
    for ld in ((-0.85, -0.35, 0.55), (0.85, -0.35, 0.55)):
        lit = shade_with_light(
            alb_b[cy3 : cy3 + ch, cx3 : cx3 + cw],
            norm_b[cy3 : cy3 + ch, cx3 : cx3 + cw],
            mask_b[cy3 : cy3 + ch, cx3 : cx3 + cw],
            em_b[cy3 : cy3 + ch, cx3 : cx3 + cw],
            spec, ld,
        )
        extras.append(Image.fromarray(lit, mode="RGB"))
    for i, ex in enumerate(extras):
        board.paste(ex.resize((cw * z, ch * z), Image.Resampling.NEAREST), (pad + i * (cw * z + pad), ry2 + 16))

    board_path = out_dir / "rig2d_swap_board.png"
    board.save(board_path)
    return {
        "board": str(board_path.relative_to(out_dir)),
        "elapsed_ms": round(elapsed_ms, 1),
        "qa_variant_a": qa_a,
        "qa_variant_b": qa_b,
    }


# ---------------------------------------------------------------------------
# Suite D: Track C Real Headless Blender 5.2 3D-to-Pixel G-Buffer
# ---------------------------------------------------------------------------

def run_suite_d(out_dir: Path, char_glb: Path | None, prop_glb: Path | None) -> dict[str, Any]:
    b_dir = out_dir / "blender3d"
    b_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {}

    panels: list[tuple[str, Image.Image]] = []

    if char_glb is not None and char_glb.is_file():
        t0 = time.perf_counter()
        c_spec = BlenderBakeSpec(
            mesh_path=str(char_glb.resolve()),
            out_dir=str((b_dir / "char_passes").resolve()),
            width=64,
            height=64,
            projection=PROJECTION_PRESETS["topdown_8way"],
            camera_elevation_deg=22.0,
            target_engine="ue5.9_ue6",
            auto_frame=True,
            frame_padding=1.18,
        )
        c_fs = run_blender_pixel_bake(c_spec)
        b_ms = (time.perf_counter() - t0) * 1000.0

        c_res_cc = bake_hd2d_bundle(
            c_fs, b_dir / "char_8way_crosscode",
            style=STYLE_PRESETS["crosscode_16bit"],
            spec=HD2DSpec(target_engine="ue5.9_ue6", guard_px=2, cols=8),
            render_preview=True, preview_steps=16, preview_scale=3,
        )
        c_res_op = bake_hd2d_bundle(
            c_fs, b_dir / "char_8way_octopath",
            style=STYLE_PRESETS["octopath_hd2d"],
            spec=HD2DSpec(target_engine="ue5.9_ue6", guard_px=2, cols=8),
            render_preview=True, preview_steps=16, preview_scale=3,
        )
        qa_cc = check_hd2d(c_res_cc["manifest_path"])
        qa_op = check_hd2d(c_res_op["manifest_path"])
        summary["char_8way"] = {
            "blender_ms": round(b_ms, 1),
            "qa_crosscode": qa_cc,
            "qa_octopath": qa_op,
        }

        for title, res in (
            (f"Char 8-Way · CrossCode 16-bit (Blender {b_ms:.0f}ms, ok={qa_cc['ok']})", c_res_cc),
            (f"Char 8-Way · Octopath HD-2D (ok={qa_op['ok']})", c_res_op),
        ):
            m = res["manifest"]
            alb = Image.open(b_dir / m["files"]["albedo"]).convert("RGBA")
            vis = _checker_bg(np.asarray(alb), (38, 42, 56), (52, 58, 76), cell=8)
            panels.append((title, vis.resize((vis.width * 2, vis.height * 2), Image.Resampling.NEAREST)))

        # True 3D Normal strip for character
        m_cc = c_res_cc["manifest"]
        norm_im = Image.open(b_dir / m_cc["files"]["normal"]).convert("RGB")
        panels.append(("Char 8-Way · True 3D Camera-Space Normal (DX -Y)", norm_im.resize((norm_im.width * 2, norm_im.height * 2), Image.Resampling.NEAREST)))

    if prop_glb is not None and prop_glb.is_file():
        t0 = time.perf_counter()
        p_spec = BlenderBakeSpec(
            mesh_path=str(prop_glb.resolve()),
            out_dir=str((b_dir / "prop_passes").resolve()),
            width=48,
            height=48,
            directions=("S", "E", "N", "W"),
            camera_elevation_deg=25.0,
            target_engine="ue5.9_ue6",
            auto_frame=True,
            frame_padding=1.22,
        )
        p_fs_true3d = run_blender_pixel_bake(p_spec)
        b_ms = (time.perf_counter() - t0) * 1000.0

        # Create height-only variant by dropping normal_3d
        p_fs_height = FrameSet(
            frames=[
                Frame(base=f.base.copy(), height=f.height.copy() if f.height is not None else None, part_id=f.part_id.copy() if f.part_id is not None else None, emit=None, normal_3d=None, ms=f.ms, pivot=f.pivot)
                for f in p_fs_true3d.frames
            ],
            width=p_fs_true3d.width, height=p_fs_true3d.height, pivot=p_fs_true3d.pivot, tags=dict(p_fs_true3d.tags),
        )
        hd_spec = HD2DSpec(target_engine="ue5.9_ue6", guard_px=2, cols=4, normal_strength=2.2)
        res_t3d = bake_hd2d_bundle(p_fs_true3d, b_dir / "chest_true3d", style=STYLE_PRESETS["octopath_hd2d"], spec=hd_spec)
        res_hgt = bake_hd2d_bundle(p_fs_height, b_dir / "chest_height", style=STYLE_PRESETS["octopath_hd2d"], spec=hd_spec)
        qa_t3d = check_hd2d(res_t3d["manifest_path"])
        qa_hgt = check_hd2d(res_hgt["manifest_path"])
        summary["prop_chest_ab"] = {
            "blender_ms": round(b_ms, 1),
            "qa_true3d": qa_t3d,
            "qa_height": qa_hgt,
        }

        # Side-by-side comparison: Albedo, True3D Normal, Height Normal, Relit L/R
        m3, mh = res_t3d["manifest"], res_hgt["manifest"]
        cw, ch = m3["cell_size"]
        alb_arr = np.asarray(Image.open(b_dir / m3["files"]["albedo"]).convert("RGBA"))
        n3_arr = np.asarray(Image.open(b_dir / m3["files"]["normal"]).convert("RGB"))
        nh_arr = np.asarray(Image.open(b_dir / mh["files"]["normal"]).convert("RGB"))
        mk_arr = np.asarray(Image.open(b_dir / m3["files"]["mask"]).convert("RGBA"))
        em_arr = np.asarray(Image.open(b_dir / m3["files"]["emissive"]).convert("RGB"))

        row_im = Image.new("RGB", (cw * 3 * 6 + 50, ch * 3), (18, 20, 28))
        items = [
            _checker_bg(alb_arr[:, :cw], (38, 42, 56), (52, 58, 76), cell=6),
            Image.fromarray(n3_arr[:, :cw], mode="RGB"),
            Image.fromarray(nh_arr[:, :cw], mode="RGB"),
            Image.fromarray(shade_with_light(alb_arr[:, :cw], n3_arr[:, :cw], mk_arr[:, :cw], em_arr[:, :cw], hd_spec, (-0.85, -0.3, 0.55)), mode="RGB"),
            Image.fromarray(shade_with_light(alb_arr[:, :cw], n3_arr[:, :cw], mk_arr[:, :cw], em_arr[:, :cw], hd_spec, (0.85, -0.3, 0.55)), mode="RGB"),
            Image.fromarray(shade_with_light(alb_arr[:, :cw], nh_arr[:, :cw], mk_arr[:, :cw], em_arr[:, :cw], hd_spec, (-0.85, -0.3, 0.55)), mode="RGB"),
        ]
        for i, it in enumerate(items):
            row_im.paste(it.resize((cw * 3, ch * 3), Image.Resampling.NEAREST), (i * (cw * 3 + 10), 0))
        panels.append((f"Chest A/B: Albedo | True3D N | Height N | 3D Lit L | 3D Lit R | Height Lit L (Blender {b_ms:.0f}ms)", row_im))

        # 4-way turnaround
        vis_4w = _checker_bg(alb_arr, (38, 42, 56), (52, 58, 76), cell=6)
        panels.append(("Chest 4-Way Turnaround (S, E, N, W)", vis_4w.resize((vis_4w.width * 3, vis_4w.height * 3), Image.Resampling.NEAREST)))

    if not panels:
        return {"skipped": True}

    pad = 14
    bw = max(p.width for _, p in panels) + pad * 2
    bh = sum(p.height + 20 + pad for _, p in panels) + pad
    board = Image.new("RGB", (bw, bh), (16, 18, 24))
    draw = ImageDraw.Draw(board)
    cy = pad
    for title, im in panels:
        draw.text((pad, cy), title, fill=(230, 234, 244))
        board.paste(im, (pad, cy + 18))
        cy += im.height + 20 + pad

    board_path = out_dir / "blender_3d_to_pixel_board.png"
    board.save(board_path)
    summary["board"] = str(board_path.relative_to(out_dir))
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Run multi-style Phase 2 proof suite for total-pixel")
    parser.add_argument("--out", required=True, help="Output directory")
    parser.add_argument("--char-glb", default=None, help="Optional character GLB for Track C 8-way bake")
    parser.add_argument("--prop-glb", default=None, help="Optional prop GLB for Track C True-3D vs Height A/B")
    parser.add_argument("--skip-blender", action="store_true")
    args = parser.parse_args()

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    t_all = time.perf_counter()

    metrics: dict[str, Any] = {
        "suite_a_vfx": run_suite_a(out_dir),
        "suite_b_env_ui": run_suite_b(out_dir),
        "suite_c_rig2d": run_suite_c(out_dir),
    }
    if not args.skip_blender:
        metrics["suite_d_blender3d"] = run_suite_d(
            out_dir,
            Path(args.char_glb) if args.char_glb else None,
            Path(args.prop_glb) if args.prop_glb else None,
        )
    metrics["total_elapsed_ms"] = round((time.perf_counter() - t_all) * 1000.0, 1)

    metrics_path = out_dir / "metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(json.dumps({"metrics": str(metrics_path), "total_elapsed_ms": metrics["total_elapsed_ms"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
