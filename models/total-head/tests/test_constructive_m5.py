"""Numerical checks on the seven registered T8 evidence packets and the T9 replay."""

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import eval_m5_poc as ev
from total_head.constructive.assemble_m5 import assemble
from total_head.constructive.cranium_sdf import CraniumSDF
from total_head.constructive.total_brow import profile
from total_head.constructive.total_eye import coons, frame_evidence

SUMMARY = ev.INPUT / "summary.json"
pytestmark = pytest.mark.skipif(not SUMMARY.exists(), reason="Requires the real T8 evidence set")
ROWS = ev.read(SUMMARY)["packets"] if SUMMARY.exists() else []


@pytest.fixture(scope="module", params=ROWS, ids=[r["packet_id"] for r in ROWS])
def packet(request):
    m, d = ev.packet(request.param)
    return request.param, m, d


def test_skin_gradient_and_socket(packet):
    _, _, d = packet
    sdf = CraniumSDF(d)
    v = sdf.project(d["cranium_pts_3d"][::97].astype(float) - sdf.origin)
    dist, n = sdf.sample(v)
    np.testing.assert_allclose(dist, 0, atol=1e-9)
    np.testing.assert_allclose(sdf.sample(d["neck_ring_3d"])[0], 0, atol=1e-8)
    step = 1.0e-6
    gradient = np.stack(
        [(sdf.sample(v + a)[0] - sdf.sample(v - a)[0]) / (2 * step) for a in step * np.eye(3)], -1
    )
    np.testing.assert_allclose(gradient, n, atol=2.0e-6)


def test_coons_preserves_all_boundaries(packet):
    _, _, d = packet
    a = d["eye_aperture_upper_2d"][0, 2:-2]
    b = d["eye_aperture_lower_2d"][0, 2:-2]
    l = np.linspace(a[0], b[0], 12)
    r = np.linspace(a[-1], b[-1], 12)
    values = coons(a, b, l, r)
    np.testing.assert_allclose(values[[0, -1]], [a, b])
    np.testing.assert_allclose(values[:, [0, -1]], np.stack([l, r], axis=1))


def test_evidence_axes_and_brow_width(packet):
    row, m, d = packet
    vertical = 0
    for i in range(m["num_eyes"]):
        (a, b, l), _ = frame_evidence(d, i)
        assert a.shape == b.shape == l.shape == (32, 2)
        np.testing.assert_allclose(a[[0, -1]], b[[0, -1]])
        vertical += int(np.ptp((a - b)[:, 0]) > np.ptp((a - b)[:, 1]))
    assert vertical == int("vert90" in row["packet_id"])
    for i in range(m["num_brows"]):
        q = profile(d, i)
        np.testing.assert_allclose(q[2], d["brow_centerline_2d"][i])
        np.testing.assert_allclose(q[-1, :, 1] - q[0, :, 1], 2 * d["brow_halfwidth_2d"][i])


def test_mouth_is_out_of_scope(packet):
    _, m, d = packet
    with pytest.raises(ValueError, match="oral"):
        assemble({**m, "mouth_enabled": True}, d)


@pytest.mark.parametrize(
    "key",
    [
        "front_valence_3",
        "front_valence_ge7",
        "degenerate",
        "nonmanifold",
        "neck_max",
        "max_uv_error",
        "max_error",
    ],
)
def test_gate_rejects_regression(key):
    record = {
        "front_valence_3": 0,
        "front_valence_ge7": 0,
        "degenerate": 0,
        "nonmanifold": 0,
        "front_vertices": 900,
        "neck_max": 0,
        "max_uv_error": 0,
        "max_error": 0,
        "min_normal_dot": 1,
        "atlas_count": 0,
        "blink_leak": {"Eye_0.Blink": 0},
        "activity": {"Eye_0.Blink": 0.1},
    }
    ev.gate({"glb": record, "blend": record}, 1, 0)
    for delta in [
        {key: 1},
        {"blink_leak": {"Eye_0.Blink": 1.0e-8}},
        {"activity": {}},
        {"min_normal_dot": np.nan},
    ]:
        with pytest.raises(ValueError):
            ev.gate({"glb": {**record, **delta}, "blend": record}, 1, 0)


def test_actual_array_replay(packet):
    if not (ev.OUT / "report.json").exists():
        pytest.skip("Run eval_m5_poc.py first")
    row, m, d = packet
    report = ev.read(ev.OUT / "report.json")
    case = report["cases"][row["packet_id"]]
    folder = ROOT / report["run"] / row["packet_id"]
    assert case["input_sha256"] == m["payload_sha256"]
    assert case["artist_part_vertices_reused"] == case["artist_part_faces_reused"] == 0
    assert case["M5"]["closed_exposed_optics_px"] == 0
    ev.gate(case["roundtrip"], m["num_eyes"], int(np.sum(d["eye_mode_id"] == 0)))
    g = ev.c.load_npz_strict(folder / "geometry.npz")
    a = ev.c.load_npz_strict(folder / "frames.npz")
    np.testing.assert_array_equal(
        a["frames"][:, :16], np.broadcast_to(d["neck_ring_3d"], a["frames"][:, :16].shape)
    )
    spec = ev.read(folder / "replay.json")
    assert spec["socket_count"] == np.count_nonzero(d["eye_mode_id"])
    names = [p["name"] for p in spec["parts"]]
    assert not any("Mouth" in n or "Oral" in n for n in names)
    for j, p in enumerate(spec["parts"]):
        assert g[f"f{j}"].shape[1] == 4
        if p["name"].startswith("Brow_"):
            assert p["name"] + ".BrowUp" in p["keys"]
        if p["name"].endswith(".Globe"):
            assert ev.topology(g[f"f{j}"], g[f"p{j}"])["boundary"] == 0
            v = g[f"p{j}"]
            dist = np.linalg.norm(v - v[0], axis=1)
            for diff in g[f"d{j}"]:
                q = v + diff
                np.testing.assert_allclose(np.linalg.norm(q - q[0], axis=1), dist, atol=2.0e-6)
    for k, mode in enumerate(d["eye_mode_id"]):
        name = f"Eye_{k}."
        assert name + ["Decal", "Sclera", "Globe"][mode] in names
        assert name + "Blink" in spec["parts"][names.index(name + "Lash")]["keys"]
