"""Tests for Blender driver script generation, synthetic pass ingestion, CLI, and portability."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from total_pixel.aseprite_io import export_frameset_to_aseprite
from total_pixel.blender_bake import (
    BlenderBakeSpec,
    generate_blender_pixel_script,
    ingest_blender_passes,
)
from total_pixel.cli import main as cli_main
from total_pixel.frames import Frame, FrameSet, PROJECTION_PRESETS
from total_pixel.paths import resolve_blender_bin


def test_generate_blender_pixel_script_valid_python_ast():
    spec = BlenderBakeSpec(
        mesh_path="assets/hero.glb",
        out_dir="out/passes",
        width=48,
        height=64,
        projection=PROJECTION_PRESETS["topdown_8way"],
        frame_start=1,
        frame_end=4,
        frame_step=1,
        target_engine="ue5.9_ue6",
    )
    script = generate_blender_pixel_script(spec)
    tree = ast.parse(script)
    assert tree is not None
    assert "ORTHO" in script
    assert "filter_size = 0.01" in script
    assert "film_transparent = True" in script
    assert "TP_NormalCam" in script


def test_ingest_blender_passes_synthetic_2d_roundtrip(tmp_path):
    # Pure synthetic 2D pass PNGs (no primitive 3D rendering).
    spec = BlenderBakeSpec(
        mesh_path="unused.glb",
        out_dir=str(tmp_path),
        width=16,
        height=16,
        directions=("S", "E"),
        frame_start=1,
        frame_end=2,
    )
    for d in ("S", "E"):
        for fi in (1, 2):
            stem = f"{d}_{fi:04d}"
            base = np.zeros((16, 16, 4), dtype=np.uint8)
            base[4:12, 5:11] = (180, 120, 90, 255)
            Image.fromarray(base, mode="RGBA").save(tmp_path / f"{stem}_base.png")

            norm = np.full((16, 16, 3), (20, 20, 20), dtype=np.uint8)
            norm[4:12, 5:11] = (128, 110, 252)
            Image.fromarray(norm, mode="RGB").save(tmp_path / f"{stem}_normal.png")

            height = np.zeros((16, 16), dtype=np.uint8)
            height[4:12, 5:11] = 200
            Image.fromarray(height, mode="L").save(tmp_path / f"{stem}_height.png")

            pid = np.zeros((16, 16), dtype=np.uint8)
            pid[4:12, 5:11] = 3
            Image.fromarray(pid, mode="L").save(tmp_path / f"{stem}_part_id.png")

    fs = ingest_blender_passes(tmp_path, spec)
    assert len(fs.frames) == 4
    assert fs.tags == {"S": (0, 1), "E": (2, 3)}
    # Background normal must be sanitized to neutral #8080FF
    assert tuple(fs.frames[0].normal_3d[0, 0]) == (128, 128, 255)
    assert tuple(fs.frames[0].normal_3d[6, 6]) == (128, 110, 252)


def test_aseprite_missing_binary_error_message(monkeypatch, tmp_path):
    monkeypatch.setenv("ASEPRITE_BIN", str(tmp_path / "nonexistent_aseprite.exe"))
    fs = FrameSet(frames=[Frame(base=np.zeros((8, 8, 4), dtype=np.uint8))], width=8, height=8, pivot=(4, 7))
    with pytest.raises(FileNotFoundError, match="ASEPRITE_BIN"):
        export_frameset_to_aseprite(fs, tmp_path / "out.aseprite", use_cli=True)


def test_cli_list_presets_bake_check_review(tmp_path, capsys):
    assert cli_main(["list-presets"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert "topdown_8way" in payload["projections"]
    assert "dnf_action" in payload["styles"]

    # Bake tileset via CLI -> check -> review
    ts_prefix = tmp_path / "grass"
    assert cli_main(["bake-tileset", "--out", str(ts_prefix), "--layout", "cardinal16", "--tile-size", "16"]) == 0
    mp = capsys.readouterr().out.strip()
    assert cli_main(["check", mp]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True
    assert cli_main(["review", mp, "--out", str(tmp_path / "grass_review.png"), "--zoom", "2"]) == 0
    assert (tmp_path / "grass_review.png").is_file()


def test_portable_blender_resolver_no_crash():
    p = resolve_blender_bin()
    assert isinstance(p, Path)
