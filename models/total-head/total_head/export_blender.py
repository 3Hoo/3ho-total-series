"""Export TotalHead prediction.npz to separated-part Blender (.blend), GLB (.glb), and multi-pose audit sheet (.png)."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())


def export_and_render(pred_npz: Path, out_dir: Path, stem: str = "TotalHead_out", ref_image: Path | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    out_blend = out_dir / f"{stem}.blend"
    out_glb = out_dir / f"{stem}.glb"
    out_png = out_dir / f"{stem}_audit.png"
    stats_json = out_dir / f"{stem}_stats.json"

    script = f"""
import bpy, bmesh, json, math, tempfile
from pathlib import Path
import numpy as np
from mathutils import Vector

d = np.load({str(pred_npz.resolve())!r})
verts = d["vertices"].astype(np.float32)
faces = d["faces"]
fp = d["face_parts"]
expr = d["expr_deltas"].astype(np.float32)
ch_names = ["Blink_L", "Blink_R", "JawOpen", "Smile_L", "Smile_R", "BrowUp", "LookLeft", "LookRight", "LookUp", "LookDown"]

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 16
sc.render.resolution_x = 320
sc.render.resolution_y = 320
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 165.0), ("Fill", (2.0, -2.0, 0.5), 80.0), ("Rim", (0.0, 2.2, 1.6), 90.0)]:
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.0
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0,0,0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()

cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 55.0
cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o

part_defs = [
    (0, "Skin", (0.89, 0.74, 0.66, 1.0)),
    (1, "Eye_L", (0.20, 0.44, 0.80, 1.0)),
    (2, "Eye_R", (0.20, 0.44, 0.80, 1.0)),
    (3, "Brow_Lash", (0.07, 0.05, 0.05, 1.0)),
    (4, "Oral", (0.56, 0.22, 0.22, 1.0)),
]

objs = []
stats = {{"archetype": str(d["archetype"]), "parts": {{}}, "total_quads": 0, "total_tris": 0, "non_manifold_edges": 0}}
for pid, pname, col in part_defs:
    mask = fp == pid
    if not mask.any():
        continue
    sub_faces = faces[mask]
    used_v = np.unique(sub_faces[sub_faces >= 0])
    remap = {{int(ov): i for i, ov in enumerate(used_v)}}
    sub_verts = verts[used_v]
    polys = [[remap[int(x)] for x in f if x >= 0] for f in sub_faces]

    me = bpy.data.meshes.new(pname)
    me.from_pydata(sub_verts.tolist(), [], polys)
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    m = bpy.data.materials.new(pname + "_Mat")
    m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = col
    me.materials.append(m)

    # Check manifold / quad integrity via bmesh
    bm = bmesh.new(); bm.from_mesh(me)
    nm_edges = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
    q_cnt = sum(1 for f in bm.faces if len(f.verts) == 4)
    t_cnt = sum(1 for f in bm.faces if len(f.verts) == 3)
    bm.free()
    stats["parts"][pname] = {{"verts": len(sub_verts), "quads": q_cnt, "tris": t_cnt, "non_manifold_edges": nm_edges}}
    stats["total_quads"] += q_cnt
    stats["total_tris"] += t_cnt
    stats["non_manifold_edges"] += nm_edges

    obj = bpy.data.objects.new(pname, me)
    sc.collection.objects.link(obj)
    obj.shape_key_add(name="Basis")
    for ci, cname in enumerate(ch_names):
        delta_sub = expr[ci, used_v]
        if np.abs(delta_sub).max() > 1e-6:
            kb = obj.shape_key_add(name=cname)
            kb.data.foreach_set("co", (sub_verts + delta_sub).reshape(-1).tolist())
    objs.append(obj)

bpy.ops.wm.save_as_mainfile(filepath={str(out_blend.resolve())!r})
bpy.ops.export_scene.gltf(filepath={str(out_glb.resolve())!r}, export_format="GLB", export_apply=False)

