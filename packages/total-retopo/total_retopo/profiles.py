"""Geometry-profile-based Stage 2 retopology orchestrator (`retopo_asset`)."""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from total_retopo.hygiene import (
    apply_solidify,
    convert_mesh,
    decimate_mesh,
    extract_outer_shell,
    run_hygiene,
)
from total_retopo.openclare_bridge import measure_openclare, remesh_openclare
from total_retopo.socket_collar import adapt_socket_collar

RetopoProfile = Literal["deform_socket", "thin_shell", "hard_surface", "organic_hybrid", "static_lod"]


@dataclass(frozen=True)
class ProfileConfig:
    """Default solver routing settings per geometry profile."""

    name: RetopoProfile
    description: str
    preset: str | None
    method: str | None
    default_target_quads: int
    crease_angle: float | None = None
    extract_outer: bool = False


PROFILE_DEFAULTS: dict[RetopoProfile, ProfileConfig] = {
    "deform_socket": ProfileConfig(
        name="deform_socket",
        description="Deforming character head/body/limbs with optional open socket collar (N>=8 even).",
        preset="animation",
        method=None,
        default_target_quads=4000,
    ),
    "thin_shell": ProfileConfig(
        name="thin_shell",
        description="Ultra-thin double-walled AI cloth/capes/flags/leaves: extract_outer_shell -> OpenClare -> optional Solidify(even=False).",
        preset="organic",
        method=None,
        default_target_quads=3500,
        extract_outer=True,
    ),
    "hard_surface": ProfileConfig(
        name="hard_surface",
        description="Mechanical/automotive props preserving dihedral creases >= 30 deg.",
        preset="hard-surface",
        method=None,
        default_target_quads=4000,
        crease_angle=30.0,
    ),
    "organic_hybrid": ProfileConfig(
        name="organic_hybrid",
        description="Organic props and multi-component AI hybrids (avoids hard-surface small-part drop).",
        preset="organic",
        method=None,
        default_target_quads=4500,
    ),
    "static_lod": ProfileConfig(
        name="static_lod",
        description="Static architectural/environment background props routed via fast Blender Collapse Decimate.",
        preset=None,
        method="decimate",
        default_target_quads=4000,
    ),
}


