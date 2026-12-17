import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.eval_same_face_identity import gate, preserve_canthi
from total_head import contracts as c
from total_head.assembly import contour_lock as lock
from total_head.assembly import sockets_dynamic as dyn
from total_head.assembly import solve


def slot_packet():
    meta = {
        "schema": c.COMPOSITIONAL_SCHEMA_V1,
        "sample_id": "measurement",
        "run_id": "test",
        "image_sha256": "a" * 64,
        "num_max_slots": 5,
        "camera": {},
    }
    data = {
        "slot_exist_prob": np.array([1, 0.5, 0.499, 0, 0.84], np.float32),
        "slot_user_injected": np.array([0, 0, 0, 1, 0], np.uint8),
        "slot_part_type": np.array([0, 1, 1, 1, 4], np.int32),
        "slot_subtype": np.zeros(5, np.int32),
        "slot_sim3_pose": np.zeros((5, 7), np.float32),
        "slot_box_2d": np.zeros((5, 4), np.float32),
        "slot_contour_2d": np.zeros((5, 16, 2), np.float32),
    }
    return meta, data


def test_existence_inclusive_and_user_override():
    assert dyn.active(*slot_packet()).tolist() == [0, 1, 3, 4]


@pytest.mark.parametrize("key", ["slot_exist_prob", "slot_box_2d", "slot_sim3_pose", "slot_contour_2d"])
def test_reject_nonfinite_slots(key):
    m, d = slot_packet()
    d[key].flat[0] = np.nan
    with pytest.raises(ValueError):
        dyn.active(m, d)


def test_image_match_keeps_injected_rows_immutable():
    m, d = slot_packet()
    observed, r = slot_packet()
    r["slot_contour_2d"][:] = 0.305
    r["slot_sim3_pose"][:, 5] = 1.57
    meta, actual = dyn.bind_observations(m, d, observed, r)
    assert meta["observed_slots"] == {"1": 1}
    for key in d:
        np.testing.assert_array_equal(actual[key][3], d[key][3])
    assert actual["slot_sim3_pose"][1, 5] == pytest.approx(1.57)
    assert not np.any(d["slot_contour_2d"])
    with pytest.raises(ValueError, match="hash"):
        dyn.bind_observations(m, d, {**observed, "image_sha256": "b" * 64}, r)


@pytest.fixture
def samples():
    return np.array(
        [
            [139, 171],
            [143, 165],
            [147, 161],
            [153, 159],
            [159, 159],
            [165, 161],
            [169, 161],
            [173, 167],
            [171, 173],
            [165, 179],
            [161, 183],
            [155, 185],
            [149, 187],
            [143, 183],
            [141, 179],
            [139, 173],
        ],
        float,
    )


def test_canthi_not_lost_during_resampling(samples):
    pts = preserve_canthi(samples, np.vstack([samples, [173, 165]]))
    u, b = lock.arch(pts)
    np.testing.assert_allclose(u[[0, -1]], [[139, 171], [173, 165]])
    np.testing.assert_allclose(u[[0, -1]], b[[0, -1]])
    assert np.all(u[1:-1, 1] < b[1:-1, 1])
    assert lock.identity([u], None, [254, 254])[0] == pytest.approx(10.00798, abs=0.00001)


def test_vertical_port_rotation_is_equivariant(samples):
    r = lock.rotation(np.pi / 2)
    u, l = lock.arch(samples)
    a, b = lock.arch(samples @ r.T, np.pi / 2)
    np.testing.assert_allclose(a, u @ r.T, atol=1e-8)
    np.testing.assert_allclose(b, l @ r.T, atol=1e-8)


def test_reprojection_holds_for_variable_depth(samples):
    camera = {
        "width_px": 256,
        "height_px": 256,
        "camera_to_canonical": [[0.8, 0, 0.6, 1.8], [0.6, 0, -0.8, -2.4], [0, 1, 0, 0], [0, 0, 0, 1]],
        "projection_gl": [[0.71, 0, 0, 0.1], [0, 0.71, 0, -0.2], [0, 0, -0.2, -0.6], [0, 0, 0, 1]],
    }
    depths = np.linspace(-0.6, -0.3, len(samples))
    q = lock.on_rays(samples, depths, camera)
    pixel, _ = solve.project(np.c_[q[:, 0], depths, q[:, 1]], camera)
    np.testing.assert_allclose(pixel, samples, atol=1e-6)


def test_identity_missing_is_unscored(samples):
    values = lock.identity([samples], None, [254, 254])
    assert len(values) == len(c.SAME_FACE_IDENTITY_METRICS)
    assert values[4:] == [None, None]
    assert lock.symmetric_error(samples, samples) == pytest.approx(0)
    assert lock.symmetric_error(samples, samples + [0, 11]) > 4
    with pytest.raises(ValueError):
        lock.arch(np.zeros_like(samples))


@pytest.mark.parametrize(
    "fault",
    [
        "nonmanifold",
        "degenerate",
        "leak",
        "contact",
        "socket",
        "activity",
        "pose_count",
        "closure",
        "missing",
        "motion",
    ],
)
def test_gate_rejects_invalid_replay(fault):
    key = "Eye_2.Blink"
    row = {
        "pose_count": 62,
        "nonmanifold": 0,
        "degenerate": 0,
        "max_error": 0,
        "socket_max_motion": 0,
        "contacts": {},
        "leak": {f"Eye_{i}.Blink": 0.0 for i in range(3)},
        "activity": {f"Eye_{i}.Blink": 0.11 for i in range(3)},
    }
    measured = [{"open_pixels": 12000, "closed_pixels": 0, "closed_gap_p95_W": 0.001} for _ in range(3)]
    for kind in ("blend", "glb"):
        from copy import deepcopy

        replay = {k: deepcopy(row) for k in ("blend", "glb")}
        closure = deepcopy(measured)
        gate(replay, closure, 3)
        g = replay[kind]
        if fault == "activity":
            g["activity"][key] = 0
        elif fault == "leak":
            g["leak"][key] = 1e-6
        elif fault == "contact":
            g["contacts"][key] = 1
        elif fault == "socket":
            g["socket_max_motion"] = 1.1e-6
        elif fault == "closure":
            closure[2]["closed_pixels"] = 1
        elif fault == "motion":
            g["max_error"] = np.nan
        elif fault == "missing":
            closure.pop()
        else:
            g[fault] = 1
        with pytest.raises(ValueError):
            gate(replay, closure, 3)
