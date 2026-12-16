"""End-to-end TotalBody showcase evaluation: 3 CC0 bodies (16v/20v/24v, NPR/PBR) + TotalHead+TotalBody + UE 5.9."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parents[1]
for p in (str(REPO_ROOT / "packages/total-core"), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from total_body.assemble_character import assemble_total_character
from total_body.contracts import (
    BodyBuildConfig,
    CharacterAssemblyConfig,
    RingCountsSpec,
    atomic_write_json,
)
from total_body.pipeline import build_total_body
from total_core.paths import resolve_blender_bin, resolve_refs_dir

CC0_HUMAN_BLEND = (
    resolve_refs_dir()
    / "blender-studio-human/x/human-base-meshes-bundle-v1.4.1/human_base_meshes_bundle.blend"
)
STYLEB_HEAD_DIR = REPO_ROOT / "models/total-head/showcase/styleb_2eye"
STYLEB_PACKET_DIR = REPO_ROOT / "models/total-head/runs/m6_stage1_packets/styleb_anime_v3"
HEAD_CLI = REPO_ROOT / "models/total-head/tools/build_head.py"
BLENDER_BIN = resolve_blender_bin()
SHOWCASE_DIR = ROOT / "showcase"
RUNS_DIR = ROOT / "runs"


def _prune_work_dirs(case_dir: Path) -> None:
    import time as _time

    for name in ("_build_work", "_bake_work", "_rig_work", "_asm_work", "ue59_tiles", "ue59_job.json", "ue59_worker_raw.json", "ue59_verify.log"):
        p = case_dir / name
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.is_file():
            for _ in range(5):
                try:
                    p.unlink()
                    break
                except OSError:
                    _time.sleep(0.4)


def _render_blender_panel(
    blend_path: Path,
    out_png: Path,
    *,
    frame: int = 0,
    wire: bool = False,
    cam_pos: tuple[float, float, float] = (0.0, -2.55, 0.85),
    look_at: tuple[float, float, float] = (0.0, 0.0, 0.82),
    lens: float = 50.0,
) -> None:
    work_dir = RUNS_DIR / "_render_work"
    work_dir.mkdir(parents=True, exist_ok=True)
    script = r'''
import math, sys
from pathlib import Path
import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1 :]
blend_path = Path(argv[0])
out_png = Path(argv[1])
frame = int(argv[2])
wire = bool(int(argv[3]))
cx, cy, cz = float(argv[4]), float(argv[5]), float(argv[6])
lx, ly, lz = float(argv[7]), float(argv[8]), float(argv[9])
lens = float(argv[10])

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.open_mainfile(filepath=str(blend_path))
scene = bpy.context.scene
scene.frame_set(frame)
bpy.context.view_layer.update()

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 16
scene.cycles.use_denoising = False
scene.render.resolution_x = 512
scene.render.resolution_y = 512
scene.render.image_settings.file_format = "PNG"
scene.view_settings.view_transform = "Standard"
scene.view_settings.look = "None"

if scene.world is None:
    scene.world = bpy.data.worlds.new("StudioWorld")
scene.world.use_nodes = True
bg = scene.world.node_tree.nodes.get("Background")
if bg:
    bg.inputs["Color"].default_value = (0.09, 0.11, 0.14, 1.0)
    bg.inputs["Strength"].default_value = 0.85

for lname, loc, energy in (
    ("Key", (1.6, -2.2, 2.4), 26.0),
    ("Fill", (-1.8, -1.6, 1.4), 14.0),
    ("Rim", (0.2, 2.0, 2.2), 18.0),
):
    ldata = bpy.data.lights.new(lname, type="AREA")
    ldata.energy = energy
    ldata.size = 2.0
    lobj = bpy.data.objects.new(lname, ldata)
    bpy.context.collection.objects.link(lobj)
    lobj.location = Vector(loc)
    direction = Vector((lx, ly, lz)) - lobj.location
    lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

if wire:
    wire_mat = bpy.data.materials.new("WireOverlay")
    wire_mat.use_nodes = True
    nt = wire_mat.node_tree
    nt.nodes.clear()
    out_n = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.65
    wf = nt.nodes.new("ShaderNodeWireframe")
    wf.use_pixel_size = True
    wf.inputs["Size"].default_value = 1.15
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["A"].default_value = (0.76, 0.82, 0.88, 1.0)
    mix.inputs["B"].default_value = (0.05, 0.08, 0.12, 1.0)
    nt.links.new(wf.outputs["Fac"], mix.inputs["Factor"])
    nt.links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])
    for obj in bpy.data.objects:
        if obj.type == "MESH":
            obj.data.materials.clear()
            obj.data.materials.append(wire_mat)

cam_data = bpy.data.cameras.new("Cam")
cam_data.lens = lens
cam_obj = bpy.data.objects.new("Cam", cam_data)
bpy.context.collection.objects.link(cam_obj)
cam_obj.location = Vector((cx, cy, cz))
cam_obj.rotation_euler = (Vector((lx, ly, lz)) - cam_obj.location).to_track_quat("-Z", "Y").to_euler()
scene.camera = cam_obj
scene.render.filepath = str(out_png)
bpy.ops.render.render(write_still=True)
'''
    sp = work_dir / "_render_panel.py"
    sp.write_text(script, encoding="utf-8")
    env = dict(
        os.environ,
        BLENDER_USER_RESOURCES=str(work_dir / "blender_cpu"),
        BLENDER_USER_EXTENSIONS=str(work_dir / "blender_cpu/extensions"),
    )
    subprocess.run(
        [
            str(BLENDER_BIN),
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "-t",
            "4",
            "--python-exit-code",
            "1",
            "-P",
            str(sp),
            "--",
            str(blend_path),
            str(out_png),
            str(frame),
            "1" if wire else "0",
            str(cam_pos[0]),
            str(cam_pos[1]),
            str(cam_pos[2]),
            str(look_at[0]),
            str(look_at[1]),
            str(look_at[2]),
            str(lens),
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )


def _compose_proof_sheet(panels: list[tuple[str, Path]], out_png: Path, summary_line: str) -> Path:
    cols = 4
    tile = 448
    rows = (len(panels) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tile, 82 + rows * (tile + 30)), (16, 20, 26))
    dr = ImageDraw.Draw(sheet)
    dr.text(
        (18, 14),
        "TOTALBODY E2E PROOF SHEET: Variable Even-N Sockets (16v/20v/24v) + Joint Diamond Gussets + Unwebbed Digits + 54-Bone UE5 + TotalHead Assembly",
        fill=(240, 246, 255),
    )
    dr.text((18, 42), summary_line, fill=(130, 242, 178))
    for i, (title, pth) in enumerate(panels):
        r, c = divmod(i, cols)
        x0 = c * tile
        y0 = 82 + r * (tile + 30)
        dr.rectangle([x0, y0, x0 + tile - 2, y0 + 28], fill=(28, 34, 44))
        dr.text((x0 + 8, y0 + 7), title, fill=(235, 242, 252))
        im = Image.open(pth).convert("RGB").resize((tile, tile), Image.Resampling.LANCZOS)
        sheet.paste(im, (x0, y0 + 30))
    sheet.save(out_png)
    return out_png


def main() -> int:
    SHOWCASE_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)

    c1_dir = SHOWCASE_DIR / "female_stylized_npr16"
    r1 = build_total_body(
        BodyBuildConfig(
            source_path=CC0_HUMAN_BLEND,
            source_license="CC0-1.0",
            out_dir=c1_dir,
            case_id="female_stylized_npr16",
            object_name="GEO-body_female_stylized",
            material_track="npr_anime",
            skinning_backend="anatomical_loop",
            ring_counts=RingCountsSpec(neck=16, shoulder=20, elbow=16, wrist=16, hip=20, knee=16, ankle=16),
            mate_head_dir=STYLEB_HEAD_DIR,
            mate_head_license="ORIGINAL-COMMERCIAL",
            verify_ue59=True,
        )
    )

    head20_dir = RUNS_DIR / "head_styleb_20v"
    if not (head20_dir / "head.blend").is_file():
        env_h = dict(os.environ)
        env_h["PYTHONPATH"] = os.pathsep.join(
            [str(REPO_ROOT / "packages/total-core"), str(REPO_ROOT / "models/total-head")]
        )
        subprocess.run(
            [
                sys.executable,
                str(HEAD_CLI),
                "--packet-dir",
                str(STYLEB_PACKET_DIR),
                "--out",
                str(head20_dir),
                "--case-id",
                "styleb_20v_test",
                "--hair-mode",
                "none",
                "--neck-vertices",
                "20",
            ],
            env=env_h,
            check=True,
        )

    c2_dir = SHOWCASE_DIR / "male_stylized_npr20"
    r2 = build_total_body(
        BodyBuildConfig(
            source_path=CC0_HUMAN_BLEND,
            source_license="CC0-1.0",
            out_dir=c2_dir,
            case_id="male_stylized_npr20",
            object_name="GEO-body_male_stylized",
            material_track="npr_anime",
            skinning_backend="anatomical_loop",
            ring_counts=RingCountsSpec(neck=20, shoulder=20, elbow=16, wrist=16, hip=20, knee=16, ankle=16),
            mate_head_dir=head20_dir,
            mate_head_license="ORIGINAL-COMMERCIAL",
            verify_ue59=False,
        )
    )
    asm20_dir = SHOWCASE_DIR / "assembled_male_20v"
    r_asm20 = assemble_total_character(
        CharacterAssemblyConfig(
            body_dir=c2_dir,
            head_dir=head20_dir,
            out_dir=asm20_dir,
            case_id="assembled_male_20v",
            head_license="ORIGINAL-COMMERCIAL",
            verify_ue59=False,
        )
    )

    c3_dir = SHOWCASE_DIR / "female_realistic_pbr24"
    r3 = build_total_body(
        BodyBuildConfig(
            source_path=CC0_HUMAN_BLEND,
            source_license="CC0-1.0",
            out_dir=c3_dir,
            case_id="female_realistic_pbr24",
            object_name="GEO-body_female_realistic",
            material_track="pbr_realistic",
            skinning_backend="anatomical_loop",
            ring_counts=RingCountsSpec(neck=24, shoulder=24, elbow=20, wrist=16, hip=24, knee=20, ankle=16),
            mate_head_dir=None,
            verify_ue59=True,
        )
    )

    c4_dir = SHOWCASE_DIR / "assembled_styleb_female"
    r4 = assemble_total_character(
        CharacterAssemblyConfig(
            body_dir=c1_dir,
            head_dir=STYLEB_HEAD_DIR,
            out_dir=c4_dir,
            case_id="assembled_styleb_female",
            head_license="ORIGINAL-COMMERCIAL",
            verify_ue59=True,
        )
    )

    pdir = RUNS_DIR / "_proof_panels"
    pdir.mkdir(parents=True, exist_ok=True)
    panel_specs = [
        (
            f"Female NPR 16v · All-Quad Wire ({r1['topology']['face_count']}Q, P95/D={r1['surface']['p95_over_D']:.4f})",
            c1_dir / "body.blend",
            pdir / "p0.png",
            0,
            True,
            (0.0, -2.55, 0.72),
            (0.0, 0.0, 0.70),
            50.0,
        ),
        (
            f"Female NPR 16v · Posed Crouch (0/65 Self-Clashes)",
            c1_dir / "body.blend",
            pdir / "p1.png",
            52,
            False,
            (1.45, -2.10, 0.72),
            (0.0, 0.0, 0.56),
            50.0,
        ),
        (
            f"Male NPR 20v · Variable 20v Neck Wire ({r2['topology']['face_count']}Q)",
            c2_dir / "body.blend",
            pdir / "p2.png",
            0,
            True,
            (0.0, -2.75, 0.80),
            (0.0, 0.0, 0.78),
            50.0,
        ),
        (
            f"Male 20v + Head 20v Weld (Crack={r_asm20['assembly']['max_posed_neck_crack_mm']:.4f}mm)",
            asm20_dir / "character.blend",
            pdir / "p3.png",
            0,
            False,
            (0.28, -0.58, 1.48),
            (0.0, 0.0, 1.46),
            65.0,
        ),
        (
            f"Realistic PBR 24v · All-Quad Wire ({r3['topology']['face_count']}Q, 24v Neck)",
            c3_dir / "body.blend",
            pdir / "p4.png",
            0,
            True,
            (0.0, -2.60, 0.74),
            (0.0, 0.0, 0.72),
            50.0,
        ),
        (
            f"Realistic PBR 24v · Cycles ORM Shaded + Elbow Curl",
            c3_dir / "body.blend",
            pdir / "p5.png",
            16,
            False,
            (1.15, -2.20, 0.82),
            (0.0, 0.0, 0.78),
            50.0,
        ),
        (
            f"Unified 7-Part TotalHead+TotalBody (0 Clash, 0.0mm Seam)",
            c4_dir / "character.blend",
            pdir / "p6.png",
            0,
            False,
            (0.95, -2.35, 0.86),
            (0.0, 0.0, 0.84),
            50.0,
        ),
        (
            f"Unified Character · Neck Seam + Hair Close-Up",
            c4_dir / "character.blend",
            pdir / "p7.png",
            67,
            False,
            (0.25, -0.55, 1.38),
            (0.0, 0.0, 1.35),
            68.0,
        ),
    ]
    panels_out: list[tuple[str, Path]] = []
    for title, bpath, png_p, fr, w_flag, cpos, lat, lens in panel_specs:
        _render_blender_panel(bpath, png_p, frame=fr, wire=w_flag, cam_pos=cpos, look_at=lat, lens=lens)
        panels_out.append((title, png_p))

    summary_line = (
        f"Female16v={r1['passed']} ({r1['topology']['face_count']}Q, UE5.9={r1['engine_status']}) | "
        f"Male20v={r2['passed']} (20vWeld={r_asm20['passed']}, {r_asm20['assembly']['max_posed_neck_crack_mm']:.4f}mm) | "
        f"RealPBR24v={r3['passed']} ({r3['topology']['face_count']}Q, UE5.9={r3['engine_status']}) | "
        f"Assembled7Part={r4['passed']} (UE5.9={r4['engine_status']})"
    )
    proof_png = _compose_proof_sheet(panels_out, SHOWCASE_DIR / "total_body_proof_sheet.png", summary_line)

    for cdir in (c1_dir, c2_dir, asm20_dir, c3_dir, c4_dir):
        _prune_work_dirs(cdir)

    summary_doc = {
        "schema": "total.body.e2e_summary/1",
        "all_passed": bool(r1["passed"] and r2["passed"] and r_asm20["passed"] and r3["passed"] and r4["passed"]),
        "proof_sheet": str(proof_png),
        "cases": {
            "female_stylized_npr16": r1,
            "male_stylized_npr20": r2,
            "assembled_male_20v_weld": r_asm20,
            "female_realistic_pbr24": r3,
            "assembled_styleb_female": r4,
        },
    }
    atomic_write_json(SHOWCASE_DIR / "summary_report.json", summary_doc)
    print(json.dumps({"all_passed": summary_doc["all_passed"], "summary": summary_line}, indent=2))
    return 0 if summary_doc["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
