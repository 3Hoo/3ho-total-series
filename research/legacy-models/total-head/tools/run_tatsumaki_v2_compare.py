"""Stage 5 Hybrid Anime Texture + Face SDF & 3x5 Before-vs-After Quality Comparison Sheet for Tatsumaki v2."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict

import numpy as np
import trimesh
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bench_retopo_common import compute_mesh_metrics, load_obj_vf, render_retopo_grid  # noqa: E402
from total_head.contracts import fit_canonical_box  # noqa: E402
from total_head.texture import apply_textures_and_render_blender, bake_hybrid_anime_textures  # noqa: E402


def _paste_labeled(sheet: Image.Image, draw: ImageDraw.ImageDraw, col: int, row: int, im: Image.Image, label: str, sz: int = 256) -> None:
    tile = im.convert("RGB").resize((sz, sz), Image.Resampling.LANCZOS)
    x, y = col * sz, row * sz
    sheet.paste(tile, (x, y))
    draw.rectangle([x + 4, y + 4, x + 210, y + 22], fill=(0, 0, 0))
    draw.text((x + 8, y + 6), label[:32], fill=(240, 240, 240))


def _compute_outer_shell_chamfer(v2_skin_obj: Path, v2_hp_obj: Path, v2_clean_skin_obj: Path, v2_manifold_obj: Path) -> Dict[str, float]:
    """Compare v2 QF skin against raw v2 HP, largest outer HP shell, Stage 1B clean target, and manifold outer voxel shell."""
    sv, sf = load_obj_vf(v2_skin_obj)
    hp_v, hp_f = load_obj_vf(v2_hp_obj)
    hp_canon = fit_canonical_box(hp_v, margin=1.05).to_canonical(hp_v).astype(np.float32)

    tm = trimesh.Trimesh(vertices=hp_canon, faces=hp_f, process=False)
    parts = tm.split(only_watertight=False)
    outer = max(parts, key=lambda m: len(m.faces))
    outer_v = np.asarray(outer.vertices, dtype=np.float32)
    outer_f = np.asarray(outer.faces, dtype=np.int64)

    cv, cf = load_obj_vf(v2_clean_skin_obj)
    mv, mf = load_obj_vf(v2_manifold_obj)

    m_raw = compute_mesh_metrics(sv, sf, hp_canon, hp_f)
    m_outer = compute_mesh_metrics(sv, sf, outer_v, outer_f)
    m_clean = compute_mesh_metrics(sv, sf, cv, cf)
    m_manifold = compute_mesh_metrics(sv, sf, mv, mf)
    return {
        "hp_components": len(parts),
        "outer_shell_faces": int(len(outer_f)),
        "total_hp_faces": int(len(hp_f)),
        "chamfer_vs_raw_hp": float(m_raw["chamfer_l1"]),
        "chamfer_vs_outer_shell": float(m_outer["chamfer_l1"]),
        "chamfer_vs_clean_skin_target": float(m_clean["chamfer_l1"]),
        "chamfer_vs_manifold_tri": float(m_manifold["chamfer_l1"]),
    }


def main() -> None:
    base = ROOT / "runs/tatsumaki_e2e"
    bald_png = base / "input/tatsumaki_bald_head_front.png"
    v1_hp = base / "stage1/tatsumaki_stage1_canon.obj"
    v2_hp = base / "stage1_refined/tatsumaki_refined_canon.obj"

    v1_qf_skin = base / "totalhead/tatsumaki/tatsumaki_qf_skin.obj"
    v2_dir = base / "totalhead_v2/tatsumaki_v2"
    v2_qf_skin = v2_dir / "tatsumaki_v2_qf_skin.obj"
    v2_clean_skin = v2_dir / "stage1b/skin_clean_target.obj"
    v2_manifold_tri = v2_dir / "stage1b/skin_manifold_tri.obj"
    v2_qw_skin = base / "totalhead_v2_qw/tatsumaki_v2_qw/tatsumaki_v2_qw_qw_skin.obj"

    uv_blend = v2_dir / "uv/tatsumaki_v2_uv.blend"
    uv_checker_strip = v2_dir / "uv/tatsumaki_v2_uv_checker.png"
    rigged_blend = v2_dir / "rig/tatsumaki_v2_rigged.blend"
    landmarks_json = v2_dir / "rig/tatsumaki_v2_landmarks.json"
    rig_poses_strip = v2_dir / "rig/tatsumaki_v2_rig_poses.png"

    tex_dir = base / "texture_v2"
    tex_info = bake_hybrid_anime_textures(
        uv_blend_path=uv_blend,
        front_image_path=bald_png,
        out_dir=tex_dir,
        stem="tatsumaki_v2",
        landmarks_json=landmarks_json,
        tex_size=1024,
    )
    final_stats = apply_textures_and_render_blender(
        rigged_blend_path=rigged_blend,
        tex_info=tex_info,
        out_dir=tex_dir,
        stem="tatsumaki_v2",
    )

    chamfer_diag = _compute_outer_shell_chamfer(v2_qf_skin, v2_hp, v2_clean_skin, v2_manifold_tri)

    # Row 1: 5 comparison tiles rendered at yaw=20 via bench_retopo_common.render_retopo_grid
    row1_strip = tex_dir / "v2_compare_row1.png"
    render_retopo_grid(
        [
            {
                "cells": [
                    {"type": "mesh", "path": str(v1_hp), "yaw": 20, "wire": False, "smooth": True, "label": "v1 TRELLIS HP"},
                    {"type": "mesh", "path": str(v2_hp), "yaw": 20, "wire": False, "smooth": True, "label": "v2 Hi3D HP"},
                    {"type": "mesh", "path": str(v1_qf_skin), "yaw": 20, "wire": True, "smooth": True, "label": "v1 Quad Wire (bnd=80)"},
                    {"type": "mesh", "path": str(v2_qf_skin), "yaw": 20, "wire": True, "smooth": True, "label": "v2 QF Wire (bnd=0)"},
                    {"type": "mesh", "path": str(v2_qw_skin), "yaw": 20, "wire": True, "smooth": True, "label": "v2 QW Wire (bnd=40)"},
                ]
            }
        ],
        row1_strip,
        cell_size=256,
    )

    sheet = Image.new("RGB", (5 * 256, 3 * 256), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)

    # Row 1
    sheet.paste(Image.open(row1_strip).convert("RGB"), (0, 0))

    # Row 2: v2 UV v3 Checker | v2 Textured Front | v2 Textured 3/4 | v2 SDF Cel +45 | v2 SDF Cel -45
    uv_3q = Image.open(uv_checker_strip).convert("RGB").crop((256, 0, 512, 256))
    _paste_labeled(sheet, draw, 0, 1, uv_3q, "v2 UV v3 Checker")
    _paste_labeled(sheet, draw, 1, 1, Image.open(final_stats["final_front_png"]), "v2 Textured Front")
    _paste_labeled(sheet, draw, 2, 1, Image.open(final_stats["final_3q_png"]), "v2 Textured 3/4")
    _paste_labeled(sheet, draw, 3, 1, Image.open(final_stats["sdf_L45_png"]), "v2 SDF Cel +45")
    _paste_labeled(sheet, draw, 4, 1, Image.open(final_stats["sdf_R45_png"]), "v2 SDF Cel -45")

    # Row 3: Rest + Rig | JawOpen | Blink | Smile | LookLeft
    sheet.paste(Image.open(rig_poses_strip).convert("RGB"), (0, 2 * 256))

    sheet_out = base / "tatsumaki_v2_compare_sheet.png"
    sheet.save(sheet_out)

    summary = {
        "texture_palette": tex_info,
        "final_stats": final_stats,
        "chamfer_diagnostic": chamfer_diag,
        "compare_sheet_png": str(sheet_out.resolve()),
    }
    summary_path = tex_dir / "tatsumaki_v2_stage5_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("Saved compare sheet:", sheet_out)
    print("Final GLB:", final_stats["final_glb"], f"({final_stats['final_glb_bytes'] // 1024} KB)")
    print("Chamfer diag:", json.dumps(chamfer_diag))


if __name__ == "__main__":
    main()
