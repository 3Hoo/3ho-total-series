"""Runs INSIDE Unreal Engine 5.9 (UnrealEditor-Cmd.exe -d3d12 -RenderOffScreen -ExecutePythonScript=...).

Imports TotalHead head.glb via Interchange with:
  - TotalHeadMorphRestorePipeline restoring canonical 18-channel morph names before factory merge
    (defeating UE 5.9 GLTFAsset::GenerateNames duplicate morph-name wipe across multi-mesh GLBs)
  - recompute_normals=False (preserving anime ellipsoid CUSTOM_NORMAL), use_full_precision_uvs=True,
    morph_threshold_position=0.0001
  - FaceSDF_Map & ILM_Mask_Map forced to sRGB=False and TC_Masks
Authors M_TotalHead_Skin_NPR (MSM_Unlit + FaceSDF_Map R/G + ILM), M_TotalHead_Organ_NPR,
M_TotalHead_Hair_NPR (two-sided + CustomStencil=2), and depth-bounded front-only bangs-over-brow
material, then captures all azimuth, 18-channel morph, and hair/head-turn D3D12 tiles.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import sys
import urllib.request

import unreal

JOB_CFG_PATH = Path((os.environ.get("TOTAL_HEAD_UE59_JOB") or sys.argv[1]).strip('"'))
JOB = json.loads(JOB_CFG_PATH.read_text(encoding="utf-8"))
GLB_MORPH_MAP: dict[str, str] = JOB["glb_morph_map"]
_RESTORED_MORPH_NODES = [0]


@unreal.uclass()
class TotalHeadMorphRestorePipeline(unreal.InterchangePipelineBase):
    """Restores canonical glTF targetNames on InterchangeMeshNode morph targets before factory merge."""

    @unreal.ufunction(override=True)
    def scripted_execute_pipeline(self, base_node_container, source_datas, content_base_path):
        try:
            uids = base_node_container.get_nodes(unreal.InterchangeMeshNode)
        except Exception:
            uids = []
        restored = 0
        for uid in uids:
            node = base_node_container.get_node(uid)
            if node is None:
                continue
            try:
                if not node.is_morph_target():
                    continue
                key_str = None
                try:
                    raw_attr = node.get_string_attribute("PayLoadKey")
                    if raw_attr:
                        key_str = str(raw_attr)
                except Exception:
                    pass
                if not key_str or key_str not in GLB_MORPH_MAP:
                    m_uid = re.search(r"_(\d+)_(\d+)_MorphTarget$", str(uid))
                    if m_uid:
                        key_str = f"{int(m_uid.group(1))}:{int(m_uid.group(2))}"
                if key_str in GLB_MORPH_MAP:
                    target_name = GLB_MORPH_MAP[key_str]
                    node.set_morph_target_name(target_name)
                    node.set_display_label(target_name)
                    if "Blink" in target_name:
                        unreal.log(f"[TotalHeadUE59] restore uid={uid} key={key_str} -> {target_name}")
                    restored += 1
            except Exception as exc:
                unreal.log_warning(f"[TotalHeadUE59] Morph restore skip {uid}: {exc}")
        _RESTORED_MORPH_NODES[0] = restored
        unreal.log(f"[TotalHeadUE59] TotalHeadMorphRestorePipeline restored {restored} morph target nodes")


def _probe_mcp_in_process(url: str) -> dict:
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "total_head_worker", "version": "1.0"},
                    },
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            body = resp.read().decode("utf-8", errors="replace").strip()
            if body.startswith("data:"):
                lines = [ln[5:].strip() for ln in body.splitlines() if ln.startswith("data:")]
                body = lines[-1] if lines else "{}"
            doc = json.loads(body) if body else {}
            return {"reachable": True, "url": url, "server_info": doc.get("result", {}).get("serverInfo")}
    except Exception as exc:
        return {"reachable": False, "url": url, "error": str(exc)}


def _import_texture(png_path: Path, dest_path: str, asset_name: str, *, srgb: bool, masks: bool = False):
    task = unreal.AssetImportTask()
    task.filename = str(png_path)
    task.destination_path = dest_path
    task.destination_name = asset_name
    task.replace_existing = True
    task.automated = True
    task.save = True
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    tex = unreal.EditorAssetLibrary.load_asset(f"{dest_path}/{asset_name}")
    if tex is None:
        raise RuntimeError(f"Failed to import texture {png_path} -> {dest_path}/{asset_name}")
    tex.set_editor_property("srgb", bool(srgb))
    if masks:
        tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_MASKS)
        tex.set_editor_property("mip_gen_settings", unreal.TextureMipGenSettings.TMGS_NO_MIPMAPS)
    else:
        tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
    unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    return tex


def _import_glb_skeletal_mesh(glb_path: Path, dest_path: str):
    if unreal.EditorAssetLibrary.does_directory_exist(dest_path):
        unreal.EditorAssetLibrary.delete_directory(dest_path)

    source_data = unreal.InterchangeManager.create_source_data(str(glb_path))
    mgr = unreal.InterchangeManager.get_interchange_manager_scripted()

    restore_pipe = TotalHeadMorphRestorePipeline()
    generic_pipe = unreal.InterchangeGenericAssetsPipeline()
    generic_pipe.use_source_name_for_asset = True

    common = generic_pipe.common_meshes_properties
    common.recompute_normals = False
    common.recompute_tangents = False
    common.use_full_precision_u_vs = True
    common.keep_sections_separate = True

    mesh_p = generic_pipe.mesh_pipeline
    mesh_p.import_skeletal_meshes = True
    mesh_p.import_static_meshes = False
    mesh_p.combine_skeletal_meshes_behavior = unreal.InterchangeCombineSkeletalMeshesBehavior.BY_SKELETON
    mesh_p.import_morph_targets = True
    mesh_p.merge_morph_targets_with_same_name = True
    mesh_p.use_high_precision_skin_weights = True
    mesh_p.morph_threshold_position = 0.0001
    mesh_p.create_physics_asset = False

    params = unreal.ImportAssetParameters()
    params.is_automated = True
    params.replace_existing = True
    params.override_pipelines = [
        unreal.SoftObjectPath(restore_pipe.get_path_name()),
        unreal.SoftObjectPath(generic_pipe.get_path_name()),
    ]

    ok = mgr.import_asset(dest_path, source_data, params)
    if not ok:
        raise RuntimeError(f"Interchange import_asset returned False for {glb_path}")

    assets = unreal.EditorAssetLibrary.list_assets(dest_path, recursive=True)
    skel_meshes = []
    for a_path in assets:
        obj = unreal.EditorAssetLibrary.load_asset(a_path)
        if isinstance(obj, unreal.SkeletalMesh):
            skel_meshes.append(obj)
    if not skel_meshes:
        raise RuntimeError(f"No USkeletalMesh found under {dest_path} (assets={assets})")
    sm = skel_meshes[0]
    build_opts = unreal.SkeletalMeshEditorSubsystem.get_lod_build_settings(sm, 0)
    recompute_actual = bool(build_opts.get_editor_property("recompute_normals"))
    return sm, int(_RESTORED_MORPH_NODES[0]), recompute_actual


def _make_material(pkg_path: str, name: str):
    full = f"{pkg_path}/{name}"
    if unreal.EditorAssetLibrary.does_asset_exist(full):
        unreal.EditorAssetLibrary.delete_asset(full)
    factory = unreal.MaterialFactoryNew()
    mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, pkg_path, unreal.Material, factory)
    mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    mat.set_editor_property("used_with_skeletal_mesh", True)
    mat.set_editor_property("used_with_morph_targets", True)
    return mat


def _build_skin_npr_material(pkg_path: str, tex_skin, tex_sdf, tex_ilm):
    mel = unreal.MaterialEditingLibrary
    mat = _make_material(pkg_path, "M_TotalHead_Skin_NPR")
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)

    uv1 = mel.create_material_expression(mat, unreal.MaterialExpressionTextureCoordinate, -900, 0)
    uv1.set_editor_property("coordinate_index", 1)

    t_base = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -600, -240)
    t_base.texture = tex_skin
    mel.connect_material_expressions(uv1, "", t_base, "UVs")

    t_sdf = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -600, 20)
    t_sdf.texture = tex_sdf
    t_sdf.sampler_type = unreal.MaterialSamplerType.SAMPLERTYPE_MASKS
    mel.connect_material_expressions(uv1, "", t_sdf, "UVs")

    t_ilm = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -600, 280)
    t_ilm.texture = tex_ilm
    t_ilm.sampler_type = unreal.MaterialSamplerType.SAMPLERTYPE_MASKS
    mel.connect_material_expressions(uv1, "", t_ilm, "UVs")

    az_param = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -600, 520)
    az_param.set_editor_property("parameter_name", "LightAzimuthDeg")
    az_param.set_editor_property("default_value", 38.0)

    custom = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, -200, 80)
    custom.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    custom.set_editor_property(
        "code",
        "\n".join(
            [
                "float thresh = (AzimuthDeg < 0.0) ? SDF.g : SDF.r;",
                "float edge = thresh - abs(AzimuthDeg) / 180.0;",
                "float lit = smoothstep(-0.025, 0.025, edge);",
                "float shadowMask = ILM.r * (1.0 - lit);",
                "float3 tint = float3(0.62, 0.52, 0.64);",
                "return BaseColor * lerp(float3(1.0, 1.0, 1.0), tint, shadowMask);",
            ]
        ),
    )
    inputs = []
    for in_name in ("BaseColor", "SDF", "ILM", "AzimuthDeg"):
        ci = unreal.CustomInput()
        ci.set_editor_property("input_name", in_name)
        inputs.append(ci)
    custom.set_editor_property("inputs", inputs)

    mel.connect_material_expressions(t_base, "RGB", custom, "BaseColor")
    mel.connect_material_expressions(t_sdf, "RGB", custom, "SDF")
    mel.connect_material_expressions(t_ilm, "RGB", custom, "ILM")
    mel.connect_material_expressions(az_param, "", custom, "AzimuthDeg")
    mel.connect_material_property(custom, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)

    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def _build_unlit_texture_material(
    pkg_path: str,
    name: str,
    tex,
    *,
    masked: bool = False,
    two_sided: bool = False,
    hair_shade: bool = False,
):
    mel = unreal.MaterialEditingLibrary
    mat = _make_material(pkg_path, name)
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED if masked else unreal.BlendMode.BLEND_OPAQUE)
    mat.set_editor_property("two_sided", bool(two_sided))
    if masked:
        mat.set_editor_property("opacity_mask_clip_value", 0.5)

    uv1 = mel.create_material_expression(mat, unreal.MaterialExpressionTextureCoordinate, -700, 0)
    uv1.set_editor_property("coordinate_index", 1)

    t_samp = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, 0)
    t_samp.texture = tex
    mel.connect_material_expressions(uv1, "", t_samp, "UVs")

    if hair_shade:
        ts = mel.create_material_expression(mat, unreal.MaterialExpressionTwoSidedSign, -420, 260)
        custom = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, -140, 40)
        custom.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)
        custom.set_editor_property(
            "code",
            "float front = saturate(SideSign * 0.5 + 0.5);\nreturn BaseColor * lerp(0.84, 1.0, front);",
        )
        ci0, ci1 = unreal.CustomInput(), unreal.CustomInput()
        ci0.set_editor_property("input_name", "BaseColor")
        ci1.set_editor_property("input_name", "SideSign")
        custom.set_editor_property("inputs", [ci0, ci1])
        mel.connect_material_expressions(t_samp, "RGB", custom, "BaseColor")
        mel.connect_material_expressions(ts, "", custom, "SideSign")
        mel.connect_material_property(custom, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    else:
        mel.connect_material_property(t_samp, "RGB", unreal.MaterialProperty.MP_EMISSIVE_COLOR)

    if masked:
        mel.connect_material_property(t_samp, "A", unreal.MaterialProperty.MP_OPACITY_MASK)

    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def _build_brow_through_hair_material(pkg_path: str, tex_brow):
    """Depth-bounded front-only bangs-over-eyebrow translucent pass-through (zero back-of-head bleed)."""
    mel = unreal.MaterialEditingLibrary
    mat = _make_material(pkg_path, "M_TotalHead_BrowThroughHair_NPR")
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    mat.set_editor_property("two_sided", False)
    try:
        mat.set_editor_property("disable_depth_test", True)
    except Exception:
        pass

    uv1 = mel.create_material_expression(mat, unreal.MaterialExpressionTextureCoordinate, -780, 0)
    uv1.set_editor_property("coordinate_index", 1)

    t_samp = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -520, -80)
    t_samp.texture = tex_brow
    mel.connect_material_expressions(uv1, "", t_samp, "UVs")

    px_depth = mel.create_material_expression(mat, unreal.MaterialExpressionPixelDepth, -520, 180)
    n_ws = mel.create_material_expression(mat, unreal.MaterialExpressionVertexNormalWS, -520, 300)
    cam_vec = mel.create_material_expression(mat, unreal.MaterialExpressionCameraVectorWS, -520, 420)
    scene_tex = mel.create_material_expression(mat, unreal.MaterialExpressionSceneTexture, -520, 560)
    scene_tex.set_editor_property("scene_texture_id", unreal.SceneTextureId.PPI_CUSTOM_DEPTH)

    custom = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, -180, 220)
    custom.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT1)
    custom.set_editor_property(
        "code",
        "\n".join(
            [
                "float facing = step(0.15, dot(normalize(Nws), normalize(CamVec)));",
                "float dz = PxDepth - CustomDepthR.r;",
                "float behindBangs = step(0.05, dz) * step(dz, 6.0);",
                "return Alpha * facing * behindBangs * 0.45;",
            ]
        ),
    )
    in_names = ("Alpha", "PxDepth", "CustomDepthR", "Nws", "CamVec")
    c_ins = []
    for nm in in_names:
        ci = unreal.CustomInput()
        ci.set_editor_property("input_name", nm)
        c_ins.append(ci)
    custom.set_editor_property("inputs", c_ins)

    mel.connect_material_expressions(t_samp, "A", custom, "Alpha")
    mel.connect_material_expressions(px_depth, "", custom, "PxDepth")
    mel.connect_material_expressions(scene_tex, "Color", custom, "CustomDepthR")
    mel.connect_material_expressions(n_ws, "", custom, "Nws")
    mel.connect_material_expressions(cam_vec, "", custom, "CamVec")

    mel.connect_material_property(t_samp, "RGB", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    mel.connect_material_property(custom, "", unreal.MaterialProperty.MP_OPACITY)
    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def _build_empty_translucent_material(pkg_path: str):
    mel = unreal.MaterialEditingLibrary
    mat = _make_material(pkg_path, "M_TotalHead_Empty_Translucent")
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    zero = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -200, 0)
    zero.set_editor_property("r", 0.0)
    mel.connect_material_property(zero, "", unreal.MaterialProperty.MP_OPACITY)
    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def _capture_tile(world, cap_comp, rt, out_dir: Path, filename: str) -> Path:
    for cand in (out_dir / filename, out_dir / f"{filename}.png"):
        if cand.is_file():
            cand.unlink()
    cap_comp.capture_scene()
    cap_comp.capture_scene()
    unreal.RenderingLibrary.export_render_target(world, rt, str(out_dir), filename)
    out_p = out_dir / filename
    if not out_p.is_file() and (out_dir / f"{filename}.png").is_file():
        out_p = out_dir / f"{filename}.png"
    if not out_p.is_file():
        raise RuntimeError(f"Failed to export UE 5.9 render target tile {out_dir / filename}")
    return out_p


def _aim_camera(cap_actor, center, yaw_deg: float, pitch_deg: float, dist_cm: float) -> None:
    # UE coords after glTF import: +Z up, character faces +Y or -Y; inspect forward vector from mesh bounds
    yaw_r = math.radians(yaw_deg)
    pitch_r = math.radians(pitch_deg)
    horiz = dist_cm * math.cos(pitch_r)
    loc = unreal.Vector(
        center.x + horiz * math.sin(yaw_r),
        center.y + horiz * math.cos(yaw_r),
        center.z + dist_cm * math.sin(pitch_r),
    )
    rot = unreal.MathLibrary.find_look_at_rotation(loc, center)
    cap_actor.set_actor_location_and_rotation(loc, rot, False, True)


def main() -> None:
    asset_dir = Path(JOB["asset_dir"])
    glb_path = Path(JOB["glb_path"])
    tiles_dir = Path(JOB["tiles_dir"])
    tiles_dir.mkdir(parents=True, exist_ok=True)
    case_id = JOB["case_id"]
    has_hair = bool(JOB["has_hair"])
    expected_controls = list(JOB["expected_controls"])

    pkg_root = f"/Game/TotalHeadVerify/{case_id}"
    tex_root = f"{pkg_root}/Textures"
    mat_root = f"{pkg_root}/Materials"

    engine_version = unreal.SystemLibrary.get_engine_version()
    cmdline = unreal.SystemLibrary.get_command_line()
    null_rhi = "-nullrhi" in cmdline.lower()
    rhi_name = "D3D12" if "-d3d12" in cmdline.lower() or "-dx12" in cmdline.lower() else "DefaultRHI"
    mcp_probe = {"reachable": False, "note": "probed externally by parent process"}

    tex_skin = _import_texture(asset_dir / "Skin.png", tex_root, "T_Skin", srgb=True)
    tex_sdf = _import_texture(asset_dir / "FaceSDF_Map.png", tex_root, "T_FaceSDF_Map", srgb=False, masks=True)
    tex_ilm = _import_texture(asset_dir / "ILM_Mask_Map.png", tex_root, "T_ILM_Mask_Map", srgb=False, masks=True)
    tex_eye_l = _import_texture(asset_dir / "Eye_L.png", tex_root, "T_Eye_L", srgb=True)
    tex_eye_r = _import_texture(asset_dir / "Eye_R.png", tex_root, "T_Eye_R", srgb=True)
    tex_brow = _import_texture(asset_dir / "Eyebrow_Eyelash.png", tex_root, "T_Eyebrow_Eyelash", srgb=True)
    tex_oral = _import_texture(asset_dir / "Oral.png", tex_root, "T_Oral", srgb=True)
    tex_hair = _import_texture(asset_dir / "Hair.png", tex_root, "T_Hair", srgb=True) if has_hair else None

    tex_srgb_audit = {
        "Skin": bool(tex_skin.get_editor_property("srgb")),
        "FaceSDF_Map": bool(tex_sdf.get_editor_property("srgb")),
        "ILM_Mask_Map": bool(tex_ilm.get_editor_property("srgb")),
        "Eye_L": bool(tex_eye_l.get_editor_property("srgb")),
        "Eye_R": bool(tex_eye_r.get_editor_property("srgb")),
        "Eyebrow_Eyelash": bool(tex_brow.get_editor_property("srgb")),
        "Oral": bool(tex_oral.get_editor_property("srgb")),
    }
    if tex_hair is not None:
        tex_srgb_audit["Hair"] = bool(tex_hair.get_editor_property("srgb"))

    tex_compression_audit = {
        "FaceSDF_Map": str(tex_sdf.get_editor_property("compression_settings").name),
        "ILM_Mask_Map": str(tex_ilm.get_editor_property("compression_settings").name),
    }

    skel_mesh, restored_morph_nodes, recompute_normals_actual = _import_glb_skeletal_mesh(glb_path, f"{pkg_root}/Mesh")
    morph_objs = list(skel_mesh.get_editor_property("morph_targets"))
    imported_morph_names = [m.get_name() for m in morph_objs]

    # Collect skeleton bone names
    skeleton = skel_mesh.get_editor_property("skeleton")
    ref_bones = []
    if skeleton is not None:
        try:
            sk_mod = unreal.SkeletonModifier()
            sk_mod.set_skeletal_mesh(skel_mesh)
            ref_bones = [str(n) for n in sk_mod.get_all_bone_names()]
        except Exception:
            ref_bones = []
    hair_bones_found = [b for b in ref_bones if b.startswith("Hair")]

    m_skin = _build_skin_npr_material(mat_root, tex_skin, tex_sdf, tex_ilm)
    m_eye_l = _build_unlit_texture_material(mat_root, "M_TotalHead_EyeL_NPR", tex_eye_l)
    m_eye_r = _build_unlit_texture_material(mat_root, "M_TotalHead_EyeR_NPR", tex_eye_r)
    m_brow = _build_unlit_texture_material(mat_root, "M_TotalHead_BrowLash_NPR", tex_brow, masked=True, two_sided=True)
    m_oral = _build_unlit_texture_material(mat_root, "M_TotalHead_Oral_NPR", tex_oral)
    m_hair = (
        _build_unlit_texture_material(mat_root, "M_TotalHead_Hair_NPR", tex_hair, two_sided=True, hair_shade=True)
        if tex_hair is not None
        else None
    )
    m_brow_thru = _build_brow_through_hair_material(mat_root, tex_brow) if tex_hair is not None else None
    m_empty = _build_empty_translucent_material(mat_root) if tex_hair is not None else None

    level_sub = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    lvl_path = f"{pkg_root}/L_Verify"
    if unreal.EditorAssetLibrary.does_asset_exist(lvl_path):
        level_sub.load_level(lvl_path)
    else:
        level_sub.new_level(lvl_path)
    editor_actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    for existing in list(editor_actor_sub.get_all_level_actors()):
        if isinstance(existing, (unreal.SkeletalMeshActor, unreal.SceneCapture2D)) or existing.get_actor_label().startswith("TH_"):
            editor_actor_sub.destroy_actor(existing)
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()

    # Helper to spawn a fresh SkeletalMeshActor with NPR materials + optional brow-through-hair overlay
    slot_names: list[str] = []
    hair_bound = False

    def _spawn_head_actor(azimuth_deg: float = 38.0):
        nonlocal slot_names, hair_bound
        act = editor_actor_sub.spawn_actor_from_class(
            unreal.SkeletalMeshActor, unreal.Vector(0, 0, 0), unreal.Rotator(0, 0, 0)
        )
        comp = act.skeletal_mesh_component
        comp.set_skeletal_mesh_asset(skel_mesh)
        comp.set_update_animation_in_editor(True)
        comp.set_editor_property(
            "visibility_based_anim_tick_option",
            unreal.VisibilityBasedAnimTickOption.ALWAYS_TICK_POSE_AND_REFRESH_BONES,
        )
        mid = None
        names = [str(s) for s in comp.get_material_slot_names()]
        if not slot_names:
            slot_names = names
        for idx, sname in enumerate(names):
            low = sname.lower()
            if "skin" in low:
                mid = comp.create_dynamic_material_instance(idx, m_skin)
                mid.set_scalar_parameter_value("LightAzimuthDeg", float(azimuth_deg))
            elif "eye_l" in low or "eye.l" in low:
                comp.set_material(idx, m_eye_l)
            elif "eye_r" in low or "eye.r" in low:
                comp.set_material(idx, m_eye_r)
            elif "eyebrow" in low or "brow" in low or "lash" in low:
                comp.set_material(idx, m_brow)
            elif "oral" in low:
                comp.set_material(idx, m_oral)
            elif "hair" in low and m_hair is not None:
                comp.set_material(idx, m_hair)
                hair_bound = True

        if has_hair:
            comp.set_render_custom_depth(True)
            comp.set_custom_depth_stencil_value(2)
            if m_brow_thru is not None and m_empty is not None:
                try:
                    sub_sys = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
                    sk_handles = sub_sys.k2_gather_subobject_data_for_instance(act)
                    b_params = unreal.AddNewSubobjectParams(
                        parent_handle=sk_handles[0],
                        new_class=unreal.SkeletalMeshComponent,
                    )
                    sub_sys.add_new_subobject(b_params)
                    sk_comps = [c for c in act.get_components_by_class(unreal.SkeletalMeshComponent) if c != comp]
                    if sk_comps:
                        brow_comp = sk_comps[-1]
                        brow_comp.set_skeletal_mesh_asset(skel_mesh)
                        brow_comp.set_leader_pose_component(comp, True, False)
                        brow_comp.set_render_custom_depth(False)
                        for idx, sname in enumerate(names):
                            low = sname.lower()
                            if "eyebrow" in low or "brow" in low or "lash" in low:
                                brow_comp.set_material(idx, m_brow_thru)
                            else:
                                brow_comp.set_material(idx, m_empty)
                except Exception as exc:
                    unreal.log_warning(f"[TotalHeadUE59] Brow-through-hair overlay skipped: {exc}")
        return act, comp, mid

    sk_actor, sk_comp, mid_skin = _spawn_head_actor(38.0)

    unreal.SystemLibrary.execute_console_command(world, "r.MorphTarget.ForceUpdate 1")

    # Determine bounding box center & front facing direction in UE world space
    bounds = skel_mesh.get_bounds()
    origin = bounds.origin
    extent = bounds.box_extent
    head_center = unreal.Vector(origin.x, origin.y, origin.z + 0.04 * extent.z)
    cam_dist = max(float(extent.z) * 5.2, 42.0)
    unreal.log(
        f"[TotalHeadUE59] bounds origin=({origin.x:.2f},{origin.y:.2f},{origin.z:.2f}) "
        f"extent=({extent.x:.2f},{extent.y:.2f},{extent.z:.2f}) cam_dist={cam_dist:.2f}"
    )

    # Create SceneCapture2D + RenderTarget2D with deterministic unlit exposure
    rt = unreal.RenderingLibrary.create_render_target2d(
        world,
        512,
        512,
        unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB,
        unreal.LinearColor(0.08, 0.095, 0.125, 1.0),
    )
    cap_actor = editor_actor_sub.spawn_actor_from_class(unreal.SceneCapture2D, unreal.Vector(0, cam_dist, head_center.z))
    cap_comp = cap_actor.capture_component2d
    cap_comp.texture_target = rt
    cap_comp.capture_source = unreal.SceneCaptureSource.SCS_FINAL_COLOR_LDR
    cap_comp.fov_angle = 26.0
    cap_comp.capture_every_frame = False
    cap_comp.capture_on_movement = False
    cap_comp.primitive_render_mode = unreal.SceneCapturePrimitiveRenderMode.PRM_RENDER_SCENE_PRIMITIVES
    sfs = []
    for flag_name in ("EyeAdaptation", "Bloom", "MotionBlur", "Vignette"):
        st = unreal.EngineShowFlagsSetting()
        st.set_editor_property("show_flag_name", flag_name)
        st.set_editor_property("enabled", False)
        sfs.append(st)
    cap_comp.show_flag_settings = sfs

    # In UE glTF import, Blender -Y front maps to +Y (yaw_deg=0 => camera at +Y looking toward origin)
    def _set_morphs(weights: dict[str, float]) -> None:
        sk_comp.clear_morph_targets()
        sk_comp.override_animation_data(None, False, False, 0.0, 0.0)
        cap_comp.capture_scene()
        for nm, val in weights.items():
            if nm in imported_morph_names:
                sk_comp.set_morph_target(nm, float(val), False)
        if "Blink_L" in weights and "Blink_R" in weights and "CenterBlink_Fix" in imported_morph_names:
            sk_comp.set_morph_target("CenterBlink_Fix", float(min(weights["Blink_L"], weights["Blink_R"])), False)
        sk_comp.override_animation_data(None, False, False, 0.0, 0.0)

    # Probe center pixel brightness; switch to SCS_SCENE_COLOR_HDR if LDR exposure is attenuated
    _set_morphs({})
    _aim_camera(cap_actor, head_center, yaw_deg=0.0, pitch_deg=2.0, dist_cm=cam_dist)
    cap_comp.capture_scene()
    cap_comp.capture_scene()
    px = unreal.RenderingLibrary.read_render_target_pixel(world, rt, 256, 256)
    unreal.log(f"[TotalHeadUE59] probe center RGB (LDR)=({px.r},{px.g},{px.b},{px.a})")
    if max(int(px.r), int(px.g), int(px.b)) < 25:
        cap_comp.capture_source = unreal.SceneCaptureSource.SCS_SCENE_COLOR_HDR
        cap_comp.capture_scene()
        cap_comp.capture_scene()
        px2 = unreal.RenderingLibrary.read_render_target_pixel(world, rt, 256, 256)
        unreal.log(f"[TotalHeadUE59] probe center RGB (HDR)=({px2.r},{px2.g},{px2.b},{px2.a})")

    # --- Capture Set 1: 7-Azimuth FaceSDF Light Sweep (-135..+135 deg) ---
    az_captures = []
    _set_morphs({})
    _aim_camera(cap_actor, head_center, yaw_deg=-18.0, pitch_deg=3.0, dist_cm=cam_dist)
    for az_deg in (-135, -90, -45, 0, 45, 90, 135):
        if mid_skin is not None:
            mid_skin.set_scalar_parameter_value("LightAzimuthDeg", float(az_deg))
        fname = f"az_{az_deg:+04d}.png".replace("+", "p").replace("-", "m")
        png_p = _capture_tile(world, cap_comp, rt, tiles_dir, fname)
        az_captures.append({"label": f"Azimuth {az_deg:+d} deg", "azimuth_deg": az_deg, "png": str(png_p)})

    # Reset azimuth to pleasing key light (+38 deg)
    if mid_skin is not None:
        mid_skin.set_scalar_parameter_value("LightAzimuthDeg", 38.0)

    # --- Capture Set 2: Neutral + 18 Morph Targets + Compound Expressions (fresh actor per shot) ---
    _aim_camera(cap_actor, head_center, yaw_deg=-10.0, pitch_deg=2.0, dist_cm=cam_dist * 0.92)
    morph_shots = [
        ("Neutral", {}),
        *[(ch, {ch: 1.0}) for ch in expected_controls],
        ("Blink_LR+Angry", {"Blink_L": 1.0, "Blink_R": 1.0, "Angry": 1.0}),
    ]
    morph_captures = []
    for idx, (label, w_dict) in enumerate(morph_shots):
        editor_actor_sub.destroy_actor(sk_actor)
        sk_actor, sk_comp, mid_skin = _spawn_head_actor(38.0)
        for nm, val in w_dict.items():
            if nm in imported_morph_names:
                sk_comp.set_morph_target(nm, float(val), False)
        if "Blink_L" in w_dict and "Blink_R" in w_dict and "CenterBlink_Fix" in imported_morph_names:
            sk_comp.set_morph_target("CenterBlink_Fix", float(min(w_dict["Blink_L"], w_dict["Blink_R"])), False)
        sk_comp.override_animation_data(None, False, False, 0.0, 0.0)
        fname = f"morph_{idx:02d}_{label.replace('+', '_')}.png"
        png_p = _capture_tile(world, cap_comp, rt, tiles_dir, fname)
        morph_captures.append({"label": label, "weights": w_dict, "png": str(png_p)})
    editor_actor_sub.destroy_actor(sk_actor)
    sk_actor, sk_comp, mid_skin = _spawn_head_actor(38.0)
    sk_comp.override_animation_data(None, False, False, 0.0, 0.0)

    # --- Capture Set 3: Multi-Angle Hair, Bangs-Over-Brow, Back 180 deg, & Head-Turn Bone Poses ---
    hair_captures = []
    view_shots = [
        ("Front_0deg", 0.0, 2.0, cam_dist),
        ("ThreeQuarter_L35", -35.0, 4.0, cam_dist),
        ("ThreeQuarter_R35", 35.0, 4.0, cam_dist),
        ("Back_180deg", 180.0, 4.0, cam_dist),
    ]
    for label, y_d, p_d, d_cm in view_shots:
        _aim_camera(cap_actor, head_center, yaw_deg=y_d, pitch_deg=p_d, dist_cm=d_cm)
        png_p = _capture_tile(world, cap_comp, rt, tiles_dir, f"view_{label}.png")
        hair_captures.append({"label": label, "png": str(png_p)})

    # Bone-posed head turns & hair chain swing via real UAnimSequence evaluated on fresh actors
    _aim_camera(cap_actor, head_center, yaw_deg=0.0, pitch_deg=2.0, dist_cm=cam_dist * 1.05)
    head_bone = "head" if "head" in ref_bones else ("Head" if "Head" in ref_bones else None)
    if skeleton is None or head_bone is None:
        raise RuntimeError(f"Missing skeleton or head bone for AnimSequence verification (bones={ref_bones})")

    def _comp_axis_rot_to_bone_local(sk_mod_ref, bone_name: str, axis_xyz: tuple[float, float, float], angle_deg: float):
        half = math.radians(angle_deg) * 0.5
        s_h = math.sin(half)
        q_delta = unreal.Quat(axis_xyz[0] * s_h, axis_xyz[1] * s_h, axis_xyz[2] * s_h, math.cos(half))
        b_global = sk_mod_ref.get_bone_transform(bone_name, True)
        p_name = str(sk_mod_ref.get_parent_name(bone_name))
        p_global = (
            sk_mod_ref.get_bone_transform(p_name, True)
            if p_name and p_name != "None"
            else unreal.Transform()
        )
        t_orig = unreal.Transform(location=unreal.Vector(0, 0, 0), rotation=b_global.rotation.rotator(), scale=unreal.Vector(1, 1, 1))
        t_delta = unreal.Transform(location=unreal.Vector(0, 0, 0), rotation=q_delta.rotator(), scale=unreal.Vector(1, 1, 1))
        t_spun = unreal.MathLibrary.compose_transforms(t_orig, t_delta)
        t_new_global = unreal.Transform(location=b_global.translation, rotation=t_spun.rotation.rotator(), scale=b_global.scale3d)
        return unreal.MathLibrary.make_relative_transform(t_new_global, p_global).rotation

    # UE component space: +Z up (yaw turns head left/right), +X lateral (pitch nods head up/down)
    turn_specs = [
        ("HeadBone_Yaw+30", (0.0, 0.0, 1.0), 30.0, 14.0),
        ("HeadBone_Yaw-30", (0.0, 0.0, 1.0), -30.0, -14.0),
        ("HeadBone_Pitch+18", (1.0, 0.0, 0.0), 18.0, 10.0),
        ("HeadBone_Pitch-18", (1.0, 0.0, 0.0), -18.0, -10.0),
    ]
    anim_pkg = f"{pkg_root}/A_TotalHead_Turns"
    if unreal.EditorAssetLibrary.does_asset_exist(anim_pkg):
        unreal.EditorAssetLibrary.delete_asset(anim_pkg)

    sk_mod2 = unreal.SkeletonModifier()
    sk_mod2.set_skeletal_mesh(skel_mesh)
    anim_factory = unreal.AnimSequenceFactory()
    anim_factory.target_skeleton = skeleton
    anim_seq = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        "A_TotalHead_Turns", pkg_root, unreal.AnimSequence, anim_factory
    )
    if anim_seq is None:
        raise RuntimeError("Failed to create UAnimSequence A_TotalHead_Turns")
    ctrl = anim_seq.controller
    ctrl.open_bracket("TotalHeadTurns", False)
    ctrl.set_frame_rate(unreal.FrameRate(30, 1), False)
    ctrl.set_number_of_frames(unreal.FrameNumber(len(turn_specs)), False)

    head_ref = sk_mod2.get_bone_transform(head_bone, False)
    h_pos = [head_ref.translation] * (len(turn_specs) + 1)
    h_scl = [head_ref.scale3d] * (len(turn_specs) + 1)
    h_rot = [
        _comp_axis_rot_to_bone_local(sk_mod2, head_bone, axis_xyz, deg_val)
        for _, axis_xyz, deg_val, _ in turn_specs
    ] + [head_ref.rotation]
    ctrl.add_bone_curve(head_bone, False)
    ctrl.set_bone_track_keys(head_bone, h_pos, h_rot, h_scl, False)

    for h_bn in hair_bones_found[:8]:
        if not h_bn.endswith("_00"):
            continue
        hb_ref = sk_mod2.get_bone_transform(h_bn, False)
        b_pos = [hb_ref.translation] * (len(turn_specs) + 1)
        b_scl = [hb_ref.scale3d] * (len(turn_specs) + 1)
        b_rot = [
            _comp_axis_rot_to_bone_local(sk_mod2, h_bn, axis_xyz, swing_deg)
            for _, axis_xyz, _, swing_deg in turn_specs
        ] + [hb_ref.rotation]
        ctrl.add_bone_curve(h_bn, False)
        ctrl.set_bone_track_keys(h_bn, b_pos, b_rot, b_scl, False)

    ctrl.close_bracket(False)
    unreal.EditorAssetLibrary.save_loaded_asset(anim_seq, False)

    # Spawn a fresh actor per pose so AnimationMode transitions Blueprint -> SingleNode and evaluates the AnimSequence
    for t_idx, (label, _, _, _) in enumerate(turn_specs):
        editor_actor_sub.destroy_actor(sk_actor)
        sk_actor, sk_comp, mid_skin = _spawn_head_actor(38.0)
        sk_comp.override_animation_data(anim_seq, False, False, float(t_idx) / 30.0, 0.0)
        png_p = _capture_tile(world, cap_comp, rt, tiles_dir, f"pose_{label}.png")
        hair_captures.append({"label": label, "png": str(png_p)})

    out_report = {
        "case_id": case_id,
        "engine_version": engine_version,
        "rhi_name": rhi_name,
        "null_rhi": null_rhi,
        "recompute_normals": recompute_normals_actual,
        "restored_morph_node_count": restored_morph_nodes,
        "anim_sequence_used": anim_seq is not None,
        "hair_mode": JOB["hair_mode"],
        "material_slots": slot_names,
        "hair_material_bound": hair_bound,
        "brow_through_hair_material": m_brow_thru.get_path_name() if m_brow_thru is not None else None,
        "imported_morph_targets": imported_morph_names,
        "skeleton_bones": ref_bones,
        "hair_bones_found": hair_bones_found,
        "texture_srgb": tex_srgb_audit,
        "texture_compression": tex_compression_audit,
        "mcp_probe": mcp_probe,
        "captures": {
            "azimuth": az_captures,
            "morphs": morph_captures,
            "hair_and_turns": hair_captures,
        },
    }
    Path(JOB["raw_report_path"]).write_text(json.dumps(out_report, indent=2), encoding="utf-8")
    unreal.log(f"[TotalHeadUE59] SUCCESS: wrote {JOB['raw_report_path']} ({len(imported_morph_names)} morphs)")


if __name__ == "__main__":
    main()