def set_cam(yaw_deg):
    rad = math.radians(yaw_deg)
    cam_o.location = (3.1 * math.sin(rad), -3.1 * math.cos(rad), 0.05)
    cam_o.rotation_euler = (Vector((0,0,0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()

def set_expr(vals):
    for o in objs:
        if not o.data.shape_keys: continue
        for k in o.data.shape_keys.key_blocks[1:]:
            k.value = vals.get(k.name, 0.0)

tmp = Path(tempfile.mkdtemp(prefix="th_export_"))
shots = [
    ("Front", 0.0, {{}}, False),
    ("3Q", 35.0, {{}}, False),
    ("Profile", 75.0, {{}}, False),
    ("Wire", 0.0, {{}}, True),
    ("Blink", 0.0, {{"Blink_L": 1.0, "Blink_R": 1.0}}, False),
    ("JawOpen", 0.0, {{"JawOpen": 1.0}}, False),
]
wire_mat = bpy.data.materials.new("Wire_Mat")
wire_mat.use_nodes = True
wire_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.04, 0.05, 0.08, 1.0)
wire_mat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.9

paths = []
for sname, yaw, ev, wire in shots:
    set_cam(yaw)
    set_expr(ev)
    mods = []
    if wire:
        for o in objs:
            o.data.materials.append(wire_mat)
            m = o.modifiers.new("Wire", "WIREFRAME")
            m.thickness = 0.0025
            m.use_replace = False
            m.material_offset = len(o.data.materials) - 1
            mods.append((o, m))
    p = tmp / f"{{sname}}.png"
    sc.render.filepath = str(p)
    bpy.ops.render.render(write_still=True)
    for o, m in mods:
        o.modifiers.remove(m)
        o.data.materials.pop()
    paths.append((sname, str(p)))

(tmp / "meta.json").write_text(json.dumps({{"paths": paths, "stats": stats}}))
"""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(script)
        py_path = Path(f.name)
    try:
        subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(py_path)], check=True)
    finally:
        py_path.unlink(missing_ok=True)

    from PIL import Image, ImageDraw
    import shutil

    cands = sorted(Path(tempfile.gettempdir()).glob("th_export_*"), key=lambda p: p.stat().st_mtime)
    latest = cands[-1]
    meta = json.loads((latest / "meta.json").read_text())
    stats_json.write_text(json.dumps(meta["stats"], indent=2), encoding="utf-8")

    shots = meta["paths"]
    tile = 320
    cols = len(shots) + (1 if ref_image is not None and ref_image.exists() else 0)
    sheet = Image.new("RGB", (tile * cols, tile), (20, 22, 26))
    draw = ImageDraw.Draw(sheet)
    x0 = 0
    if ref_image is not None and ref_image.exists():
        ref = Image.open(ref_image).convert("RGB").resize((tile, tile), Image.Resampling.LANCZOS)
        sheet.paste(ref, (0, 0))
        draw.text((8, 8), "Input", fill=(255, 255, 255))
        x0 = 1
    for i, (nm, ip) in enumerate(shots):
        sheet.paste(Image.open(ip).convert("RGB"), ((x0 + i) * tile, 0))
        draw.text(((x0 + i) * tile + 8, 8), nm, fill=(255, 255, 255))
    sheet.save(out_png)
    shutil.rmtree(latest, ignore_errors=True)
    return out_png


def export_assembly(objects, root, images, folder: Path) -> None:
    import struct

    import bpy

    from total_head.rig.assembly_blender import connect_maps, set_drivers

    for obj in objects:
        connect_maps(obj, images, True)
    set_drivers(root, objects, True)
    bpy.context.scene.view_settings.view_transform = "Standard"
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "head.blend"))
    set_drivers(root, objects, False)
    for obj in objects:
        connect_maps(obj, images, False)
    path = folder / "head.glb"
    bpy.ops.export_scene.gltf(
        filepath=str(path), export_format="GLB", export_apply=False, export_attributes=True,
        export_extras=True, export_morph=True, export_morph_normal=False, export_texcoords=True,
        export_normals=True, export_skins=True, export_animations=False, export_image_format="AUTO",
    )
    raw = path.read_bytes()
    size, tag = struct.unpack_from("<I4s", raw, 12)
    if tag != b"JSON":
        raise ValueError("Unexpected GLB header")
    doc = json.loads(raw[20 : 20 + size])
    doc["extensionsUsed"] = sorted(set(doc.get("extensionsUsed", [])) | {"KHR_materials_unlit"})
    for material in doc["materials"]:
        material.setdefault("extensions", {})["KHR_materials_unlit"] = {}
        base = material["pbrMetallicRoughness"]["baseColorTexture"]
        if base.get("texCoord", 0) != 1:
            raise ValueError("BakeUV was not exported as TEXCOORD_1")
        if material["name"].startswith("Eyebrow_Eyelash"):
            material.update(alphaMode="MASK", alphaCutoff=0.5)
        if material["name"].startswith("Hair"):
            material["doubleSided"] = True
    data = json.dumps(doc, separators=(",", ":")).encode()
    data += b" " * (-len(data) % 4)
    tail = raw[20 + size :]
    path.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 20 + len(data) + len(tail), len(data), tag) + data + tail)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pred_npz", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--stem", default="TotalHead_out")
    ap.add_argument("--ref", type=Path, default=None)
    a = ap.parse_args()
    out_png = export_and_render(a.pred_npz, a.out_dir, a.stem, a.ref)
    print("Exported & rendered:", out_png)


if __name__ == "__main__":
    main()
