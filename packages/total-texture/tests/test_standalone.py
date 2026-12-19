from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import cv2
import numpy as np
import pytest

from total_texture.bake import _scene, bake
from total_texture.guides import guides
from total_texture.repair import MissingEvidence


@pytest.fixture
def standalone(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "total-core/tests"))
    from cc0_glb import split_chest

    mesh = split_chest(tmp_path / "part.glb")
    assert list(tmp_path.iterdir()) == [mesh]
    return mesh


def run(folder, command, *args):
    exe = Path(sys.executable).with_name("total-texture.exe" if os.name == "nt" else "total-texture")
    subprocess.run([exe, command, "--mesh", "part.glb", *args], cwd=folder, check=True)


def observations(folder, meta):
    images = folder / "images"
    images.mkdir()
    for view in meta["views"]:
        name = view["camera"]["view_id"]
        shutil.copyfile(folder / "views" / view["images"]["color_id"]["path"], images / f"{name}.png")
    return images


def test_standalone_transfer_and_repair(standalone, tmp_path):
    run(tmp_path, "guides", "--source-license", "CC0-1.0", "--out", "views", "--size", "256",
        "--slot", "HydraulicPiston", "--uv-set", "TEXCOORD_2")
    root = tmp_path / "views"
    meta = json.loads((root / "views.json").read_bytes())
    assert meta["glb_sha256"] == sha256(standalone.read_bytes()).hexdigest()
    scene = _scene(root, meta)
    selected = [s for s in scene.surfaces if s["selected"]]
    assert len(scene.surfaces) == 8 and len(selected) == 2
    assert [s["surface_id"] for s in selected] == ["7:1:0", "7:1:1"]
    full = tmp_path / "full"
    all_views = guides(dict(glb=standalone, source_license="CC0-1.0", size=256), full)
    for a, b in zip(meta["views"], all_views["views"], strict=True):
        assert a["visibility"] == b["visibility"]
    observations(tmp_path, meta)
    run(tmp_path, "bake", "--guides", "views", "--images", "images", "--image-license", "CC0-1.0",
        "--size", "128", "--save-projection", "--out", "baked")
    out = tmp_path / "baked"
    doc = json.loads((out / "textures.json").read_bytes())
    assert [m["surface_id"] for m in doc["maps"]] == ["7:1:0", "7:1:1"]
    for row, surface in zip(doc["maps"], selected, strict=True):
        assert row["uv_set"] == "TEXCOORD_2" and row["material_index"] == 3
        image = cv2.imread(str(out / row["path"]))
        assert np.all(image[image.any(axis=2), ::-1] == surface["color_rgb"])
        assert image.any()
    run(tmp_path, "repair", "--projection", "baked/7-1-0/projection.npz", "--out", "repair")
    assert (out / doc["maps"][0]["path"]).read_bytes() == (tmp_path / "repair/base_color.png").read_bytes()
    request = tmp_path / "request.json"
    request.write_text(json.dumps(dict(glb="part.glb", views="full", images="images", image_license="CC0-1.0",
                                       surface_ids=["7:1:0"], size=128, uv_set="TEXCOORD_2")), encoding="utf8")
    exe = Path(sys.executable).with_name("total-texture.exe" if os.name == "nt" else "total-texture")
    subprocess.run([exe, "bake", "--request", request.relative_to(tmp_path.parent),
                    "--out", tmp_path / "single"], cwd=tmp_path.parent, check=True)
    assert (tmp_path / "single/base_color.png").read_bytes() == (tmp_path / "repair/base_color.png").read_bytes()
    assert meta["glb_sha256"] == sha256(standalone.read_bytes()).hexdigest()


def test_selection_preserves_shared_atlas_padding(standalone, tmp_path):
    from cc0_glb import untextured_chest, write_glb
    from total_texture import api

    doc, data = untextured_chest()
    for mesh in doc["meshes"]:
        for primitive in mesh["primitives"]:
            primitive["material"] = 0
    path = write_glb(tmp_path / "shared.glb", doc, data)
    options = dict(uv_set="TEXCOORD_1", source_license="CC0-1.0", size=128,
                   ramps=[dict(signal="z", strength=1., stops=[[0, [0, 0, 0]], [1, [1, 0, 0]]])])
    single, full = tmp_path / "one", tmp_path / "all"
    api.gradient(path, out=single, surface_ids=["6:0:0"], **options)
    api.gradient(path, out=full, **options)
    assert (single / "base_color.png").read_bytes() == (full / "6-0-0/base_color.png").read_bytes()


def test_all_slots_and_chained_selection(standalone, tmp_path):
    from total_texture import api

    ramp = [dict(signal="z", strength=.6, stops=[[0, [0, 0, 0]], [1, [1, .3, .2]]])]
    initial = tmp_path / "colors"
    doc = api.gradient(standalone, out=initial, source_license="CC0-1.0", size=128,
                       ramps=ramp, uv_set="TEXCOORD_2")
    assert len(doc["maps"]) == 8
    assert len({row["surface_id"] for row in doc["maps"]}) == 8
    assert all(row["uv_set"] == "TEXCOORD_2" for row in doc["maps"])
    selected = tmp_path / "changed"
    api.gradient(standalone, out=selected, textures=initial, ramps=ramp, surface_ids=["7:1:0"])
    prior = {m["surface_id"]: m["sha256"] for m in doc["maps"]}
    current = json.loads((selected / "textures.json").read_bytes())
    assert len(current["maps"]) == 8
    for m in current["maps"]:
        assert (prior[m["surface_id"]] != m["sha256"]) == (m["surface_id"] == "7:1:0")
        assert sha256((selected / m["path"]).read_bytes()).hexdigest() == m["sha256"]
    with pytest.raises(ValueError, match="UV"):
        api.gradient(standalone, out=tmp_path / "wrong", textures=initial, ramps=ramp, uv_set="TEXCOORD_0")
    assert not (tmp_path / "wrong").exists()


