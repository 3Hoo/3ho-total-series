"""Isolated fitting regressions using the approved, editable Meridian watch."""

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("base_fit.py")
WATCH = "9c0cfe642a46dc0203e9e5e413b78363334c2652ed93af42288ee9ca95ec4816"


def invoke(path, *args, success=True):
    blender = os.getenv("BLENDER_BIN") or shutil.which("blender")
    if not blender:
        pytest.skip("Blender is required")
    result = subprocess.run(
        [
            blender,
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            path,
            "--python-exit-code",
            "1",
            *args,
        ],
        timeout=90,
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == (0 if success else 1), (result.stdout + result.stderr)[-1500:]
    return result.stdout + result.stderr


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    root = os.getenv("TOTAL_REFS_DIR")
    if not root or not (watch := Path(root) / "meridian/watch/delivery/LowTide.blend").is_file():
        pytest.skip("Requires approved Meridian watch")
    assert hashlib.sha256(watch.read_bytes()).hexdigest() == WATCH
    path = tmp_path_factory.mktemp("fitting") / "registered.blend"
    invoke(
        watch,
        "--python-expr",
        """
import bpy,sys
base=bpy.data.objects['Band']
target=base.copy()
target.data=base.data.copy()
target.name='Guide'
bpy.context.scene.collection.objects.link(target)
group=base.vertex_groups.new(name='Movable')
width=base.dimensions.x
for v in target.data.vertices:
    group.add([v.index],max(0.,min(1.,v.co.x/(.4*width))),'REPLACE')
    v.co.x*=1.04
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1],copy=True)
""",
        "--",
        path,
    )
    yield path
    assert hashlib.sha256(watch.read_bytes()).hexdigest() == WATCH


def run(source, out, *args):
    invoke(source, "-P", SCRIPT, "--", *args, "--out", out)
    result = json.loads((out / "report.json").read_bytes())
    assert hashlib.sha256(source.read_bytes()).hexdigest() == result["source_sha256"]
    return result


@pytest.mark.parametrize("option", ["--corresponding", "--subdivide"])
def test_fit_and_reopen(source, tmp_path, option):
    common = ["--object", "Band", "--target", "Guide", "--cut", "X", "0"]
    out = tmp_path / "fit"
    runargs = ["fit", *common, "--group", "Movable", "--limit-mm", "3", option]
    result = run(source, out, *runargs)
    assert result["moved"] > 0 and result["protected"] > 0
    assert result["after"]["to_target"]["mean_mm"] < result["before"]["to_target"]["mean_mm"]
    assert result["after"]["from_target"]["mean_mm"] <= result["before"]["from_target"]["mean_mm"]
    assert result["after"]["sections"][0]["source"]["span_mm"][2] > 60
    assert result["trials"][-1]["nonadjacent_pairs"] == 0
    if option == "--subdivide":
        assert 0 < result["applied"] < 1 and result["trials"][0]["flipped_or_flat"] > 0
        assert result["triangles"] == 4992
    else:
        assert result["applied"] == 1 and result["triangles"] == 1248
    path = out / "fit.blend"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == result["output_sha256"]
    checked = run(path, tmp_path / "check", "compare", *common)
    for key in ("to_target", "from_target", "sections"):
        assert checked[key] == result["after"][key]
    assert "FileExistsError" in invoke(
        source, "-P", SCRIPT, "--", *runargs, "--out", out, success=False
    )


def test_cover_views(source, tmp_path):
    result = run(
        source,
        tmp_path / "sweep",
        "cover",
        "--object",
        "Tide",
        "--cover",
        "Case",
        "Band",
        "Lid",
        "--step",
        "45",
        "--elevations",
        "0",
        "30",
    )
    views = result["views"]
    assert len(views) == 16
    assert views[0]["fraction"] == 1 and views[4]["fraction"] == 0
    assert any(0 < r["fraction"] < 1 for r in views if r["fraction"] is not None)
