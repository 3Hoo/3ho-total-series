"""Fit & Parent HairDeck Colored Hair Cards onto Textured + Rigged TotalHead Asset and Export Final Blend/GLB."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Dict

from PIL import Image, ImageDraw

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())


def assemble_head_with_hair(
    head_blend: Path,
    hair_glb: Path,
    landmarks_json: Path,
    out_dir: Path,
    stem: str = "tatsumaki_with_hair",
) -> Dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    lm = json.loads(landmarks_json.read_text(encoding="utf-8"))
    out_blend = (out_dir / f"{stem}_final.blend").resolve()
    out_glb = (out_dir / f"{stem}_final.glb").resolve()
    audit_png = (out_dir / f"{stem}_audit.png").resolve()
    stats_json = (out_dir / f"{stem}_stats.json").resolve()

    tmp = Path(tempfile.mkdtemp(prefix="hair_asm_"))
    shots_dir = (tmp / "shots").resolve()
    shots_dir.mkdir(exist_ok=True)

    bscript = f"""
import bpy, json, math
import numpy as np
from pathlib import Path
from mathutils import Euler, Matrix, Vector

bpy.ops.wm.open_mainfile(filepath={str(head_blend.resolve())!r})
sc = bpy.context.scene
lm = json.loads({json.dumps(lm)!r})

skin_o = bpy.data.objects.get("Skin")
arm_o = bpy.data.objects.get("TotalHead_Rig")
before_names = set(bpy.data.objects.keys())

bpy.ops.import_scene.gltf(filepath={str(hair_glb.resolve())!r})
new_objs = [bpy.data.objects[k] for k in bpy.data.objects.keys() if k not in before_names]
hair_meshes = [o for o in new_objs if o.type == "MESH"]
for o in new_objs:
    if o.type != "MESH":
        bpy.data.objects.remove(o, do_unlink=True)

if not hair_meshes:
    raise RuntimeError("No MESH objects found inside hair_glb")

bpy.ops.object.select_all(action="DESELECT")
for o in hair_meshes:
    o.select_set(True)
bpy.context.view_layer.objects.active = hair_meshes[0]
if len(hair_meshes) > 1:
    bpy.ops.object.join()
hair_o = bpy.context.view_layer.objects.active
hair_o.name = "Hair_Cards"
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

# Clean zero-area / exact duplicate card vertices only; NEVER remesh hair cards
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.remove_doubles(threshold=0.0004)
bpy.ops.object.mode_set(mode="OBJECT")

# Fit Hair_Cards onto Skin cranium cleanly using HairDeck's canonical head frame
# (HairDeck outputs cards around a proxy head of extent ~[0.1034, 0.1276, 0.1276] centered at X=0, Y=0, Z=[0.358, 0.486]).
from mathutils.bvhtree import BVHTree

skin_v = np.array([(skin_o.matrix_world @ v.co)[:] for v in skin_o.data.vertices], dtype=np.float32)
eye_z = float(lm["eye_l"][2])
chin_z = float(lm["chin"][2]) if "chin" in lm else float(eye_z - 0.55)
head_top_z = float(lm["head_top"][2])
head_v = skin_v[skin_v[:, 2] >= chin_z - 0.05]
cranium_v = skin_v[skin_v[:, 2] >= eye_z]
skin_w = float(cranium_v[:, 0].max() - cranium_v[:, 0].min()) if len(cranium_v) else 1.12
skin_d = float(cranium_v[:, 1].max() - cranium_v[:, 1].min()) if len(cranium_v) else 1.27
skin_h = max(head_top_z - chin_z, 0.8)