def retopo_asset(
    input_path: str | Path,
    output_path: str | Path,
    *,
    profile: RetopoProfile = "organic_hybrid",
    target_quads: int | None = None,
    preset: str | None = None,
    method: str | None = None,
    symmetry: str | None = None,
    crease_angle: float | str | None = None,
    curves_path: str | Path | None = None,
    density_path: str | Path | None = None,
    density_contrast: float | None = None,
    groups_path: str | Path | None = None,
    creases_out_path: str | Path | None = None,
    socket_end: str | None = None,
    socket_target_spec: dict[str, Any] | str | Path | None = None,
    solidify_thickness: float = 0.0,
    cap_tris: int = 100000,
    skip_hygiene: bool = False,
    run_measure: bool = True,
    work_dir: str | Path | None = None,
    openclare_bin: Path | None = None,
    blender_bin: Path | None = None,
) -> dict[str, Any]:
    """Execute full Stage 2 retopology flow for any arbitrary `.glb`/`.obj`/`.fbx`/`.blend` mesh."""
    if profile not in PROFILE_DEFAULTS:
        raise ValueError(f"Unknown RetopoProfile {profile!r}; expected one of {tuple(PROFILE_DEFAULTS)}")
    cfg = PROFILE_DEFAULTS[profile]
    tgt = target_quads if target_quads is not None else cfg.default_target_quads
    src = Path(input_path)
    dst = Path(output_path)

    tmp_ctx = None
    if work_dir is not None:
        wdir = Path(work_dir)
        wdir.mkdir(parents=True, exist_ok=True)
    else:
        tmp_ctx = tempfile.TemporaryDirectory(prefix="total_retopo_run_")
        wdir = Path(tmp_ctx.name)

    try:
        stages: dict[str, Any] = {}
        # Step 1: Hygiene
        hyg_obj = wdir / "01_hygiene.obj"
        if skip_hygiene and src.suffix.lower() == ".obj":
            shutil.copy2(src, hyg_obj)
            stages["hygiene"] = {"skipped": True, "output": str(hyg_obj)}
        else:
            stages["hygiene"] = run_hygiene(src, hyg_obj, cap_tris=cap_tris, blender_bin=blender_bin)

        # Static LOD branch (Blender Decimate)
        if profile == "static_lod":
            lod_obj = wdir / "02_decimate.obj"
            stages["decimate"] = decimate_mesh(hyg_obj, lod_obj, target_tris=2 * tgt, blender_bin=blender_bin)
            if dst.suffix.lower() == ".obj":
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(lod_obj, dst)
                stages["export"] = {"output": str(dst)}
            else:
                stages["export"] = convert_mesh(lod_obj, dst, triangulate=False, blender_bin=blender_bin)
            if run_measure:
                stages["measure"] = measure_openclare(hyg_obj, lod_obj, target_quads=tgt, openclare_bin=openclare_bin)
            return {"profile": profile, "target_quads": tgt, "output": str(dst), "stages": stages}

        # Step 2: Optional thin-shell outer extraction
        remesh_in = hyg_obj
        if cfg.extract_outer:
            outer_obj = wdir / "02_outer_shell.obj"
            stages["outer_shell"] = extract_outer_shell(hyg_obj, outer_obj, blender_bin=blender_bin)
            remesh_in = outer_obj

        # Step 3: OpenClare quad retopology
        remesh_obj = wdir / "03_remeshed.obj"
        eff_preset = preset or cfg.preset or "organic"
        eff_method = method if method is not None else cfg.method
        eff_crease = crease_angle if crease_angle is not None else cfg.crease_angle
        stages["openclare"] = remesh_openclare(
            remesh_in,
            remesh_obj,
            target_quads=tgt,
            preset=eff_preset,
            method=eff_method,
            symmetry=symmetry,
            crease_angle=eff_crease,
            curves_path=curves_path,
            density_path=density_path,
            density_contrast=density_contrast,
            groups_path=groups_path,
            creases_out_path=creases_out_path,
            openclare_bin=openclare_bin,
        )
        cur_obj = remesh_obj

        # Step 4: Optional open socket collar adaptation
        if socket_end is not None and socket_target_spec is not None:
            collar_obj = wdir / "04_collar.obj"
            stages["socket_collar"] = adapt_socket_collar(
                cur_obj,
                socket_end,
                socket_target_spec,
                collar_obj,
                blender_bin=blender_bin,
            )
            cur_obj = collar_obj

        # Step 5: Optional safe solidify (`use_even_offset=False`) for thin-shell
        if cfg.extract_outer and solidify_thickness > 0.0:
            sol_obj = wdir / "05_solidified.obj"
            stages["solidify"] = apply_solidify(
                cur_obj,
                sol_obj,
                thickness=solidify_thickness,
                offset=-1.0,
                use_even_offset=False,
                use_rim=True,
                blender_bin=blender_bin,
            )
            cur_obj = sol_obj

        # Step 6: Final export (OBJ or GLB preserving quads)
        if dst.suffix.lower() == ".obj":
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cur_obj, dst)
            stages["export"] = {"output": str(dst)}
        else:
            stages["export"] = convert_mesh(cur_obj, dst, triangulate=False, blender_bin=blender_bin)

        # Step 7: Measure against active geometry source (`remesh_in`)
        if run_measure:
            stages["measure"] = measure_openclare(
                remesh_in,
                cur_obj,
                target_quads=tgt,
                creases_path=creases_out_path,
                openclare_bin=openclare_bin,
            )

        return {"profile": profile, "target_quads": tgt, "output": str(dst), "stages": stages}
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


__all__ = ["PROFILE_DEFAULTS", "ProfileConfig", "RetopoProfile", "retopo_asset"]
