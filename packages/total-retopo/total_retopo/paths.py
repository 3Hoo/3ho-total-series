"""Portable runtime resolution for OpenClare and Blender binaries."""

from __future__ import annotations

import os
from pathlib import Path
import shutil

from total_core.paths import REPO_ROOT, resolve_blender_bin


def _env_path(keys: tuple[str, ...]) -> Path | None:
    for key in keys:
        val = os.environ.get(key, "").strip()
        if val:
            return Path(val)
    return None


def resolve_openclare_bin() -> Path:
    """Resolve the process-isolated `openclare` executable without personal paths."""
    env = _env_path(("OPENCLARE_BIN", "OPENCLARE_EXE"))
    if env is not None:
        return env
    found = shutil.which("openclare")
    if found:
        return Path(found)
    exe_name = "openclare.exe" if os.name == "nt" else "openclare"
    for base in (REPO_ROOT / ".local", REPO_ROOT / ".cache" / "local"):
        cand = base / "openclare" / "target" / "release" / exe_name
        if cand.is_file():
            return cand
    return REPO_ROOT / ".local" / "openclare" / "target" / "release" / exe_name


__all__ = ["REPO_ROOT", "resolve_blender_bin", "resolve_openclare_bin"]
