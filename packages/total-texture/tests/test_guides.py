import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import cv2
import numpy as np
import pytest
from scipy.ndimage import map_coordinates

from total_texture import OrthographicView
from total_texture.geometry import Scene
from total_texture.guides import guides
from total_texture.raster import render_visibility


ROOT = Path(__file__).resolve().parents[3]
PROPS = {
    "jrpg_chest": "2bf2f11ca61ded8da5f37e95409aa6e93275c6522b694fa2055e6151923ccfa7",
    "barramundi": "4ec6a54812962e6774ee4b52ba11a612cc81ebd774d2256cf8c6b4dc351782e9",
}


def request_for(case, tmp_path):
    kind = "prop" if case in PROPS else "head"
    folder = ROOT / f"research/legacy-models/total-{kind}/showcase" / case
    asset = json.loads((folder / "asset.json").read_bytes())
    glb = folder / f"{kind}.glb"
    if kind == "head":
        evidence = ROOT / "research/legacy-models/total-body/showcase/assembled_styleb_female/asset.json"
        rights = json.loads(evidence.read_bytes())
        assert rights["head_source"] == "models/" + folder.relative_to(ROOT / "research/legacy-models").as_posix()
        assert rights["head_license"] == "ORIGINAL-COMMERCIAL" and asset["engine_status"] == "verified"
        license_id = rights["head_license"]
        digest = asset["sha256"]["head.glb"]
    else:
        assert json.loads((folder / "report.json").read_bytes())["status"] == "pass"
        license_id = asset["license"]
        assert license_id in ("CC0", "CC0-1.0")
        digest = PROPS[case]
    assert hashlib.sha256(glb.read_bytes()).hexdigest() == digest
    bundle = tmp_path / "input"
    bundle.mkdir()
    for name in (glb.name, "asset.json", "bindings.json"):
        shutil.copyfile(folder / name, bundle / name)
    return dict(glb=f"input/{glb.name}", glb_sha256=digest, source_license=license_id, size=192,
                asset_sha256=hashlib.sha256((bundle / "asset.json").read_bytes()).hexdigest(),
                bindings_sha256=hashlib.sha256((bundle / "bindings.json").read_bytes()).hexdigest())


def checked(folder, ref):
    path = folder / ref["path"]
    assert path.parent == folder and hashlib.sha256(path.read_bytes()).hexdigest() == ref["sha256"]
    return path


def first_hit(corners, camera, x, y):
    direction = camera.pixel_to_world_matrix[:3, 2]
    start = camera.pixel_to_world([x, y], 1.0) - direction
    p, q, r = corners[:, :, :3].transpose(1, 0, 2)
    e1, e2 = q - p, r - p
    h = np.cross(direction, e2)
    det = np.einsum("ij,ij->i", e1, h)
    offset = start - p
    cross = np.cross(offset, e1)
    with np.errstate(divide="ignore", invalid="ignore"):
        u = np.einsum("ij,ij->i", offset, h) / det
        v = (cross @ direction) / det
        dist = np.einsum("ij,ij->i", e2, cross) / det
        hits = (det != 0) & (u >= 0) & (v >= 0) & (u + v <= 1) & (dist > 0)
    indices = np.flatnonzero(hits)
    if not len(indices):
        return -1, 0, indices
    nearest = indices[dist[indices].argmin()]
    return nearest, dist[nearest], indices


def assert_source_uv(scene, glb):
    raw = glb.read_bytes()
    size = int.from_bytes(raw[12:16], "little")
    doc = json.loads(raw[20:20 + size])

    def array(index, width):
        accessor = doc["accessors"][index]
        view = doc["bufferViews"][accessor["bufferView"]]
        dtype = {5123: "<u2", 5125: "<u4", 5126: "<f4"}[accessor["componentType"]]
        offset = 28 + size + view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        return np.frombuffer(raw, dtype, width * accessor["count"], offset).reshape(-1, width)

    for sid, surface in enumerate(scene.surfaces):
        node = next(n for n in doc["nodes"] if n.get("name") == surface["part"] and "mesh" in n)
        prim, = doc["meshes"][node["mesh"]]["primitives"]
        uv = array(prim["attributes"][surface["uv_set"]], 2)
        expected = uv[array(prim["indices"], 1).ravel()]
        actual = scene.corners[scene.surface_ids == sid, :, 6:].reshape(-1, 2)
        np.testing.assert_allclose(actual, expected, rtol=0, atol=6e-8)


def assert_mask_samples(scene, cam, lash):
    before, _, _, _ = render_visibility(scene, cam)
    selected = (before >= 0) & (scene.surface_ids[before] == lash)
    assert selected.any()
    y, x = np.nonzero(selected)
    triangles = scene.corners[before[selected]]
    xy, _ = cam.world_to_pixel(triangles[..., :3])
    matrix = np.concatenate((xy, np.ones((*xy.shape[:2], 1))), axis=2)
    coords = np.column_stack((x, y, np.ones(len(x))))
    weights = np.linalg.solve(matrix.transpose(0, 2, 1), coords[..., None])[..., 0]
    uv = np.einsum("ij,ijk->ik", weights, triangles[..., 6:])
    surface = scene.surfaces[lash]
    w, h = surface["width"], surface["height"]
    scene.alpha[:] = np.random.default_rng(70).integers(0, 256, size=scene.alpha.size)
    alpha = map_coordinates(scene.alpha.reshape(h, w).astype(float),
                            (uv * [w, h] - 0.5).T[::-1], order=1, mode="grid-wrap")
    after, _, _, _ = render_visibility(scene, cam)
    assert alpha.min() < 127.5 < alpha.max()
    np.testing.assert_array_equal(after[selected] == before[selected], alpha >= 127.5)


