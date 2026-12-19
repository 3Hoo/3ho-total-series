import json
import os
from pathlib import Path

import numpy as np
import pytest
import test_kinematics
from motion_inputs import digest, write
from scipy.spatial.transform import Rotation
from total_core import evaluate_poses
from total_motion import UE5_SOMA30, compile_map, inbetween, validate
from total_motion._motionbricks import load_rig, predict
from total_motion.cli import main
from total_motion.inbetween import (
    _allowed_tokens,
    _Bridge,
    _decode,
    _encode,
    _guides,
    _measure,
    _plant,
    _plants,
)

rigs = test_kinematics.inputs


def source(rigs):
    files, catalog = rigs
    path = files[0][1]
    return json.loads(path.read_bytes()), compile_map(path, profile=UE5_SOMA30, catalog=catalog)


@pytest.mark.parametrize("issue", ["boolean", "short", "late", "reversed", "root", "bone", "contact", "channel"])
def test_refuse_invalid_guide(rigs, issue):
    data, mapping = source(rigs)
    start, end = 5, 16
    if issue == "boolean":
        start = True
    if issue == "short":
        start = 2
    if issue == "late":
        end = 62
    if issue == "reversed":
        start = end
    if issue == "root":
        data["local"]["rotation_xyzw"][7][0] = [0, 0, 1, 0]
    if issue == "bone":
        data["local"]["translation_m"][0][-1][2] += 0.01
    if issue == "contact":
        data["contacts"]["foot_l"] = [True] * 65
    if issue == "channel":
        data["channels"]["blink"] = [0.] * 65
    with pytest.raises(ValueError):
        _guides(data, mapping, start, end)


def test_plant_whole_foot_and_refuse_incompatible_endpoints(rigs):
    data, mapping = source(rigs)
    _, guide = _guides(data, mapping, 5, 16)
    t = np.array(data["local"]["translation_m"])[5:17]
    q = np.array(data["local"]["rotation_xyzw"])[5:17]
    chains, feet = _plants(data, mapping, guide[3:5])
    q[1:-1, chains[0][0]] = [0, 0, 0, 1]
    t[1:-1, 1, 1] -= .002
    solved, error = _plant(data, t, q, guide[3:5], chains, feet)
    assert error < 1e-6
    world = evaluate_poses(data["skeleton"]["parents"], t, solved)[0]
    turns = Rotation.from_quat(world[:, feet, 3:].reshape(-1, 4))
    expected = Rotation.from_quat(np.tile(guide[3, feet, 3:], (len(t), 1)))
    assert (turns.inv() * expected).magnitude().max() < 1e-6
    _, incompatible = _guides(data, mapping, 5, 40)
    with pytest.raises(ValueError, match="matching ankle"):
        _plants(data, mapping, incompatible[3:5])
    t[3, 1, 1] += 1
    with pytest.raises(ValueError, match="unreachable"):
        _plant(data, t, q, guide[3:5], chains, feet)


def test_duration_mask_counts_intervals_after_trimming():
    assert _allowed_tokens(None).sum() == 11
    assert _allowed_tokens(17 / 30).sum() == 1
    assert _allowed_tokens(0.9).tolist() == [[1, 1, 1] + [0] * 8]
    for bad in (0.56, -1, True, "1", np.inf, np.nan):
        with pytest.raises(ValueError):
            _allowed_tokens(bad)


def test_decode_invalid_and_boundary():
    raw = np.zeros((24, 366), dtype=np.float32)
    with pytest.raises(ValueError, match="degenerate"):
        _decode(raw, np.eye(3), np.zeros(3))
    raw[:, 0] = np.arange(24)
    raw[:, 92:272] = np.tile([2, 0, 0, 1, 1, 0], 30)
    raw[:, -4:] = [-1, 0.4, 0.6, 2]
    turn = Rotation.from_euler("y", 90, degrees=True).as_matrix()
    xyz, rotations, scores = _decode(raw, turn, np.array([1, 2, 3]))
    assert rotations.shape == (18, 30, 3, 3)
    np.testing.assert_allclose(xyz[[0, -1]], [[1, 2, 0], [1, 2, -17]], atol=1e-9)
    np.testing.assert_allclose(rotations[-1, 0], turn)
    np.testing.assert_allclose(scores[0], [0, 0.4, 0.6, 1])


@pytest.mark.parametrize("count", [5, 6, 17])
def test_unusable_model_output(count):
    class Failed:
        def run(self, names, feed):
            return np.full((1, 64, 366), np.nan, "f4"), np.array([count], "i4")

    with pytest.raises(ValueError):
        predict(Failed(), {})


