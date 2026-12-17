from hashlib import sha256
import json

import cv2
import numpy as np
import pytest

from test_decal import layer, request_for_layer
from test_guides import ROOT, checked
from total_texture.camera import build_views
from total_texture.decal import decal
from total_texture.detail import Detail, _rnm
from total_texture.projection import _target


def test_rnm_preserves_sloping_base_and_relief_angle():
    base = np.array([[0, .6, .8], [.8, 0, -.6]])
    flat = np.array([[0., 0., 1.]] * 2)
    np.testing.assert_allclose(_rnm(base, flat), base)
    np.testing.assert_allclose(_rnm(flat, base), base)
    detail = np.array([[.6, 0., .8], [0., .6, .8]])
    result = _rnm(base, detail)
    np.testing.assert_allclose((result * base).sum(axis=1), .8)
    np.testing.assert_allclose(np.linalg.norm(result, axis=1), 1)


@pytest.mark.parametrize("sign", [-1, 1])
def test_screen_up_and_mirrored_bitangent(sign):
    cam = build_views((-1, -1, -1), (1, 1, 1), 128)[0]
    assert cam.view_id == "front"
    frames = np.tile([1., 0., 0., sign], (1, 3, 1))
    base = np.full((1, 2, 3), (128, 128, 255), np.uint8)
    obj = Detail(b"", base, np.empty(0), frames, np.array([4]))
    result = obj.apply(cam, np.arange(2), np.array([4, 4]), np.full((2, 3), 1/3),
                       np.array([[0, -1, 0]] * 2), np.array([[0., .75], [.75, 0.]]))
    np.testing.assert_array_equal(result[0, 0], [128, 204 if sign == 1 else 51, 230])
    np.testing.assert_array_equal(result[0, 1], [204, 128, 230])


def prepare(layer, folder, flat=False):
    request, _ = request_for_layer(layer, folder)
    spec = json.loads(request.read_bytes())
    root = ROOT / "research/legacy-models/total-prop/showcase/jrpg_chest"

    def ref(path):
        data = path.read_bytes()
        if path.parent != folder:
            (folder / path.name).write_bytes(data)
        return dict(path=path.name, sha256=sha256(data).hexdigest())

    spec["blend"] = ref(root / "prop.blend")
    spec["bindings"] = ref(root / "bindings.json")
    spec["base_color"].update(ref(root / "BaseColor.png"))
    spec["normal"] = dict(spec["base_color"], color_space="linear", normal_space="OpenGL_+Y",
                          **ref(root / "Normal.png"))
    vector = [255, 128, 128] if flat else [230, 204, 128]
    assert cv2.imwrite(str(folder / "relief.png"), np.full((*layer[3].shape, 3), vector, np.uint8))
    spec["decal"]["detail_normal"] = ref(folder / "relief.png")
    request.write_text(json.dumps(spec), encoding="utf8")
    return request, root


@pytest.mark.parametrize("flat", [True, False])
def test_paired_publication_and_atlas_isolation(layer, tmp_path, flat):
    request, root = prepare(layer, tmp_path, flat)
    dest = tmp_path / "done"
    report = decal(request, dest)
    assert report["changed"] > 0 and (report["normal_changed"] == 0) == flat
    doc = json.loads((dest / "textures.json").read_bytes())
    color, normal = doc["maps"]
    assert normal["semantic"] == "normal" and normal["normal_space"] == "OpenGL_+Y"
    assert normal["color_space"] == "linear"
    image = checked(dest, normal)
    if flat:
        assert image.read_bytes() == (root / "Normal.png").read_bytes()
    output = cv2.imread(str(image))
    source = cv2.imread(str(root / "Normal.png"))
    scene = layer[1]
    valid = _target(scene, "Body", normal["slot"], len(output))[0] >= 0
    untouched = valid & (np.load(checked(dest, report["opacity"])) == 0)
    np.testing.assert_array_equal(output[untouched], source[untouched])
    others = np.zeros_like(valid)
    for surface in scene.surfaces:
        if surface["part"] != "Body":
            others |= _target(scene, surface["part"], surface["slot"], len(output))[0] >= 0
    assert others.any()
    np.testing.assert_array_equal(output[others], source[others])
    np.testing.assert_array_equal(cv2.imread(str(checked(dest, color)))[others],
                                  cv2.imread(str(root / "BaseColor.png"))[others])


@pytest.mark.parametrize("fault", ["space", "hash", "bindings", "missing", "zero"])
def test_invalid_detail_leaves_no_manifest(layer, tmp_path, fault):
    request, _ = prepare(layer, tmp_path)
    spec = json.loads(request.read_bytes())
    if fault == "space":
        spec["normal"]["normal_space"] = "DirectX_-Y"
    elif fault == "hash":
        spec["decal"]["detail_normal"]["sha256"] = "0" * 64
    elif fault == "bindings":
        spec["bindings"]["sha256"] = "0" * 64
    elif fault == "missing":
        del spec["decal"]["detail_normal"]
    else:
        path = tmp_path / "relief.png"
        assert cv2.imwrite(str(path), np.full((*layer[3].shape, 3), 128, np.uint8))
        spec["decal"]["detail_normal"]["sha256"] = sha256(path.read_bytes()).hexdigest()
    request.write_text(json.dumps(spec), encoding="utf8")
    with pytest.raises(ValueError):
        decal(request, tmp_path / "bad")
    assert not (tmp_path / "bad").exists()
