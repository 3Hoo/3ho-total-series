"""Render real-speed Nearest-neighbor MP4/GIF showcase videos from Phase 2 & Phase 4 proof bundles.

Usage:
  uv run --project packages/total-pixel python packages/total-pixel/examples/render_showcase_videos.py \
    --phase2 packages/total-pixel/runs/phase2_proof \
    --phase4 packages/total-pixel/runs/phase4_proof \
    --out packages/total-pixel/runs/videos
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from total_pixel.hd2d import HD2DSpec, shade_with_light
from total_pixel.video import export_frames_to_gif, export_frames_to_mp4

FPS = 30.0
CANVAS_W, CANVAS_H = 1280, 720
BG = (14, 16, 22)


def _load_bundle(manifest_path: Path) -> dict:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    root = manifest_path.parent
    files = data["files"]
    alb = np.asarray(Image.open(root / files["albedo"]).convert("RGBA"), dtype=np.uint8)
    nrm = np.asarray(Image.open(root / files["normal"]).convert("RGB"), dtype=np.uint8)
    msk = np.asarray(Image.open(root / files["mask"]).convert("RGBA"), dtype=np.uint8)
    emi = np.asarray(Image.open(root / files["emissive"]).convert("RGB"), dtype=np.uint8)
    frames_alb, frames_nrm, frames_msk, frames_emi, durs = [], [], [], [], []
    for e in data["frames"]:
        cx, cy, cw, ch = e["cell_rect"]
        frames_alb.append(alb[cy : cy + ch, cx : cx + cw])
        frames_nrm.append(nrm[cy : cy + ch, cx : cx + cw])
        frames_msk.append(msk[cy : cy + ch, cx : cx + cw])
        frames_emi.append(emi[cy : cy + ch, cx : cx + cw])
        durs.append(max(1, int(e.get("ms", 60))))
    return {
        "alb": frames_alb,
        "nrm": frames_nrm,
        "msk": frames_msk,
        "emi": frames_emi,
        "ms": durs,
        "total_ms": sum(durs),
        "spec": HD2DSpec(target_engine=data.get("target_engine", "ue5.9_ue6")),
    }


def _sample_idx(bundle: dict, t_ms: float, rest_ms: int = 0) -> int:
    period = bundle["total_ms"] + rest_ms
    local = t_ms % period
    if local >= bundle["total_ms"]:
        return -1
    acc = 0
    for i, d in enumerate(bundle["ms"]):
        acc += d
        if local < acc:
            return i
    return len(bundle["ms"]) - 1


def _fit_nearest(img: Image.Image, box_w: int, box_h: int, bg_rgb: tuple[int, int, int] = (20, 23, 32)) -> Image.Image:
    iw, ih = img.size
    scale = max(1, min(box_w // iw, box_h // ih))
    if iw * scale <= box_w and ih * scale <= box_h:
        res = img.resize((iw * scale, ih * scale), Image.Resampling.NEAREST)
    else:
        ratio = min(box_w / iw, box_h / ih)
        res = img.resize((max(1, int(iw * ratio)), max(1, int(ih * ratio))), Image.Resampling.NEAREST)
    out = Image.new("RGB", (box_w, box_h), bg_rgb)
    out.paste(res, ((box_w - res.width) // 2, (box_h - res.height) // 2))
    return out


def _checker_tile(w: int, h: int, c1=(26, 30, 42), c2=(34, 39, 54), cell: int = 12) -> Image.Image:
    yy, xx = np.mgrid[0:h, 0:w]
    pat = ((xx // cell) + (yy // cell)) % 2 == 0
    rgb = np.where(pat[:, :, None], np.array(c1, dtype=np.uint8), np.array(c2, dtype=np.uint8))
    return Image.fromarray(rgb, mode="RGB")


def _comp_checker(rgba: np.ndarray, box_w: int, box_h: int) -> Image.Image:
    h, w = rgba.shape[:2]
    chk = _checker_tile(w, h, (28, 32, 44), (38, 43, 58), cell=8).convert("RGBA")
    chk.alpha_composite(Image.fromarray(rgba, mode="RGBA"))
    return _fit_nearest(chk.convert("RGB"), box_w, box_h, bg_rgb=(20, 23, 32))


def _scene_vfx_6style_gpu(phase4: Path, duration_s: float = 4.5) -> list[np.ndarray]:
    items = [
        ("CrossCode · Plasma Slash (64x64)", phase4 / "gpu_vfx/crosscode_plasma_slash.hd2d.json"),
        ("MapleStory · Galaxy Nova (96x96)", phase4 / "gpu_vfx/maplestory_galaxy_nova.hd2d.json"),
        ("DNF · Inferno Cleave (128x96)", phase4 / "gpu_vfx/dnf_inferno_cleave.hd2d.json"),
        ("Octopath HD-2D · Caustic Flame (64x80)", phase4 / "gpu_vfx/octopath_caustic_flame.hd2d.json"),
        ("Celeste · Aurora Dash (48x48)", phase4 / "gpu_vfx/celeste_aurora_dash.hd2d.json"),
        ("Metal Slug · Billow Blast (80x80)", phase4 / "gpu_vfx/metalslug_billow_blast.hd2d.json"),
    ]
    loaded = [(label, _load_bundle(mp)) for label, mp in items]
    n_frames = int(round(duration_s * FPS))
    box_w, box_h = 400, 290
    frames_out: list[np.ndarray] = []

    for fi in range(n_frames):
        t_ms = (fi / FPS) * 1000.0
        canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), BG)
        draw = ImageDraw.Draw(canvas)
        draw.text((24, 14), "Total Pixel · GPU GLSL 330 Procedural VFX — 6 Game Styles (Real Speed, Nearest Upscale, .aseprite Raw Included)", fill=(235, 240, 250))

        for i, (label, b) in enumerate(loaded):
            r, c = divmod(i, 3)
            x0 = 24 + c * (box_w + 16)
            y0 = 48 + r * (box_h + 36)
            draw.text((x0, y0), label, fill=(180, 212, 236))
            idx = _sample_idx(b, t_ms, rest_ms=240)
            if idx < 0:
                tile = Image.new("RGB", (box_w, box_h), (20, 23, 32))
            else:
                tile = _comp_checker(b["alb"][idx], box_w, box_h)
            canvas.paste(tile, (x0, y0 + 18))
            draw.rectangle((x0, y0 + 18, x0 + box_w - 1, y0 + 18 + box_h - 1), outline=(52, 60, 78))
        frames_out.append(np.asarray(canvas, dtype=np.uint8))
    return frames_out


def _scene_cpu_vs_gpu_ab(phase2: Path, phase4: Path, duration_s: float = 4.0) -> list[np.ndarray]:
    pairs = [
        ("DNF", phase2 / "vfx/dnf_crimson_cleave.hd2d.json", phase4 / "gpu_vfx/dnf_inferno_cleave.hd2d.json"),
        ("MapleStory", phase2 / "vfx/maplestory_arcane_burst.hd2d.json", phase4 / "gpu_vfx/maplestory_galaxy_nova.hd2d.json"),
        ("Octopath HD-2D", phase2 / "vfx/octopath_ember_pillar.hd2d.json", phase4 / "gpu_vfx/octopath_caustic_flame.hd2d.json"),
        ("Metal Slug", phase2 / "vfx/metalslug_grenade_blast.hd2d.json", phase4 / "gpu_vfx/metalslug_billow_blast.hd2d.json"),
    ]
    loaded = [(name, _load_bundle(c), _load_bundle(g)) for name, c, g in pairs]
    n_frames = int(round(duration_s * FPS))
    box_w, box_h = 296, 286
    frames_out: list[np.ndarray] = []

    for fi in range(n_frames):
        t_ms = (fi / FPS) * 1000.0
        canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), BG)
        draw = ImageDraw.Draw(canvas)
        draw.text((24, 14), "Side-by-Side Comparison: CPU PCG64 Layers (Left)  vs  GPU GLSL 330 Curl/Voronoi/Warp (Right)", fill=(235, 240, 250))

        for i, (name, bc, bg) in enumerate(loaded):
            r, c = divmod(i, 2)
            gx = 24 + c * (box_w * 2 + 32)
            gy = 50 + r * (box_h + 42)
            draw.text((gx, gy), f"{name} — CPU (left) vs GPU GLSL (right)", fill=(186, 214, 240))
            ic = _sample_idx(bc, t_ms, rest_ms=260)
            ig = _sample_idx(bg, t_ms, rest_ms=260)
            tc = Image.new("RGB", (box_w, box_h), (20, 23, 32)) if ic < 0 else _comp_checker(bc["alb"][ic], box_w, box_h)
            tg = Image.new("RGB", (box_w, box_h), (20, 23, 32)) if ig < 0 else _comp_checker(bg["alb"][ig], box_w, box_h)
            canvas.paste(tc, (gx, gy + 20))
            canvas.paste(tg, (gx + box_w + 6, gy + 20))
        frames_out.append(np.asarray(canvas, dtype=np.uint8))
    return frames_out


def _scene_blender_ribbon(phase4: Path, duration_s: float = 3.5) -> list[np.ndarray]:
    b_dnf = _load_bundle(phase4 / "blender_vfx/ribbon_dnf.hd2d.json")
    b_cc = _load_bundle(phase4 / "blender_vfx/ribbon_crosscode.hd2d.json")
    n_frames = int(round(duration_s * FPS))
    box_w, box_h = 296, 360
    frames_out: list[np.ndarray] = []

    for fi in range(n_frames):
        t_ms = (fi / FPS) * 1000.0
        canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), BG)
        draw = ImageDraw.Draw(canvas)
        draw.text((24, 18), "Track C · Blender 5.2 Procedural 3D Swept Ribbon Slash -> 1x Pixel + True 3D DX -Y Normal (6.4s render)", fill=(235, 240, 250))

        idx = _sample_idx(b_dnf, t_ms, rest_ms=160)
        theta = (fi / max(1, n_frames)) * 2.0 * math.pi * 2.0
        ld = (math.cos(theta) * 0.85, math.sin(theta) * 0.85, 0.55)
        labels = ["DNF Action (Black Outline)", "CrossCode 16-bit (Re-styled)", "True 3D Normal (DX -Y)", "Dynamic 360° Lit (DNF)"]
        for i, lbl in enumerate(labels):
            x0 = 24 + i * (box_w + 16)
            y0 = 140
            draw.text((x0, y0 - 22), lbl, fill=(186, 214, 240))
            if idx < 0:
                tile = Image.new("RGB", (box_w, box_h), (20, 23, 32))
            elif i == 0:
                tile = _comp_checker(b_dnf["alb"][idx], box_w, box_h)
            elif i == 1:
                tile = _comp_checker(b_cc["alb"][idx], box_w, box_h)
            elif i == 2:
                tile = _fit_nearest(Image.fromarray(b_dnf["nrm"][idx], mode="RGB"), box_w, box_h)
            else:
                lit = shade_with_light(b_dnf["alb"][idx], b_dnf["nrm"][idx], b_dnf["msk"][idx], b_dnf["emi"][idx], b_dnf["spec"], ld)
                tile = _fit_nearest(Image.fromarray(lit, mode="RGB"), box_w, box_h)
            canvas.paste(tile, (x0, y0))
            draw.rectangle((x0, y0, x0 + box_w - 1, y0 + box_h - 1), outline=(52, 60, 78))
        frames_out.append(np.asarray(canvas, dtype=np.uint8))
    return frames_out


def _scene_rig2d_swap(phase2: Path, duration_s: float = 3.5) -> list[np.ndarray]:
    ba = _load_bundle(phase2 / "rig2d/adventurer_blue_steel.hd2d.json")
    bb = _load_bundle(phase2 / "rig2d/adventurer_crimson_flame.hd2d.json")
    n_frames = int(round(duration_s * FPS))
    box_w, box_h = 296, 360
    frames_out: list[np.ndarray] = []

    for fi in range(n_frames):
        t_ms = (fi / FPS) * 1000.0
        canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), BG)
        draw = ImageDraw.Draw(canvas)
        draw.text((24, 18), "Track B · MapleStory-Style Modular 2D Socket Rig (4x EPX RotSprite + Live Part Swap + DX -Y Relight)", fill=(235, 240, 250))

        idx = _sample_idx(ba, t_ms, rest_ms=0)
        theta = (fi / max(1, n_frames)) * 2.0 * math.pi * 2.0
        ld = (math.cos(theta) * 0.85, math.sin(theta) * 0.85, 0.55)
        labels = ["Variant A: Blue + Steel", "Variant B: Crimson + Flame", "Normal DX -Y (Var B)", "Dynamic 360° Lit (Var B)"]
        for i, lbl in enumerate(labels):
            x0 = 24 + i * (box_w + 16)
            y0 = 140
            draw.text((x0, y0 - 22), lbl, fill=(186, 214, 240))
            if i == 0:
                tile = _comp_checker(ba["alb"][idx], box_w, box_h)
            elif i == 1:
                tile = _comp_checker(bb["alb"][idx], box_w, box_h)
            elif i == 2:
                tile = _fit_nearest(Image.fromarray(bb["nrm"][idx], mode="RGB"), box_w, box_h)
            else:
                lit = shade_with_light(bb["alb"][idx], bb["nrm"][idx], bb["msk"][idx], bb["emi"][idx], bb["spec"], ld)
                tile = _fit_nearest(Image.fromarray(lit, mode="RGB"), box_w, box_h)
            canvas.paste(tile, (x0, y0))
            draw.rectangle((x0, y0, x0 + box_w - 1, y0 + box_h - 1), outline=(52, 60, 78))
        frames_out.append(np.asarray(canvas, dtype=np.uint8))
    return frames_out


def _scene_blender_3d_turnaround(phase2: Path, duration_s: float = 4.0) -> list[np.ndarray]:
    b_cc = _load_bundle(phase2 / "blender3d/char_8way_crosscode.hd2d.json")
    b_op = _load_bundle(phase2 / "blender3d/char_8way_octopath.hd2d.json")
    c_3d = _load_bundle(phase2 / "blender3d/chest_true3d.hd2d.json")
    c_ht = _load_bundle(phase2 / "blender3d/chest_height.hd2d.json")
    dirs_8 = ["S", "SE", "E", "NE", "N", "NW", "W", "SW"]
    n_frames = int(round(duration_s * FPS))
    box_w, box_h = 236, 300
    frames_out: list[np.ndarray] = []

    for fi in range(n_frames):
        canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), BG)
        draw = ImageDraw.Draw(canvas)
        c_idx = (fi // 6) % 8
        p_idx = (fi // 12) % 4
        theta = (fi / max(1, n_frames)) * 2.0 * math.pi * 2.0
        ld = (math.cos(theta) * 0.85, math.sin(theta) * 0.85, 0.55)
        draw.text((24, 18), f"Track C · Blender 5.2 3D-to-Pixel — 8-Way Character ({dirs_8[c_idx]}) + Chest True-3D vs Height Normal (360° Light)", fill=(235, 240, 250))

        panels = [
            (f"Char · CrossCode ({dirs_8[c_idx]})", _comp_checker(b_cc["alb"][c_idx], box_w, box_h)),
            (f"Char · Octopath ({dirs_8[c_idx]})", _comp_checker(b_op["alb"][c_idx], box_w, box_h)),
            ("Char · True 3D Normal", _fit_nearest(Image.fromarray(b_cc["nrm"][c_idx], mode="RGB"), box_w, box_h)),
            ("Chest · True 3D Lit", _fit_nearest(Image.fromarray(shade_with_light(c_3d["alb"][p_idx], c_3d["nrm"][p_idx], c_3d["msk"][p_idx], c_3d["emi"][p_idx], c_3d["spec"], ld), mode="RGB"), box_w, box_h)),
            ("Chest · Height Lit", _fit_nearest(Image.fromarray(shade_with_light(c_ht["alb"][p_idx], c_ht["nrm"][p_idx], c_ht["msk"][p_idx], c_ht["emi"][p_idx], c_ht["spec"], ld), mode="RGB"), box_w, box_h)),
        ]
        for i, (lbl, tile) in enumerate(panels):
            x0 = 24 + i * (box_w + 13)
            y0 = 180
            draw.text((x0, y0 - 22), lbl, fill=(186, 214, 240))
            canvas.paste(tile, (x0, y0))
            draw.rectangle((x0, y0, x0 + box_w - 1, y0 + box_h - 1), outline=(52, 60, 78))
        frames_out.append(np.asarray(canvas, dtype=np.uint8))
    return frames_out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase2", required=True)
    parser.add_argument("--phase4", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    p2 = Path(args.phase2).resolve()
    p4 = Path(args.phase4).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    s_gpu = _scene_vfx_6style_gpu(p4, duration_s=4.5)
    s_ab = _scene_cpu_vs_gpu_ab(p2, p4, duration_s=4.0)
    s_rib = _scene_blender_ribbon(p4, duration_s=3.5)
    s_rig = _scene_rig2d_swap(p2, duration_s=3.5)
    s_3d = _scene_blender_3d_turnaround(p2, duration_s=4.0)

    outputs = {}
    for name, seq in (
        ("vfx_6style_gpu_live.mp4", s_gpu),
        ("vfx_6style_cpu_vs_gpu_ab.mp4", s_ab),
        ("blender_ribbon_vfx_live.mp4", s_rib),
        ("rig2d_modular_swap_live.mp4", s_rig),
        ("blender_3d_to_pixel_live.mp4", s_3d),
    ):
        p = export_frames_to_mp4(seq, fps=FPS, out_path=out / name)
        outputs[name] = p.stat().st_size

    # Compact animated GIF of the 6 GPU VFX grid (every 2nd frame @ 15fps, 640x360)
    gif_frames = [
        np.asarray(Image.fromarray(f, mode="RGB").resize((640, 360), Image.Resampling.NEAREST), dtype=np.uint8)
        for f in s_gpu[::2]
    ]
    gp = export_frames_to_gif(gif_frames, durations_ms=67, out_path=out / "vfx_6style_gpu_live.gif")
    outputs[gp.name] = gp.stat().st_size

    reel = s_gpu + s_rib + s_rig + s_3d
    rp = export_frames_to_mp4(reel, fps=FPS, out_path=out / "total_pixel_full_showcase.mp4")
    outputs[rp.name] = rp.stat().st_size

    print(json.dumps(outputs, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
