"""Tests for total-3d scripts (side_by_side, clash_check)."""

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

import side_by_side

SCRIPTS_DIR = Path(__file__).resolve().parent


def _find_blender() -> str | None:
    for env_key in ("BLENDER_BIN", "BLENDER_EXE"):
        val = os.environ.get(env_key, "").strip()
        if val and Path(val).is_file():
            return val
    if shutil.which("blender"):
        return shutil.which("blender")
    prog_files = os.environ.get("ProgramFiles", "").strip()
    if prog_files:
        bf_dir = Path(prog_files) / "Blender Foundation"
        if bf_dir.is_dir():
            for candidate in sorted(bf_dir.glob("Blender */blender.exe"), reverse=True):
                if candidate.is_file():
                    return str(candidate)
    return None


def test_side_by_side_single_and_multi_pair(tmp_path: Path):
    ref_a = tmp_path / "ref_a.png"
    ren_a = tmp_path / "ren_a.png"
    ref_b = tmp_path / "ref_b.png"
    ren_b = tmp_path / "ren_b.png"

    Image.new("RGBA", (200, 100), (255, 0, 0, 128)).save(ref_a)
    Image.new("RGB", (100, 100), (0, 255, 0)).save(ren_a)
    Image.new("RGB", (150, 150), (0, 0, 255)).save(ref_b)
    Image.new("RGB", (300, 150), (255, 255, 0)).save(ren_b)

    single_out = tmp_path / "out_single.png"
    assert side_by_side.main(["--ref", str(ref_a), "--render", str(ren_a), "--title", "front", "--height", "128", "--out", str(single_out)]) == 0
    with Image.open(single_out) as img:
        assert img.mode == "RGB"
        assert img.width > 256 and img.height > 128

    multi_out = tmp_path / "out_multi.png"
    rc = side_by_side.main(
        [
            "--pair",
            f"front:{ref_a}:{ren_a}",
            "--pair",
            f"side:{ref_b}:{ren_b}",
            "--height",
            "100",
            "--out",
            str(multi_out),
        ]
    )
    assert rc == 0
    with Image.open(multi_out) as img:
        assert img.height > 250


def test_side_by_side_missing_input_fails(tmp_path: Path):
    rc = side_by_side.main(["--ref", str(tmp_path / "missing.png"), "--render", str(tmp_path / "missing2.png"), "--out", str(tmp_path / "out.png")])
    assert rc == 1


def _meridian_file(relative, expected):
    root = os.environ.get("TOTAL_REFS_DIR")
    if not root:
        pytest.skip("requires the authorized Meridian production references")
    source = Path(root) / "meridian" / relative
    if not source.is_file():
        pytest.skip(f"missing Meridian reference: {relative}")
    assert hashlib.sha256(source.read_bytes()).hexdigest() == expected
    return source.resolve()


def _check(tmp_path, source, options, *, before=None, success=True):
    blender = _find_blender()
    if not blender:
        pytest.skip("Blender executable not found")
    out = tmp_path / "report.json"
    out.unlink(missing_ok=True)
    cmd = [blender, "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "7"]
    if source.suffix == ".blend":
        cmd.append(str(source))
    else:
        options = ["--glb", str(source), "--fps", "30", *options]
    if before:
        cmd.extend(["--python-expr", before])
    cmd.extend(["-P", str(SCRIPTS_DIR / "clash_check.py"), "--", *options, "--out", str(out)])
    res = subprocess.run(cmd, capture_output=True, timeout=150, env={
        **os.environ, "BLENDER_USER_RESOURCES": str(tmp_path / "resources"),
    })
    assert res.returncode == (0 if success else 1), (res.stderr + res.stdout)[-1400:]
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["pass"] is success
    return report


@pytest.mark.parametrize("extension,digest", [
    ("blend", "9c0cfe642a46dc0203e9e5e413b78363334c2652ed93af42288ee9ca95ec4816"),
    ("glb", "4bc064c0f725b368ef3b62c5a7a0f6ccc075835a2f9af0dcaa27526725c3548c"),
])
def test_rigid_timeline_checks_only_between_groups(tmp_path, extension, digest):
    watch = _meridian_file(f"watch/delivery/LowTide.{extension}", digest)
    options = "--timeline 0 120 --group Case Band --group Lid --group Tide --group Minute --group Hour"
    result = _check(tmp_path, watch, options.split())
    assert result["fps"] == 30
    assert result["pairs_per_frame"] == 14
    assert result["sampled_frames"] == list(range(121))
    assert not result["clashes"]


def test_timeline_keeps_initial_intersections_while_armature_subtracts_rest(tmp_path):
    book = _meridian_file("book/delivery/Pelagos.blend", "a65b8fc7592fb184b222fa6b971b0fd42c101cbcd2349a86af77f705b22f4ddb")
    pose = "import bpy; o=bpy.data.objects['Folio1']; o.location.z=-0.00127; o.rotation_euler.x=0.01"
    result = _check(tmp_path, book, "--timeline 0 7 --step 3 --group Folio1 --group Folio2".split(),
                    before=pose, success=False)
    assert result["sampled_frames"] == [0, 3, 6, 7]
    assert [c["frame"] for c in result["clashes"]] == result["sampled_frames"]
    armature = "--armature Armature --actions Passage_Wake --objects Folio1 Folio2 --step 105"
    report = _check(tmp_path, book, armature.split(), before=pose)
    assert report["rest_pairs_ignored"] == [["Folio1", "Folio2"]]
    assert report["actions_checked"][0]["sampled"] == 3
    duplicate = _check(tmp_path, book, "--timeline 0 7 --group Folio1 --group Folio1".split(), success=False)
    assert "duplicate mesh" in duplicate["error"]
