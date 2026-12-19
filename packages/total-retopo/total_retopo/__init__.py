"""Stage 2 universal quad retopology, hygiene, thin-shell extraction, and socket collar package."""

from total_retopo.guides import (
    GuideCurveSpec,
    parse_obj_vf,
    project_surface_guides,
    write_curves_file,
    write_density_file,
    write_groups_file,
)
from total_retopo.hygiene import (
    apply_solidify,
    convert_mesh,
    decimate_mesh,
    extract_outer_shell,
    run_hygiene,
)
from total_retopo.openclare_bridge import (
    analyse_openclare,
    measure_openclare,
    parse_openclare_stdout,
    remesh_openclare,
)
from total_retopo.paths import REPO_ROOT, resolve_blender_bin, resolve_openclare_bin
from total_retopo.profiles import PROFILE_DEFAULTS, ProfileConfig, RetopoProfile, retopo_asset
from total_retopo.socket_collar import adapt_socket_collar, extract_socket_loop

__all__ = [
    "GuideCurveSpec",
    "PROFILE_DEFAULTS",
    "ProfileConfig",
    "REPO_ROOT",
    "RetopoProfile",
    "adapt_socket_collar",
    "analyse_openclare",
    "apply_solidify",
    "convert_mesh",
    "decimate_mesh",
    "extract_outer_shell",
    "extract_socket_loop",
    "measure_openclare",
    "parse_obj_vf",
    "parse_openclare_stdout",
    "project_surface_guides",
    "remesh_openclare",
    "resolve_blender_bin",
    "resolve_openclare_bin",
    "retopo_asset",
    "run_hygiene",
    "write_curves_file",
    "write_density_file",
    "write_groups_file",
]
