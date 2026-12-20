"""Process-isolated CLI wrapper for OpenClare (`GPL-3.0-or-later`)."""

from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from total_retopo.paths import resolve_openclare_bin

_RE_GUIDES = re.compile(r"guides\s+(\d+)\s+edges along the guide curves,\s+(\d+)\s+breaks")
_RE_SHARP = re.compile(r"(\d+)\s+hard edges along the curves drawn as sharp")
_RE_GROUPS = re.compile(r"groups\s+(\d+)\s+edges along their borders,\s+(\d+)\s+faces across a border")
_RE_OUTPUT = re.compile(r"output\s+(\d+)\s+vertices,\s+(\d+)\s+faces\s+\((\d+)\s+quads,\s+(\d+)\s+triangles,\s+(\d+)\s+n-gons\)")


def parse_openclare_stdout(stdout: str) -> dict[str, Any]:
    """Extract solver diagnostics, fallback flags, guide alignment, and group counts from OpenClare stdout."""
    fell_back = ("the integer-grid chain did the job" in stdout) or ("meshed by the integer-grid chain instead" in stdout)
    guides_edges = None
    guides_breaks = None
    sharp_edges = None
    group_border_edges = None
    faces_across_groups = None

    if m := _RE_GUIDES.search(stdout):
        guides_edges = int(m.group(1))
        guides_breaks = int(m.group(2))
    if m := _RE_SHARP.search(stdout):
        sharp_edges = int(m.group(1))
    if m := _RE_GROUPS.search(stdout):
        group_border_edges = int(m.group(1))
        faces_across_groups = int(m.group(2))

    summary: dict[str, Any] = {
        "fell_back_to_integer_grid": fell_back,
        "guides_edges": guides_edges,
        "guides_breaks": guides_breaks,
        "sharp_edges_along_curves": sharp_edges,
        "group_border_edges": group_border_edges,
        "faces_across_groups": faces_across_groups,
    }
    if m := _RE_OUTPUT.search(stdout):
        summary.update(
            {
                "vertices": int(m.group(1)),
                "faces": int(m.group(2)),
                "quads": int(m.group(3)),
                "triangles": int(m.group(4)),
                "ngons": int(m.group(5)),
            }
        )
    return summary


def _run_subprocess(cmd: list[str], timeout_s: int) -> tuple[int, float, str, str]:
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            encoding="utf-8",
            errors="replace",
        )
        return proc.returncode, round(time.perf_counter() - t0, 3), proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as exc:
        return -999, round(time.perf_counter() - t0, 3), (exc.stdout or ""), f"TIMEOUT after {timeout_s}s"


