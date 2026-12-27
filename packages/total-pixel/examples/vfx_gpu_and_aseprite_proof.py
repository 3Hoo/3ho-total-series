"""Phase 4 Proof: GPU GLSL 330 VFX (6 game styles) + Blender 5.2 3D Ribbon VFX + .aseprite raw round-trip.

Usage:
  uv run --project packages/total-pixel python packages/total-pixel/examples/vfx_gpu_and_aseprite_proof.py \
    --out packages/total-pixel/runs/phase4_proof
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import time
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from total_pixel.aseprite_io import export_frameset_to_aseprite, import_aseprite_to_frameset
from total_pixel.blender_vfx import BlenderVFXSpec, run_blender_vfx_bake
from total_pixel.gpu_vfx import GPU_VFX_PRESETS, render_glsl_seamless_noise, render_glsl_vfx_frameset
from total_pixel.hd2d import HD2DSpec, bake_hd2d_bundle, shade_with_light
from total_pixel.qa import check_hd2d, check_sheet
from total_pixel.style import STYLE_PRESETS
from total_pixel.tileset import seamless_edge_score


def _composite_bg(rgba: np.ndarray, bg_rgb: tuple[int, int, int]) -> Image.Image:
    h, w = rgba.shape[:2]
    bg = Image.new("RGBA", (w, h), (*bg_rgb, 255))
    bg.alpha_composite(Image.fromarray(rgba, mode="RGBA"))
    return bg.convert("RGB")


def _checker_bg(rgba: np.ndarray, c1: tuple[int, int, int], c2: tuple[int, int, int], cell: int = 6) -> Image.Image:
    h, w = rgba.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    pat = ((xx // cell) + (yy // cell)) % 2 == 0
    bg = np.where(pat[:, :, None], np.array(c1, dtype=np.uint8), np.array(c2, dtype=np.uint8))
    im = Image.fromarray(np.concatenate([bg, np.full((h, w, 1), 255, dtype=np.uint8)], axis=-1), mode="RGBA")
    im.alpha_composite(Image.fromarray(rgba, mode="RGBA"))
    return im.convert("RGB")


def _fit_nearest(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    iw, ih = img.size
    if iw == 0 or ih == 0:
        return Image.new("RGB", (target_w, target_h), (20, 22, 30))
    scale = max(1, min(target_w // iw, target_h // ih))
    if iw * scale <= target_w and ih * scale <= target_h:
        resized = img.resize((iw * scale, ih * scale), Image.Resampling.NEAREST)
    else:
        ratio = min(target_w / iw, target_h / ih)
        resized = img.resize((max(1, int(iw * ratio)), max(1, int(ih * ratio))), Image.Resampling.NEAREST)
    canvas = Image.new("RGB", (target_w, target_h), (20, 22, 32))
    canvas.paste(resized, ((target_w - resized.width) // 2, (target_h - resized.height) // 2))
    return canvas


def run_gpu_vfx_suite(out_dir: Path) -> dict[str, Any]:
    vfx_dir = out_dir / "gpu_vfx"
    vfx_dir.mkdir(parents=True, exist_ok=True)
    presets = list(GPU_VFX_PRESETS.values())

    tile_w, tile_h = 152, 120
    label_w = 196
    pad = 8
    cols = 6  # 4 beats + Normal_DX + Emit
    board = Image.new("RGB", (label_w + cols * (tile_w + pad) + pad, 34 + len(presets) * (tile_h + pad) + pad), (15, 17, 23))
    draw = ImageDraw.Draw(board)
    for ci, htxt in enumerate(["Early", "Peak / Hit", "Active", "Dissolve", "Normal DX (Peak)", "Emit (Peak)"]):
        draw.text((label_w + ci * (tile_w + pad) + 4, 10), htxt, fill=(225, 230, 242))

    results: dict[str, Any] = {}
    for ri, preset in enumerate(presets):
        t0 = time.perf_counter()
        fs = render_glsl_vfx_frameset(preset.spec, preset.fragment_body)
        res = bake_hd2d_bundle(
            fs,
            vfx_dir / preset.id,
            style=preset.style,
            spec=HD2DSpec(target_engine="ue5.9_ue6", guard_px=2, normal_strength=preset.normal_strength),
            render_preview=True,
            preview_steps=16,
            preview_scale=2,
            export_raw_aseprite=True,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        mp = Path(res["manifest_path"])
        m = res["manifest"]
        qa_rep = check_hd2d(mp)
        sheet_rep = check_sheet(vfx_dir / m["files"]["albedo"], m["cell_size"][0], m["cell_size"][1], len(fs.frames), max_colors=128)
        results[preset.id] = {
            "elapsed_ms": round(elapsed_ms, 1),
            "raw_aseprite": m.get("raw_aseprite"),
            "check_hd2d": qa_rep,
            "check_sheet": sheet_rep,
        }

        alb = np.asarray(Image.open(vfx_dir / m["files"]["albedo"]).convert("RGBA"))
        norm = np.asarray(Image.open(vfx_dir / m["files"]["normal"]).convert("RGB"))
        mask = np.asarray(Image.open(vfx_dir / m["files"]["mask"]).convert("RGBA"))

        ry = 34 + ri * (tile_h + pad)
        draw.multiline_text((10, ry + 26), preset.label, fill=(225, 230, 242))
        info = f"GLSL330 + .aseprite\n{m['style_name']}\n{elapsed_ms:.0f}ms ok={qa_rep['ok']}"
        draw.multiline_text((10, ry + 64), info, fill=(148, 218, 186) if qa_rep["ok"] else (255, 110, 110))

        for ci, fi in enumerate(preset.beats):
            cx, cy, cw, ch = m["frames"][fi]["cell_rect"]
            cell = alb[cy : cy + ch, cx : cx + cw]
            vis = _checker_bg(cell, (38, 42, 56), (52, 58, 76), cell=6) if ci == 1 else _composite_bg(cell, (20, 22, 32))
            board.paste(_fit_nearest(vis, tile_w, tile_h), (label_w + ci * (tile_w + pad), ry))

        pfi = preset.beats[1]
        cx, cy, cw, ch = m["frames"][pfi]["cell_rect"]
        board.paste(_fit_nearest(Image.fromarray(norm[cy : cy + ch, cx : cx + cw], mode="RGB"), tile_w, tile_h), (label_w + 4 * (tile_w + pad), ry))
        board.paste(_fit_nearest(Image.fromarray(mask[cy : cy + ch, cx : cx + cw, 3], mode="L").convert("RGB"), tile_w, tile_h), (label_w + 5 * (tile_w + pad), ry))

    # Seamless GPU noise preview row at bottom
    noise_scores: dict[str, float] = {}
    noise_strip = Image.new("RGB", (board.width, 108), (15, 17, 23))
    nd = ImageDraw.Draw(noise_strip)
    nd.text((10, 8), "GPU GLSL Seamless Periodic Noise (Voronoi Stone | Water Caustics | fBm Moss) — 2x2 Tiled", fill=(225, 230, 242))
    for i, mode in enumerate(("voronoi_stone", "water_caustics", "fbm_moss")):
        _, h_u8 = render_glsl_seamless_noise(32, mode=mode, seed=7 + i, cells=4)
        tile_rgb = np.stack([h_u8, h_u8, h_u8], axis=-1)
        sc = seamless_edge_score(tile_rgb)
        noise_scores[mode] = round(sc, 4)
        tiled = np.tile(tile_rgb, (2, 2, 1))
        im = Image.fromarray(tiled, mode="RGB").resize((64, 64), Image.Resampling.NEAREST)
        x0 = 10 + i * 240
        noise_strip.paste(im, (x0, 30))
        nd.text((x0 + 74, 52), f"{mode}\nseamless={sc:.4f}", fill=(168, 224, 194))

    full = Image.new("RGB", (board.width, board.height + noise_strip.height), (15, 17, 23))
    full.paste(board, (0, 0))
    full.paste(noise_strip, (0, board.height))
    board_path = out_dir / "gpu_vfx_6style_matrix.png"
    full.save(board_path)
    return {"board": board_path.name, "assets": results, "seamless_noise_scores": noise_scores}


def run_blender_vfx_and_aseprite_roundtrip(out_dir: Path) -> dict[str, Any]:
    from aseprite import ColorMode, Pixels, Sprite

    b_dir = out_dir / "blender_vfx"
    b_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    vfx_fs = run_blender_vfx_bake(
        BlenderVFXSpec(
            out_dir=str((b_dir / "ribbon_passes").resolve()),
            width=96,
            height=96,
            frames=8,
            ms=55,
            effect="ribbon_slash",
            target_engine="ue5.9_ue6",
        )
    )
    blender_ms = (time.perf_counter() - t0) * 1000.0
    spec_hd = HD2DSpec(target_engine="ue5.9_ue6", guard_px=2, cols=8)
    res_dnf = bake_hd2d_bundle(vfx_fs, b_dir / "ribbon_dnf", style=STYLE_PRESETS["dnf_action"], spec=spec_hd, render_preview=True, preview_steps=16, preview_scale=2)
    res_cc = bake_hd2d_bundle(vfx_fs, b_dir / "ribbon_crosscode", style=STYLE_PRESETS["crosscode_16bit"], spec=spec_hd, render_preview=False)
    qa_dnf = check_hd2d(res_dnf["manifest_path"])
    qa_cc = check_hd2d(res_cc["manifest_path"])

    # Simulate human artist opening the generated .aseprite raw asset, painting a bright cyan sparkle crest
    # on a new visible layer "Human_Polish", saving it, re-importing, and re-baking HD-2D!
    rt_dir = out_dir / "aseprite_roundtrip"
    rt_dir.mkdir(parents=True, exist_ok=True)
    raw_ase = rt_dir / "plasma_raw.aseprite"
    src_fs = render_glsl_vfx_frameset(GPU_VFX_PRESETS["crosscode_plasma_slash"].spec, GPU_VFX_PRESETS["crosscode_plasma_slash"].fragment_body)
    export_frameset_to_aseprite(src_fs, raw_ase, include_aux_layers=True)

    sp = Sprite.open(raw_ase)
    polish_layer = sp.add_layer("Human_Polish")
    w, h = sp.size
    # Paint a unmistakable 7x7 bright gold+cyan diamond badge at top-right of frame 2 (peak)
    for fi, af in enumerate(sp.frames):
        patch = np.zeros((h, w, 4), dtype=np.uint8)
        if fi == 2:
            cx, cy = w - 12, 12
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    if abs(dx) + abs(dy) <= 4:
                        patch[cy + dy, cx + dx] = (255, 250, 120, 255) if (abs(dx) + abs(dy) <= 2) else (48, 255, 232, 255)
        af.set_cel(polish_layer, Pixels(w, h, bytearray(patch.tobytes()), ColorMode.RGBA), x=0, y=0)
    edited_ase = rt_dir / "plasma_human_edited.aseprite"
    sp.save(edited_ase)

    reimported = import_aseprite_to_frameset(edited_ase)
    assert reimported.has_channel("height") and reimported.has_channel("part_id") and reimported.has_channel("emit")
    # Confirm human badge survived re-import intact
    badge_px = reimported.frames[2].base[12, w - 12]
    assert tuple(badge_px) == (255, 250, 120, 255), f"human polish lost: {badge_px}"
    rebaked = bake_hd2d_bundle(
        reimported,
        rt_dir / "plasma_rebaked",
        style=STYLE_PRESETS["crosscode_16bit"],
        spec=HD2DSpec(target_engine="ue5.9_ue6", guard_px=2, cols=8),
        render_preview=False,
    )
    qa_rebake = check_hd2d(rebaked["manifest_path"])

    # Build combined visual proof board
    m_dnf, m_cc = res_dnf["manifest"], res_cc["manifest"]
    alb_dnf = np.asarray(Image.open(b_dir / m_dnf["files"]["albedo"]).convert("RGBA"))
    alb_cc = np.asarray(Image.open(b_dir / m_cc["files"]["albedo"]).convert("RGBA"))
    norm_dnf = np.asarray(Image.open(b_dir / m_dnf["files"]["normal"]).convert("RGB"))
    m_before = bake_hd2d_bundle(src_fs, rt_dir / "plasma_before", style=STYLE_PRESETS["crosscode_16bit"], spec=HD2DSpec(guard_px=2, cols=8), render_preview=False)["manifest"]
    alb_bef = np.asarray(Image.open(rt_dir / m_before["files"]["albedo"]).convert("RGBA"))
    alb_aft = np.asarray(Image.open(rt_dir / rebaked["manifest"]["files"]["albedo"]).convert("RGBA"))
    norm_aft = np.asarray(Image.open(rt_dir / rebaked["manifest"]["files"]["normal"]).convert("RGB"))

    cw, ch = m_dnf["cell_size"]
    pad = 12
    board_w = max(8 * (cw + 4) + pad * 2, 920)
    board_h = 3 * (ch + 28) + 185
    board = Image.new("RGB", (board_w, board_h), (16, 18, 24))
    draw = ImageDraw.Draw(board)

    y = pad
    draw.text((pad, y), f"Blender 5.2 3D Swept Ribbon Slash — DNF Action (8f, Blender {blender_ms:.0f}ms, ok={qa_dnf['ok']})", fill=(230, 234, 244))
    board.paste(_checker_bg(alb_dnf, (34, 38, 50), (48, 54, 70), cell=8), (pad, y + 18))
    y += ch + 28

    draw.text((pad, y), f"Same 3D Ribbon Slash — CrossCode 16-bit Re-styled (ok={qa_cc['ok']}, 0s Blender re-run!)", fill=(230, 234, 244))
    board.paste(_checker_bg(alb_cc, (34, 38, 50), (48, 54, 70), cell=8), (pad, y + 18))
    y += ch + 28

    draw.text((pad, y), "True 3D Camera-Space Normal (DX -Y) from Blender 5.2 Ribbon Geometry", fill=(230, 234, 244))
    board.paste(Image.fromarray(norm_dnf, mode="RGB"), (pad, y + 18))
    y += ch + 30

    # Aseprite human round-trip comparison (Frame 2 enlarged 2x)
    draw.text((pad, y), f".aseprite Raw Asset Human-Edit Round-Trip (before | after Human_Polish layer | re-baked Normal DX, ok={qa_rebake['ok']})", fill=(230, 234, 244))
    bx, by, bw, bh = m_before["frames"][2]["cell_rect"]
    t_bef = _checker_bg(alb_bef[by : by + bh, bx : bx + bw], (34, 38, 50), (48, 54, 70), cell=6).resize((bw * 2, bh * 2), Image.Resampling.NEAREST)
    t_aft = _checker_bg(alb_aft[by : by + bh, bx : bx + bw], (34, 38, 50), (48, 54, 70), cell=6).resize((bw * 2, bh * 2), Image.Resampling.NEAREST)
    t_nrm = Image.fromarray(norm_aft[by : by + bh, bx : bx + bw], mode="RGB").resize((bw * 2, bh * 2), Image.Resampling.NEAREST)
    board.paste(t_bef, (pad, y + 20))
    board.paste(t_aft, (pad + bw * 2 + 16, y + 20))
    board.paste(t_nrm, (pad + (bw * 2 + 16) * 2, y + 20))

    board_path = out_dir / "blender_vfx_and_aseprite_roundtrip.png"
    board.save(board_path)
    return {
        "board": board_path.name,
        "blender_ms": round(blender_ms, 1),
        "qa_dnf": qa_dnf,
        "qa_crosscode": qa_cc,
        "qa_aseprite_rebake": qa_rebake,
        "human_badge_preserved": True,
        "aux_channels_preserved": ["height", "part_id", "emit"],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    metrics = {
        "gpu_vfx_suite": run_gpu_vfx_suite(out_dir),
        "blender_vfx_and_aseprite": run_blender_vfx_and_aseprite_roundtrip(out_dir),
        "total_elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
    mp = out_dir / "metrics.json"
    mp.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(json.dumps({"metrics": str(mp), "total_elapsed_ms": metrics["total_elapsed_ms"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