def verify(folder):
    m = json.loads((folder / "views.json").read_bytes())
    assert m["schema"] == "total.texture.views/1" and m["uv_origin"] == "top_left"
    assert len(m["views"]) == len({v["camera"]["view_id"] for v in m["views"]}) == 10
    assert cv2.imread(str(checked(folder, m["sheet"]))).size > 0
    with np.load(checked(folder, m["scene"]), allow_pickle=False) as data:
        scene = Scene({}, m["surfaces"], data["corners"], data["surface_ids"], data["alpha"])
    assert all(item["two_sided"] for item in scene.surfaces)
    assert np.all(scene.alpha >= 128)
    palette = np.asarray([s["color_rgb"] for s in scene.surfaces], np.uint8)
    self_hidden = other_hidden = 0
    for view in m["views"]:
        cam = OrthographicView.from_dict(view["camera"])
        with np.load(checked(folder, view["visibility"]), allow_pickle=False) as raw:
            ids, depth, back = raw["triangle"], raw["depth_m"], raw["backface"]
        mask = ids >= 0
        assert ids.shape == depth.shape == (cam.size, cam.size)
        assert mask.sum() == view["valid_pixels"] > 0
        assert np.isfinite(depth).all() and (depth[mask] > 0).all() and not depth[~mask].any()
        assert view["depth_range_m"] == [depth[mask].min(), depth.max()]
        assert set(view["images"]) == {"clay", "normal", "depth", "color_id"}
        images = {k: cv2.imread(str(checked(folder, f))) for k, f in view["images"].items()}
        assert all(img.shape == (*ids.shape, 3) for img in images.values())
        assert images["depth"][mask].min() == 16 and images["depth"][mask].max() == 245
        assert not images["color_id"][~mask].any()
        np.testing.assert_array_equal(images["color_id"][mask, ::-1], palette[scene.surface_ids[ids[mask]]])
        p, q, r = scene.corners[:, :, :3].transpose(1, 0, 2)
        reversed_winding = (np.cross(q - p, r - p) @ cam.pixel_to_world_matrix[:3, 2]) > 0
        np.testing.assert_array_equal(back, mask & reversed_winding[ids])
        for index in np.random.default_rng(99).choice(np.flatnonzero(~mask), 4, replace=False):
            y, x = np.unravel_index(index, ids.shape)
            assert first_hit(scene.corners, cam, x, y)[0] == -1
        sampled = np.random.default_rng(43).choice(np.flatnonzero(mask), 12, replace=False)
        for y, x in zip(*np.unravel_index(sampled, ids.shape)):
            tri, distance, hits = first_hit(scene.corners, cam, x, y)
            assert tri == ids[y, x] and abs(distance - depth[y, x]) < 1e-9
            same = scene.surface_ids[hits] == scene.surface_ids[tri]
            self_hidden += int(same.sum() > 1)
            other_hidden += int(not same.all())
    assert self_hidden > 0
    if len(scene.surfaces) > 1:
        assert other_hidden > 0
    return scene, self_hidden, other_hidden


@pytest.mark.parametrize("case", [*PROPS, "styleb_2eye"])
def test_installed_guides(tmp_path, case):
    request = tmp_path / "guide.json"
    request.write_text(json.dumps(request_for(case, tmp_path)), encoding="utf8")
    output = tmp_path / "version"
    exe = Path(sys.executable).with_name("total-texture.exe" if os.name == "nt" else "total-texture")
    subprocess.run([exe, "guides", "--request", request, "--out", output], check=True)
    scene, _, _ = verify(output)
    assert_source_uv(scene, tmp_path / json.loads(request.read_bytes())["glb"])
    if case == "styleb_2eye":
        skin = next(s for s in scene.surfaces if s["part"] == "Skin")
        assert (skin["slot"], skin["uv_set"]) == ("Skin_NPR.001", "TEXCOORD_1")
        front = json.loads((output / "views.json").read_bytes())["views"][0]
        cam = OrthographicView.from_dict(front["camera"])
        lash = next(i for i, s in enumerate(scene.surfaces) if s["alpha_mode"] == "MASK")
        assert_mask_samples(scene, cam, lash)
        scene.alpha.fill(255)
        before, _, _, reversed_pixels = render_visibility(scene, cam)
        assert reversed_pixels.any()
        for surface in scene.surfaces:
            surface["two_sided"] = False
        after, _, _, back = render_visibility(scene, cam)
        assert not back.any() and np.all(before[reversed_pixels] != after[reversed_pixels])
    else:
        assert all(s["uv_set"] == "TEXCOORD_0" and s["slot"] == "M_TotalProp_PBR" for s in scene.surfaces)
    with pytest.raises(FileExistsError):
        guides(request, output)


@pytest.mark.parametrize("override", [
    {"source_license": "NC"}, {"source_license": "MIT"}, {"size": True},
    {"glb_sha256": "0" * 64}, {"asset_sha256": "0" * 64}, {"bindings_sha256": "0" * 64}, {"size": 1},
])
def test_invalid_request_never_publishes(tmp_path, override):
    request = tmp_path / "guide.json"
    request.write_text(json.dumps(request_for("jrpg_chest", tmp_path) | override), encoding="utf8")
    with pytest.raises(ValueError):
        guides(request, tmp_path / "bad")
    assert not (tmp_path / "bad/views.json").exists()


def test_write_interruption_is_retryable(tmp_path, monkeypatch):
    request = tmp_path / "guide.json"
    request.write_text(json.dumps(request_for("jrpg_chest", tmp_path)), encoding="utf8")

    def interrupt(*args):
        raise OSError("interrupted")

    monkeypatch.setattr("total_texture.guides._png", interrupt)
    with pytest.raises(OSError, match="interrupted"):
        guides(request, tmp_path / "out")
    assert not (tmp_path / "out").exists()