def test_standalone_gradient_decal_chain(standalone, tmp_path):
    from total_texture.camera import build_views
    from total_texture.geometry import load_scene
    from total_texture.raster import render_visibility

    size = 256
    ramps = [dict(signal="z", strength=.8, stops=[[0, [.15, .05, .01]], [.7, [.94, .67, .31]]]),
             dict(signal="curvature", strength=.1, stops=[[-1, [0, 0, 0]], [1, [1, 1, 1]]])]
    (tmp_path / "ramps.json").write_text(json.dumps(ramps), encoding="utf8")
    run(tmp_path, "gradient", "--source-license", "CC0-1.0", "--uv-set", "TEXCOORD_2",
        "--slot", "HydraulicPiston", "--ramps", "ramps.json", "--size", "256", "--out", "graded")
    graded = tmp_path / "graded"
    before = json.loads((graded / "textures.json").read_bytes())
    assert len(before["maps"]) == 2
    scene = load_scene(standalone, source_license="CC0-1.0", uv_set="TEXCOORD_2")
    sid = next(i for i, s in enumerate(scene.surfaces) if s["surface_id"] == "7:1:0")
    best = 0
    for cam in build_views(*scene.bounds, size):
        ids, z, n, back = render_visibility(scene, cam)
        mask = (ids >= 0) & ~back & (scene.surface_ids[ids] == sid)
        if mask.sum() <= best:
            continue
        best = int(mask.sum())
        layer = dict(view_id=cam.view_id, source_license="CC0-1.0", rgba="paint.png",
                     surface="support.npz", detail_normal="detail.png")
        paint = np.zeros((size, size, 4), np.uint8)
        paint[mask] = [20, 130, 240, 230]
        assert cv2.imwrite(str(tmp_path / "paint.png"), paint)
        np.savez(tmp_path / "support.npz", depth_m=z, normal_world=n)
    assert best > 0
    assert cv2.imwrite(str(tmp_path / "detail.png"), np.full((size, size, 3), [230, 204, 128], np.uint8))
    (tmp_path / "layer.json").write_text(json.dumps(layer), encoding="utf8")
    run(tmp_path, "decal", "--textures", "graded", "--surface", "7:1:0",
        "--decal", "layer.json", "--out", "painted")
    painted = tmp_path / "painted"
    after = json.loads((painted / "textures.json").read_bytes())
    assert after["glb_sha256"] == sha256(standalone.read_bytes()).hexdigest()
    rows = {(m["surface_id"], m["semantic"]): m for m in after["maps"]}
    assert len(rows) == len(after["maps"]) == 3
    assert rows["7:1:0", "base_color"]["sha256"] != before["maps"][0]["sha256"]
    assert rows["7:1:1", "base_color"]["sha256"] == before["maps"][1]["sha256"]
    assert rows["7:1:0", "normal"]["normal_space"] == "OpenGL_+Y"
    for row in rows.values():
        assert sha256((painted / row["path"]).read_bytes()).hexdigest() == row["sha256"]
    report = json.loads((painted / "report.json").read_bytes())
    assert report["topology"] == "glb_triangles" and report["normal_changed"] > 0
    run(tmp_path, "gradient", "--textures", "painted", "--surface", "7:1:0",
        "--ramps", "ramps.json", "--out", "tinted")
    tinted = json.loads((tmp_path / "tinted/textures.json").read_bytes())
    retained, = [m for m in tinted["maps"] if m["semantic"] == "normal"]
    assert retained["sha256"] == rows["7:1:0", "normal"]["sha256"]


def test_unanchored_surface_blocks_publication(standalone, tmp_path):
    meta = guides(dict(glb=standalone, source_license="CC0-1.0", size=256), tmp_path / "views")
    images = observations(tmp_path, meta)
    spec = dict(glb=standalone, views=tmp_path / "views", images=images, image_license="CC0-1.0", size=128,
                surface_ids=["7:1:0", "8:2:0"])
    with pytest.raises(MissingEvidence):
        bake(spec, tmp_path / "failed")
    assert {p.name for p in (tmp_path / "failed").iterdir()} == {"report.json", "missing.png"}
    report = json.loads((tmp_path / "failed/report.json").read_bytes())
    assert report["surface_id"] == "8:2:0" and report["missing"] > 0
    meta["surfaces"][0]["material_index"] = 12
    (tmp_path / "views/views.json").write_text(json.dumps(meta), encoding="utf8")
    with pytest.raises(ValueError, match="guide geometry"):
        bake(spec, tmp_path / "bad")
    assert not (tmp_path / "bad").exists()
