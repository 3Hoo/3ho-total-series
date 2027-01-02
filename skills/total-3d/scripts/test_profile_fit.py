"""Optional approved Corsair fixture under TOTAL_REFS_DIR/highpoly."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

SCRIPT = Path(__file__).with_name("profile_fit.py")


def fixture(name, sha):
    root = os.getenv("TOTAL_REFS_DIR")
    if not root or not (p := Path(root) / "highpoly" / name).is_file():
        pytest.skip(f"Requires approved highpoly/{name}")
    with p.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == sha
    return p


def test_profile_real_cutout(tmp_path):
    source = fixture(
        "corsair-decimated.glb",
        "f33766d912ee84e61dd4b4198a75e47eadcb776a1cb0914025d862f3bee2624c",
    )
    art = fixture(
        "corsair-profile.png",
        "a28be7eb60e0a6f579522fa7a8bc204c0285c9d98407825afa55eab455466045",
    )
    out = tmp_path / "result"
    args = [
        sys.executable,
        SCRIPT,
        source,
        art,
        "--height-mm",
        "118.88",
        "--max-shift-mm",
        "2",
        "--holes",
        "2",
    ]
    subprocess.run(
        [*args, "--close-mm", "0.3", "--polish-mm", "0.25", "--out", out],
        check=True,
        timeout=180,
    )
    report = json.loads((out / "report.json").read_bytes())
    assert report["after"]["iou"] > 0.985 > report["before"]["iou"]
    assert report["after"]["p95_px"] < report["before"]["p95_px"]
    assert report["flap_faces_removed"] == 4 and report["caps"] == 1
    assert report["bvh_pairs"][0] > 0 and report["bvh_pairs"][-1] == 0
    assert not any(
        report["output"][key]
        for key in ("boundary", "over_two", "winding", "zero_area")
    )
    assert report["output"]["components"] == 6
    assert report["max_movement_mm"] <= 2.25
    assert all(
        (out / name).is_file() for name in ("candidate.glb", "before.png", "after.png")
    )
    from total_core.glb_io import load_glb

    weights = np.zeros(report["input"]["vertices"], "f")
    np.save(tmp_path / "locked.npy", weights)
    locked = tmp_path / "locked"
    subprocess.run(
        [*args, "--weights", tmp_path / "locked.npy", "--out", locked],
        check=True,
        timeout=90,
    )
    (original,) = load_glb(source, coordinates="blender").surfaces
    (kept,) = load_glb(locked / "candidate.glb", coordinates="blender").surfaces
    np.testing.assert_array_equal(kept.indices, original.indices)
    np.testing.assert_allclose(
        kept.positions, original.positions * report["scale"], rtol=1e-6
    )
