"""Portable repository, skill, runtime, and reference path resolution for Total Series."""

from __future__ import annotations

import os
from pathlib import Path
import shutil

REPO_ROOT = Path(__file__).resolve().parents[3]
SKILLS_DIR = REPO_ROOT / "skills"


def _env_path(keys: tuple[str, ...]) -> Path | None:
    for key in keys:
        val = os.environ.get(key, "").strip()
        if val:
            return Path(val)
    return None


def resolve_total_comfy_dir() -> Path:
    env = _env_path(("TOTAL_COMFY_DIR",))
    if env is not None:
        return env
    return SKILLS_DIR / "total-comfy"


def resolve_review_sheet_py() -> Path:
    env = _env_path(("TOTAL_REVIEW_SHEET_PY",))
    if env is not None:
        return env
    return SKILLS_DIR / "shared" / "review_sheet.py"


def resolve_clash_check_py() -> Path:
    env = _env_path(("TOTAL_CLASH_CHECK_PY",))
    if env is not None:
        return env
    return SKILLS_DIR / "total-3d" / "scripts" / "clash_check.py"


def resolve_blender_bin() -> Path:
    env = _env_path(("BLENDER_BIN", "BLENDER_EXE"))
    if env is not None:
        return env
    found = shutil.which("blender")
    if found:
        return Path(found)
    prog_files = os.environ.get("ProgramFiles", "").strip()
    if prog_files:
        bf_root = Path(prog_files) / "Blender Foundation"
        if bf_root.is_dir():
            for pattern in ("Blender 5.*/blender.exe", "Blender */blender.exe"):
                candidates = sorted(bf_root.glob(pattern), reverse=True)
                if candidates:
                    return candidates[0]
    return Path("blender")


def _local_runtime_path(rel: str) -> Path:
    cache_cand = REPO_ROOT / ".cache" / "local" / rel
    if cache_cand.exists():
        return cache_cand
    local_cand = REPO_ROOT / ".local" / rel
    if local_cand.exists():
        return local_cand
    return cache_cand


def resolve_ue_root() -> Path:
    env = _env_path(("UE_ROOT", "UE59_ROOT"))
    if env is not None:
        return env
    ue_exe = _env_path(("UE_EDITOR_EXE",))
    if ue_exe is not None:
        resolved = ue_exe.resolve()
        if len(resolved.parents) >= 4:
            return resolved.parents[3]
    local_ue = _local_runtime_path("UE_5.9")
    if local_ue.exists():
        return local_ue
    for cmd_name in ("UnrealEditor-Cmd", "UnrealEditor"):
        found = shutil.which(cmd_name)
        if found:
            resolved = Path(found).resolve()
            if len(resolved.parents) >= 4:
                return resolved.parents[3]
    return local_ue


def resolve_comfy_dir() -> Path:
    env = _env_path(("COMFYUI_DIR", "COMFYUI_ROOT"))
    if env is not None:
        if (env / "ComfyUI").is_dir() and not (env / "custom_nodes").is_dir():
            return env / "ComfyUI"
        return env
    return _local_runtime_path("ComfyUI")


def resolve_refs_dir() -> Path:
    env = _env_path(("TOTAL_REFS_DIR",))
    if env is not None:
        return env
    local_refs = _local_runtime_path("refs")
    if local_refs.exists():
        return local_refs
    return REPO_ROOT / "data" / "raw" / "refs"


def resolve_licensed_artist_dir() -> Path:
    env = _env_path(("TOTAL_LICENSED_ARTIST_DIR",))
    if env is not None:
        return env
    return _local_runtime_path("licensed_refs")


def resolve_system_font(filename: str = "segoeui.ttf") -> Path:
    env = _env_path(("TOTAL_FONT_PATH",))
    if env is not None:
        return env
    sys_root = os.environ.get("SYSTEMROOT", "").strip()
    if sys_root:
        cand = Path(sys_root) / "Fonts" / filename
        if cand.is_file():
            return cand
        return cand
    return Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def to_repo_relative_posix(path: str | Path) -> str:
    """Normalizes a path inside REPO_ROOT to a repo-relative POSIX string."""
    p = Path(path)
    try:
        rel = p.resolve().relative_to(REPO_ROOT.resolve())
        return rel.as_posix()
    except ValueError:
        return p.name if p.is_absolute() else p.as_posix()


__all__ = [
    "REPO_ROOT",
    "SKILLS_DIR",
    "resolve_blender_bin",
    "resolve_clash_check_py",
    "resolve_comfy_dir",
    "resolve_licensed_artist_dir",
    "resolve_refs_dir",
    "resolve_review_sheet_py",
    "resolve_system_font",
    "resolve_total_comfy_dir",
    "resolve_ue_root",
    "to_repo_relative_posix",
]