def test_preflight_cli_and_request(rigs, tmp_path):
    files, catalog = rigs
    clip = tmp_path / "source.json"
    clip.write_bytes(files[0][1].read_bytes())
    job = write(tmp_path / "job.json", {"clip": clip.name, "start": 5, "end": 40, "plant_feet": True})
    args = ["inbetween", "--model-dir", str(tmp_path), "--out", str(tmp_path / "bad"), "--catalog", str(catalog)]
    for extra in (["--request", str(job)], ["--request", str(job), "--start", "5"],
                  ["--clip", str(clip), "--start", "5", "--end", "40", "--plant-feet"]):
        assert main(args + extra) == 1
    with pytest.raises(ValueError, match="unapproved"):
        inbetween(clip, start=5, end=16, catalog=write(tmp_path / "empty.json", {}),
                  model_dir=tmp_path, out=tmp_path / "bad")
    assert not (tmp_path / "bad").exists()


@pytest.mark.skipif(not os.environ.get("SOMA_MODEL_DIR"), reason="requires verified local Apache SOMA reference")
def test_authorized_skeleton_roundtrip(rigs):
    data, mapping = source(rigs)
    rig = load_rig(Path(os.environ["SOMA_MODEL_DIR"]))
    at, guides = _guides(data, mapping, 5, 16)
    bridge = _Bridge(data, mapping, rig)
    assert len(rig["names"]) == 77
    world = bridge.project(guides)
    feed, align, origin = _encode(world, bridge.names)
    assert feed["local_poses"].shape == (1, 8, 267)
    assert feed["has_local_poses"].all()
    np.testing.assert_allclose(np.diff(at.reshape(2, 4)), 1 / 30)
    np.testing.assert_allclose(feed["global_root_values"][0, 3, [0, 2, 3, 4]], [0, 0, 0, 1], atol=1e-6)
    rows = np.hstack((feed["global_root_values"][0], feed["local_poses"][0], np.zeros((8, 94))))
    raw = np.pad(rows, ((3, 3), (0, 0)))
    xyz, rotations, _ = _decode(raw, align, origin)
    np.testing.assert_allclose(xyz, world[:, 0, :3], atol=1e-6)
    expected = Rotation.from_quat(world[..., 3:].reshape(-1, 4)).as_matrix()
    np.testing.assert_allclose(rotations.reshape(-1, 3, 3), expected, atol=1e-6)
    original = evaluate_poses(data["skeleton"]["parents"], **data["local"])[0][5:17]
    projected = bridge.project(original)
    rotations = Rotation.from_quat(projected[..., 3:].reshape(-1, 4)).as_matrix().reshape(12, 30, 3, 3)
    t, q = bridge.recover(data, 5, 16, projected[:, 0, :3], rotations)
    result = evaluate_poses(data["skeleton"]["parents"], t, q)[0]
    np.testing.assert_allclose(result[..., :3], original[..., :3], atol=1e-6)
    metrics = _measure(data, mapping, t, q, guides[3:5], np.zeros((12, 4)))
    assert metrics["max_endpoint_m"] < 1e-6


@pytest.mark.skipif(not os.environ.get("TOTAL_TEST_SOMA_GPU"), reason="explicit local GPU test only")
def test_installed_inference(rigs, tmp_path, capsys):
    files, catalog = rigs
    model = Path(os.environ["SOMA_MODEL_DIR"])
    path = tmp_path / "clip.json"
    path.write_bytes(files[0][1].read_bytes())
    before = digest(path)
    job = write(tmp_path / "job.json", {"clip": path.name, "start": 5, "end": 16, "plant_feet": True})
    report = inbetween(path, start=5, end=16, plant_feet=True, model_dir=model, catalog=catalog, out=tmp_path / "api")
    assert main(["inbetween", "--model-dir", str(model), "--request", str(job), "--out", str(tmp_path / "cli"),
                 "--catalog", str(catalog)]) == 0
    other = json.loads(capsys.readouterr().out)
    assert report["provider"] == other["provider"] == "CUDAExecutionProvider"
    assert 18 <= report["frames"] == other["frames"] <= 58
    assert report["requires_derived_approval"] and not report["contacts_verified"]
    assert report["max_pin_error_m"] < 1e-5
    assert report["max_endpoint_deg"] < 0.01
    assert report["raw_sha256"] == other["raw_sha256"]
    assert digest(tmp_path / "api/clip.json") == digest(tmp_path / "cli/clip.json") == report["clip_sha256"]
    assert digest(path) == before
    with pytest.raises(ValueError, match="unapproved"):
        validate(tmp_path / "api/clip.json", catalog=catalog)
