"""Runs INSIDE Unreal Engine 5.9 (UnrealEditor-Cmd.exe -d3d12 -RenderOffScreen -ExecutePythonScript=...)."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import sys
import urllib.request

import unreal

JOB_CFG_PATH = Path((os.environ.get("TOTAL_BODY_UE59_JOB") or sys.argv[1]).strip('"'))
JOB = json.loads(JOB_CFG_PATH.read_text(encoding="utf-8"))
GLB_MORPH_MAP: dict[str, str] = JOB.get("glb_morph_map", {})


@unreal.uclass()
class TotalCharacterMorphRestorePipeline(unreal.InterchangePipelineBase):
    """Restores canonical glTF morph target names across multi-mesh TotalHead+TotalBody GLBs."""

    @unreal.ufunction(override=True)
    def scripted_execute_pipeline(self, base_node_container, source_datas, content_base_path):
        if not GLB_MORPH_MAP:
            return
        try:
            uids = base_node_container.get_nodes(unreal.InterchangeMeshNode)
        except Exception:
            uids = []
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
                    tname = GLB_MORPH_MAP[key_str]
                    node.set_morph_target_name(tname)
                    node.set_display_label(tname)
            except Exception:
                pass


def _probe_mcp(url: str) -> dict:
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
                        "clientInfo": {"name": "total_body_worker", "version": "1.0"},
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


def _import_texture(png_path: Path, dest_path: str, asset_name: str, *, srgb: bool, masks: bool = False, normal: bool = False):
    if not png_path.is_file():
        return None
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
        return None
    tex.set_editor_property("srgb", bool(srgb))
    if normal:
        tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
    elif masks:
        tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_MASKS)
    else:
        tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
    unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    return tex


def _build_material(
    mat_root: str,
    mat_name: str,
    tex_bc,
    *,
    tex_norm=None,
    tex_orm=None,
    unlit: bool = False,
    masked: bool = False,
    two_sided: bool = False,
):
    pkg = f"{mat_root}/{mat_name}"
    if unreal.EditorAssetLibrary.does_asset_exist(pkg):
        unreal.EditorAssetLibrary.delete_asset(pkg)
    factory = unreal.MaterialFactoryNew()
    mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(mat_name, mat_root, unreal.Material, factory)
    mat.set_editor_property("used_with_skeletal_mesh", True)
    mat.set_editor_property("used_with_morph_targets", True)
    mat.set_editor_property("two_sided", bool(two_sided))
    if masked:
        mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
        mat.set_editor_property("opacity_mask_clip_value", 0.5)
    if unlit:
        mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)

    mel = unreal.MaterialEditingLibrary
    if tex_bc is not None:
        n_bc = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -380, -120)
        n_bc.texture = tex_bc
        if unlit:
            mel.connect_material_property(n_bc, "RGB", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
        else:
            mel.connect_material_property(n_bc, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
        if masked:
            mel.connect_material_property(n_bc, "A", unreal.MaterialProperty.MP_OPACITY_MASK)

    if not unlit:
        if tex_orm is not None:
            n_orm = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -380, 120)
            n_orm.texture = tex_orm
            n_orm.sampler_type = unreal.MaterialSamplerType.SAMPLERTYPE_MASKS
            mel.connect_material_property(n_orm, "R", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
            mel.connect_material_property(n_orm, "G", unreal.MaterialProperty.MP_ROUGHNESS)
            mel.connect_material_property(n_orm, "B", unreal.MaterialProperty.MP_METALLIC)
        else:
            c_r = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -260, 120)
            c_r.r = 0.68
            mel.connect_material_property(c_r, "", unreal.MaterialProperty.MP_ROUGHNESS)
            c_m = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -260, 200)
            c_m.r = 0.0
            mel.connect_material_property(c_m, "", unreal.MaterialProperty.MP_METALLIC)
        if tex_norm is not None:
            n_nrm = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -380, 320)
            n_nrm.texture = tex_norm
            n_nrm.sampler_type = unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL
            mel.connect_material_property(n_nrm, "RGB", unreal.MaterialProperty.MP_NORMAL)

    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def _import_glb(glb_path: Path, dest_path: str):
    if unreal.EditorAssetLibrary.does_directory_exist(dest_path):
        unreal.EditorAssetLibrary.delete_directory(dest_path)

    source_data = unreal.InterchangeManager.create_source_data(str(glb_path))
    mgr = unreal.InterchangeManager.get_interchange_manager_scripted()

    restore_pipe = TotalCharacterMorphRestorePipeline()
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
    generic_pipe.animation_pipeline.import_animations = True

    params = unreal.ImportAssetParameters()
    params.is_automated = True
    params.replace_existing = True
    params.override_pipelines = [
        unreal.SoftObjectPath(restore_pipe.get_path_name()),
        unreal.SoftObjectPath(generic_pipe.get_path_name()),
    ]
    mgr.import_asset(dest_path, source_data, params)

    assets = unreal.EditorAssetLibrary.list_assets(dest_path, recursive=True, include_folder=False)
    sk_mesh = None
    anim_seq = None
    for ap in assets:
        obj = unreal.EditorAssetLibrary.load_asset(ap)
        if sk_mesh is None and isinstance(obj, unreal.SkeletalMesh):
            sk_mesh = obj
        elif anim_seq is None and isinstance(obj, unreal.AnimSequence):
            anim_seq = obj
    if sk_mesh is None:
        raise RuntimeError(f"No USkeletalMesh imported from {glb_path}")
    if anim_seq is None or float(anim_seq.get_play_length()) <= 0.1:
        raise RuntimeError(f"No non-empty delivered UAnimSequence imported from {glb_path}")
    return sk_mesh, anim_seq


def _apply_materials(comp, mat_map: dict[str, object]) -> None:
    names = [str(s) for s in comp.get_material_slot_names()]
    for idx, sname in enumerate(names):
        low = sname.lower()
        chosen = None
        if "hair" in low:
            chosen = mat_map.get("hair")
        elif "eye_l" in low or "eye.l" in low:
            chosen = mat_map.get("eye_l")
        elif "eye_r" in low or "eye.r" in low:
            chosen = mat_map.get("eye_r")
        elif "eyebrow" in low or "brow" in low or "lash" in low:
            chosen = mat_map.get("brow")
        elif "oral" in low:
            chosen = mat_map.get("oral")
        elif "skin" in low and mat_map.get("skin") is not None:
            chosen = mat_map.get("skin")
        elif "body" in low or mat_map.get("body") is not None:
            chosen = mat_map.get("body")
        if chosen is not None:
            comp.set_material(idx, chosen)


def _capture_scene(
    world,
    rt,
    cap_actor,
    sk_mesh,
    anim_seq,
    mat_map: dict[str, object],
    imported_morphs: set[str],
    out_png: Path,
    *,
    cam_pos: tuple[float, float, float],
    look_at: tuple[float, float, float],
    anim_time: float | None = None,
    morphs: dict[str, float] | None = None,
    fov_deg: float = 34.0,
) -> Path:
    editor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    actor = editor_sub.spawn_actor_from_class(unreal.SkeletalMeshActor, unreal.Vector(0, 0, 0), unreal.Rotator(0, 0, 0))
    comp = actor.skeletal_mesh_component
    comp.set_skeletal_mesh_asset(sk_mesh)
    _apply_materials(comp, mat_map)
    comp.set_update_animation_in_editor(True)
    comp.set_editor_property(
        "visibility_based_anim_tick_option",
        unreal.VisibilityBasedAnimTickOption.ALWAYS_TICK_POSE_AND_REFRESH_BONES,
    )

    if anim_seq is not None and anim_time is not None:
        comp.override_animation_data(anim_seq, False, False, float(anim_time), 0.0)
    else:
        comp.override_animation_data(None, False, False, 0.0, 0.0)

    if morphs:
        for k, val in morphs.items():
            if k in imported_morphs:
                comp.set_morph_target(k, float(val), False)
        if anim_time is None:
            comp.override_animation_data(None, False, False, 0.0, 0.0)

    cam_loc = unreal.Vector(*cam_pos)
    cam_rot = unreal.MathLibrary.find_look_at_rotation(cam_loc, unreal.Vector(*look_at))
    cap_actor.set_actor_location_and_rotation(cam_loc, cam_rot, False, True)
    cap_comp = cap_actor.capture_component2d
    cap_comp.fov_angle = float(fov_deg)
    cap_comp.capture_scene()
    cap_comp.capture_scene()

    unreal.RenderingLibrary.export_render_target(world, rt, str(out_png.parent), out_png.name)
    out_p = out_png
    if not out_p.is_file() and (out_png.parent / f"{out_png.name}.png").is_file():
        out_p = out_png.parent / f"{out_png.name}.png"
    editor_sub.destroy_actor(actor)
    if not out_p.is_file():
        raise RuntimeError(f"Failed to export UE 5.9 render target {out_png}")
    return out_p


def main() -> None:
    case_id = JOB["case_id"]
    asset_dir = Path(JOB["asset_dir"])
    glb_path = Path(JOB["glb_path"])
    tiles_dir = Path(JOB["tiles_dir"])
    tiles_dir.mkdir(parents=True, exist_ok=True)
    is_char = bool(JOB.get("is_character", False))
    safe_id = re.sub(r"[^A-Za-z0-9_]", "_", case_id)
    pkg_root = f"/Game/TotalBodyVerify/{safe_id}"
    tex_root = f"{pkg_root}/Textures"
    mat_root = f"{pkg_root}/Materials"

    lvl_sub = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    lvl_path = f"/Game/TotalBodyVerify/Map_{safe_id}"
    if unreal.EditorAssetLibrary.does_asset_exist(lvl_path):
        lvl_sub.load_level(lvl_path)
    else:
        lvl_sub.new_level(lvl_path)

    editor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    for existing in list(editor_sub.get_all_level_actors()):
        if isinstance(existing, (unreal.SkeletalMeshActor, unreal.SceneCapture2D, unreal.DirectionalLight, unreal.SkyLight)):
            editor_sub.destroy_actor(existing)
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    unreal.SystemLibrary.execute_console_command(world, "r.MorphTarget.ForceUpdate 1")

    key_light = editor_sub.spawn_actor_from_class(unreal.DirectionalLight, unreal.Vector(0, 0, 200), unreal.Rotator(-35, 145, 0))
    key_light.light_component.set_intensity(3.6)
    key_light.light_component.set_cast_shadows(True)

    fill_light = editor_sub.spawn_actor_from_class(unreal.DirectionalLight, unreal.Vector(0, 0, 200), unreal.Rotator(-15, -45, 0))
    fill_light.light_component.set_intensity(1.6)
    fill_light.light_component.set_cast_shadows(False)

    sky = editor_sub.spawn_actor_from_class(unreal.SkyLight, unreal.Vector(0, 0, 300))
    sky.light_component.set_intensity(1.2)

    sk_mesh, rom_anim = _import_glb(glb_path, f"{pkg_root}/Mesh")
    material_track = str(JOB.get("material_track", "npr_anime"))
    is_pbr = material_track == "pbr_realistic"

    t_bc = _import_texture(asset_dir / "BaseColor.png", tex_root, "T_Body_BC", srgb=True)
    t_nrm = _import_texture(asset_dir / "Normal.png", tex_root, "T_Body_NRM", srgb=False, normal=True) if is_pbr else None
    t_orm = _import_texture(asset_dir / "ORM.png", tex_root, "T_Body_ORM", srgb=False, masks=True) if is_pbr else None
    mat_map: dict[str, object] = {
        "body": _build_material(
            mat_root,
            "M_UE_Body",
            t_bc,
            tex_norm=t_nrm,
            tex_orm=t_orm,
            unlit=not is_pbr,
        ),
    }
    if is_char:
        t_skin = _import_texture(asset_dir / "Skin.png", tex_root, "T_Head_Skin", srgb=True)
        t_el = _import_texture(asset_dir / "Eye_L.png", tex_root, "T_Head_EyeL", srgb=True)
        t_er = _import_texture(asset_dir / "Eye_R.png", tex_root, "T_Head_EyeR", srgb=True)
        t_br = _import_texture(asset_dir / "Eyebrow_Eyelash.png", tex_root, "T_Head_Brow", srgb=True)
        t_or = _import_texture(asset_dir / "Oral.png", tex_root, "T_Head_Oral", srgb=True)
        t_hr = _import_texture(asset_dir / "Hair.png", tex_root, "T_Head_Hair", srgb=True)
        mat_map["skin"] = _build_material(mat_root, "M_UE_HeadSkin", t_skin, unlit=True)
        mat_map["eye_l"] = _build_material(mat_root, "M_UE_EyeL", t_el, unlit=True)
        mat_map["eye_r"] = _build_material(mat_root, "M_UE_EyeR", t_er, unlit=True)
        mat_map["brow"] = _build_material(mat_root, "M_UE_Brow", t_br, unlit=True, masked=True, two_sided=True)
        mat_map["oral"] = _build_material(mat_root, "M_UE_Oral", t_or, unlit=True)
        if t_hr is not None:
            mat_map["hair"] = _build_material(mat_root, "M_UE_Hair", t_hr, unlit=True, two_sided=True)

    sk_sub = unreal.get_editor_subsystem(unreal.SkeletalMeshEditorSubsystem)
    lod0_settings = sk_sub.get_lod_build_settings(sk_mesh, 0)
    recompute_normals = bool(lod0_settings.recompute_normals)

    probe_actor = editor_sub.spawn_actor_from_class(unreal.SkeletalMeshActor, unreal.Vector(0, 0, 0))
    probe_actor.skeletal_mesh_component.set_skeletal_mesh_asset(sk_mesh)
    bone_count = int(probe_actor.skeletal_mesh_component.get_num_bones())
    editor_sub.destroy_actor(probe_actor)

    bounds = sk_mesh.get_bounds()
    z_center = float(bounds.origin.z)
    z_max = float(bounds.origin.z + bounds.box_extent.z)

    morph_objs = list(sk_mesh.get_editor_property("morph_targets"))
    morph_names = [str(m.get_name()) for m in morph_objs]
    morph_set = set(morph_names)

    rt = unreal.RenderingLibrary.create_render_target2d(
        world,
        512,
        512,
        unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB,
        unreal.LinearColor(0.08, 0.095, 0.125, 1.0),
    )
    cap_actor = editor_sub.spawn_actor_from_class(unreal.SceneCapture2D, unreal.Vector(0.0, 280.0, z_center))
    cap_comp = cap_actor.capture_component2d
    cap_comp.texture_target = rt
    cap_comp.capture_source = unreal.SceneCaptureSource.SCS_FINAL_COLOR_LDR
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

    d_full = 290.0 if is_char else 270.0
    play_len = float(rom_anim.get_play_length())
    total_fr = 71.0 if is_char else 64.0
    t_elbow = play_len * (16.0 / total_fr)
    t_crouch = play_len * (52.0 / total_fr)
    t_twist = play_len * (60.0 / total_fr)
    if is_char:
        head_cam = (20.0, 68.0, z_max - 19.0)
        head_look = (0.0, 0.0, z_max - 21.0)
        shots = [
            ("Front_Rest", (0.0, d_full, z_center), (0.0, 0.0, z_center), 0.0, None, 35.0),
            ("ThreeQuarter_Rest", (d_full * 0.62, d_full * 0.78, z_center + 12.0), (0.0, 0.0, z_center), 0.0, None, 35.0),
            ("Pose_ElbowCurl", (0.0, d_full, z_center), (0.0, 0.0, z_center), t_elbow, None, 35.0),
            ("Pose_Crouch", (0.0, d_full, z_center), (0.0, 0.0, z_center), t_crouch, None, 35.0),
            ("Head_Neutral_CloseUp", head_cam, head_look, None, None, 32.0),
            (
                "Head_Morph_CloseUp",
                head_cam,
                head_look,
                None,
                {"JawOpen": 1.0, "Smile_L": 0.9, "Smile_R": 0.9, "Blink_L": 1.0, "Blink_R": 1.0, "Angry": 0.8},
                32.0,
            ),
        ]
    else:
        shots = [
            ("Front_Rest", (0.0, d_full, z_center), (0.0, 0.0, z_center), 0.0, None, 35.0),
            ("ThreeQuarter_Rest", (d_full * 0.62, d_full * 0.78, z_center + 12.0), (0.0, 0.0, z_center), 0.0, None, 35.0),
            ("Back_Rest", (0.0, -d_full, z_center), (0.0, 0.0, z_center), 0.0, None, 35.0),
            ("Pose_ElbowCurl", (0.0, d_full, z_center), (0.0, 0.0, z_center), t_elbow, None, 35.0),
            ("Pose_Crouch", (0.0, d_full, z_center), (0.0, 0.0, z_center), t_crouch, None, 35.0),
            ("Pose_TorsoTwist", (0.0, d_full, z_center), (0.0, 0.0, z_center), t_twist, None, 35.0),
        ]

    captures = []
    for label, cpos, look, atime, morphs, fov in shots:
        png_path = _capture_scene(
            world,
            rt,
            cap_actor,
            sk_mesh,
            rom_anim,
            mat_map,
            morph_set,
            tiles_dir / f"{label}.png",
            cam_pos=cpos,
            look_at=look,
            anim_time=atime,
            morphs=morphs,
            fov_deg=fov,
        )
        captures.append({"label": label, "png": str(png_path)})

    editor_sub.destroy_actor(cap_actor)
    mcp_probe = _probe_mcp(JOB["mcp_url"])
    raw_report = {
        "case_id": case_id,
        "engine_version": str(unreal.SystemLibrary.get_engine_version()),
        "bone_count": bone_count,
        "morph_count": len(morph_names),
        "morph_names": morph_names,
        "lod0_recompute_normals": recompute_normals,
        "imported_from_glb_anim": True,
        "anim_asset_name": str(rom_anim.get_name()),
        "anim_length_s": round(play_len, 4),
        "captures": captures,
        "mcp_probe": mcp_probe,
    }
    Path(JOB["raw_report_path"]).write_text(json.dumps(raw_report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
