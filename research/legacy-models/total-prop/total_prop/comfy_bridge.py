"""ComfyUI workflow command builders and commercial license guards for TotalProp Stage 0-1 & Stage 3."""

from __future__ import annotations

from pathlib import Path
import subprocess
from typing import Literal

from total_core.paths import resolve_total_comfy_dir

DEFAULT_WORKFLOW_SKILL = resolve_total_comfy_dir()


def _runner_path(skill_dir: Path = DEFAULT_WORKFLOW_SKILL) -> Path:
    return Path(skill_dir) / "run_workflow.py"


def build_stage0_ph3_sheet_cmd(
    concept_image: Path,
    out_dir: Path,
    *,
    prompt: str,
    save_prefix: str = "total_prop/sheet",
    skill_dir: Path = DEFAULT_WORKFLOW_SKILL,
    comfy_url: str = "http://127.0.0.1:8188",
) -> list[str]:
    return [
        "uv",
        "run",
        "python",
        str(_runner_path(skill_dir)),
        "image-edit-ph3.json",
        "--url",
        comfy_url,
        "--var",
        f"input={Path(concept_image)}",
        "--var",
        f"prompt={prompt}",
        "--var",
        f"savepath={save_prefix}",
        "--out",
        str(out_dir),
    ]


def build_stage1_multiview_3d_cmds(
    views_4: dict[str, Path],
    out_dir: Path,
    *,
    generator: Literal["trellis2", "pixal3d"] = "trellis2",
    refine_direct3d: bool = True,
    coarse_server_glb: str = "3d/prop_coarse.glb",
    skill_dir: Path = DEFAULT_WORKFLOW_SKILL,
    comfy_url: str = "http://127.0.0.1:8188",
) -> list[list[str]]:
    for key in ("front", "back", "left", "right"):
        if key not in views_4:
            raise ValueError(f"Missing required multiview image key: {key!r}")
    gen_graph = "3d-gen-trellis2-mv.json" if generator == "trellis2" else "3d-gen-pixal3d-mv.json"
    cmds: list[list[str]] = [
        [
            "uv",
            "run",
            "python",
            str(_runner_path(skill_dir)),
            gen_graph,
            "--url",
            comfy_url,
            "--var",
            f"front={views_4['front']}",
            "--var",
            f"back={views_4['back']}",
            "--var",
            f"left={views_4['left']}",
            "--var",
            f"right={views_4['right']}",
            "--out",
            str(out_dir / "coarse"),
        ]
    ]
    if refine_direct3d:
        cmds.append(
            [
                "uv",
                "run",
                "python",
                str(_runner_path(skill_dir)),
                "3d-refine-direct3d-v3-mv.json",
                "--url",
                comfy_url,
                "--var",
                f"MeshPath={coarse_server_glb}",
                "--var",
                f"front={views_4['front']}",
                "--var",
                f"back={views_4['back']}",
                "--var",
                f"left={views_4['left']}",
                "--var",
                f"right={views_4['right']}",
                "--out",
                str(out_dir / "refined"),
            ]
        )
    return cmds


def build_stage3_ultratex_cmd(
    server_lowpoly_glb: str,
    reference_front: Path,
    out_dir: Path,
    *,
    texture_source: Literal["sheet", "auto", "premade"] = "sheet",
    sheet_views: dict[str, Path] | None = None,
    allow_flux2_klein: bool = False,
    flux2_license_confirmed: bool = False,
    save_prefix: str = "UltraTex/prop",
    skill_dir: Path = DEFAULT_WORKFLOW_SKILL,
    comfy_url: str = "http://127.0.0.1:8188",
) -> list[str]:
    """Builds the UltraTex ComfyUI command while blocking unlicensed FLUX.2 Klein base 9B execution."""
    # Even UltraTex's `premade` preset runs a 45-degree Pass-2 FLUX.2 Klein sampler unless pruned;
    # require explicit opt-in and documented commercial license confirmation before running this graph.
    if not (allow_flux2_klein is True and flux2_license_confirmed is True):
        raise PermissionError(
            "UltraTex executes FLUX.2 Klein base 9B (including Pass-2 on 'premade'). "
            "Set allow_flux2_klein=True and flux2_license_confirmed=True after verifying commercial rights, "
            "or use TotalProp's clean-room headless Cycles PBR baker (total_prop.baking_pbr)."
        )
    cmd = [
        "uv",
        "run",
        "python",
        str(_runner_path(skill_dir)),
        "3d-texture-ultratex.json",
        "--url",
        comfy_url,
        "--var",
        f"MeshPath={server_lowpoly_glb}",
        "--var",
        f"ReferenceImage={Path(reference_front)}",
        "--var",
        f"texture_source={texture_source}",
        "--var",
        f"SavePath={save_prefix}",
        "--out",
        str(out_dir),
    ]
    if texture_source == "sheet":
        if not sheet_views:
            raise ValueError("sheet_views (back/left/right/top/bottom) required when texture_source='sheet'")
        mapping = {
            "back": "SheetBack",
            "left": "SheetLeft",
            "right": "SheetRight",
            "top": "SheetTop",
            "bottom": "SheetBottom",
        }
        for key, var_name in mapping.items():
            if key not in sheet_views:
                raise ValueError(f"Missing required sheet view: {key!r}")
            cmd.extend(["--var", f"{var_name}={Path(sheet_views[key])}"])
    return cmd


def build_stage3_skintokens_cmd(
    server_mesh_glb: str,
    out_dir: Path,
    *,
    is_humanoid_biped: bool = False,
    skill_dir: Path = DEFAULT_WORKFLOW_SKILL,
    comfy_url: str = "http://127.0.0.1:8188",
) -> list[str]:
    """Builds SkinTokens auto-rig command enforcing `use_skeleton=false` and `bone_names='articulated'` for non-humanoids."""
    bone_names = "ue5" if is_humanoid_biped else "articulated"
    return [
        "uv",
        "run",
        "python",
        str(_runner_path(skill_dir)),
        "3d-rig-skintokens.json",
        "--url",
        comfy_url,
        "--var",
        f"MeshPath={server_mesh_glb}",
        "--set",
        "3850.inputs.use_skeleton=false",
        "--set",
        "3850.inputs.use_transfer=true",
        "--set",
        "3850.inputs.use_postprocess=true",
        "--set",
        f"3850.inputs.bone_names={bone_names}",
        "--out",
        str(out_dir),
    ]


def run_comfy_command(cmd: list[str], *, timeout_s: int = 1800) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, check=True)
