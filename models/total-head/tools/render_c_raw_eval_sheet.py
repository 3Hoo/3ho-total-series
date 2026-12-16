"""Render a 4x5 visual comparison sheet & summary JSON for C-Raw zero-shot evaluation (PartCrafter + Hunyuan3D-Part)."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
EVAL_ROOT = ROOT / "runs/c_raw_eval"
OUT_ROOT = EVAL_ROOT / "outputs"
BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())


def _load_metrics(case_dir: Path) -> Dict[str, Any]:
    p = case_dir / "metrics.json"
    if not p.exists():
        return {"case": case_dir.name, "missing": True}
    return json.loads(p.read_text(encoding="utf-8"))


def _paste_tile(
    sheet: Image.Image,
    draw: ImageDraw.ImageDraw,
    col: int,
    row: int,
    img_path: Optional[Path],
    label: str,
    sz: int,
    hdr_h: int,
) -> None:
    x0 = col * sz
    y0 = row * (sz + hdr_h) + hdr_h
    if img_path is not None and img_path.exists():
        im = Image.open(img_path).convert("RGB").resize((sz, sz), Image.Resampling.LANCZOS)
        sheet.paste(im, (x0, y0))
    else:
        draw.rectangle([x0, y0, x0 + sz - 1, y0 + sz - 1], fill=(35, 25, 25))
        draw.text((x0 + 16, y0 + sz // 2 - 6), "MISSING", fill=(230, 120, 120))
    draw.rectangle([x0 + 4, y0 + 4, x0 + sz - 4, y0 + 22], fill=(0, 0, 0))
    draw.text((x0 + 8, y0 + 6), label[:36], fill=(238, 242, 246))


def _render_blender_shots(jobs: List[Dict[str, Any]], shots_dir: Path, cell_size: int = 256) -> None:
    cfg_p = shots_dir / "render_jobs.json"
    cfg_p.write_text(json.dumps(jobs, indent=2), encoding="utf-8")

    bscript = f"""
import bpy, json, math
import numpy as np
from pathlib import Path
from mathutils import Vector

PALETTE = [
    (0.32, 0.67, 0.86, 1.0),
    (0.84, 0.36, 0.31, 1.0),
    (0.18, 0.53, 0.46, 1.0),
    (0.97, 0.67, 0.33, 1.0),
    (0.74, 0.47, 0.58, 1.0),
    (0.50, 0.67, 0.82, 1.0),
    (0.95, 0.60, 0.40, 1.0),
    (0.57, 0.80, 0.75, 1.0),
    (0.59, 0.23, 0.47, 1.0),
    (0.71, 0.81, 0.31, 1.0),
    (0.78, 0.59, 0.21, 1.0),
    (0.93, 0.43, 0.40, 1.0),
    (0.63, 0.63, 0.86, 1.0),
    (0.47, 0.82, 0.55, 1.0),
    (0.93, 0.71, 0.83, 1.0),
    (0.49, 0.47, 0.47, 1.0),
]

jobs = json.loads(Path({str(cfg_p)!r}).read_text(encoding="utf-8"))
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 16
sc.render.resolution_x = {int(cell_size)}
sc.render.resolution_y = {int(cell_size)}
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("Studio")
sc.world = w
w.use_nodes = True
bg = w.node_tree.nodes.get("Background")
if bg:
    bg.inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
    bg.inputs["Strength"].default_value = 1.0

