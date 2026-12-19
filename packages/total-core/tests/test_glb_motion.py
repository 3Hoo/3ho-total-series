from copy import deepcopy

import numpy as np
import pytest
from cc0_glb import CC0_SHA256, CHEST, untextured_chest, write_glb
from scipy.spatial.transform import Rotation
from total_core import load_glb, load_glb_motion


@pytest.fixture
def rig():
    doc, blob = untextured_chest()
    return doc, bytearray(blob)


def track(doc, data, sampler, side="output"):
    item = doc["animations"][0]["samplers"][sampler]
    acc = doc["accessors"][item[side]]
    view = doc["bufferViews"][acc["bufferView"]]
    size = {"VEC3": 3, "VEC4": 4, "SCALAR": 1}[acc["type"]]
    return np.frombuffer(data, "<f4", acc["count"] * size, view.get("byteOffset", 0) + acc.get("byteOffset", 0)).reshape(-1, size)


def test_real_axis_and_rate():
    gltf = load_glb_motion(CHEST, coordinates="gltf", expected_sha256=CC0_SHA256)
    motion = load_glb_motion(CHEST.read_bytes(), rate_hz=24)
    assert motion.nodes == (5, 4, 0, 1, 2, 3)
    assert not motion.rotation_xyzw.flags.writeable
    assert not motion.time_s.flags.writeable
    assert len(motion.time_s) == len(gltf.time_s) == 30
    assert motion.time_s[0] > 0 and motion.time_s[-1] == 1.25
    np.testing.assert_allclose(motion.rotation_xyzw[:, 1:], gltf.rotation_xyzw[:, 1:], atol=1e-6)
    np.testing.assert_allclose(motion.translation_m[:, 1:], gltf.translation_m[:, 1:], atol=1e-6)
    assert motion.rest_rotation_xyzw[0] == pytest.approx([2**-0.5, 0, 0, 2**-0.5], abs=1e-6)
    for settings in ({"skin_index": 4}, {"animation_index": -1}, {"scene_index": True},
                     {"rate_hz": True}, {"rate_hz": 10**500}, {"rate_hz": 1e12}, {"rate_hz": 0}, {"rate_hz": float("nan")},
                     {"expected_sha256": "0" * 64}):
        with pytest.raises(ValueError):
            load_glb_motion(CHEST, **settings)


def test_parent_chain_and_basis(rig, tmp_path):
    doc, data = rig
    original = load_glb_motion(CHEST)
    nodes = doc["nodes"]
    nodes[12]["translation"] = [1, 2, 3]
    nodes[4]["children"][0] = len(nodes)
    nodes.append({"translation": [0.25, 0, 0], "children": [0]})
    nodes[0].pop("name")
    motion = load_glb_motion(write_glb(tmp_path / "input.glb", doc, data))
    assert motion.parents == original.parents and motion.names[2] is None
    np.testing.assert_allclose(motion.rest_translation_m[0], [1, -3, 2])
    np.testing.assert_allclose(motion.translation_m[0, 0], [1, -3, 2])
    np.testing.assert_allclose(motion.translation_m[:, 2], original.translation_m[:, 2] + [0.25, 0, 0])


def test_nonuniform_track_clamping_step_and_shortest_arc(rig, tmp_path):
    doc, data = rig
    anim = doc["animations"][0]
    anim["channels"][0]["target"]["node"] = 12
    track(doc, data, 0, "input")[:, 0] = [0.25, 0.75]
    track(doc, data, 0)[:] = [[1, 2, 3], [4, 5, 6]]
    track(doc, data, 1)[:] = [[0, 0, 0, 1], [0, 0, -2**-0.5, -2**-0.5]]
    anim["samplers"][1]["interpolation"] = "LINEAR"
    path = write_glb(tmp_path / "mixed.glb", doc, data)
    motion = load_glb_motion(path, coordinates="gltf")
    times = motion.time_s
    assert len(times) == 30
    assert (motion.translation_m[times < 0.75, 0] == [1, 2, 3]).all()
    assert (motion.translation_m[times >= 0.75, 0] == [4, 5, 6]).all()
    rotations = Rotation.from_quat(motion.rotation_xyzw[:, 0]).as_rotvec()
    np.testing.assert_allclose(rotations[:, 2], np.pi * np.clip(times - 0.25, 0, 0.5), atol=1e-6)
    assert np.allclose(rotations[:, :2], 0)
    anim["samplers"][0]["interpolation"] = "LINEAR"
    track(doc, data, 0, "input")[:, 0] = [0.26, 0.74]
    sampled = load_glb_motion(write_glb(path, doc, data), coordinates="gltf")
    assert len(sampled.time_s) == 32
    np.testing.assert_allclose(sampled.translation_m[:, 0, 0],
                               1 + 3 * np.clip((sampled.time_s - 0.26) / 0.48, 0, 1), atol=1e-6)


