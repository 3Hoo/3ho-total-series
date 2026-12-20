"""Unit and integration tests for `total-retopo`."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from total_retopo import (
    PROFILE_DEFAULTS,
    GuideCurveSpec,
    parse_obj_vf,
    parse_openclare_stdout,
    remesh_openclare,
    resolve_blender_bin,
    resolve_openclare_bin,
    retopo_asset,
    write_curves_file,
    write_density_file,
    write_groups_file,
)
from total_retopo.paths import REPO_ROOT


def test_portable_openclare_resolution(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    fake_exe = tmp_path / "openclare.exe"
    fake_exe.write_bytes(b"")
    monkeypatch.setenv("OPENCLARE_BIN", str(fake_exe))
    assert resolve_openclare_bin() == fake_exe

    monkeypatch.delenv("OPENCLARE_BIN", raising=False)
    monkeypatch.delenv("OPENCLARE_EXE", raising=False)
    resolved = resolve_openclare_bin()
    assert resolved.is_absolute()
    assert "klklp" not in str(resolved).lower()


def test_profile_defaults_and_static_lod_contract():
    assert set(PROFILE_DEFAULTS.keys()) == {
        "deform_socket",
        "thin_shell",
        "hard_surface",
        "organic_hybrid",
        "static_lod",
    }
    assert PROFILE_DEFAULTS["thin_shell"].extract_outer is True
    assert PROFILE_DEFAULTS["hard_surface"].crease_angle == 30.0
    assert PROFILE_DEFAULTS["deform_socket"].preset == "animation"
    assert PROFILE_DEFAULTS["static_lod"].method == "decimate"


def test_integer_grid_with_guides_rejected(tmp_path: Path):
    fake_exe = tmp_path / "openclare.exe"
    fake_exe.write_bytes(b"")
    in_obj = tmp_path / "in.obj"
    in_obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
    curves = tmp_path / "c.txt"
    curves.write_text("0 0 0\n1 0 0\n", encoding="utf-8")

    with pytest.raises(ValueError, match="integer-grid"):
        remesh_openclare(
            in_obj,
            tmp_path / "out.obj",
            method="integer-grid",
            curves_path=curves,
            openclare_bin=fake_exe,
        )

    cf = tmp_path / "cf.txt"
    cf.write_text("1 0 0 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="integer-grid"):
        remesh_openclare(
            in_obj,
            tmp_path / "out.obj",
            method="integer-grid",
            cross_field_path=cf,
            openclare_bin=fake_exe,
        )


def test_parse_openclare_stdout():
    sample = """
output   2956 vertices, 2847 faces (2847 quads, 0 triangles, 0 n-gons), edge length 0.0378
guides   42 edges along the guide curves, 1 breaks
         14 hard edges along the curves drawn as sharp
groups   18 edges along their borders, 3 faces across a border
note     the integer-grid chain did the job
"""
    parsed = parse_openclare_stdout(sample)
    assert parsed["fell_back_to_integer_grid"] is True
    assert parsed["vertices"] == 2956
    assert parsed["quads"] == 2847
    assert parsed["guides_edges"] == 42
    assert parsed["guides_breaks"] == 1
    assert parsed["sharp_edges_along_curves"] == 14
    assert parsed["group_border_edges"] == 18
    assert parsed["faces_across_groups"] == 3


def test_guide_writers_and_obj_parser(tmp_path: Path):
    obj = tmp_path / "tri.obj"
    obj.write_text(
        "v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 2\nf 1/1 2/2 3/3\nf 1 2 4\n",
        encoding="utf-8",
    )
    verts, faces = parse_obj_vf(obj)
    assert len(verts) == 4
    assert len(faces) == 2

    dens = write_density_file(
        obj,
        tmp_path / "d.txt",
        hotspots=[((0.0, 0.0, 0.0), 0.5, 1.0)],
        base_weight=0.2,
        z_tapers=[(1.0, 2.0, 0.5)],
    )
    weights = [float(x) for x in dens.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(weights) == 4
    assert abs(weights[0] - 1.0) < 1e-4
    assert weights[3] <= 0.11

    grp = write_groups_file([1, 2], tmp_path / "g.txt")
    assert grp.read_text(encoding="utf-8") == "1\n2\n"

    crv = write_curves_file(
        [("eye", [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)], True, False, True)],
        tmp_path / "c.txt",
    )
    txt = crv.read_text(encoding="utf-8")
    assert "closed\nsharp\n0.000000 0.000000 0.000000" in txt
    assert GuideCurveSpec(label="neck", kind="slice_loop").to_dict()["kind"] == "slice_loop"


def test_real_openclare_and_blender_integration(tmp_path: Path):
    oc = resolve_openclare_bin()
    bl = resolve_blender_bin()
    spot = REPO_ROOT / ".local" / "research_total_retopo" / "inputs" / "05_prop_organic.obj"
    if not (oc.is_file() and bl.is_file() and spot.is_file()):
        pytest.skip("Optional compiled openclare.exe / Blender / spot fixture not present")

    out_glb = tmp_path / "spot_retopo.glb"
    rep = retopo_asset(
        spot,
        out_glb,
        profile="organic_hybrid",
        target_quads=1500,
        skip_hygiene=True,
        work_dir=tmp_path / "work",
    )
    assert out_glb.is_file()
    assert rep["stages"]["openclare"]["parsed"]["quads"] > 1000
    assert rep["stages"]["measure"]["quads"] > 1000
    assert rep["stages"]["measure"]["non_manifold_edges"] == 0