for nm, loc, en in [("Key", (-1.8, -2.8, 1.8), 220.0), ("Fill", (2.1, -2.3, 0.8), 140.0), ("Rim", (0.0, 2.5, 1.7), 125.0)]:
    ld = bpy.data.lights.new(nm, "AREA")
    ld.energy = en
    ld.size = 2.4
    lo = bpy.data.objects.new(nm, ld)
    sc.collection.objects.link(lo)
    lo.location = loc
    lo.rotation_euler = (Vector((0.0, 0.0, 0.0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()

cd = bpy.data.cameras.new("Cam")
cd.lens = 52.0
cam = bpy.data.objects.new("Cam", cd)
sc.collection.objects.link(cam)
sc.camera = cam

part_mats = []
for idx, rgba in enumerate(PALETTE):
    m = bpy.data.materials.new(f"PartMat_{{idx}}")
    m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Roughness"].default_value = 0.55
    part_mats.append(m)

clay_mat = bpy.data.materials.new("ClayMat")
clay_mat.use_nodes = True
clay_bsdf = clay_mat.node_tree.nodes["Principled BSDF"]
clay_bsdf.inputs["Base Color"].default_value = (0.78, 0.74, 0.71, 1.0)
clay_bsdf.inputs["Roughness"].default_value = 0.55

def make_vcol_mat(attr_name: str):
    m = bpy.data.materials.new(f"VCol_{{attr_name}}")
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.55
    vnode = nt.nodes.new("ShaderNodeVertexColor")
    vnode.layer_name = attr_name
    nt.links.new(vnode.outputs["Color"], bsdf.inputs["Base Color"])
    return m

def import_glb_flat(filepath: str):
    before = set(bpy.data.objects.keys())
    bpy.ops.import_scene.gltf(filepath=filepath)
    added = [bpy.data.objects[k] for k in bpy.data.objects.keys() if k not in before]
    meshes = [o for o in added if o.type == "MESH"]
    bpy.ops.object.select_all(action="DESELECT")
    for o in meshes:
        if o.parent is not None:
            o.select_set(True)
            bpy.context.view_layer.objects.active = o
            bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
            o.select_set(False)
    for o in added:
        if o.type != "MESH":
            bpy.data.objects.remove(o, do_unlink=True)
    for o in meshes:
        bpy.ops.object.select_all(action="DESELECT")
        o.select_set(True)
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        o.data.polygons.foreach_set("use_smooth", [True] * len(o.data.polygons))
    return meshes

def normalize_objects(objs, target_extent=1.65):
    pts = []
    for o in objs:
        for v in o.data.vertices:
            pts.append(v.co[:])
    arr = np.array(pts, dtype=np.float32)
    bmin = arr.min(axis=0)
    bmax = arr.max(axis=0)
    center = 0.5 * (bmin + bmax)
    ext = float(np.max(bmax - bmin))
    scale = float(target_extent / max(ext, 1e-6))
    for o in objs:
        for v in o.data.vertices:
            v.co = (v.co - Vector(center)) * scale
        o.data.update()
    return center, scale

def explode_objects(objs, dist=0.38):
    if len(objs) <= 1:
        return
    centers = []
    for o in objs:
        arr = np.array([v.co[:] for v in o.data.vertices], dtype=np.float32)
        centers.append(arr.mean(axis=0) if len(arr) else np.zeros(3, dtype=np.float32))
    centers_arr = np.stack(centers, axis=0)
    gcenter = centers_arr.mean(axis=0)
    for o, c in zip(objs, centers_arr):
        d = c - gcenter
        n = float(np.linalg.norm(d))
        if n > 1e-5:
            d = (d / n) * dist
        else:
            d = np.zeros(3, dtype=np.float32)
        o.location = Vector(d.tolist())

def render_yaw(yaw_deg: float, out_png: str, dist: float = 3.2):
    rad = math.radians(yaw_deg)
    cam.location = (dist * math.sin(rad), -dist * math.cos(rad), 0.14)
    cam.rotation_euler = (Vector((0.0, 0.0, 0.0)) - cam.location).normalized().to_track_quat("-Z", "Y").to_euler()
    sc.render.filepath = out_png
    bpy.ops.render.render(write_still=True)

def cleanup(objs):
    for o in objs:
        me = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)
    for m in list(bpy.data.materials):
        if m not in part_mats and m != clay_mat and m.users == 0:
            bpy.data.materials.remove(m)

for job in jobs:
    mode = job["mode"]
    objs = []
    if mode == "single_clay":
        meshes = import_glb_flat(job["paths"][0])
        for o in meshes:
            o.data.materials.clear()
            o.data.materials.append(clay_mat)
        objs.extend(meshes)
    elif mode == "single_vcol":
        meshes = import_glb_flat(job["paths"][0])
        for o in meshes:
            attrs = getattr(o.data, "color_attributes", None)
            if attrs and len(attrs) > 0:
                mat = make_vcol_mat(attrs[0].name)
                o.data.materials.clear()
                o.data.materials.append(mat)
            else:
                o.data.materials.clear()
                o.data.materials.append(clay_mat)
        objs.extend(meshes)
    elif mode == "parts":
        for i, p in enumerate(job["paths"]):
            meshes = import_glb_flat(p)
            mat = part_mats[i % len(part_mats)]
            for o in meshes:
                o.data.materials.clear()
                o.data.materials.append(mat)
            objs.extend(meshes)

    if objs:
        normalize_objects(objs, target_extent=1.65)
        yaw_off = float(job.get("yaw_offset", 0.0))
        for shot in job["shots"]:
            if shot.get("explode", False):
                explode_objects(objs, dist=0.38)
            else:
                for o in objs:
                    o.location = (0.0, 0.0, 0.0)
            render_yaw(float(shot["yaw"]) + yaw_off, shot["out_png"], dist=float(shot.get("dist", 3.2)))
        cleanup(objs)
"""
    spy = shots_dir / "render_sheet.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="craw_sheet_"))

    pc_bald_dir = OUT_ROOT / "partcrafter_bald"
    pc_conc_dir = OUT_ROOT / "partcrafter_concept"
    hy_hi3d_dir = OUT_ROOT / "hunyuan_hi3d"
    hy_trel_dir = OUT_ROOT / "hunyuan_trellis"

    summary = {
        "cases": [
            _load_metrics(pc_bald_dir),
            _load_metrics(pc_conc_dir),
            _load_metrics(hy_hi3d_dir),
            _load_metrics(hy_trel_dir),
        ]
    }
    summary_path = EVAL_ROOT / "c_raw_eval_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    def sorted_parts(d: Path) -> List[str]:
        return [str(p.resolve()) for p in sorted(d.glob("part_*.glb"))]

    jobs: List[Dict[str, Any]] = []

    # Row 1: PartCrafter Bald
    pc_bald_parts = sorted_parts(pc_bald_dir)
    if pc_bald_parts:
        jobs.append(
            {
                "mode": "parts",
                "paths": pc_bald_parts,
                "yaw_offset": 0.0,
                "shots": [
                    {"yaw": 0.0, "out_png": str((tmp / "r0_c1.png").resolve())},
                    {"yaw": 35.0, "out_png": str((tmp / "r0_c2.png").resolve())},
                    {"yaw": 90.0, "out_png": str((tmp / "r0_c3.png").resolve())},
                    {"yaw": 35.0, "explode": True, "dist": 3.7, "out_png": str((tmp / "r0_c4.png").resolve())},
                ],
            }
        )

    # Row 2: PartCrafter Concept
    pc_conc_parts = sorted_parts(pc_conc_dir)
    if pc_conc_parts:
        jobs.append(
            {
                "mode": "parts",
                "paths": pc_conc_parts,
                "yaw_offset": 0.0,
                "shots": [
                    {"yaw": 0.0, "out_png": str((tmp / "r1_c1.png").resolve())},
                    {"yaw": 35.0, "out_png": str((tmp / "r1_c2.png").resolve())},
                    {"yaw": 90.0, "out_png": str((tmp / "r1_c3.png").resolve())},
                    {"yaw": 35.0, "explode": True, "dist": 3.7, "out_png": str((tmp / "r1_c4.png").resolve())},
                ],
            }
        )

    # Row 3: Hunyuan3D-Part Hi3D
    hi3d_in = ROOT / "runs/tatsumaki_e2e/stage1_hi3d/tatsumaki_hi3d_00001_.glb"
    if hi3d_in.exists():
        jobs.append(
            {
                "mode": "single_clay",
                "paths": [str(hi3d_in.resolve())],
                "shots": [{"yaw": 0.0, "out_png": str((tmp / "r2_c0.png").resolve())}],
            }
        )
    if (hy_hi3d_dir / "p3sam_seg.glb").exists():
        jobs.append(
            {
                "mode": "single_vcol",
                "paths": [str((hy_hi3d_dir / "p3sam_seg.glb").resolve())],
                "shots": [{"yaw": 0.0, "out_png": str((tmp / "r2_c1.png").resolve())}],
            }
        )
    hy_hi3d_parts = sorted_parts(hy_hi3d_dir)
    if hy_hi3d_parts:
        jobs.append(
            {
                "mode": "parts",
                "paths": hy_hi3d_parts,
                "shots": [
                    {"yaw": 0.0, "out_png": str((tmp / "r2_c2.png").resolve())},
                    {"yaw": 35.0, "out_png": str((tmp / "r2_c3.png").resolve())},
                    {"yaw": 35.0, "explode": True, "dist": 3.7, "out_png": str((tmp / "r2_c4.png").resolve())},
                ],
            }
        )

    # Row 4: Hunyuan3D-Part TRELLIS.2
    trel_in = hy_trel_dir / "input_trellis_yup.glb"
    if trel_in.exists():
        jobs.append(
            {
                "mode": "single_clay",
                "paths": [str(trel_in.resolve())],
                "shots": [{"yaw": 0.0, "out_png": str((tmp / "r3_c0.png").resolve())}],
            }
        )
    if (hy_trel_dir / "p3sam_seg.glb").exists():
        jobs.append(
            {
                "mode": "single_vcol",
                "paths": [str((hy_trel_dir / "p3sam_seg.glb").resolve())],
                "shots": [{"yaw": 0.0, "out_png": str((tmp / "r3_c1.png").resolve())}],
            }
        )
    hy_trel_parts = sorted_parts(hy_trel_dir)
    if hy_trel_parts:
        jobs.append(
            {
                "mode": "parts",
                "paths": hy_trel_parts,
                "shots": [
                    {"yaw": 0.0, "out_png": str((tmp / "r3_c2.png").resolve())},
                    {"yaw": 35.0, "out_png": str((tmp / "r3_c3.png").resolve())},
                    {"yaw": 35.0, "explode": True, "dist": 3.7, "out_png": str((tmp / "r3_c4.png").resolve())},
                ],
            }
        )

    _render_blender_shots(jobs, tmp, cell_size=256)

    sz = 256
    hdr_h = 28
    sheet = Image.new("RGB", (5 * sz, 4 * (sz + hdr_h)), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)

    m0, m1, m2, m3 = summary["cases"]
    headers = [
        f"1. PartCrafter Zero-Shot (Bald 5 parts) | vram={m0.get('peak_vram_gb','?')}GB t={m0.get('elapsed_sec','?')}s valid={m0.get('num_nonempty_parts','?')}/5",
        f"2. PartCrafter Zero-Shot (Concept+Hair 6 parts) | vram={m1.get('peak_vram_gb','?')}GB t={m1.get('elapsed_sec','?')}s valid={m1.get('num_nonempty_parts','?')}/6",
        f"3. Hunyuan3D-Part (Hi3D Bald) | p3sam={m2.get('p3sam_num_parts','?')} xpart={m2.get('xpart_num_parts','?')} vram={m2.get('peak_vram_gb','?')}GB t={m2.get('elapsed_sec','?')}s",
        f"4. Hunyuan3D-Part (TRELLIS.2 Bald) | p3sam={m3.get('p3sam_num_parts','?')} xpart={m3.get('xpart_num_parts','?')} vram={m3.get('peak_vram_gb','?')}GB t={m3.get('elapsed_sec','?')}s",
    ]
    for r, htext in enumerate(headers):
        y0 = r * (sz + hdr_h)
        draw.rectangle([0, y0, 5 * sz, y0 + hdr_h - 1], fill=(28, 32, 38))
        draw.text((8, y0 + 7), htext, fill=(235, 240, 246))

    # Row 1 tiles
    _paste_tile(sheet, draw, 0, 0, pc_bald_dir / "rmbg_input.png", "RMBG Input", sz, hdr_h)
    _paste_tile(sheet, draw, 1, 0, tmp / "r0_c1.png", "Colored Front", sz, hdr_h)
    _paste_tile(sheet, draw, 2, 0, tmp / "r0_c2.png", "Colored 3/4", sz, hdr_h)
    _paste_tile(sheet, draw, 3, 0, tmp / "r0_c3.png", "Colored Side", sz, hdr_h)
    _paste_tile(sheet, draw, 4, 0, tmp / "r0_c4.png", "Exploded 3/4", sz, hdr_h)

    # Row 2 tiles
    _paste_tile(sheet, draw, 0, 1, pc_conc_dir / "rmbg_input.png", "RMBG Input", sz, hdr_h)
    _paste_tile(sheet, draw, 1, 1, tmp / "r1_c1.png", "Colored Front", sz, hdr_h)
    _paste_tile(sheet, draw, 2, 1, tmp / "r1_c2.png", "Colored 3/4", sz, hdr_h)
    _paste_tile(sheet, draw, 3, 1, tmp / "r1_c3.png", "Colored Side", sz, hdr_h)
    _paste_tile(sheet, draw, 4, 1, tmp / "r1_c4.png", "Exploded 3/4", sz, hdr_h)

    # Row 3 tiles
    _paste_tile(sheet, draw, 0, 2, tmp / "r2_c0.png", "Input Hi3D Front", sz, hdr_h)
    _paste_tile(sheet, draw, 1, 2, tmp / "r2_c1.png", "P3-SAM Seg Front", sz, hdr_h)
    _paste_tile(sheet, draw, 2, 2, tmp / "r2_c2.png", "X-Part Colored Front", sz, hdr_h)
    _paste_tile(sheet, draw, 3, 2, tmp / "r2_c3.png", "X-Part 3/4", sz, hdr_h)
    _paste_tile(sheet, draw, 4, 2, tmp / "r2_c4.png", "X-Part Exploded 3/4", sz, hdr_h)

    # Row 4 tiles
    _paste_tile(sheet, draw, 0, 3, tmp / "r3_c0.png", "Input TRELLIS Front", sz, hdr_h)
    _paste_tile(sheet, draw, 1, 3, tmp / "r3_c1.png", "P3-SAM Seg Front", sz, hdr_h)
    _paste_tile(sheet, draw, 2, 3, tmp / "r3_c2.png", "X-Part Colored Front", sz, hdr_h)
    _paste_tile(sheet, draw, 3, 3, tmp / "r3_c3.png", "X-Part 3/4", sz, hdr_h)
    _paste_tile(sheet, draw, 4, 3, tmp / "r3_c4.png", "X-Part Exploded 3/4", sz, hdr_h)

    out_png = EVAL_ROOT / "c_raw_zero_shot_sheet.png"
    sheet.save(out_png)
    print(json.dumps({"sheet": str(out_png), "summary": str(summary_path)}, indent=2))


if __name__ == "__main__":
    main()
