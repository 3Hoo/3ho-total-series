"""Option C Stage 1 -> TotalHead-AR v2 Pipeline: Canonicalize raw TRELLIS.2/VecShape/Hi3D GLBs and run AR retopology."""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.ar.infer_ar import run_ar_inference  # noqa: E402
from total_head.ar.stage1_bridge import prepare_stage1_npz  # noqa: E402
from tools.run_ar_audit import BLENDER_EXE, render_ar_audit_cases  # noqa: E402


def render_stage1_alignment_sheet(stage1_npz: Path, out_png: Path) -> None:
    """Render Front (-Y), 3Q (+32 deg), and Profile (+75 deg) views in Blender to verify Stage 1 canonical alignment."""
    tmp = Path(tempfile.mkdtemp(prefix="stage1_align_"))
    bscript = f"""
import bpy, math
import numpy as np
from mathutils import Vector

d = np.load({str(stage1_npz.resolve())!r})
hv = d["hp_verts"].astype(np.float32)
hf = d["hp_faces"]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 12
sc.render.resolution_x = 256
sc.render.resolution_y = 256
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 165.0), ("Fill", (2.0, -2.0, 0.5), 85.0), ("Rim", (0.0, 2.2, 1.6), 90.0)]:
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.0
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0,0,0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 55.0
cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o

mat = bpy.data.materials.new("Stage1_HP"); mat.use_nodes = True
mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.76, 0.80, 0.86, 1.0)
me = bpy.data.meshes.new("Stage1")
me.from_pydata(hv.tolist(), [], [[int(x) for x in f if x >= 0] for f in hf])
me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
me.materials.append(mat)
o = bpy.data.objects.new("Stage1", me); sc.collection.objects.link(o)

for sname, yaw in [("Front_-Y", 0.0), ("3Q_32deg", 32.0), ("Profile_75deg", 75.0)]:
    rad = math.radians(yaw)
    cam_o.location = (3.0 * math.sin(rad), -3.0 * math.cos(rad), 0.05)
    cam_o.rotation_euler = (Vector((0,0,0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()
    sc.render.filepath = str({str(tmp)!r} + f"/{{sname}}.png")
    bpy.ops.render.render(write_still=True)
"""
    spy = tmp / "align.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True)

    views = ["Front_-Y", "3Q_32deg", "Profile_75deg"]
    sz = 256
    sheet = Image.new("RGB", (len(views) * sz, sz), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)
    for c, vname in enumerate(views):
        im = Image.open(tmp / f"{vname}.png").convert("RGB")
        sheet.paste(im, (c * sz, 0))
        draw.rectangle([c * sz + 4, 4, c * sz + 180, 22], fill=(0, 0, 0))
        draw.text((c * sz + 8, 6), vname, fill=(240, 240, 240))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", type=Path, required=True, help="Stage 1 raw .glb/.gltf/.obj/.ply/.stl mesh")
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--ckpt", type=Path, default=None, help="TotalHead-AR v2 checkpoint; omit for canonicalize+align check only")
    ap.add_argument("--prepare-only", action="store_true")
    ap.add_argument("--up-axis", choices=("auto", "y", "z"), default="auto")
    ap.add_argument("--yaw-deg", type=float, default=0.0)
    ap.add_argument("--crop-top", type=float, default=0.0, help="Crop top fraction of Z range (e.g. 0.25 for full body)")
    ap.add_argument("--no-center-x", action="store_true")
    ap.add_argument("--sym", choices=("half", "full"), default="half")
    ap.add_argument("--target-quads", type=int, default=1400)
    ap.add_argument("--temp", type=float, default=0.30)
    ap.add_argument("--snap", type=float, default=0.010)
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    stage1_npz = args.out_dir / "stage1_input.npz"
    info: Dict = prepare_stage1_npz(
        args.input,
        stage1_npz,
        up_axis=args.up_axis,
        yaw_deg=args.yaw_deg,
        crop_top_ratio=args.crop_top,
        center_x_symmetry=not args.no_center_x,
    )
    info["bridge_time_s"] = round(time.perf_counter() - t0, 3)

    if args.prepare_only or args.ckpt is None:
        align_png = args.out_dir / "stage1_alignment_sheet.png"
        render_stage1_alignment_sheet(stage1_npz, align_png)
        info["alignment_sheet"] = str(align_png)
    else:
        pred_npz = args.out_dir / "ar_retopo.npz"
        ar_info = run_ar_inference(
            args.ckpt,
            stage1_npz,
            pred_npz,
            temperature=args.temp,
            top_p=0.90,
            top_k=50,
            max_snap=args.snap,
            sym_mode=args.sym,
            target_quads=args.target_quads,
        )
        info["ar_inference"] = ar_info
        sheet_png = args.out_dir / "stage1_to_ar_sheet.png"
        render_ar_audit_cases([{"id": args.input.stem, "pred_npz": str(pred_npz), "input_npz": str(stage1_npz)}], sheet_png)
        info["retopo_sheet"] = str(sheet_png)

    (args.out_dir / "summary.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
