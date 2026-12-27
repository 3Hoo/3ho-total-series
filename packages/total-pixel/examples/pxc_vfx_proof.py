"""Live Pixel Composer 4-style VFX proof + MP4/GIF showcase + 3-way A/B comparison video.

Usage:
  uv run --project packages/total-pixel python packages/total-pixel/examples/pxc_vfx_proof.py \
    --out packages/total-pixel/runs/phase5_pxc \
    --pxc-mcp-dir <PATH_TO_PIXEL_COMPOSER_MCP> \
    --phase4 packages/total-pixel/runs/phase4_proof
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import time
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from total_pixel.hd2d import HD2DSpec, shade_with_light
from total_pixel.pxc_bridge import PXC_VFX_PRESETS, build_pxc_vfx, import_pxc_modules
from total_pixel.video import export_frames_to_gif, export_frames_to_mp4

FPS = 30.0
CANVAS_W, CANVAS_H = 1280, 720
BG = (14, 16, 22)


def _checker(w: int, h: int, c1=(26, 30, 42), c2=(36, 41, 56), cell: int = 8) -> Image.Image:
    yy, xx = np.mgrid[0:h, 0:w]
    pat = ((xx // cell) + (yy // cell)) % 2 == 0
    rgb = np.where(pat[:, :, None], np.array(c1, dtype=np.uint8), np.array(c2, dtype=np.uint8))
    return Image.fromarray(rgb, mode="RGB")


def _fit_nearest(img: Image.Image, bw: int, bh: int, bg_rgb=(20, 23, 32)) -> Image.Image:
    iw, ih = img.size
    scale = max(1, min(bw // iw, bh // ih))
    if iw * scale <= bw and ih * scale <= bh:
        res = img.resize((iw * scale, ih * scale), Image.Resampling.NEAREST)
    else:
        ratio = min(bw / iw, bh / ih)
        res = img.resize((max(1, int(iw * ratio)), max(1, int(ih * ratio))), Image.Resampling.NEAREST)
    out = Image.new("RGB", (bw, bh), bg_rgb)
    out.paste(res, ((bw - res.width) // 2, (bh - res.height) // 2))
    return out


def _comp_checker(rgba: np.ndarray, bw: int, bh: int) -> Image.Image:
    h, w = rgba.shape[:2]
    chk = _checker(w, h, (28, 32, 44), (38, 43, 58), cell=8).convert("RGBA")
    chk.alpha_composite(Image.fromarray(rgba, mode="RGBA"))
    return _fit_nearest(chk.convert("RGB"), bw, bh)


def _load_bundle(manifest_path: Path) -> dict[str, Any]:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    root = manifest_path.parent
    files = data["files"]
    alb = np.asarray(Image.open(root / files["albedo"]).convert("RGBA"), dtype=np.uint8)
    nrm = np.asarray(Image.open(root / files["normal"]).convert("RGB"), dtype=np.uint8)
    msk = np.asarray(Image.open(root / files["mask"]).convert("RGBA"), dtype=np.uint8)
    emi = np.asarray(Image.open(root / files["emissive"]).convert("RGB"), dtype=np.uint8)
    fa, fn, fm, fe, durs = [], [], [], [], []
    for e in data["frames"]:
        cx, cy, cw, ch = e["cell_rect"]
        fa.append(alb[cy : cy + ch, cx : cx + cw])
        fn.append(nrm[cy : cy + ch, cx : cx + cw])
        fm.append(msk[cy : cy + ch, cx : cx + cw])
        fe.append(emi[cy : cy + ch, cx : cx + cw])
        durs.append(max(1, int(e.get("ms", 83))))
    return {"alb": fa, "nrm": fn, "msk": fm, "emi": fe, "ms": durs, "total_ms": sum(durs), "spec": HD2DSpec(target_engine=data.get("target_engine", "ue5.9_ue6"))}


def _sample_idx(b: dict[str, Any], t_ms: float, rest_ms: int = 0) -> int:
    local = t_ms % (b["total_ms"] + rest_ms)
    if local >= b["total_ms"]:
        return -1
    acc = 0
    for i, d in enumerate(b["ms"]):
        acc += d
        if local < acc:
            return i
    return len(b["ms"]) - 1


def _build_contact_sheet(results: list[tuple[str, dict[str, Any]]], out_path: Path) -> Path:
    tw, th = 128, 160
    label_w = 210
    pad = 8
    cols = 8  # 6 beats + Normal DX + Emit
    board = Image.new("RGB", (label_w + cols * (tw + pad) + pad, 34 + len(results) * (th + pad) + pad), (15, 17, 23))
    draw = ImageDraw.Draw(board)
    for ci, ht in enumerate(["Telegraph", "Bang!", "Peak", "Hold", "Decay", "Smoke/Mist", "Normal DX (Peak)", "Emit (Peak)"]):
        draw.text((label_w + ci * (tw + pad) + 4, 10), ht, fill=(226, 232, 244))

    for ri, (pid, r) in enumerate(results):
        preset = PXC_VFX_PRESETS[pid]
        b = _load_bundle(Path(r["manifest_path"]))
        ry = 34 + ri * (th + pad)
        ok = r["check_hd2d"]["ok"] and r["check_sheet"]["ok"]
        bc = r["check_hd2d"]["body_colors"]
        tc = r["check_hd2d"]["total_colors"]
        draw.multiline_text((10, ry + 34), preset.label, fill=(230, 234, 244))
        draw.multiline_text((10, ry + 78), f"30f@12fps + .aseprite\n{bc}/{tc} colors · {r['elapsed_s']:.1f}s\nok={ok}", fill=(144, 224, 184) if ok else (255, 110, 110))
        for ci, fi in enumerate(preset.beats):
            vis = _comp_checker(b["alb"][min(fi, len(b["alb"]) - 1)], tw, th)
            board.paste(vis, (label_w + ci * (tw + pad), ry))
        pfi = min(preset.beats[2], len(b["nrm"]) - 1)
        board.paste(_fit_nearest(Image.fromarray(b["nrm"][pfi], mode="RGB"), tw, th), (label_w + 6 * (tw + pad), ry))
        board.paste(_fit_nearest(Image.fromarray(b["msk"][pfi][:, :, 3], mode="L").convert("RGB"), tw, th), (label_w + 7 * (tw + pad), ry))

    board.save(out_path)
    return out_path


def _render_live_videos(results: list[tuple[str, dict[str, Any]]], out_dir: Path, phase4: Path | None) -> dict[str, int]:
    loaded = [(PXC_VFX_PRESETS[pid].label.replace("\n", " · "), _load_bundle(Path(r["manifest_path"]))) for pid, r in results]
    outputs: dict[str, int] = {}

    # 1) 2x2 grid live showcase (6s: 3.5s albedo @ real 12fps speed, 2.5s dynamic 360° HD-2D relit)
    dur_s = 6.0
    n_frames = int(round(dur_s * FPS))
    box_w, box_h = 608, 300
    frames_live: list[np.ndarray] = []

    for fi in range(n_frames):
        t_ms = (fi / FPS) * 1000.0
        relit_mode = fi >= int(3.5 * FPS)
        theta = (fi / FPS) * math.pi * 1.4
        ld = (math.cos(theta) * 0.85, math.sin(theta) * 0.85, 0.55)
        canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), BG)
        draw = ImageDraw.Draw(canvas)
        mode_txt = "360° Dynamic HD-2D Relit (DX -Y Normal + Emit)" if relit_mode else "Raw Styled Albedo (60f->30f @ 12fps Real Speed)"
        draw.text((24, 14), f"Pixel Composer Live VFX -> Total Pixel FrameSet / .aseprite / HD-2D — {mode_txt}", fill=(235, 240, 250))

        for i, (label, b) in enumerate(loaded):
            r, c = divmod(i, 2)
            x0 = 24 + c * (box_w + 16)
            y0 = 46 + r * (box_h + 34)
            draw.text((x0, y0), label, fill=(186, 214, 240))
            idx = _sample_idx(b, t_ms, rest_ms=250)
            if idx < 0:
                tile = Image.new("RGB", (box_w, box_h), (20, 23, 32))
            elif relit_mode:
                # Split cell into [Albedo | Normal DX | 360° Relit] side-by-side!
                sw = (box_w - 8) // 3
                tile = Image.new("RGB", (box_w, box_h), (20, 23, 32))
                tile.paste(_comp_checker(b["alb"][idx], sw, box_h), (0, 0))
                tile.paste(_fit_nearest(Image.fromarray(b["nrm"][idx], mode="RGB"), sw, box_h), (sw + 4, 0))
                lit = shade_with_light(b["alb"][idx], b["nrm"][idx], b["msk"][idx], b["emi"][idx], b["spec"], ld)
                tile.paste(_fit_nearest(Image.fromarray(lit, mode="RGB"), sw, box_h), ((sw + 4) * 2, 0))
            else:
                tile = _comp_checker(b["alb"][idx], box_w, box_h)
            canvas.paste(tile, (x0, y0 + 18))
            draw.rectangle((x0, y0 + 18, x0 + box_w - 1, y0 + 18 + box_h - 1), outline=(54, 62, 82))
        frames_live.append(np.asarray(canvas, dtype=np.uint8))

    p_mp4 = export_frames_to_mp4(frames_live, fps=FPS, out_path=out_dir / "pxc_4style_vfx_live.mp4")
    outputs[p_mp4.name] = p_mp4.stat().st_size

    gif_frames = [
        np.asarray(Image.fromarray(f, mode="RGB").resize((640, 360), Image.Resampling.NEAREST), dtype=np.uint8)
        for f in frames_live[: int(3.2 * FPS) : 2]
    ]
    p_gif = export_frames_to_gif(gif_frames, durations_ms=67, out_path=out_dir / "pxc_4style_vfx_live.gif")
    outputs[p_gif.name] = p_gif.stat().st_size

    # 2) Honest 3-way A/B comparison video: Blender 3D Ribbon vs GPU GLSL 8f vs Pixel Composer 30f
    if phase4 is not None and (phase4 / "blender_vfx/ribbon_dnf.hd2d.json").is_file():
        b_blend = _load_bundle(phase4 / "blender_vfx/ribbon_dnf.hd2d.json")
        b_gpu = _load_bundle(phase4 / "gpu_vfx/dnf_inferno_cleave.hd2d.json")
        b_pxc = _load_bundle(Path(results[0][1]["manifest_path"]))  # dnf_hellfire_burst
        b_pxc_ice = _load_bundle(Path(results[2][1]["manifest_path"]))  # crosscode_frost_spikes
        b_gpu_map = _load_bundle(phase4 / "gpu_vfx/maplestory_galaxy_nova.hd2d.json")
        b_pxc_map = _load_bundle(Path(results[1][1]["manifest_path"]))  # maplestory_starlight_pillar

        ab_frames: list[np.ndarray] = []
        ab_dur = 5.0
        n_ab = int(round(ab_dur * FPS))
        bw, bh = 398, 276
        for fi in range(n_ab):
            t_ms = (fi / FPS) * 1000.0
            canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), BG)
            draw = ImageDraw.Draw(canvas)
            draw.text((24, 14), "Direct VFX Comparison: Blender 5.2 3D Ribbon  vs  GPU GLSL 330 (8f)  vs  Pixel Composer Live (30f @ 12fps)", fill=(235, 240, 250))

            row1 = [
                ("DNF · Blender 5.2 3D Ribbon (experimental)", b_blend, 350),
                ("DNF · GPU GLSL 330 Inferno Cleave (8f)", b_gpu, 350),
                ("DNF · Pixel Composer Hellfire Burst (30f)", b_pxc, 250),
            ]
            row2 = [
                ("MapleStory · GPU GLSL Galaxy Nova (10f)", b_gpu_map, 350),
                ("MapleStory · Pixel Composer Starlight (30f)", b_pxc_map, 250),
                ("CrossCode · Pixel Composer Frost Spikes (30f)", b_pxc_ice, 250),
            ]
            for ri, row in enumerate((row1, row2)):
                for ci, (lbl, bun, rest) in enumerate(row):
                    x0 = 24 + ci * (bw + 19)
                    y0 = 56 + ri * (bh + 56)
                    draw.text((x0, y0), lbl, fill=(186, 214, 240))
                    idx = _sample_idx(bun, t_ms, rest_ms=rest)
                    tile = Image.new("RGB", (bw, bh), (20, 23, 32)) if idx < 0 else _comp_checker(bun["alb"][idx], bw, bh)
                    canvas.paste(tile, (x0, y0 + 20))
                    draw.rectangle((x0, y0 + 20, x0 + bw - 1, y0 + 20 + bh - 1), outline=(54, 62, 82))
            ab_frames.append(np.asarray(canvas, dtype=np.uint8))

        p_ab = export_frames_to_mp4(ab_frames, fps=FPS, out_path=out_dir / "pxc_vs_blender_vs_gpu_ab.mp4")
        outputs[p_ab.name] = p_ab.stat().st_size

    return outputs


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--pxc-mcp-dir", default=None)
    parser.add_argument("--phase4", default=None)
    args = parser.parse_args()

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("PXC_WINDOW_MODE", "hidden")

    pxc_app, _ = import_pxc_modules(args.pxc_mcp_dir)
    inst = pxc_app.Instance()
    results: list[tuple[str, dict[str, Any]]] = []
    t_all = time.perf_counter()
    try:
        for pid in PXC_VFX_PRESETS:
            t0 = time.perf_counter()
            res = build_pxc_vfx(inst, pid, out_dir / pid, pxc_mcp_dir=args.pxc_mcp_dir, timeout=240)
            res["elapsed_s"] = round(time.perf_counter() - t0, 2)
            print(f"[PXC] {pid}: ok_hd2d={res['check_hd2d']['ok']} ok_sheet={res['check_sheet']['ok']} elapsed={res['elapsed_s']}s", flush=True)
            results.append((pid, res))
    finally:
        try:
            inst.close()
        except Exception:
            pass

    contact = _build_contact_sheet(results, out_dir / "pxc_4style_contact.png")
    phase4_path = Path(args.phase4).resolve() if args.phase4 else None
    videos = _render_live_videos(results, out_dir, phase4_path)

    metrics = {
        "total_elapsed_s": round(time.perf_counter() - t_all, 2),
        "contact_sheet": contact.name,
        "videos": videos,
        "assets": {
            pid: {
                "elapsed_s": r["elapsed_s"],
                "raw_aseprite_bytes": Path(r["raw_aseprite"]).stat().st_size if r["raw_aseprite"] else 0,
                "check_hd2d": r["check_hd2d"],
                "check_sheet": r["check_sheet"],
            }
            for pid, r in results
        },
    }
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(json.dumps({"metrics": str(out_dir / "metrics.json"), "videos": videos}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
