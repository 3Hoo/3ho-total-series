import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from total_head.assembly import critic


def candidate(step):
    checks = {key: 0 for key in critic.ZERO}
    checks.update(
        status="pass",
        pose_count=62,
        arc_pose_count=62,
        socket_max_motion=0,
        opposite_eye_leak={"l": 0.0, "r": 0.0},
        closed_to_neutral_mean_aperture={"l": 0.014, "r": 0.014},
    )
    report = {
        "status": "pass",
        "roundtrip": {"blend": checks.copy(), "glb": checks.copy()},
        "sockets": {
            "max_neck_mm": 0.2,
            "socket_max_motion": 0.0,
            "poses": 62,
            "scalp_motion": 0.0,
            "hair_forbidden_pairs": 0,
            "scalp_anchors": 1,
            "reversed_faces": 0,
            "contact_violations": 0,
            "closed_eye_pixels_front_1024": 0,
            "max_closed_gap_p95_over_W": 0.014,
            "jaw_monotone": True,
        },
        "sdf": {"monotonic_violations": 0},
        "skin": dict.fromkeys(critic.CLEAN, 0),
        "residual": {"silhouette": 10 - step, "cheek": 8, "jaw": 6 - step, "lid_l": 5, "lid_r": None},
    }
    return critic.Candidate(Path(str(step)), Path(str(step)) / "packet", report)


def propose(good, history):
    return {"region": "jaw", "solver_edit": {"chin_height": -0.01}}


def test_bounded_to_two_even_while_improving():
    final, history = critic.repair(candidate(0), propose, lambda _, req, k: candidate(k))
    assert final.packet == candidate(2).packet
    assert [r["action"] for r in history] == ["accept", "accept"]


@pytest.mark.parametrize(
    "where,key,value",
    [
        *[("glb", k, 1) for k in critic.ZERO],
        ("blend", "arc_pose_count", 61),
        ("glb", "pose_count", 61),
        ("blend", "opposite_eye_leak", {"l": 0.01, "r": 0.0}),
        ("glb", "closed_to_neutral_mean_aperture", {"l": 0.015, "r": 0.014}),
        ("sockets", "max_neck_mm", 1.001),
        ("sockets", "socket_max_motion", 1.01e-6),
        ("sockets", "scalp_motion", 1.1e-6),
        ("sockets", "max_neck_mm", np.nan),
        ("sockets", "max_closed_gap_p95_over_W", np.nan),
        ("blend", "opposite_eye_leak", {}),
        ("glb", "socket_max_motion", np.nan),
        ("sockets", "scalp_anchors", 0),
        ("sockets", "hair_forbidden_pairs", 1),
        ("sockets", "reversed_faces", 1),
        ("sockets", "closed_eye_pixels_front_1024", 1),
        ("sockets", "contact_violations", 1),
        ("sockets", "max_closed_gap_p95_over_W", 0.021),
        ("sockets", "jaw_monotone", False),
        ("sdf", "monotonic_violations", 1),
        ("skin", "occluded_pixels_used", 1),
        ("skin", "out_of_palette_texels", 1),
        ("residual", "jaw", 5),
        ("residual", "jaw", None),
        ("residual", "jaw", np.nan),
        ("residual", "lid_l", 5.1),
        ("residual", "cheek", 9),
        ("residual", "silhouette", 9.5),
    ],
)
def test_failed_second_pass_restores_first_not_base(where, key, value):
    first = candidate(1)

    def build(good, request, step):
        if step == 1:
            return first
        trial = candidate(2)
        row = trial.report["roundtrip"][where] if where in ("blend", "glb") else trial.report[where]
        row[key] = value
        return trial

    final, history = critic.repair(candidate(0), propose, build)
    assert final is first
    assert history[-1]["action"] == "rollback" and history[-1]["reasons"]


def test_failed_build_stops_at_immutable_baseline():
    original = candidate(0)

    def rejected(*args):
        raise RuntimeError("invalid export")

    result, history = critic.repair(original, propose, rejected)
    assert result is original and len(history) == 1


def test_bad_baseline_is_not_a_last_good():
    bad = candidate(0)
    bad.report["sockets"]["hair_forbidden_pairs"] = 1
    with pytest.raises(ValueError, match="baseline"):
        critic.repair(bad, propose, None)


@pytest.mark.parametrize("key", ["neck", "jaw", "lid_l"])
def test_protected_or_overspecified_edit_rejected(key):
    def invalid(*args):
        return {"region": key, "solver_edit": {"chin_height": 0.01, "offset": 0.02, "angle": 0.1}}

    with pytest.raises(ValueError, match="Unsafe"):
        critic.repair(candidate(0), invalid, None)


def test_nonfinite_initial_residual_is_not_a_reference():
    bad = candidate(0)
    bad.report["residual"]["jaw"] = np.nan
    with pytest.raises(ValueError, match="nonfinite"):
        critic.repair(bad, propose, None)


def test_trial_cannot_overwrite_current_packet():
    original = candidate(0)
    result, log = critic.repair(original, propose, lambda good, *args: good)
    assert result is original and log[0]["action"] == "rollback"


def test_ordered_socket_converts_only_measured_correspondence():
    displacements = np.zeros((16, 3))
    displacements[3, 0] = 0.008
    norm, mm = critic.ordered_socket(displacements, np.zeros_like(displacements), 0.125)
    assert norm == 0.008 and mm == 1
    with pytest.raises(ValueError):
        critic.ordered_socket(displacements[:15], displacements, 0.125)
    with pytest.raises(ValueError):
        critic.ordered_socket(displacements, displacements, np.nan)
    assert critic.ordered_socket(displacements, np.roll(displacements, 1, axis=0), 0.125)[1] == 1
