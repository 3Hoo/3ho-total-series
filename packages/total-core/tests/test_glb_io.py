from copy import deepcopy
from hashlib import sha256

import numpy as np
import pytest

from total_core import load_glb


from cc0_glb import CHEST, CC0_SHA256, untextured_chest, write_glb


@pytest.fixture
def model():
    return untextured_chest()


def test_untextured_multislot_real_geometry(tmp_path, model):
    path = write_glb(tmp_path / "input.glb", *model)
    assert list(tmp_path.iterdir()) == [path]
    assert b"\x89PNG" not in path.read_bytes()
    scene = load_glb(path)
    assert scene.sha256 == sha256(path.read_bytes()).hexdigest()
    assert len(scene.surfaces) == 7 and not scene.images
    assert sum(len(s.indices) for s in scene.surfaces) == 8646
    assert [s.id.primitive for s in scene.surfaces[:2]] == [0, 1]
    assert {s.id for s in scene.select(slots=["미광"])} == {s.id for s in scene.select(slots=[1])}
    assert len(scene.select(slots=[1])) == 3
    original = load_glb(CHEST, expected_sha256=CC0_SHA256)
    assert len(original.images) == 3
    assert original.materials[0]["pbrMetallicRoughness"]["baseColorTexture"]["index"] >= 0
    for s in scene.surfaces:
        assert set(s.uv_sets) == {"TEXCOORD_0", "TEXCOORD_1"}
        np.testing.assert_allclose(s.uv_sets["TEXCOORD_0"][:, 0] + s.uv_sets["TEXCOORD_1"][:, 0], 1)
    for i, source in enumerate(original.surfaces):
        parts = [s for s in scene.surfaces if s.id.mesh == i]
        np.testing.assert_array_equal(np.vstack([s.indices for s in parts]), source.indices)
        np.testing.assert_array_equal(parts[0].positions, source.positions)
    points = np.vstack([s.positions for s in scene.surfaces])
    np.testing.assert_allclose(points.min(0), [-0.3965129, -0.2926726, -0.00126848], atol=2e-6)
    np.testing.assert_allclose(points.max(0), [0.39649063, 0.27050748, 0.6997041], atol=2e-6)


def test_instances_axis_and_mirror(tmp_path, model):
    doc, data = model
    doc["scenes"].append({"nodes": [len(doc["nodes"]), len(doc["nodes"]) + 1]})
    doc["nodes"].extend([{"mesh": 1}, {"mesh": 1, "scale": [-2, 3, 1]}])
    doc["materials"][2]["name"] = "미광"
    attrs = doc["meshes"][1]["primitives"][0]["attributes"]
    attrs["_VENDOR_UV"] = attrs["TEXCOORD_0"]
    doc["meshes"][1]["primitives"][0].pop("material")
    path = write_glb(tmp_path / "m.glb", doc, data)
    with pytest.raises(ValueError, match="ambiguous"):
        load_glb(path).select(slots=["미광"])
    a, b = load_glb(path, coordinates="gltf", scene_index=1).surfaces
    assert a.id != b.id and a.material_index is None
    np.testing.assert_allclose(b.positions, a.positions * [-2, 3, 1], atol=1e-7)
    expected = a.normals / [-2, 3, 1]
    np.testing.assert_allclose(b.normals, expected / np.linalg.norm(expected, axis=1, keepdims=True), atol=1e-7)
    np.testing.assert_array_equal(a.indices[:, [0, 2, 1]], b.indices)
    c = load_glb(path, scene_index=1).surfaces[0]
    np.testing.assert_allclose(c.positions, a.positions[:, [0, 2, 1]] * [1, -1, 1])


@pytest.mark.parametrize("component,limit", [(5121, 255), (5123, 65535)])
def test_quantized_weight_sum(tmp_path, model, component, limit):
    doc, blob = model
    data = bytearray(blob)
    attrs = doc["meshes"][1]["primitives"][0]["attributes"]
    joints, weights = [doc["accessors"][attrs[k]] for k in ("JOINTS_0", "WEIGHTS_0")]
    weights.update(componentType=component, normalized=True)
    path = tmp_path / "skin.glb"

    def vectors(acc):
        view = doc["bufferViews"][acc["bufferView"]]
        dtype = {5121: "u1", 5123: "<u2"}[acc["componentType"]]
        return np.ndarray((acc["count"], 4), dtype, data, view["byteOffset"])

    vectors(joints)[:] = [0, 1, 0, 0]
    values = vectors(weights)
    values[:] = [limit // 2, limit // 2 + 1, 0, 0]
    assert len(load_glb(write_glb(path, doc, bytes(data))).surfaces) == 7
    for wrong in ([limit // 2 + 1, limit // 2 + 1, 0, 0], [0, 0, 0, 0]):
        values[0] = wrong
        with pytest.raises(ValueError, match="skin weights"):
            load_glb(write_glb(path, doc, bytes(data)))


def test_reject_bad_inputs(tmp_path, model):
    doc, data = model
    path = write_glb(tmp_path / "input.glb", doc, data)
    with pytest.raises(ValueError, match="SHA-256"):
        load_glb(path, expected_sha256="0" * 64)
    with pytest.raises(ValueError):
        load_glb(path, scene_index=100)
    path.write_bytes(path.read_bytes()[:-4])
    with pytest.raises(ValueError):
        load_glb(path)
    for change in (lambda d: d["accessors"][0].update(byteOffset=len(data)),
                   lambda d: d["nodes"][12].update(children=[12]),
                   lambda d: d.update(images=[{"bufferView": 1}]),
                   lambda d: d.update(images=[{}]),
                   lambda d: d.update(extensionsRequired=["EXT_unknown"])):
        broken = deepcopy(doc)
        change(broken)
        with pytest.raises(ValueError):
            load_glb(write_glb(path, broken, data))
