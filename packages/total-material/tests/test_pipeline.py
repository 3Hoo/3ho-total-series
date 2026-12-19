from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import cv2
import numpy as np
import pytest


PACKAGES = Path(__file__).resolve().parents[2]


def test_production_has_no_producer_dependency():
    forbidden = re.compile(
        r"total[._]?(?:head|prop|body)\b|_HEAD_PARTS|_SCHEMAS\b|(?:asset|bindings)\.json"
        r"|research[/\\]+legacy-models|total\.preview\.bindings|\blegacy\b", re.I,
    )
    violations = []
    for name in ("total-core/total_core", "total-core/src", "total-texture/total_texture",
                 "total-material/total_material", "total-material/total_preview"):
        sources = [p for p in (PACKAGES / name).rglob("*") if p.suffix in {".py", ".rs", ".pyi", ".glsl"}]
        assert sources
        for path in sources:
            for number, line in enumerate(path.read_text(encoding="utf8").splitlines(), 1):
                if forbidden.search(line):
                    violations.append((str(path.relative_to(PACKAGES)), number, line))
    assert not violations


def _run(folder, tool, operation, *args):
    exe = Path(sys.executable).with_name(tool + (".exe" if os.name == "nt" else ""))
    subprocess.run([exe, operation, *args], cwd=folder, check=True, timeout=180)


def _json(path):
    return json.loads(path.read_bytes())


def test_generic_end_to_end(tmp_path, monkeypatch):
    from total_texture.camera import build_views
    from total_texture.geometry import load_scene
    from total_texture.raster import render_visibility
    from total_material.scene import load_scene as material_scene

    monkeypatch.syspath_prepend(str(PACKAGES / "total-core/tests"))
    from cc0_glb import split_chest

    path = split_chest(tmp_path / "mesh.glb")
    digest = sha256(path.read_bytes()).hexdigest()
    assert list(tmp_path.iterdir()) == [path] and b"\x89PNG" not in path.read_bytes()
    mesh = ["--mesh", path.name]
    license_args = ["--source-license", "CC0-1.0"]
    target = ["--slot", "HydraulicPiston", "--uv-set", "TEXCOORD_2"]
    _run(tmp_path, "total-texture", "guides", *mesh, *license_args, *target, "--size", "256", "--out", "guides")
    views = _json(tmp_path / "guides/views.json")
    images = tmp_path / "images"
    images.mkdir()
    for entry in views["views"]:
        shutil.copyfile(tmp_path / "guides" / entry["images"]["color_id"]["path"],
                        images / (entry["camera"]["view_id"] + ".png"))
    _run(tmp_path, "total-texture", "bake", *mesh, *target, "--guides", "guides", "--image-license", "CC0-1.0",
         "--images", "images", "--size", "256", "--out", "baked")
    ramps = [dict(signal="z", strength=.8, stops=[[0, [.12, .05, .01]], [.7, [.94, .67, .31]]])]
    (tmp_path / "ramps.json").write_text(json.dumps(ramps), encoding="utf8")
    _run(tmp_path, "total-texture", "gradient", *mesh, *target, "--textures", "baked",
         "--ramps", "ramps.json", "--out", "graded")
    scene = load_scene(path, source_license="CC0-1.0", uv_set="TEXCOORD_2")
    sid = next(i for i, s in enumerate(scene.surfaces) if s["surface_id"] == "7:1:0")
    count = 0
    for cam in build_views(*scene.bounds, 256):
        ids, depth, normals, back = render_visibility(scene, cam)
        selected = (ids >= 0) & ~back & (scene.surface_ids[ids] == sid)
        if selected.sum() > count:
            count = selected.sum()
            layer = dict(view_id=cam.view_id, rgba="decal.png", surface="surface.npz",
                         detail_normal="relief.png", source_license="CC0-1.0")
            paint = np.zeros((256, 256, 4), np.uint8)
            paint[selected] = [20, 130, 240, 230]
            assert cv2.imwrite(str(tmp_path / "decal.png"), paint)
            np.savez(tmp_path / "surface.npz", depth_m=depth, normal_world=normals)
    assert count > 0
    assert cv2.imwrite(str(tmp_path / "relief.png"), np.full((256, 256, 3), [230, 204, 128], np.uint8))
    (tmp_path / "decal.json").write_text(json.dumps(layer), encoding="utf8")
    _run(tmp_path, "total-texture", "decal", *mesh, "--textures", "graded", "--surface", "7:1:0",
         "--decal", "decal.json", "--out", "painted")
    _run(tmp_path, "total-material", "define", *mesh, "--textures", "painted", "--out", "part")
    _run(tmp_path, "total-preview", "render", "--material", "part", "--out", "sheet")
    assert (tmp_path / "part/sheet.png").read_bytes() == (tmp_path / "sheet/sheet.png").read_bytes()
    recipe = _json(tmp_path / "part/recipe.json")
    assert len(recipe["instances"]) == 8 and recipe["glb_sha256"] == digest
    bound = {(r["surface_id"], k): v for r in recipe["instances"] for k, v in r["textures"].items()}
    manifest = tmp_path / "painted/textures.json"
    maps = _json(manifest)["maps"]
    assert len(bound) == len(maps) == 3
    for m in maps:
        slot = bound[m["surface_id"], m["semantic"]]
        assert slot["sha256"] == m["sha256"] and slot["uv_set"] == "TEXCOORD_2"
    transform = np.eye(4).tolist()
    placements = [dict(id="placed", material="part/material.json", transform=transform,
                       overrides=[dict(surface_id="7:1:0", tint=[1., .4, .4])])]
    (tmp_path / "assembly.json").write_text(json.dumps(dict(assembly_id="fit", placements=placements)), encoding="utf8")
    _run(tmp_path, "total-material", "calibrate", "--assembly", "assembly.json", "--out", "fit")
    _run(tmp_path, "total-material", "recipe", "--material", "fit", "--out", "export")
    exported = _json(tmp_path / "export/recipe.json")
    assert exported == _json(tmp_path / "fit/recipe.json")
    assert [s["surface_id"] for s in exported["instances"] if s["vectors"]["BaseColorTint"] != [1, 1, 1]] == ["7:1:0"]
    assert sha256(path.read_bytes()).hexdigest() == digest
    _run(tmp_path, "total-preview", "render", *mesh, *license_args, "--out", "bare")
    assert not any(i["textures"] for i in _json(tmp_path / "bare/recipe.json")["instances"])
    factor = [.5, .5, .5, 1]
    affected, _, _ = material_scene(path, texture_set=manifest, spec={"defaults": {"base_factor": factor}})
    assert all(s.base_factor == tuple(factor) for s in affected.materials.slots)
    bad = _json(manifest)
    bad["maps"][0]["surface_id"] = "7:1:1"
    alternate = manifest.with_name("renamed.json")
    alternate.write_text(json.dumps(bad), encoding="utf8")
    with pytest.raises(ValueError):
        material_scene(path, texture_set=alternate)
    changed = manifest.parent / maps[0]["path"]
    changed.write_bytes(b"modified")
    with pytest.raises(ValueError, match="SHA-256"):
        material_scene(path, texture_set=manifest)