@pytest.mark.parametrize("field", ["sampler", "skin", "view", "component"])
def test_large_integer_cannot_alias_a_valid_index(rig, tmp_path, field):
    doc, data = rig
    channel = doc["animations"][0]["channels"][0]
    output = doc["animations"][0]["samplers"][channel["sampler"]]["output"]
    acc = doc["accessors"][output]
    obj, key = {
        "sampler": (channel, "sampler"),
        "skin": (doc["nodes"][6], "skin"),
        "view": (acc, "bufferView"),
        "component": (acc, "componentType"),
    }[field]
    obj[key] += 2**32
    path = write_glb(tmp_path / "overflow.glb", doc, data)
    for loader in (load_glb_motion, load_glb):
        with pytest.raises(ValueError, match="32-bit"):
            loader(path)


def test_large_custom_metadata(rig, tmp_path):
    doc, data = rig
    doc["nodes"][5]["extras"] = {"asset_id": 2**60}
    path = write_glb(tmp_path / "metadata.glb", doc, data)
    assert load_glb_motion(path).nodes[0] == 5


def test_skeleton_ancestry_and_duplicate_sampler_key(rig, tmp_path):
    doc, data = rig
    path = tmp_path / "input.glb"
    doc["skins"][0]["skeleton"] = 14
    with pytest.raises(ValueError, match="common ancestor"):
        load_glb_motion(write_glb(path, doc, data))
    doc["skins"][0]["skeleton"] = 12
    assert load_glb_motion(write_glb(path, doc, data)).parents[0] == -1
    doc["animations"][0]["channels"][0]["padding"] = 0
    raw = write_glb(path, doc, data).read_bytes().replace(b'"padding"', b'"sampler"')
    with pytest.raises(ValueError, match="duplicate"):
        load_glb_motion(raw)


def test_explicit_selection(rig, tmp_path):
    doc, data = rig
    doc["animations"].append(deepcopy(doc["animations"][0]))
    doc["animations"][1]["name"] = "Second"
    doc["skins"].append(deepcopy(doc["skins"][0]))
    doc["nodes"][7]["skin"] = 1
    path = write_glb(tmp_path / "multi.glb", doc, data)
    with pytest.raises(ValueError, match="skin"):
        load_glb_motion(path)
    with pytest.raises(ValueError, match="animation"):
        load_glb_motion(path, skin_index=0)
    result = load_glb_motion(path, skin_index=1, animation_index=1)
    assert result.animation_name == "Second" and result.skin_index == 1


@pytest.mark.parametrize("issue", [
    "no_animation", "multiple_roots", "duplicate_joint", "scale", "matrix", "shear", "reflection",
    "target", "path", "sampler", "accessor", "range", "count", "dimensions", "integer", "normalized",
    "duplicate_channel", "cubic", "morph", "unordered", "negative", "nan", "infinite", "quaternion",
])
def test_reject_invalid_motion(rig, tmp_path, issue):
    doc, data = rig
    anim = doc["animations"][0]
    channel = anim["channels"][0]
    sampler = anim["samplers"][0]
    output = doc["accessors"][sampler["output"]]
    if issue == "no_animation":
        del doc["animations"]
    elif issue == "multiple_roots":
        doc["nodes"][5].pop("children")
        doc["nodes"][12]["children"].append(4)
    elif issue == "duplicate_joint":
        doc["skins"][0]["joints"][-1] = 0
    elif issue == "scale":
        track(doc, data, 2)[1, 1] = 1.2
    elif issue in ("matrix", "shear", "reflection"):
        matrix = np.eye(4)
        if issue == "shear":
            matrix[0, 1] = 0.1
        if issue == "reflection":
            matrix[0, 0] = -1
        doc["nodes"][5 if issue == "matrix" else 12]["matrix"] = matrix.flatten().tolist()
    elif issue == "target":
        channel["target"]["node"] = 10000
    elif issue == "path":
        channel["target"]["path"] = "unknown"
    elif issue == "sampler":
        channel["sampler"] = 1000
    elif issue == "accessor":
        sampler["input"] = 1000
    elif issue == "range":
        output["byteOffset"] = 10000
    elif issue == "count":
        output["count"] = 1
    elif issue == "dimensions":
        output["type"] = "VEC2"
    elif issue == "integer":
        output["componentType"] = 5123
    elif issue == "normalized":
        output["normalized"] = True
    elif issue == "duplicate_channel":
        anim["channels"].append(channel)
    elif issue == "cubic":
        sampler["interpolation"] = "CUBICSPLINE"
    elif issue == "morph":
        channel["target"]["path"] = "weights"
    elif issue in ("unordered", "negative", "nan"):
        track(doc, data, 0, "input")[0] = {"unordered": 2, "negative": -1, "nan": np.nan}[issue]
    elif issue == "infinite":
        track(doc, data, 0)[1, 1] = np.inf
    elif issue == "quaternion":
        track(doc, data, 1)[1] = 0
    path = write_glb(tmp_path / "bad.glb", doc, data)
    with pytest.raises(ValueError):
        load_glb_motion(path)
    if issue in ("cubic", "morph", "no_animation"):
        assert len(load_glb(path).surfaces) == 7
