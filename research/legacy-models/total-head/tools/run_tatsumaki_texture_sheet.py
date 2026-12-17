"""Stage 5 Hybrid Texture + Face SDF Application & 3x5 Showcase Audit Sheet Builder for Tatsumaki E2E."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bench_retopo_common import render_retopo_grid  # noqa: E402
from total_head.texture import apply_textures_and_render_blender, bake_hybrid_anime_textures  # noqa: E402


def _paste_labeled(sheet: Image.Image, draw: ImageDraw.ImageDraw, col: int, row: int, im: Image.Image, label: str, sz: int = 256) -> None:
    tile = im.convert("RGB").resize((sz, sz), Image.Resampling.LANCZOS)
    x, y = col * sz, row * sz
    sheet.paste(tile, (x, y))
    draw.rectangle([x + 4, y + 4, x + 190, y + 22], fill=(0, 0, 0))
    draw.text((x + 8, y + 6), label[:30], fill=(240, 240, 240))


def main() -> None:
    base = ROOT / "runs/tatsumaki_e2e"
    concept_png = base / "input/tatsumaki_concept_front.png"
    bald_png = base / "input/tatsumaki_bald_head_front.png"
    stage1_hp = base / "stage1/tatsumaki_stage1_canon.obj"

    th_dir = base / "totalhead/tatsumaki"
    uv_blend = th_dir / "uv/tatsumaki_uv.blend"
    rigged_blend = th_dir / "rig/tatsumaki_rigged.blend"
    landmarks_json = th_dir / "rig/tatsumaki_landmarks.json"
    qf_skin_obj = th_dir / "tatsumaki_qf_skin.obj"
    uv_checker_strip = th_dir / "uv/tatsumaki_uv_checker.png"
    rig_poses_strip = th_dir / "rig/tatsumaki_rig_poses.png"

    tex_dir = base / "texture"
    tex_info = bake_hybrid_anime_textures(
        uv_blend_path=uv_blend,
        front_image_path=bald_png,
        out_dir=tex_dir,
        stem="tatsumaki",
        landmarks_json=landmarks_json,
        tex_size=1024,
    )
    final_stats = apply_textures_and_render_blender(
        rigged_blend_path=rigged_blend,
        tex_info=tex_info,
        out_dir=tex_dir,
        stem="tatsumaki",
    )

    # Render clean Stage 1 HP & Quad Wireframe 256x256 tiles via bench_retopo_common.render_retopo_grid
    topo_strip = tex_dir / "topo_pair.png"
    render_retopo_grid(
        [
            {
                "cells": [
                    {"type": "mesh", "path": str(stage1_hp), "yaw": 20, "wire": False, "smooth": True, "label": "Stage 1 HP"},
                    {"type": "mesh", "path": str(qf_skin_obj), "yaw": 20, "wire": True, "smooth": True, "label": "Quad Wireframe"},
                ]
            }
        ],
        topo_strip,
        cell_size=256,
    )
    topo_im = Image.open(topo_strip).convert("RGB")
    hp_tile = topo_im.crop((0, 0, 256, 256))
    qf_tile = topo_im.crop((256, 0, 512, 256))
    uv_im = Image.open(uv_checker_strip).convert("RGB").crop((256, 0, 512, 256))  # 3Q checker view

    sheet = Image.new("RGB", (5 * 256, 3 * 256), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)

    # Row 1: Concept Front | Bald Stage 1 Input | Stage 1 HP | Quad Wireframe | UV v3 Checker
    _paste_labeled(sheet, draw, 0, 0, Image.open(concept_png), "Concept Front")
    _paste_labeled(sheet, draw, 1, 0, Image.open(bald_png), "Bald Stage 1 Input")
    sheet.paste(hp_tile, (2 * 256, 0))
    sheet.paste(qf_tile, (3 * 256, 0))
    _paste_labeled(sheet, draw, 4, 0, uv_im, "UV v3 Checker")

    # Row 2: Textured Front | Textured 3/4 | Face SDF Map | SDF Cel +45 | SDF Cel -45
    _paste_labeled(sheet, draw, 0, 1, Image.open(final_stats["final_front_png"]), "Textured Front")
    _paste_labeled(sheet, draw, 1, 1, Image.open(final_stats["final_3q_png"]), "Textured 3/4")
    _paste_labeled(sheet, draw, 2, 1, Image.open(tex_info["face_sdf_png"]), "Face SDF Map")
    _paste_labeled(sheet, draw, 3, 1, Image.open(final_stats["sdf_L45_png"]), "SDF Cel +45")
    _paste_labeled(sheet, draw, 4, 1, Image.open(final_stats["sdf_R45_png"]), "SDF Cel -45")

    # Row 3: Rest + Rig | JawOpen | Blink | Smile | LookLeft
    sheet.paste(Image.open(rig_poses_strip).convert("RGB"), (0, 2 * 256))

    sheet_out = base / "tatsumaki_final_sheet.png"
    sheet.save(sheet_out)

    summary = {"texture_palette": tex_info, "final_stats": final_stats, "final_sheet_png": str(sheet_out.resolve())}
    (tex_dir / "tatsumaki_stage5_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("Saved:", sheet_out, "and final GLB:", final_stats["final_glb"], f"({final_stats['final_glb_bytes']//1024} KB)")


if __name__ == "__main__":
    main()