hv = np.array([v.co[:] for v in hair_o.data.vertices], dtype=np.float32)
h_raw_z = float(hv[:, 2].max() - hv[:, 2].min())
# Detect whether hair_glb is in HairDeck's 0.1m proxy-head scale (~0.17 tall) or canonical ~1.0+ scale
if h_raw_z < 0.45:
    # Canonical HairDeck head_proxy extent: W=0.1034, D=0.1276, H=0.1276, top_z~0.4858, crown_y~0.0
    sx = (skin_w * 1.03) / 0.1034
    sy = (skin_d * 1.03) / 0.1276
    sz = (skin_h * 0.96) / 0.1276
    scale_vec = Vector((sx, sy, sz))
    scale = float((sx + sy + sz) / 3.0)
    skin_cx = float(0.5 * (cranium_v[:, 0].min() + cranium_v[:, 0].max())) if len(cranium_v) else 0.0
    skin_cy = float(0.5 * (cranium_v[:, 1].min() + cranium_v[:, 1].max())) if len(cranium_v) else 0.0
    dx = skin_cx
    dy = skin_cy
    dz = (head_top_z + 0.01 * sz * 0.1276) - 0.4858 * sz
else:
    h_w = float(hv[:, 0].max() - hv[:, 0].min())
    scale = float(np.clip((skin_w * 1.25) / max(h_w, 1e-4), 0.25, 4.0))
    scale_vec = Vector((scale, scale, scale))
    hv_scaled = hv * scale
    dx = -float(0.5 * (hv_scaled[:, 0].min() + hv_scaled[:, 0].max()))
    dy = (float(0.5 * (cranium_v[:, 1].min() + cranium_v[:, 1].max())) if len(cranium_v) else 0.0) - float(0.5 * (hv_scaled[:, 1].min() + hv_scaled[:, 1].max()))
    dz = (head_top_z + 0.06) - float(hv_scaled[:, 2].max())

for v in hair_o.data.vertices:
    v.co = Vector((v.co.x * scale_vec.x + dx, v.co.y * scale_vec.y + dy, v.co.z * scale_vec.z + dz))

# Soft non-penetration push against Skin cranium so inner hair roots don't sink inside the skull
deps = bpy.context.evaluated_depsgraph_get()
bvh = BVHTree.FromObject(skin_o, deps)
cran_center = Vector((float(cranium_v[:, 0].mean()), float(cranium_v[:, 1].mean()), float(eye_z + 0.18 * skin_h)))
for v in hair_o.data.vertices:
    if v.co.z < chin_z:
        continue
    loc, nrm, idx, dist = bvh.find_nearest(v.co)
    if loc is not None and nrm is not None:
        to_v = v.co - loc
        # Inside mesh if pointing opposite to face normal and within shallow skull wall
        if to_v.dot(nrm) < 0.0 and dist < 0.14:
            v.co = loc + nrm * 0.022
hair_o.data.update()

# Ensure HairDeck vertex colors display crisply under EEVEE & glTF export
col_attr_name = hair_o.data.color_attributes[0].name if len(hair_o.data.color_attributes) > 0 else None
hmat = bpy.data.materials.new("HairDeck_Mat")
hmat.use_nodes = True
hnt = hmat.node_tree
hbs = hnt.nodes["Principled BSDF"]
hbs.inputs["Roughness"].default_value = 0.75
if "Specular IOR Level" in hbs.inputs:
    hbs.inputs["Specular IOR Level"].default_value = 0.15
if col_attr_name:
    ca_n = hnt.nodes.new("ShaderNodeAttribute")
    ca_n.attribute_name = col_attr_name
    hnt.links.new(ca_n.outputs["Color"], hbs.inputs["Base Color"])
else:
    hbs.inputs["Base Color"].default_value = (0.20, 0.65, 0.44, 1.0)
hair_o.data.materials.clear()
hair_o.data.materials.append(hmat)

# Parent Hair_Cards cleanly to TotalHead_Rig Head bone while preserving exact world transform
if arm_o is not None and "Head" in arm_o.data.bones:
    bpy.ops.object.select_all(action="DESELECT")
    hair_o.select_set(True)
    arm_o.select_set(True)
    bpy.context.view_layer.objects.active = arm_o
    arm_o.data.bones.active = arm_o.data.bones["Head"]
    bpy.ops.object.parent_set(type="BONE", keep_transform=True)
    bpy.context.view_layer.update()

bpy.ops.wm.save_as_mainfile(filepath={str(out_blend)!r})
bpy.ops.export_scene.gltf(
    filepath={str(out_glb)!r},
    export_format="GLB",
    export_apply=False,
    export_skins=True,
    export_morph=True,
    export_texcoords=True,
    export_materials="EXPORT",
)

