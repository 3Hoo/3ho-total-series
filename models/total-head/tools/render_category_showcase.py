"""Render high-resolution Blender EEVEE shaded + wireframe showcase sheets for curated head .npz files."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
OBJ_ROOT = ROOT / "data/raw/objaverse_cc"
EXTRA_SPRITE = ROOT / "data/raw/extra_cc/curated/studio_sprite.npz"

BLENDER_SHOWCASE_CODE = r'''
import bpy, json, math, sys
from pathlib import Path
import numpy as np
from mathutils import Vector

jobs = json.loads(open(sys.argv[-1], "r", encoding="utf-8").read())
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 16
sc.render.resolution_x = 320
sc.render.resolution_y = 320
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.13, 0.15, 0.19, 1.0)
for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 165.0), ("Fill", (2.0, -2.0, 0.5), 85.0), ("Rim", (0.0, 2.2, 1.6), 95.0)]:
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.0
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0, 0, 0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 52.0
cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o

def set_cam(yaw_deg):
    rad = math.radians(yaw_deg)
    cam_o.location = (3.1 * math.sin(rad), -3.1 * math.cos(rad), 0.08)
    cam_o.rotation_euler = (Vector((0, 0, 0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()

part_defs = [
    (0, "Skin", (0.87, 0.76, 0.69, 1.0)),
    (1, "Eye_L", (0.24, 0.52, 0.88, 1.0)),
    (2, "Eye_R", (0.24, 0.52, 0.88, 1.0)),
    (3, "Brow_Lash", (0.08, 0.06, 0.06, 1.0)),
    (4, "Oral", (0.60, 0.24, 0.24, 1.0)),
]
wire_mat = bpy.data.materials.new("Wire_Mat"); wire_mat.use_nodes = True
wire_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.03, 0.04, 0.06, 1.0)

for job in jobs:
    sdir = Path(job["shots_dir"]); sdir.mkdir(parents=True, exist_ok=True)
    pd = np.load(job["npz"], allow_pickle=False)
    verts = pd["vertices"].astype(np.float32)
    faces = pd["faces"]
    fp = pd["face_parts"] if "face_parts" in pd else np.zeros(len(faces), dtype=np.uint8)
    objs = []
    for pid, pname, col in part_defs:
        mask = fp == pid
        if not mask.any():
            continue
        sub_f = faces[mask]
        used_v = np.unique(sub_f[sub_f >= 0])
        rm = {int(ov): i for i, ov in enumerate(used_v)}
        polys = [[rm[int(x)] for x in f if x >= 0] for f in sub_f]
        me = bpy.data.meshes.new(pname)
        me.from_pydata(verts[used_v].tolist(), [], polys)
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        m = bpy.data.materials.new(pname + "_Mat"); m.use_nodes = True
        m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = col
        me.materials.append(m)
        o = bpy.data.objects.new(pname, me); sc.collection.objects.link(o); objs.append(o)

    for sname, yaw, wire in [("Front", 0.0, False), ("3Q", 34.0, False), ("WireFront", 0.0, True), ("Wire3Q", 34.0, True)]:
        set_cam(yaw)
        mods = []
        if wire:
            for o in objs:
                o.data.materials.append(wire_mat)
                m = o.modifiers.new("Wire", "WIREFRAME")
                m.thickness = 0.0032
                m.use_replace = False
                m.material_offset = len(o.data.materials) - 1
                mods.append((o, m))
        sc.render.filepath = str(sdir / f"{sname}.png")
        bpy.ops.render.render(write_still=True)
        for o, m in mods:
            o.modifiers.remove(m)
            o.data.materials.pop()

    for o in objs:
        me = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.meshes.remove(me)
'''


def render_showcase(records: List[Dict], out_png: Path) -> None:
    if not records:
        return
    tmp = Path(tempfile.mkdtemp(prefix="showcase_"))
    jobs = []
    for r in records:
        jobs.append({"label": r["label"], "npz": r["npz"], "shots_dir": str((tmp / r["key"]).resolve())})
    cfg_p = tmp / "jobs.json"
    cfg_p.write_text(json.dumps(jobs), encoding="utf-8")
    bpy_p = tmp / "worker.py"
    bpy_p.write_text(BLENDER_SHOWCASE_CODE, encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(bpy_p), "--", str(cfg_p)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    cols = ["Front", "3Q", "WireFront", "Wire3Q"]
    sz = 320
    header_h = 26
    sheet = Image.new("RGB", (len(cols) * sz, len(jobs) * (sz + header_h)), (20, 23, 28))
    draw = ImageDraw.Draw(sheet)
    for r_i, job in enumerate(jobs):
        y0 = r_i * (sz + header_h)
        draw.rectangle([0, y0, len(cols) * sz, y0 + header_h], fill=(32, 36, 44))
        draw.text((10, y0 + 6), job["label"], fill=(242, 244, 248))
        sdir = Path(job["shots_dir"])
        for c_i, col in enumerate(cols):
            im = Image.open(sdir / f"{col}.png").convert("RGB")
            sheet.paste(im, (c_i * sz, y0 + header_h))
            draw.rectangle([c_i * sz + 4, y0 + header_h + 4, c_i * sz + 84, y0 + header_h + 22], fill=(0, 0, 0))
            draw.text((c_i * sz + 8, y0 + header_h + 6), col, fill=(225, 230, 240))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png)
    print(f"Saved showcase ({len(jobs)} heads) -> {out_png}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("curated", "extra_json"), default="curated")
    ap.add_argument("--extra-json", type=Path, default=None)
    ap.add_argument("--out-png", type=Path, default=None)
    args = ap.parse_args()

    if args.mode == "extra_json":
        items = json.loads(args.extra_json.read_text(encoding="utf-8"))
        recs = [
            {
                "key": f"{x['category']}_{x['uid'][:8]}",
                "npz": x["npz"],
                "label": f"[{x['category']}] {x['uid'][:8]} | {x['name'][:36]} | Q={x['quad_ratio']:.2f} F={x['F']} | {x['license']}",
            }
            for x in items
        ]
        render_showcase(recs, args.out_png or (OBJ_ROOT / "showcase_extra_mobian_anthro.png"))
        return

    man = json.loads((OBJ_ROOT / "curated_manifest.json").read_text(encoding="utf-8"))
    anthro_recs = []
    mobian_recs = []
    for x in man["accepted"]:
        rec = {
            "key": x["uid"][:8],
            "npz": x["npz"],
            "label": f"[{x['category']}] {x['uid'][:8]} | {x['name'][:36]} | Q={x['quad_ratio']:.2f} F={x['F']} | {x['license']}",
        }
        if x["category"] == "anthro_furry_head":
            anthro_recs.append(rec)
        elif x["category"] == "mobian_cartoon_head":
            mobian_recs.append(rec)

    if EXTRA_SPRITE.exists():
        import numpy as np

        sd = np.load(EXTRA_SPRITE, allow_pickle=False)
        sf = sd["faces"]
        qr = float((sf[:, 3] >= 0).sum()) / max(len(sf), 1)
        mobian_recs.insert(
            0,
            {
                "key": "studio_sprite",
                "npz": str(EXTRA_SPRITE),
                "label": f"[blender_studio] studio_sprite | Sprite (Sprite Fright) | Q={qr:.2f} F={len(sf)} | CC-BY-4.0",
            },
        )

    render_showcase(anthro_recs, OBJ_ROOT / "showcase_anthro_furry.png")
    render_showcase(mobian_recs, OBJ_ROOT / "showcase_mobian_cartoon.png")


if __name__ == "__main__":
    main()
