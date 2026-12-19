import json

import numpy as np
import pytest
import test_kinematics
from motion_inputs import digest, record, sample, write
from scipy.spatial.transform import Rotation
from total_motion import audit
from total_motion._audit_skin import Support
from total_motion.audit import _loop, _rules
from total_motion.cli import main

rigs = test_kinematics.inputs


def policy():
    return {
        "floor_m": 0, "travel_xy_m": [0, 0],
        "supports": [{"first": 0, "last": 2, "bones": ["j0"]}],
        "loop": None,
    }


def seam():
    return {"root_xy_m": [0, -1], "max_linear_jump_m_s": 0.1, "max_angular_jump_deg_s": 15}


def test_loop_unequal_intervals_translation_direction_and_quaternion_sign():
    times = np.array([4, 4.1, 4.5, 4.8, 5])
    world = np.zeros((len(times), 2, 7))
    world[:, :, 1] = 4 - times[:, None]
    world[:, :, 6] = 1
    world[:, 1, 3:] = Rotation.from_euler("x", [[0], [5], [0], [-10], [0]], degrees=True).as_quat()
    world[-1, :, 3:] *= -1

    def measure():
        return _loop(world, times, ["base", "child"], seam())

    assert all(row["passed"] for row in measure().values())
    world[-2, 1, 1] = -1.2
    world[-2, 1, 3] *= -1
    result = measure()
    assert result["linear_jump_m_s"]["max"] == pytest.approx(2)
    assert result["angular_jump_deg_s"]["max"] == pytest.approx(100)
    assert not result["angular_jump_deg_s"]["passed"] and not result["linear_jump_m_s"]["passed"]
    assert result["rotation_deg"]["passed"] and result["position_m"]["passed"]
    world[-1, 1] = world[1, 1]
    assert not measure()["rotation_deg"]["passed"] and not measure()["position_m"]["passed"]


@pytest.mark.parametrize("bad", [
    {"supports": []}, {"supports": [{"first": True, "last": 2, "bones": ["j0"]}]},
    {"supports": [{"first": 1, "last": 1, "bones": ["j0"]}]},
    {"supports": [{"first": 0, "last": 2, "bones": ["missing"]}]},
    {"floor_m": float("nan")}, {"loop": seam()}, {"travel_xy_m": [True, 1]},
])
def test_invalid_supports_or_double_motion(bad):
    with pytest.raises(ValueError):
        _rules(policy() | bad, sample(2), np.eye(3))


def test_game_travel_only_with_stationary_root():
    rules = policy() | {"travel_xy_m": [0, -1]}
    _rules(rules, sample(2), np.zeros((3, 3)))
    with pytest.raises(ValueError, match="stationary root"):
        _rules(rules, sample(2), np.eye(3))


def test_support_tracks_same_vertices_not_new_lowest_point():
    support = Support(policy()["supports"][0], [{"j0": 1.0}] * 3)
    shift = np.zeros(2)
    points = np.zeros((3, 3))
    points[:, 2] = [0, 0.001, 0.03]
    support.sample(0, points, shift, 0)
    points[:, 2] = [0.012, 0.001, 0]
    support.sample(1, points, shift, 0)
    assert not support.report()["passed"]
    assert support.report()["max_vertical_change_m"] == pytest.approx(0.012)
    points[:, 2] = [0.014, 0.012, 0]
    support.sample(2, points, shift, 0)
    assert support.report()["max_gap_m"] == pytest.approx(0.012)


def test_reject_ambiguous_loop_travel():
    clip = sample(2)
    clip["time_s"] = [0, 1, 2, 3]
    with pytest.raises(ValueError, match="movement authority"):
        _rules(policy() | {"travel_xy_m": [0, -1], "loop": seam()}, clip, np.zeros((4, 3)))


def test_skin_requires_compatible_approved_clip_and_mesh(rigs, tmp_path):
    files, catalog = rigs
    mesh, clip = files[0]
    rules = write(tmp_path / "rules.json", policy() | {"supports": [{"first": 0, "last": 2, "bones": ["foot_l"]}]})
    out = tmp_path / "audit"
    with pytest.raises(ValueError, match="rest mismatch"):
        audit(clip, mesh=files[1][0], rules=rules, catalog=catalog, out=out)
    bad = write(tmp_path / "sample.glb", {})
    for source, skin in ((clip, bad), (bad, mesh)):
        with pytest.raises(ValueError, match="unapproved"):
            audit(source, mesh=skin, rules=rules, catalog=catalog, out=out)
    assert not out.exists()


def test_real_skin_cli_reports_drift_and_protects_input(rigs, tmp_path, capsys):
    files, catalog = rigs
    mesh, clip = files[0]
    skin = tmp_path / "skin.glb"
    skin.write_bytes(mesh.read_bytes())
    source = json.loads(clip.read_bytes())
    source["time_s"] = [1, 1.125, 1.5, 2]
    source["local"] = {key: [track[0]] * 4 for key, track in source["local"].items()}
    motion = write(tmp_path / "source.json", source)
    ledger = write(tmp_path / "ledger.json", json.loads(catalog.read_bytes()) | {digest(motion): record(digest(clip))})
    config = policy() | {
        "supports": [{"first": 0, "last": 3, "bones": ["foot_l", "ball_l"]}],
        "loop": seam() | {"root_xy_m": [0, 0]},
    }
    rules = write(tmp_path / "rules.json", config)
    job = write(tmp_path / "job.json", {"clip": motion.name, "mesh": skin.name, "rules": rules.name})
    good = tmp_path / "good"
    assert main(["audit", "--catalog", str(ledger), "--request", str(job), "--out", str(good)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result == json.loads((good / "report.json").read_bytes())
    assert result["passed"] and result["skin"]["samples"] == 4
    assert result["mesh_sha256"] == digest(mesh) and result["rules_sha256"] == digest(rules)
    assert not result["skin"]["crossings"] and result["skin"]["supports"][0]["max_drift_m"] == 0
    bad = tmp_path / "bad"
    write(rules, config | {"travel_xy_m": [0, 0.03]})
    assert main(["audit", "--clip", str(motion), "--mesh", str(skin), "--rules", str(rules),
                 "--catalog", str(ledger), "--out", str(bad)]) == 1
    report = json.loads((bad / "report.json").read_bytes())
    assert not report["passed"] and not report["skin"]["passed"]
    assert report["skin"]["supports"][0]["max_drift_m"] == pytest.approx(0.03)
    assert list(bad.iterdir()) == [bad / "report.json"]
    with pytest.raises(FileExistsError):
        audit(motion, mesh=skin, rules=rules, catalog=ledger, out=good)
    assert result == json.loads((good / "report.json").read_bytes())
