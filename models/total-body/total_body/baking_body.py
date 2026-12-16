"""Headless Blender 5.2 Cycles dual-track NPR/PBR baking and review_sheet.py verification for TotalBody."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import numpy as np
from PIL import Image

from total_body.retopo_body import BodyRetopoResult
from total_body.sculpt_ingest import IngestedBodySculpt
from total_core.uv_unwrap import BLENDER

REVIEW_SHEET_PY = Path(r"C:\Users\klklp\.pi\agent\skills\game-asset-pipeline\shared\review_sheet.py")


def bake_body_maps(
    out_dir: Path,
    sculpt: IngestedBodySculpt,
    retopo: BodyRetopoResult,
    uv_corners: np.ndarray,
    *,
    material_track: str = "npr_anime",
    tex_res: int = 2048,
    blender_bin: str | Path = BLENDER,
) -> dict[str, Any]:
    """Bakes high->low body textures via headless Cycles and validates them with review_sheet.py."""
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = out_dir / "_bake_work"
    work_dir.mkdir(parents=True, exist_ok=True)

    # Harmonize dermal albedo with mated TotalHead Skin.png median RGB when present.
    if sculpt.mate_skin_median_rgb is not None:
        base_rgb = list(sculpt.mate_skin_median_rgb)
    elif material_track == "npr_anime":
        base_rgb = [0.955, 0.855, 0.805]
    else:
        base_rgb = [0.785, 0.615, 0.525]

    bake_npz = work_dir / "bake_input.npz"
    np.savez(
        bake_npz,
        hp_v=sculpt.hp_v.astype(np.float64),
        hp_tri=sculpt.hp_tri.astype(np.int32),
        lp_v=retopo.v.astype(np.float64),
        lp_f=retopo.f.astype(np.int32),
        lp_uv=uv_corners.astype(np.float32),
        base_rgb=np.asarray(base_rgb, dtype=np.float64),
        body_height=np.float64(sculpt.body_height_m),
    )

    worker = r'''
import json, sys
from pathlib import Path
import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1 :]
inp_npz = Path(argv[0])
out_dir = Path(argv[1])
track = argv[2]
tex_res = int(argv[3])

data = np.load(inp_npz)
hp_v = data["hp_v"]
hp_tri = data["hp_tri"]
lp_v = data["lp_v"]
lp_f = data["lp_f"]
lp_uv = data["lp_uv"]
base_rgb = data["base_rgb"].tolist()
body_h = float(data["body_height"])

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 16
scene.cycles.use_adaptive_sampling = False
scene.cycles.use_denoising = False
scene.view_settings.view_transform = "Standard"
scene.view_settings.look = "None"
scene.render.bake.use_selected_to_active = True
scene.render.bake.cage_extrusion = 0.018
scene.render.bake.max_ray_distance = 0.045
scene.render.bake.margin = 16
scene.render.bake.margin_type = "EXTEND"

hp_me = bpy.data.meshes.new("HP_Body")
hp_me.from_pydata(hp_v.tolist(), [], hp_tri.tolist())
hp_me.update()
hp_me.polygons.foreach_set("use_smooth", np.ones(len(hp_tri), dtype=bool))
hp_obj = bpy.data.objects.new("HP_Body", hp_me)
bpy.context.collection.objects.link(hp_obj)

hp_mat = bpy.data.materials.new("HP_AnatomicalSkin")
hp_mat.use_nodes = True
nt = hp_mat.node_tree
nt.nodes.clear()

out_node = nt.nodes.new("ShaderNodeOutputMaterial")
bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
bsdf.inputs["Metallic"].default_value = 0.0
nt.links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])

geom = nt.nodes.new("ShaderNodeNewGeometry")
sep_xyz = nt.nodes.new("ShaderNodeSeparateXYZ")
nt.links.new(geom.outputs["Position"], sep_xyz.inputs["Vector"])

ramp_pt = nt.nodes.new("ShaderNodeValToRGB")
ramp_pt.color_ramp.elements[0].position = 0.44
ramp_pt.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
ramp_pt.color_ramp.elements[1].position = 0.56
ramp_pt.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
nt.links.new(geom.outputs["Pointiness"], ramp_pt.inputs["Fac"])

noise_dermal = nt.nodes.new("ShaderNodeTexNoise")
noise_dermal.inputs["Scale"].default_value = 42.0 if track == "pbr_realistic" else 16.0
noise_dermal.inputs["Detail"].default_value = 6.0 if track == "pbr_realistic" else 3.0
noise_dermal.inputs["Roughness"].default_value = 0.55
nt.links.new(geom.outputs["Position"], noise_dermal.inputs["Vector"])

z_div = nt.nodes.new("ShaderNodeMath")
z_div.operation = "DIVIDE"
z_div.inputs[1].default_value = max(body_h, 1.0)
nt.links.new(sep_xyz.outputs["Z"], z_div.inputs[0])

warm_tint = [max(0.0, base_rgb[0] * 0.94), max(0.0, base_rgb[1] * 0.80), max(0.0, base_rgb[2] * 0.78), 1.0]
cool_hi = [min(1.0, base_rgb[0] * 1.03), min(1.0, base_rgb[1] * 1.02), min(1.0, base_rgb[2] * 1.01), 1.0]
mix_cav = nt.nodes.new("ShaderNodeMix")
mix_cav.data_type = "RGBA"
mix_cav.inputs["A"].default_value = warm_tint
mix_cav.inputs["B"].default_value = cool_hi
nt.links.new(ramp_pt.outputs["Color"], mix_cav.inputs["Factor"])

mix_grad = nt.nodes.new("ShaderNodeMix")
mix_grad.data_type = "RGBA"
mix_grad.inputs["Factor"].default_value = 0.16 if track == "npr_anime" else 0.24
mix_grad.inputs["B"].default_value = [max(0.0, base_rgb[0] * 0.88), max(0.0, base_rgb[1] * 0.74), max(0.0, base_rgb[2] * 0.73), 1.0]
nt.links.new(mix_cav.outputs["Result"], mix_grad.inputs["A"])

mix_noise = nt.nodes.new("ShaderNodeMix")
mix_noise.data_type = "RGBA"
mix_noise.inputs["Factor"].default_value = 0.08 if track == "npr_anime" else 0.14
nt.links.new(mix_grad.outputs["Result"], mix_noise.inputs["A"])
nt.links.new(noise_dermal.outputs["Color"], mix_noise.inputs["B"])
nt.links.new(mix_noise.outputs["Result"], bsdf.inputs["Base Color"])

map_r = nt.nodes.new("ShaderNodeMapRange")
map_r.inputs["From Min"].default_value = 0.25
map_r.inputs["From Max"].default_value = 0.78
map_r.inputs["To Min"].default_value = 0.36 if track == "pbr_realistic" else 0.45
map_r.inputs["To Max"].default_value = 0.62 if track == "pbr_realistic" else 0.68
nt.links.new(noise_dermal.outputs["Fac"], map_r.inputs["Value"])
nt.links.new(map_r.outputs["Result"], bsdf.inputs["Roughness"])

bump = nt.nodes.new("ShaderNodeBump")
bump.inputs["Strength"].default_value = 0.12 if track == "pbr_realistic" else 0.05
bump.inputs["Distance"].default_value = 0.0018
nt.links.new(noise_dermal.outputs["Fac"], bump.inputs["Height"])
nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
hp_me.materials.append(hp_mat)

lp_me = bpy.data.meshes.new("LP_Body")
lp_me.from_pydata(lp_v.tolist(), [], lp_f.tolist())
lp_me.update()
lp_me.polygons.foreach_set("use_smooth", np.ones(len(lp_f), dtype=bool))
uv_layer = lp_me.uv_layers.new(name="UVMap")
uv_layer.data.foreach_set("uv", np.ascontiguousarray(lp_uv, dtype=np.float32).ravel())
lp_me.uv_layers.active = uv_layer
lp_obj = bpy.data.objects.new("LP_Body", lp_me)
bpy.context.collection.objects.link(lp_obj)

lp_mat = bpy.data.materials.new("LP_BakeTarget")
lp_mat.use_nodes = True
lnt = lp_mat.node_tree
img_node = lnt.nodes.new("ShaderNodeTexImage")
lnt.nodes.active = img_node
lp_me.materials.append(lp_mat)

def _bake_pass(bake_type: str, filename: str, *, non_color: bool = False, pass_filter: set | None = None):
    img = bpy.data.images.new(filename, width=tex_res, height=tex_res, alpha=False, float_buffer=False)
    img.colorspace_settings.name = "Non-Color" if non_color else "sRGB"
    img_node.image = img
    lnt.nodes.active = img_node
    bpy.ops.object.select_all(action="DESELECT")
    hp_obj.select_set(True)
    lp_obj.select_set(True)
    bpy.context.view_layer.objects.active = lp_obj
    kwargs = {"type": bake_type}
    if pass_filter is not None:
        kwargs["pass_filter"] = pass_filter
    bpy.ops.object.bake(**kwargs)
    img.filepath_raw = str(out_dir / filename)
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)

_bake_pass("DIFFUSE", "BaseColor.png", non_color=False, pass_filter={"COLOR"})
_bake_pass("NORMAL", "Normal.png", non_color=True)
_bake_pass("AO", "AO.png", non_color=True)
_bake_pass("ROUGHNESS", "Roughness.png", non_color=True)
'''
    script_path = work_dir / "_bake_worker.py"
    script_path.write_text(worker, encoding="utf-8")
    env = dict(
        os.environ,
        BLENDER_USER_RESOURCES=str(work_dir / "blender_cpu"),
        BLENDER_USER_EXTENSIONS=str(work_dir / "blender_cpu/extensions"),
    )
    cmd = [
        str(blender_bin),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "-t",
        "4",
        "--python-exit-code",
        "1",
        "-P",
        str(script_path),
        "--",
        str(bake_npz),
        str(out_dir),
        material_track,
        str(int(tex_res)),
    ]
    with (work_dir / "bake.log").open("w", encoding="utf-8") as log:
        subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)

    ao_arr = np.asarray(Image.open(out_dir / "AO.png").convert("L"), dtype=np.float32) / 255.0
    rough_arr = np.asarray(Image.open(out_dir / "Roughness.png").convert("L"), dtype=np.float32) / 255.0

    if material_track == "pbr_realistic":
        (out_dir / "ILM_Mask_Map.png").unlink(missing_ok=True)
        # ORM packing: R=AO, G=Roughness, B=Metallic (0 for dielectric skin).
        metal_arr = np.zeros_like(ao_arr, dtype=np.uint8)
        Image.fromarray(metal_arr, mode="L").save(out_dir / "Metallic.png")
        orm_rgb = np.stack(
            [
                np.clip(np.rint(ao_arr * 255.0), 0, 255).astype(np.uint8),
                np.clip(np.rint(rough_arr * 255.0), 0, 255).astype(np.uint8),
                metal_arr,
            ],
            axis=-1,
        )
        Image.fromarray(orm_rgb, mode="RGB").save(out_dir / "ORM.png")
    else:
        (out_dir / "ORM.png").unlink(missing_ok=True)
        (out_dir / "Metallic.png").unlink(missing_ok=True)
        # ILM_Mask_Map: R=cel shadow weight from AO cavity, G=specular/rim mask from smoothness, B=line/crevice accent.
        ilm_r = np.clip(np.rint((0.35 + 0.65 * ao_arr) * 255.0), 0, 255).astype(np.uint8)
        ilm_g = np.clip(np.rint(np.clip(1.0 - rough_arr, 0.0, 1.0) * 255.0), 0, 255).astype(np.uint8)
        ilm_b = np.clip(np.rint(np.clip((1.0 - ao_arr) * 1.4, 0.0, 1.0) * 255.0), 0, 255).astype(np.uint8)
        Image.fromarray(np.stack([ilm_r, ilm_g, ilm_b], axis=-1), mode="RGB").save(out_dir / "ILM_Mask_Map.png")

    profile = "char-anime" if material_track == "npr_anime" else "char-realistic"
    rs_cmd = [
        sys.executable,
        str(REVIEW_SHEET_PY),
        "--check-pbr-maps",
        "--profile",
        profile,
        "--basecolor",
        str(out_dir / "BaseColor.png"),
        "--normal",
        str(out_dir / "Normal.png"),
        "--ao",
        str(out_dir / "AO.png"),
    ]
    if material_track == "npr_anime":
        rs_cmd.extend(["--ilm", str(out_dir / "ILM_Mask_Map.png")])
    else:
        rs_cmd.extend(["--orm", str(out_dir / "ORM.png"), "--roughness", str(out_dir / "Roughness.png")])

    rs_proc = subprocess.run(rs_cmd, capture_output=True, text=True)
    rs_out = rs_proc.stdout.strip()
    try:
        rs_json = json.loads(rs_out)
    except json.JSONDecodeError:
        rs_json = {"pass": rs_proc.returncode == 0, "raw_stdout": rs_out, "raw_stderr": rs_proc.stderr.strip()}

    textures = {
        "BaseColor.png": "sRGB",
        "Normal.png": "Non-Color",
        "AO.png": "Non-Color",
    }
    if material_track == "npr_anime":
        textures["ILM_Mask_Map.png"] = "Non-Color"
    else:
        textures["Roughness.png"] = "Non-Color"
        textures["Metallic.png"] = "Non-Color"
        textures["ORM.png"] = "Non-Color"

    return {
        "material_track": material_track,
        "profile": profile,
        "tex_res": int(tex_res),
        "textures": textures,
        "review_sheet_pass": bool(rs_proc.returncode == 0 and rs_json.get("pass", False)),
        "review_sheet": rs_json,
    }
