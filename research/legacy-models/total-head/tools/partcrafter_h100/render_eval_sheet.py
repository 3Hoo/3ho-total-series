"""Render a multi-view Blender 5.2 visual inspection sheet for Stage-1 val_eval_* outputs."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())

SLOT_COLORS = {
    0: (0.86, 0.72, 0.62, 1.0),  # Skin
    1: (0.20, 0.50, 0.92, 1.0),  # Eye_L (+X)
    2: (0.15, 0.78, 0.88, 1.0),  # Eye_R (-X)
    3: (0.85, 0.58, 0.15, 1.0),  # Eyebrow_Eyelash
    4: (0.82, 0.24, 0.24, 1.0),  # Oral
}

_BLENDER_WORKER = r'''
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

jobs_path = Path(sys.argv[-1])
jobs = json.loads(jobs_path.read_text(encoding="utf-8"))

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 24
sc.render.resolution_x = 384
sc.render.resolution_y = 384
sc.render.image_settings.file_format = "PNG"
sc.render.image_settings.color_mode = "RGB"
sc.view_settings.view_transform = "Standard"

w = bpy.data.worlds.new("StudioWhite")
sc.world = w
w.use_nodes = True
nt = w.node_tree
nt.nodes.clear()
out_w = nt.nodes.new("ShaderNodeOutputWorld")
mix_w = nt.nodes.new("ShaderNodeMixShader")
lp = nt.nodes.new("ShaderNodeLightPath")
bg_cam = nt.nodes.new("ShaderNodeBackground")
bg_cam.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
bg_cam.inputs["Strength"].default_value = 1.0
bg_env = nt.nodes.new("ShaderNodeBackground")
bg_env.inputs["Color"].default_value = (0.18, 0.19, 0.22, 1.0)
bg_env.inputs["Strength"].default_value = 0.55
nt.links.new(lp.outputs["Is Camera Ray"], mix_w.inputs["Fac"])
nt.links.new(bg_env.outputs["Background"], mix_w.inputs[1])
nt.links.new(bg_cam.outputs["Background"], mix_w.inputs[2])
nt.links.new(mix_w.outputs["Shader"], out_w.inputs["Surface"])

def add_light(name, kind, loc, rot_deg, energy, size=1.0):
    ld = bpy.data.lights.new(name, type=kind)
    ld.energy = energy
    if hasattr(ld, "size"):
        ld.size = size
    lo = bpy.data.objects.new(name, ld)
    sc.collection.objects.link(lo)
    lo.location = loc
    lo.rotation_euler = tuple(math.radians(a) for a in rot_deg)
    return lo

add_light("Key", "AREA", (0.8, -1.0, 0.8), (55, 0, 35), 40.0, 1.5)
add_light("Fill", "AREA", (-0.9, -0.8, 0.3), (75, 0, -45), 22.0, 1.8)
add_light("Rim", "AREA", (0.2, 1.1, 0.6), (-60, 0, 180), 30.0, 1.6)

cam_data = bpy.data.cameras.new("Cam")
cam_data.lens = 45.0
cam_data.clip_start = 0.005
cam_data.clip_end = 50.0
cam_obj = bpy.data.objects.new("Cam", cam_data)
sc.collection.objects.link(cam_obj)
sc.camera = cam_obj

SLOT_COLORS = {
    0: (0.86, 0.72, 0.62, 1.0),
    1: (0.20, 0.50, 0.92, 1.0),
    2: (0.15, 0.78, 0.88, 1.0),
    3: (0.85, 0.58, 0.15, 1.0),
    4: (0.82, 0.24, 0.24, 1.0),
}

def aim_camera(pos, target):
    cam_obj.location = pos
    direction = (target - pos).normalized()
    cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

def clear_imported():
    for o in list(bpy.data.objects):
        if o.type in ("MESH", "EMPTY"):
            bpy.data.objects.remove(o, do_unlink=True)
    for m in list(bpy.data.meshes):
        bpy.data.meshes.remove(m)
    for mat in list(bpy.data.materials):
        bpy.data.materials.remove(mat)

for job in jobs:
    clear_imported()
    case_dir = Path(job["case_dir"])
    out_dir = Path(job["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)

    slot_objs = {}
    all_pts = []
    for slot in range(5):
        glb_p = case_dir / f"part_{slot:02d}.glb"
        if not glb_p.exists():
            continue
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(glb_p))
        added = [o for o in bpy.data.objects if o not in before]
        mat = bpy.data.materials.new(f"SlotMat_{slot}")
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = SLOT_COLORS[slot]
            bsdf.inputs["Roughness"].default_value = 0.55 if slot == 0 else 0.30
        slot_meshes = []
        for o in added:
            if o.type == "MESH":
                o.data.polygons.foreach_set("use_smooth", [True] * len(o.data.polygons))
                o.data.materials.clear()
                o.data.materials.append(mat)
                slot_meshes.append(o)
                for corner in o.bound_box:
                    all_pts.append(o.matrix_world @ Vector(corner))
        slot_objs[slot] = added

    if not all_pts:
        continue
    mn = Vector((min(p.x for p in all_pts), min(p.y for p in all_pts), min(p.z for p in all_pts)))
    mx = Vector((max(p.x for p in all_pts), max(p.y for p in all_pts), max(p.z for p in all_pts)))
    center = 0.5 * (mn + mx)
    ext = mx - mn
    radius = max(ext.x, ext.y, ext.z, 0.05) * 0.5
    dist = max(radius * 3.3, 0.24)

    views = [
        ("front", Vector((center.x, center.y - dist, center.z + radius * 0.05))),
        ("three_quarter", Vector((center.x + dist * 0.72, center.y - dist * 0.72, center.z + dist * 0.22))),
        ("back", Vector((center.x, center.y + dist, center.z + radius * 0.05))),
    ]
    for name, pos in views:
        aim_camera(pos, center)
        sc.render.filepath = str(out_dir / f"{name}.png")
        bpy.ops.render.render(write_still=True)

    # Exploded horizontal layout by semantic slot
    dx_map = {0: -1.6 * radius, 1: 0.0, 2: 0.85 * radius, 3: 1.75 * radius, 4: 2.65 * radius}
    for slot, objs in slot_objs.items():
        roots = [o for o in objs if o.parent is None] or objs
        for o in roots:
            o.location.x += dx_map.get(slot, 0.0)
    ex_center = Vector((center.x + 0.5 * radius, center.y, center.z))
    aim_camera(Vector((ex_center.x, ex_center.y - dist * 1.65, ex_center.z + radius * 0.25)), ex_center)
    sc.render.filepath = str(out_dir / "exploded.png")
    bpy.ops.render.render(write_still=True)
'''


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run_dir", type=Path, required=True)
    ap.add_argument("--out_png", type=Path, required=True)
    ap.add_argument("--eval_dirs", nargs="*", default=None, help="Optional explicit val_eval_* folder names")
    args = ap.parse_args()

    run_dir = args.run_dir.resolve()
    if args.eval_dirs:
        eval_dirs = [run_dir / d for d in args.eval_dirs if (run_dir / d).is_dir()]
    else:
        eval_dirs = sorted([d for d in run_dir.glob("val_eval_*") if d.is_dir()])

    rows: List[Tuple[str, Path, str]] = []
    for ed in eval_dirs:
        for case_dir in sorted(ed.iterdir()):
            if not case_dir.is_dir() or not (case_dir / "part_00.glb").exists():
                continue
            st_p = case_dir / "stage1_result.json"
            label = f"{ed.name} | {case_dir.name}"
            if st_p.exists():
                st = json.loads(st_p.read_text(encoding="utf-8"))
                present = [p["slot"] for p in st.get("parts", []) if p.get("present")]
                skin_tris = st["parts"][0].get("triangles", 0) if st.get("parts") else 0
                label = f"{ed.name} | {case_dir.name} | slots={present} | Skin_tris={skin_tris:,}"
            rows.append((ed.name, case_dir, label))

    if not rows:
        raise RuntimeError(f"No rendered GLB cases found under {run_dir}")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        jobs = []
        render_dirs: List[Path] = []
        for idx, (ed_name, case_dir, _) in enumerate(rows):
            od = tmp_p / f"row_{idx:02d}_{ed_name}"
            render_dirs.append(od)
            jobs.append({"case_dir": str(case_dir), "out_dir": str(od)})

        jobs_json = tmp_p / "jobs.json"
        worker_py = tmp_p / "worker.py"
        jobs_json.write_text(json.dumps(jobs, indent=2), encoding="utf-8")
        worker_py.write_text(_BLENDER_WORKER, encoding="utf-8")

        subprocess.run(
            [str(BLENDER_EXE), "--background", "--python", str(worker_py), "--", str(jobs_json)],
            check=True,
        )

        tile_sz = 384
        hdr_h = 34
        cols = ["Input", "Front (Assembled)", "3/4 View", "Back (Cranium Closure)", "Exploded Slots (0..4)"]
        w_tot = tile_sz * len(cols)
        h_tot = (tile_sz + hdr_h) * len(rows)
        sheet = Image.new("RGB", (w_tot, h_tot), (255, 255, 255))
        draw = ImageDraw.Draw(sheet)

        for r_idx, ((_, case_dir, label), od) in enumerate(zip(rows, render_dirs)):
            y0 = r_idx * (tile_sz + hdr_h)
            draw.rectangle([0, y0, w_tot - 1, y0 + hdr_h - 1], fill=(24, 28, 34))
            draw.text((10, y0 + 9), label, fill=(240, 244, 248))

            imgs: List[Path] = [
                case_dir / "input_512.png",
                od / "front.png",
                od / "three_quarter.png",
                od / "back.png",
                od / "exploded.png",
            ]
            for c_idx, (col_name, ip) in enumerate(zip(cols, imgs)):
                x0 = c_idx * tile_sz
                y_im = y0 + hdr_h
                if ip.exists():
                    im = Image.open(ip).convert("RGB").resize((tile_sz, tile_sz), Image.Resampling.LANCZOS)
                    sheet.paste(im, (x0, y_im))
                else:
                    draw.rectangle([x0, y_im, x0 + tile_sz - 1, y_im + tile_sz - 1], fill=(40, 20, 20))
                draw.rectangle([x0 + 4, y_im + 4, x0 + 180, y_im + 22], fill=(20, 20, 20))
                draw.text((x0 + 8, y_im + 7), col_name, fill=(255, 255, 255))

        args.out_png.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(args.out_png)
        print(f"Saved visual summary ({len(rows)} rows): {args.out_png}")


if __name__ == "__main__":
    main()
