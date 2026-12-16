"""Blender 5.2 Anime Texture & Procedural Face SDF Cel-Shader Application, Final GLB Export & Verification."""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
from pathlib import Path
from typing import Dict

from PIL import Image, ImageDraw

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())


def apply_textures_and_render_blender(
    rigged_blend_path: Path,
    tex_info: Dict,
    out_dir: Path,
    stem: str,
) -> Dict:
    """Bind Skin Albedo + Face SDF + Eye/Brow materials onto rigged.blend, export final GLB, and render SDF light sweep."""
    out_dir.mkdir(parents=True, exist_ok=True)
    out_blend = (out_dir / f"{stem}_final.blend").resolve()
    out_glb = (out_dir / f"{stem}_final.glb").resolve()
    shots_dir = (out_dir / "shots").resolve()
    shots_dir.mkdir(parents=True, exist_ok=True)
    stats_json = (out_dir / f"{stem}_tex_stats.json").resolve()

    skin_albedo = Path(tex_info["skin_albedo_png"]).resolve()
    face_sdf = Path(tex_info["face_sdf_png"]).resolve()
    eye_albedo = Path(tex_info["eye_albedo_png"]).resolve()
    brow_col = list(tex_info.get("brow_col", [0.12, 0.36, 0.24])) + [1.0]

    tmp = Path(tempfile.mkdtemp(prefix="th_tex_"))
    bscript = f"""
import bpy, json, math
from pathlib import Path
from mathutils import Vector

bpy.ops.wm.open_mainfile(filepath={str(rigged_blend_path.resolve())!r})
sc = bpy.context.scene

img_skin = bpy.data.images.load({str(skin_albedo)!r})
img_skin.colorspace_settings.name = "sRGB"
img_sdf = bpy.data.images.load({str(face_sdf)!r})
img_sdf.colorspace_settings.name = "Non-Color"
img_eye = bpy.data.images.load({str(eye_albedo)!r})
img_eye.colorspace_settings.name = "sRGB"

# 1) Build clean matte PBR Skin material for glTF export & Front/3Q views
skin_o = bpy.data.objects.get("Skin")
skin_mat_pbr = bpy.data.materials.new("Skin_PBR_Anime")
skin_mat_pbr.use_nodes = True
nt = skin_mat_pbr.node_tree
nt.nodes.clear()
out_n = nt.nodes.new("ShaderNodeOutputMaterial")
bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
bsdf.inputs["Roughness"].default_value = 0.85
if "Specular IOR Level" in bsdf.inputs:
    bsdf.inputs["Specular IOR Level"].default_value = 0.08
tex_n = nt.nodes.new("ShaderNodeTexImage")
tex_n.image = img_skin
tc_n = nt.nodes.new("ShaderNodeTexCoord")
nt.links.new(tc_n.outputs["UV"], tex_n.inputs["Vector"])
nt.links.new(tex_n.outputs["Color"], bsdf.inputs["Base Color"])
nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])

if skin_o is not None:
    skin_o.data.materials.clear()
    skin_o.data.materials.append(skin_mat_pbr)

# Optional secondary parts if present
for ename in ("Eye_L", "Eye_R"):
    eo = bpy.data.objects.get(ename)
    if eo is None:
        continue
    emat = bpy.data.materials.new(ename + "_Mat")
    emat.use_nodes = True
    ent = emat.node_tree
    ebs = ent.nodes["Principled BSDF"]
    ebs.inputs["Roughness"].default_value = 0.15
    etex = ent.nodes.new("ShaderNodeTexImage")
    etex.image = img_eye
    etc = ent.nodes.new("ShaderNodeTexCoord")
    ent.links.new(etc.outputs["UV"], etex.inputs["Vector"])
    ent.links.new(etex.outputs["Color"], ebs.inputs["Base Color"])
    eo.data.materials.clear()
    eo.data.materials.append(emat)

bro = bpy.data.objects.get("Brow_Lash")
if bro is not None:
    bmat = bpy.data.materials.new("Brow_Anime_Mat")
    bmat.use_nodes = True
    bbs = bmat.node_tree.nodes["Principled BSDF"]
    bbs.inputs["Base Color"].default_value = {brow_col!r}
    bbs.inputs["Roughness"].default_value = 0.70
    bro.data.materials.clear()
    bro.data.materials.append(bmat)

# Keep Face SDF packed in the .blend file as an asset image
img_skin.pack()
img_sdf.pack()
img_eye.pack()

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

# Setup clean studio render lighting for PBR Front & 3/4
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 16
sc.render.resolution_x = 256
sc.render.resolution_y = 256
sc.render.image_settings.file_format = "PNG"
if not sc.world:
    w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
sc.world.use_nodes = True
sc.world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
for nm in [x.name for x in bpy.data.objects if x.type == "LIGHT"]:
    bpy.data.objects.remove(bpy.data.objects[nm], do_unlink=True)
for nm, loc, en in [("Key", (-1.5, -2.8, 1.6), 190.0), ("Fill", (1.8, -2.5, 0.8), 140.0), ("Rim", (0.0, 2.5, 1.6), 110.0)]:
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.4
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0,0,0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()

cam_o = bpy.data.objects.get("RigCam")
if cam_o is None:
    cd = bpy.data.cameras.new("TexCam"); cd.lens = 54.0
    cam_o = bpy.data.objects.new("TexCam", cd); sc.collection.objects.link(cam_o)
sc.camera = cam_o

def _render_cam(yaw_deg, path):
    rad = math.radians(yaw_deg)
    cam_o.location = (3.0 * math.sin(rad), -3.0 * math.cos(rad), 0.04)
    cam_o.rotation_euler = (Vector((0,0,0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()
    sc.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)

_render_cam(0.0, {str((shots_dir / "final_front.png"))!r})
_render_cam(28.0, {str((shots_dir / "final_3q.png"))!r})

# 2) Build Anime Face SDF Cel-Shader (Hoyoverse/ZZZ style emission shader driven by Azimuth Light Param)
sdf_mat = bpy.data.materials.new("Skin_FaceSDF_Toon")
sdf_mat.use_nodes = True
snt = sdf_mat.node_tree
snt.nodes.clear()
s_out = snt.nodes.new("ShaderNodeOutputMaterial")
s_em = snt.nodes.new("ShaderNodeEmission")
s_tc = snt.nodes.new("ShaderNodeTexCoord")

t_alb = snt.nodes.new("ShaderNodeTexImage"); t_alb.image = img_skin
t_sdf = snt.nodes.new("ShaderNodeTexImage"); t_sdf.image = img_sdf

# Shadow color = skin_albedo * warm peach cel-shadow tint (0.84, 0.72, 0.70)
mix_sh_tint = snt.nodes.new("ShaderNodeMix")
mix_sh_tint.data_type = "RGBA"
mix_sh_tint.blend_type = "MULTIPLY"
mix_sh_tint.inputs["Factor"].default_value = 1.0
mix_sh_tint.inputs["B"].default_value = (0.85, 0.72, 0.70, 1.0)

# Threshold driver node (Value) + Invert node (1 - sdf for right-side lighting)
val_side = snt.nodes.new("ShaderNodeValue")   # 0.0 = left (+X) light, 1.0 = right (-X) light, 0.5 = front lit
val_side.outputs[0].default_value = 0.0
val_thr = snt.nodes.new("ShaderNodeValue")
val_thr.outputs[0].default_value = 0.58

# Compute flipped_sdf = 1 - sdf, pick via mix(val_side, sdf, flipped_sdf)
m_inv = snt.nodes.new("ShaderNodeMath"); m_inv.operation = "SUBTRACT"; m_inv.inputs[0].default_value = 1.0
mix_dir = snt.nodes.new("ShaderNodeMix"); mix_dir.data_type = "FLOAT"
snt.links.new(val_side.outputs[0], mix_dir.inputs["Factor"])
snt.links.new(t_sdf.outputs["Color"], m_inv.inputs[1])
snt.links.new(t_sdf.outputs["Color"], mix_dir.inputs["A"])
snt.links.new(m_inv.outputs[0], mix_dir.inputs["B"])

# Soft smoothstep cel boundary over [thr - 0.04, thr + 0.04] using Map Range
mr = snt.nodes.new("ShaderNodeMapRange")
mr.interpolation_type = "SMOOTHSTEP"
mr.clamp = True
m_lo = snt.nodes.new("ShaderNodeMath"); m_lo.operation = "SUBTRACT"; m_lo.inputs[1].default_value = 0.035
m_hi = snt.nodes.new("ShaderNodeMath"); m_hi.operation = "ADD"; m_hi.inputs[1].default_value = 0.035
snt.links.new(val_thr.outputs[0], m_lo.inputs[0])
snt.links.new(val_thr.outputs[0], m_hi.inputs[0])
snt.links.new(mix_dir.outputs["Result"], mr.inputs["Value"])
snt.links.new(m_lo.outputs[0], mr.inputs["From Min"])
snt.links.new(m_hi.outputs[0], mr.inputs["From Max"])
mr.inputs["To Min"].default_value = 1.0   # sdf < thr => LIT (1.0)
mr.inputs["To Max"].default_value = 0.0   # sdf > thr => SHADOW (0.0)

mix_cel = snt.nodes.new("ShaderNodeMix")
mix_cel.data_type = "RGBA"
mix_cel.blend_type = "MIX"

snt.links.new(s_tc.outputs["UV"], t_alb.inputs["Vector"])
snt.links.new(s_tc.outputs["UV"], t_sdf.inputs["Vector"])
snt.links.new(t_alb.outputs["Color"], mix_sh_tint.inputs["A"])
snt.links.new(mr.outputs["Result"], mix_cel.inputs["Factor"])
snt.links.new(mix_sh_tint.outputs["Result"], mix_cel.inputs["A"])
snt.links.new(t_alb.outputs["Color"], mix_cel.inputs["B"])
snt.links.new(mix_cel.outputs["Result"], s_em.inputs["Color"])
s_em.inputs["Strength"].default_value = 1.0
snt.links.new(s_em.outputs["Emission"], s_out.inputs["Surface"])

if skin_o is not None:
    skin_o.data.materials.clear()
    skin_o.data.materials.append(sdf_mat)

# Render SDF Light +45 deg (left side lit) and -45 deg (right side lit)
val_side.outputs[0].default_value = 0.0
val_thr.outputs[0].default_value = 0.56
_render_cam(0.0, {str((shots_dir / "sdf_light_L45.png"))!r})

val_side.outputs[0].default_value = 1.0
val_thr.outputs[0].default_value = 0.56
_render_cam(0.0, {str((shots_dir / "sdf_light_R45.png"))!r})

stats = {{
    "final_blend": {str(out_blend)!r},
    "final_glb": {str(out_glb)!r},
    "final_front_png": {str((shots_dir / "final_front.png"))!r},
    "final_3q_png": {str((shots_dir / "final_3q.png"))!r},
    "sdf_L45_png": {str((shots_dir / "sdf_light_L45.png"))!r},
    "sdf_R45_png": {str((shots_dir / "sdf_light_R45.png"))!r},
}}
Path({str(stats_json)!r}).write_text(json.dumps(stats, indent=2), encoding="utf-8")
"""
    spy = tmp / "apply_tex.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )

    stats = json.loads(stats_json.read_text(encoding="utf-8"))
    stats["final_glb_bytes"] = int(out_glb.stat().st_size) if out_glb.exists() else 0

    # Render a clean 1x4 Texture & SDF preview strip
    strip_p = out_dir / f"{stem}_texture_strip.png"
    tiles = [
        ("Textured Front", stats["final_front_png"]),
        ("Textured 3/4", stats["final_3q_png"]),
        ("SDF Cel +45", stats["sdf_L45_png"]),
        ("SDF Cel -45", stats["sdf_R45_png"]),
    ]
    strip = Image.new("RGB", (len(tiles) * 256, 256), (18, 20, 24))
    draw = ImageDraw.Draw(strip)
    for ci, (lbl, ip) in enumerate(tiles):
        im = Image.open(ip).convert("RGB")
        strip.paste(im, (ci * 256, 0))
        draw.rectangle([ci * 256 + 4, 4, ci * 256 + 170, 22], fill=(0, 0, 0))
        draw.text((ci * 256 + 8, 6), lbl, fill=(240, 240, 240))
    strip.save(strip_p)
    stats["texture_strip_png"] = str(strip_p.resolve())
    return stats
