"""Portable optional binary path resolution for Total Pixel (zero personal paths)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil


def _env_path(keys: tuple[str, ...]) -> Path | None:
    for key in keys:
        val = os.environ.get(key, "").strip()
        if val:
            return Path(val)
    return None


def resolve_blender_bin() -> Path:
    """Resolve Blender executable via env vars, PATH, or OS standard install folder."""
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
    for posix_cand in (Path("/usr/bin/blender"), Path("/usr/local/bin/blender")):
        if posix_cand.is_file():
            return posix_cand
    return Path("blender")


def resolve_aseprite_bin() -> Path:
    """Resolve Aseprite executable via env vars, PATH, or OS standard install folder."""
    env = _env_path(("ASEPRITE_BIN", "ASEPRITE_EXE"))
    if env is not None:
        return env
    found = shutil.which("aseprite")
    if found:
        return Path(found)
    for env_key in ("ProgramFiles", "ProgramFiles(x86)"):
        root = os.environ.get(env_key, "").strip()
        if root:
            candidates = (
                Path(root) / "Aseprite" / "Aseprite.exe",
                Path(root) / "Steam" / "steamapps" / "common" / "Aseprite" / "Aseprite.exe",
            )
            for cand in candidates:
                if cand.is_file():
                    return cand
    for posix_cand in (
        Path("/usr/bin/aseprite"),
        Path("/usr/local/bin/aseprite"),
        Path("/Applications/Aseprite.app/Contents/MacOS/aseprite"),
    ):
        if posix_cand.is_file():
            return posix_cand
    return Path("aseprite")


def resolve_material_maker_bin() -> Path:
    """Resolve optional Material Maker CLI executable via env vars, PATH, or standard install path."""
    env = _env_path(("MATERIAL_MAKER_BIN", "MATERIAL_MAKER_EXE"))
    if env is not None:
        return env
    for cmd in ("material_maker", "material_maker.exe"):
        found = shutil.which(cmd)
        if found:
            return Path(found)
    for posix_cand in (Path("/usr/bin/material_maker"), Path("/usr/local/bin/material_maker")):
        if posix_cand.is_file():
            return posix_cand
    return Path("material_maker")


def resolve_ue_root() -> Path | None:
    """Resolve optional Unreal Engine root directory via env vars or PATH."""
    env = _env_path(("UE_ROOT", "UE59_ROOT"))
    if env is not None:
        return env
    ue_exe = _env_path(("UE_EDITOR_EXE",))
    if ue_exe is not None:
        resolved = ue_exe.resolve()
        if len(resolved.parents) >= 4:
            return resolved.parents[3]
    for cmd_name in ("UnrealEditor-Cmd", "UnrealEditor"):
        found = shutil.which(cmd_name)
        if found:
            resolved = Path(found).resolve()
            if len(resolved.parents) >= 4:
                return resolved.parents[3]
    return None
