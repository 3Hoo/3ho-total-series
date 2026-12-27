"""Command-line entry point (`total-pixel`) for presets, baking, auditing, and review boards."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from total_pixel.aseprite_io import export_frameset_to_aseprite, import_aseprite_to_frameset
from total_pixel.frames import FrameSet, PROJECTION_PRESETS, SliceSpec
from total_pixel.gpu_vfx import GPU_VFX_PRESETS, render_glsl_vfx_frameset
from total_pixel.hd2d import HD2DSpec, bake_hd2d_bundle
from total_pixel.nine_slice import bake_9slice_bundle
from total_pixel.qa import check_hd2d, render_review_board
from total_pixel.style import PaletteSpec, STYLE_PRESETS
from total_pixel.tileset import bake_tileset_bundle, build_autotile_sheet
from total_pixel.video import export_hd2d_manifest_animation
from PIL import Image


def _cmd_list_presets(_: argparse.Namespace) -> int:
    payload = {
        "projections": {k: v.to_dict() for k, v in PROJECTION_PRESETS.items()},
        "styles": {
            k: {
                "outline": v.outline.mode,
                "dither": v.dither.mode,
                "max_colors": v.palette.max_colors if v.palette else None,
                "palette_size": len(v.palette.colors) if v.palette else 0,
            }
            for k, v in STYLE_PRESETS.items()
        },
    }
    print(json.dumps(payload, indent=2))
    return 0


def _cmd_bake_hd2d(args: argparse.Namespace) -> int:
    fs = FrameSet.load_snapshot(args.frameset)
    style = STYLE_PRESETS[args.style]
    spec = HD2DSpec(
        target_engine=args.engine,
        guard_px=args.guard_px,
        normal_strength=args.normal_strength,
        texel_density_ppu=args.ppu,
        include_orm=args.include_orm,
    )
    res = bake_hd2d_bundle(fs, args.out, style=style, spec=spec, render_preview=not args.no_preview)
    print(res["manifest_path"])
    return 0


def _cmd_bake_tileset(args: argparse.Namespace) -> int:
    style = STYLE_PRESETS[args.style]
    ramp = PaletteSpec.build_hue_shifted_ramp(args.base_hex, steps=5)
    fs = build_autotile_sheet(
        tile_size=args.tile_size,
        palette_ramp=ramp,
        layout=args.layout,
        style=None,
        seed=args.seed,
        wall_front_ratio=args.wall_front_ratio,
    )
    spec = HD2DSpec(target_engine=args.engine, include_orm=args.include_orm)
    res = bake_tileset_bundle(fs, args.out, layout=args.layout, style=style, spec=spec, gutter_px=args.gutter_px)
    print(res["manifest_path"])
    return 0


def _cmd_bake_9slice(args: argparse.Namespace) -> int:
    with Image.open(args.image) as im:
        rgba = im.convert("RGBA")
        w, h = rgba.size
    bounds = tuple(int(v) for v in args.bounds.split(",")) if args.bounds else (0, 0, w, h)
    border = tuple(int(v) for v in args.border.split(","))
    content = tuple(int(v) for v in args.content.split(",")) if args.content else border
    rp = tuple(int(v) for v in args.repeat_period.split(",")) if args.repeat_period else None
    spec = SliceSpec(bounds=bounds, border=border, content=content, mode=args.mode, repeat_period=rp)
    style = STYLE_PRESETS[args.style] if args.style else None
    res = bake_9slice_bundle(rgba, spec, args.out, style=style)
    print(res["manifest_path"])
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    report = check_hd2d(args.manifest)
    print(json.dumps(report, indent=2))
    return 0 if report.get("ok") else 1


def _cmd_export_aseprite(args: argparse.Namespace) -> int:
    fs = FrameSet.load_snapshot(args.frameset)
    out = export_frameset_to_aseprite(fs, args.out, include_aux_layers=not args.no_aux)
    print(str(out))
    return 0


def _cmd_import_aseprite(args: argparse.Namespace) -> int:
    fs = import_aseprite_to_frameset(args.aseprite)
    snap = fs.save_snapshot(args.out)
    print(str(snap))
    return 0


def _cmd_render_gpu_vfx(args: argparse.Namespace) -> int:
    preset = GPU_VFX_PRESETS[args.preset]
    fs = render_glsl_vfx_frameset(preset.spec, preset.fragment_body)
    style = STYLE_PRESETS[args.style] if args.style else preset.style
    spec = HD2DSpec(target_engine=args.engine, guard_px=2, normal_strength=preset.normal_strength)
    res = bake_hd2d_bundle(fs, args.out, style=style, spec=spec, export_raw_aseprite=True)
    print(res["manifest_path"])
    return 0


def _cmd_export_video(args: argparse.Namespace) -> int:
    out = export_hd2d_manifest_animation(
        args.manifest, args.out, scale=args.scale, loops=args.loops, fps=args.fps, show_normal=args.normal
    )
    print(str(out))
    return 0


def _cmd_review(args: argparse.Namespace) -> int:
    out = render_review_board(args.manifest, args.out, zoom=args.zoom)
    print(str(out))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="total-pixel", description="Native headless pixel-art pipeline CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list-presets", help="List available projection and style presets")
    p_list.set_defaults(func=_cmd_list_presets)

    p_hd = sub.add_parser("bake-hd2d", help="Bake a FrameSet snapshot into an HD-2D bundle")
    p_hd.add_argument("frameset", help="Path to frameset directory or frameset.json")
    p_hd.add_argument("--out", required=True, help="Output prefix path")
    p_hd.add_argument("--style", default="octopath_hd2d", choices=sorted(STYLE_PRESETS))
    p_hd.add_argument("--engine", default="ue5.9_ue6", choices=("ue5.9_ue6", "godot", "unity"))
    p_hd.add_argument("--guard-px", type=int, default=2)
    p_hd.add_argument("--normal-strength", type=float, default=2.0)
    p_hd.add_argument("--ppu", type=int, default=32)
    p_hd.add_argument("--include-orm", action="store_true")
    p_hd.add_argument("--no-preview", action="store_true")
    p_hd.set_defaults(func=_cmd_bake_hd2d)

    p_ts = sub.add_parser("bake-tileset", help="Generate and bake an autotile bundle")
    p_ts.add_argument("--out", required=True, help="Output prefix path")
    p_ts.add_argument("--layout", default="blob47", choices=("cardinal16", "blob47"))
    p_ts.add_argument("--tile-size", type=int, default=16)
    p_ts.add_argument("--base-hex", default="#5c9ca6")
    p_ts.add_argument("--style", default="crosscode_16bit", choices=sorted(STYLE_PRESETS))
    p_ts.add_argument("--engine", default="ue5.9_ue6", choices=("ue5.9_ue6", "godot", "unity"))
    p_ts.add_argument("--gutter-px", type=int, default=2)
    p_ts.add_argument("--wall-front-ratio", type=float, default=0.0)
    p_ts.add_argument("--seed", type=int, default=0)
    p_ts.add_argument("--include-orm", action="store_true")
    p_ts.set_defaults(func=_cmd_bake_tileset)

    p_ns = sub.add_parser("bake-9slice", help="Bake a UI 9-slice bundle from an image")
    p_ns.add_argument("image", help="Input PNG image")
    p_ns.add_argument("--out", required=True, help="Output prefix path")
    p_ns.add_argument("--border", required=True, help="L,T,R,B integer px")
    p_ns.add_argument("--content", default=None, help="L,T,R,B integer px")
    p_ns.add_argument("--bounds", default=None, help="x,y,w,h integer px")
    p_ns.add_argument("--mode", default="scale", choices=("scale", "repeat"))
    p_ns.add_argument("--repeat-period", default=None, help="rw,rh integer px")
    p_ns.add_argument("--style", default=None, choices=sorted(STYLE_PRESETS))
    p_ns.set_defaults(func=_cmd_bake_9slice)

    p_ck = sub.add_parser("check", help="Audit a manifest (.hd2d/.tileset/.9slice/.paper2d)")
    p_ck.add_argument("manifest", help="Manifest JSON path")
    p_ck.set_defaults(func=_cmd_check)

    p_rv = sub.add_parser("review", help="Render diagnostic review board PNG")
    p_rv.add_argument("manifest", help="Manifest JSON path")
    p_rv.add_argument("--out", required=True, help="Output PNG path")
    p_rv.add_argument("--zoom", type=int, default=4)
    p_rv.set_defaults(func=_cmd_review)

    p_ea = sub.add_parser("export-aseprite", help="Export a FrameSet snapshot to binary .aseprite raw asset")
    p_ea.add_argument("frameset", help="FrameSet directory or frameset.json")
    p_ea.add_argument("--out", required=True, help="Output .aseprite path")
    p_ea.add_argument("--no-aux", action="store_true")
    p_ea.set_defaults(func=_cmd_export_aseprite)

    p_ia = sub.add_parser("import-aseprite", help="Import an .aseprite raw asset into a FrameSet snapshot")
    p_ia.add_argument("aseprite", help="Input .aseprite path")
    p_ia.add_argument("--out", required=True, help="Output snapshot directory")
    p_ia.set_defaults(func=_cmd_import_aseprite)

    p_gv = sub.add_parser("render-gpu-vfx", help="Render a GPU GLSL 330 VFX preset and bake HD-2D + .aseprite")
    p_gv.add_argument("preset", choices=sorted(GPU_VFX_PRESETS))
    p_gv.add_argument("--out", required=True, help="Output prefix path")
    p_gv.add_argument("--style", default=None, choices=sorted(STYLE_PRESETS))
    p_gv.add_argument("--engine", default="ue5.9_ue6", choices=("ue5.9_ue6", "godot", "unity"))
    p_gv.set_defaults(func=_cmd_render_gpu_vfx)

    p_ev = sub.add_parser("export-video", help="Export an .hd2d.json bundle to crisp MP4 or GIF")
    p_ev.add_argument("manifest", help="Path to *.hd2d.json")
    p_ev.add_argument("--out", required=True, help="Output .mp4 or .gif path")
    p_ev.add_argument("--scale", type=int, default=4)
    p_ev.add_argument("--loops", type=int, default=4)
    p_ev.add_argument("--fps", type=float, default=30.0)
    p_ev.add_argument("--normal", action="store_true")
    p_ev.set_defaults(func=_cmd_export_video)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
