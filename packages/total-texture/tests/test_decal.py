from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

import cv2
import numpy as np
import pytest
from scipy.ndimage import distance_transform_edt

from test_guides import ROOT, checked, first_hit, request_for
from total_texture.bake import _cameras, _scene
from total_texture.decal import _composite, decal
from total_texture.guides import guides
from total_texture.projection import _target
from total_texture.raster import render_visibility


@pytest.fixture(scope="module")
def layer(tmp_path_factory):
    folder = tmp_path_factory.mktemp("decal")
    req = folder / "guide.json"
    req.write_text(json.dumps(request_for("jrpg_chest", folder)), encoding="utf8")
    meta = guides(req, folder / "views")
    scene = _scene(folder / "views", meta)
    cam, _ = _cameras(scene)["front"]
    ids, depth, normals, _ = render_visibility(scene, cam)
    return folder, scene, cam, ids, depth, normals


def request_for_layer(layer, folder, fault=None):
    base, scene, cam, ids, depth, normals = layer
    z = depth.copy()
    n = normals.copy()
    painted = (ids >= 0) & (np.indices(ids.shape)[1] < cam.size // 2)
    if fault == "depth":
        z[painted] += 1 / cam.pixels_per_meter
    if fault == "normal":
        n *= -1
    if fault == "nan":
        n[0, 0] = np.nan
    if fault == "empty":
        painted[:] = False
    rgba = np.zeros((*ids.shape, 4), np.uint8)
    rgba[..., 1] = 255
    rgba[painted] = (0, 0, 255, 128)
    assert cv2.imwrite(str(folder / "paint.png"), rgba)
    np.savez(folder / "surface.npz", depth_m=z, normal_world=n)

    def ref(path):
        return dict(path=Path(os.path.relpath(path, folder)).as_posix(), sha256=sha256(path.read_bytes()).hexdigest())

    source = ROOT / "research/legacy-models/total-prop/showcase/jrpg_chest/BaseColor.png"
    original = cv2.resize(cv2.imread(str(source)), (256, 256), interpolation=cv2.INTER_AREA)
    assert cv2.imwrite(str(folder / "original.png"), original)
    meta = scene.source
    image = dict(**ref(folder / "original.png"), glb_sha256=meta["glb_sha256"], source_license=meta["source_license"],
                 part="Body", slot="M_TotalProp_PBR", uv_set="TEXCOORD_0", color_space="sRGB")
    art = dict(view_id="front", source_license="ORIGINAL-COMMERCIAL",
               rgba=ref(folder / "paint.png"), surface=ref(folder / "surface.npz"))
    if fault == "license":
        art["source_license"] = "NC"
    if fault == "hash":
        art["surface"]["sha256"] = "0" * 64
    spec = dict(views=ref(base / "views/views.json"), part=image["part"], slot=image["slot"],
                base_color=image, padding_px=3, decal=art)
    request = folder / "decal.json"
    request.write_text(json.dumps(spec), encoding="utf8")
    return request, original


def test_installed_decal_linear_alpha_and_visibility(layer, tmp_path):
    request, original = request_for_layer(layer, tmp_path)
    dest = tmp_path / "result"
    exe = Path(sys.executable).with_name("total-texture.exe" if os.name == "nt" else "total-texture")
    subprocess.run([exe, "decal", "--request", request, "--out", dest], check=True)
    manifest = json.loads((dest / "textures.json").read_bytes())
    row, = manifest["maps"]
    assert (row["part"], row["semantic"], row["uv_set"]) == ("Body", "base_color", "TEXCOORD_0")
    result = cv2.imread(str(checked(dest, row)))
    report = json.loads(checked(dest, manifest["report"]).read_bytes())
    assert report["input_pixels"]["off_target"] > 0
    assert report["source_licenses"] == ["CC0-1.0", "ORIGINAL-COMMERCIAL"]
    opacity = np.load(checked(dest, report["opacity"]))
    assert np.isclose(opacity.max(), 128 / 255) and (opacity > 0).sum() == report["covered"]
    assert np.any((opacity > 0) & (opacity < .45))
    _, scene, cam, *_ = layer
    owner, bary = _target(scene, next(s for s in scene.surfaces if s["part"] == row["part"]), len(original))
    valid = owner >= 0
    protected = (valid & (opacity == 0)) | (distance_transform_edt(~valid) > 3)
    np.testing.assert_array_equal(result[protected], original[protected])
    srgb = original[valid] / 255
    linear = np.where(srgb <= .04045, srgb / 12.92, ((srgb + .055) / 1.055) ** 2.4)
    a = opacity[valid, None]
    expected = linear * (1 - a) + a * [0, 0, 1]
    encoded = np.where(expected <= .0031308, expected * 12.92, 1.055 * expected ** (1/2.4) - .055)
    np.testing.assert_allclose(result[valid], np.rint(encoded * 255), atol=1)
    for y, x in np.argwhere(opacity > 0)[::57]:
        xyz = bary[y, x] @ scene.corners[owner[y, x], :, :3]
        xy, distance = cam.world_to_pixel(xyz)
        nearest, actual, _ = first_hit(scene.corners, cam, *xy)
        assert nearest == owner[y, x] and abs(actual - distance) < 1e-9
        assert xy[0] < cam.size / 2
    with pytest.raises(FileExistsError):
        decal(request, dest)


@pytest.mark.parametrize("reason", ["depth", "normal", "empty", "license", "hash", "nan"])
def test_no_false_publication(layer, tmp_path, reason):
    request, _ = request_for_layer(layer, tmp_path, reason)
    dest = tmp_path / "blocked"
    with pytest.raises(ValueError):
        decal(request, dest)
    assert not (dest / "textures.json").exists()
    if reason in ("depth", "normal", "empty"):
        report = json.loads((dest / "report.json").read_bytes())
        assert report["covered"] == 0
        if reason != "empty":
            assert report["input_pixels"][reason] > 0
    else:
        assert not dest.exists()


def test_decal_never_colors_unseen_texels(target):
    scene, views, part, surface = target
    view = views[0]
    base = np.full((192, 192, 3), 110, np.uint8)
    alpha = np.full(view.mask.shape, 255, np.uint8)
    _, opacity, valid, _ = _composite(scene, surface, base, view, alpha, 2)
    assert (opacity > 0).any() and not opacity[~valid].any()
    owner, bary = _target(scene, surface, len(base))
    for y, x in np.argwhere(valid)[::83]:
        triangle = owner[y, x]
        point = bary[y, x] @ scene.corners[triangle, :, :3]
        xy, depth = view.camera.world_to_pixel(point)
        nearest, actual, _ = first_hit(scene.corners, view.camera, *xy)
        if actual < depth - 1e-9 or triangle != nearest:
            assert opacity[y, x] == 0
