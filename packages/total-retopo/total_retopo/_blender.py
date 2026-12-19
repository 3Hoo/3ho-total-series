"""Shared headless Blender subprocess runner using temp .py files (Windows-safe)."""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from total_retopo.paths import resolve_blender_bin


def run_blender_script(
    script_body: str,
    *,
    blender_bin: Path | None = None,
    timeout_s: int = 120,
    marker: str | None = None,
) -> dict[str, Any]:
    """Execute a Blender Python script via temporary file and return stdout/timing/parsed JSON."""
    exe = Path(blender_bin) if blender_bin is not None else resolve_blender_bin()
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="total_retopo_bl_") as tmp_dir:
        script_path = Path(tmp_dir) / "job.py"
        script_path.write_text(script_body, encoding="utf-8")
        proc = subprocess.run(
            [str(exe), "--background", "--python-exit-code", "1", "--python", str(script_path)],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            encoding="utf-8",
            errors="replace",
        )
    dt = round(time.perf_counter() - t0, 3)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Blender headless job failed (exit {proc.returncode}) in {dt}s:\n"
            f"STDOUT:\n{proc.stdout[-800:]}\nSTDERR:\n{proc.stderr[-800:]}"
        )
    parsed: Any = None
    if marker:
        prefix = f"{marker} "
        for line in proc.stdout.splitlines():
            if line.startswith(prefix):
                parsed = json.loads(line[len(prefix) :])
                break
        if parsed is None:
            raise RuntimeError(
                f"Blender job succeeded but missing marker '{marker}':\n"
                f"STDOUT:\n{proc.stdout[-600:]}\nSTDERR:\n{proc.stderr[-400:]}"
            )
    return {"time_s": dt, "stdout": proc.stdout, "data": parsed}