# Setup clean studio world + 3-point lighting & render 5 audit shots (Front, 3Q, Side, Back, JawOpen+Hair)
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 16
sc.render.resolution_x = 256
sc.render.resolution_y = 256
sc.render.image_settings.file_format = "PNG"
if not sc.world:
    w = bpy.data.worlds.new("AuditWorld")
    sc.world = w
sc.world.use_nodes = True
bg = sc.world.node_tree.nodes.get("Background")
if bg:
    bg.inputs["Color"].default_value = (0.16, 0.18, 0.22, 1.0)
    bg.inputs["Strength"].default_value = 1.0
for nm in [x.name for x in bpy.data.objects if x.type == "LIGHT"]:
    bpy.data.objects.remove(bpy.data.objects[nm], do_unlink=True)
for nm, loc, en in [("Key", (-1.5, -2.8, 1.6), 210.0), ("Fill", (1.8, -2.5, 0.9), 150.0), ("Rim", (0.0, 2.5, 1.8), 120.0)]:
    ld = bpy.data.lights.new(nm, "AREA")
    ld.energy = en
    ld.size = 2.6
    lo = bpy.data.objects.new(nm, ld)
    sc.collection.objects.link(lo)
    lo.location = loc
    lo.rotation_euler = (Vector((0, 0, 0.1)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()

cam_o = sc.camera
if cam_o is None:
    cd = bpy.data.cameras.new("HairCam"); cd.lens = 50.0
    cam_o = bpy.data.objects.new("HairCam", cd); sc.collection.objects.link(cam_o); sc.camera = cam_o

def _shot(yaw, path):
    rad = math.radians(yaw)
    cam_o.location = (3.55 * math.sin(rad), -3.55 * math.cos(rad), 0.12)
    cam_o.rotation_euler = (Vector((0, 0, 0.08)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()
    sc.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)

_shot(0.0, {str((shots_dir / "Front.png"))!r})
_shot(32.0, {str((shots_dir / "3Q.png"))!r})
_shot(90.0, {str((shots_dir / "Side.png"))!r})
_shot(180.0, {str((shots_dir / "Back.png"))!r})

# JawOpen test with Hair attached
if skin_o.data.shape_keys and "JawOpen" in skin_o.data.shape_keys.key_blocks:
    skin_o.data.shape_keys.key_blocks["JawOpen"].value = 1.0
_shot(18.0, {str((shots_dir / "JawOpen.png"))!r})

Path({str(stats_json)!r}).write_text(json.dumps({{
    "scale": round(scale, 4),
    "hair_faces": len(hair_o.data.polygons),
    "color_attr": col_attr_name,
    "out_blend": {str(out_blend)!r},
    "out_glb": {str(out_glb)!r},
}}, indent=2), encoding="utf-8")
"""
    spy = tmp / "asm.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )

    shots = ["Front", "3Q", "Side", "Back", "JawOpen"]
    strip = Image.new("RGB", (len(shots) * 256, 256), (18, 20, 24))
    draw = ImageDraw.Draw(strip)
    for i, nm in enumerate(shots):
        im = Image.open(shots_dir / f"{nm}.png").convert("RGB")
        strip.paste(im, (i * 256, 0))
        draw.rectangle([i * 256 + 4, 4, i * 256 + 150, 22], fill=(0, 0, 0))
        draw.text((i * 256 + 8, 6), nm, fill=(240, 240, 240))
    strip.save(audit_png)
    st = json.loads(stats_json.read_text(encoding="utf-8"))
    st["audit_png"] = str(audit_png)
    st["glb_bytes"] = int(out_glb.stat().st_size) if out_glb.exists() else 0
    return st


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--head-blend", type=Path, required=True)
    ap.add_argument("--hair-glb", type=Path, required=True)
    ap.add_argument("--landmarks-json", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--stem", type=str, default="tatsumaki_with_hair")
    args = ap.parse_args()
    st = assemble_head_with_hair(args.head_blend, args.hair_glb, args.landmarks_json, args.out_dir, args.stem)
    print(json.dumps(st, indent=2))


if __name__ == "__main__":
    main()