def remesh_openclare(
    input_obj: str | Path,
    output_obj: str | Path,
    *,
    target_quads: int = 3500,
    preset: str = "organic",
    method: str | None = None,
    symmetry: str | None = None,
    crease_angle: float | str | None = None,
    curves_path: str | Path | None = None,
    density_path: str | Path | None = None,
    density_contrast: float | None = None,
    groups_path: str | Path | None = None,
    poles_path: str | Path | None = None,
    cross_field_path: str | Path | None = None,
    alignment: float | None = None,
    creases_out_path: str | Path | None = None,
    quads_around: int | None = None,
    adaptivity: float | None = None,
    draft: bool = False,
    notes: bool = True,
    symmetry_timeout_s: int = 120,
    timeout_s: int = 240,
    fallback_nosym_on_timeout: bool = True,
    allow_guides_with_integer_grid: bool = False,
    openclare_bin: Path | None = None,
) -> dict[str, Any]:
    """Run OpenClare `remesh` in an isolated subprocess with `integer-grid` guide guard and `--symmetry` fallback."""
    exe = Path(openclare_bin) if openclare_bin is not None else resolve_openclare_bin()
    if not exe.is_file():
        raise FileNotFoundError(f"OpenClare binary not found at {exe}; set OPENCLARE_BIN")

    has_guides = any(
        p is not None for p in (curves_path, density_path, groups_path, poles_path, cross_field_path)
    )
    if method == "integer-grid" and has_guides and not allow_guides_with_integer_grid:
        raise ValueError(
            "OpenClare `--method integer-grid` discards `--curves`, `--density`, `--groups`, `--poles`, and `--cross-field`. "
            "Use default `quad-layout` (method=None) when passing guides."
        )

    src = Path(input_obj)
    dst = Path(output_obj)
    dst.parent.mkdir(parents=True, exist_ok=True)

    def build_cmd(sym: str | None) -> list[str]:
        cmd = [str(exe), "remesh", str(src), str(dst), "--quads", str(target_quads), "--preset", preset]
        if method:
            cmd.extend(["--method", method])
        if sym and sym != "none":
            cmd.extend(["--symmetry", sym])
        if crease_angle is not None:
            cmd.extend(["--crease-angle", str(crease_angle)])
        if curves_path is not None:
            cmd.extend(["--curves", str(curves_path)])
        if density_path is not None:
            cmd.extend(["--density", str(density_path)])
        if density_contrast is not None:
            cmd.extend(["--density-contrast", str(density_contrast)])
        if groups_path is not None:
            cmd.extend(["--groups", str(groups_path)])
        if poles_path is not None:
            cmd.extend(["--poles", str(poles_path)])
        if cross_field_path is not None:
            cmd.extend(["--cross-field", str(cross_field_path)])
        if alignment is not None:
            cmd.extend(["--alignment", str(alignment)])
        if creases_out_path is not None:
            Path(creases_out_path).parent.mkdir(parents=True, exist_ok=True)
            cmd.extend(["--creases-out", str(creases_out_path)])
        if quads_around is not None:
            cmd.extend(["--quads-around", str(quads_around)])
        if adaptivity is not None:
            cmd.extend(["--adaptivity", str(adaptivity)])
        if draft:
            cmd.append("--draft")
        if notes:
            cmd.append("--notes")
        return cmd

    sym_used = symmetry
    sym_timed_out = False
    first_timeout = symmetry_timeout_s if (symmetry and symmetry != "none" and fallback_nosym_on_timeout) else timeout_s
    rc, dt, stdout, stderr = _run_subprocess(build_cmd(symmetry), first_timeout)

    if rc != 0 and symmetry and symmetry != "none" and fallback_nosym_on_timeout:
        sym_timed_out = True
        sym_used = None
        rc, dt2, stdout, stderr = _run_subprocess(build_cmd(None), timeout_s)
        dt = dt2

    if rc != 0:
        raise RuntimeError(
            f"OpenClare remesh failed (exit {rc}, symmetry={sym_used}) in {dt}s:\n"
            f"STDOUT:\n{stdout[-800:]}\nSTDERR:\n{stderr[-800:]}"
        )

    parsed = parse_openclare_stdout(stdout)
    groups_out = dst.with_suffix(".groups")
    return {
        "output": str(dst),
        "preset": preset,
        "method_requested": method or "quad-layout",
        "symmetry_requested": symmetry,
        "symmetry_used": sym_used,
        "symmetry_fallback_triggered": sym_timed_out,
        "time_s": dt,
        "groups_out_file": str(groups_out) if groups_out.is_file() else None,
        "creases_out_file": str(creases_out_path) if (creases_out_path and Path(creases_out_path).is_file()) else None,
        "parsed": parsed,
        "stdout": stdout,
    }


def measure_openclare(
    source_obj: str | Path,
    quads_obj: str | Path,
    *,
    target_quads: int | None = None,
    creases_path: str | Path | None = None,
    timeout_s: int = 120,
    openclare_bin: Path | None = None,
) -> dict[str, Any]:
    """Run `openclare measure ... --json` and return parsed quality metrics."""
    exe = Path(openclare_bin) if openclare_bin is not None else resolve_openclare_bin()
    cmd = [str(exe), "measure", str(source_obj), str(quads_obj), "--json"]
    if target_quads is not None:
        cmd.extend(["--target", str(target_quads)])
    if creases_path is not None:
        cmd.extend(["--creases", str(creases_path)])
    rc, dt, stdout, stderr = _run_subprocess(cmd, timeout_s)
    if rc != 0:
        raise RuntimeError(f"OpenClare measure failed (exit {rc}):\n{stderr[-600:]}")
    metrics = json.loads(stdout)
    metrics["_measure_time_s"] = dt
    return metrics


def analyse_openclare(
    input_obj: str | Path,
    *,
    target_quads: int = 4000,
    preset: str = "organic",
    timeout_s: int = 60,
    openclare_bin: Path | None = None,
) -> str:
    """Run `openclare analyse` and return diagnostic sizing summary."""
    exe = Path(openclare_bin) if openclare_bin is not None else resolve_openclare_bin()
    rc, _, stdout, stderr = _run_subprocess(
        [str(exe), "analyse", str(input_obj), "--quads", str(target_quads), "--preset", preset],
        timeout_s,
    )
    if rc != 0:
        raise RuntimeError(f"OpenClare analyse failed (exit {rc}):\n{stderr[-600:]}")
    return stdout


__all__ = [
    "analyse_openclare",
    "measure_openclare",
    "parse_openclare_stdout",
    "remesh_openclare",
]
