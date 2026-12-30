"""Offline CLI checks. Optional real fixtures live in TOTAL_REFS_DIR/highpoly."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

SCRIPT = Path(__file__).with_name("highpoly.py")
AUDIT = SCRIPT.parents[3] / "packages/total-retopo/total_retopo/static_audit.py"


def reference(name, digest):
    root = os.getenv("TOTAL_REFS_DIR")
    if not root or not (source := Path(root) / "highpoly" / name).is_file():
        pytest.skip(f"Requires approved highpoly/{name}")
    with source.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == digest
    return source


def invoke(out, *args, failure=None):
    result = subprocess.run(
        [sys.executable, SCRIPT, *args, "--out", out],
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
        env={**os.environ, "NUMBA_NUM_THREADS": "4"},
    )
    if failure:
        assert result.returncode != 0 and failure in result.stderr, result.stderr
        return
    assert result.returncode == 0, result.stderr
    report = json.loads((out / "report.json").read_bytes())
    stats = report["output"]
    assert stats["components"] == 1 and stats["euler"] == 2
    assert not any(stats[k] for k in ("zero_area", "over_two", "boundary", "winding"))
    assert stats["self_intersections"] is None
    blender = os.getenv("BLENDER_BIN") or shutil.which("blender")
    if not blender:
        pytest.skip("Requires isolated Blender for intersection checks")
    subprocess.run(
        [
            blender,
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "-P",
            AUDIT,
            "--",
            out / "candidate.glb",
            out / "scan.json",
        ],
        check=True,
        timeout=180,
    )
    scan = json.loads((out / "scan.json").read_bytes())
    assert stats["sha256"] == scan["sha256"]
    assert scan["triangles"] == stats["triangles"]
    assert all(not obj["nonadjacent_pairs"] and not obj["zero_area"] for obj in scan["objects"])
    return report


def test_reject_invalid_grid_and_reused_output(tmp_path):
    pytest.importorskip("total_core._glb")
    pytest.importorskip("numba")
    pytest.importorskip("skimage")
    pytest.importorskip("trimesh")
    source = tmp_path / "missing.glb"
    invoke(tmp_path, "repair", source, "--voxel-mm", "0.2", failure="new output directory")
    invoke(tmp_path / "new", "repair", source, "--voxel-mm", "nan", failure="positive and finite")
    assert not (tmp_path / "new").exists()


def test_open_surface_repair(tmp_path):
    source = reference(
        "carapace.glb", "7b2ad6e6a51477cf0d58b8dd5fc17889678ee45433ec78117d02a4bce98c2f48"
    )
    result = invoke(tmp_path / "closed", "repair", source, "--voxel-mm", "1.67")
    assert result["input"]["triangles"] == 3955210
    assert result["before_repair"]["boundary"] == 78
    assert result["before_repair"]["over_two"] == 20
    np.testing.assert_allclose(result["input"]["span_mm"], result["output"]["span_mm"], atol=1.67)
    assert 0 < result["transfer"]["peak_shift_mm"] < 2.75 * 1.67


def test_direct_and_masked_transfer(tmp_path):
    field = reference("jaw-xyz.npy", "944d06818c4036016fbf4dc5ee961930de2d2f04be5d00ce7de662546bdf3165")
    donor = reference("ivory.glb", "ae48aed265c08998c1d8b20af8ed260731e06ec2296a165c99efe9890984c9ce")
    from total_core.glb_io import load_glb

    pitch = ("--voxel-mm", "0.1312")
    base = tmp_path / "direct"
    invoke(base, "field", field, *pitch, "--origin-mm", "-24.688", "-20.5984", "-38.7104")
    source = base / "candidate.glb"
    (surface,) = load_glb(source).surfaces
    weights = np.clip((-surface.positions[:, 1] - 0.003) / 0.007, 0, 1)
    np.save(tmp_path / "weights.npy", weights)
    args = ("transfer", source, "--donor", donor, *pitch, "--strength", "0.32")
    invoke(tmp_path / "ambiguous", *args, failure="Select one surface")
    np.save(tmp_path / "bad.npy", weights[:-1])
    invoke(
        tmp_path / "invalid",
        *args,
        "--donor-surface",
        "0",
        "--weights",
        tmp_path / "bad.npy",
        failure="one finite weight",
    )
    out = tmp_path / "transfer"
    report = invoke(out, *args, "--donor-surface", "0", "--weights", tmp_path / "weights.npy")
    assert report["transfer"]["fold_seed_vertices"] > 0
    (restored,) = load_glb(out / "candidate.glb").surfaces
    np.testing.assert_array_equal(surface.indices, restored.indices)
    changed = (surface.positions != restored.positions).any(axis=1)
    assert changed.any() and (weights == 0).any() and not changed[weights == 0].any()
