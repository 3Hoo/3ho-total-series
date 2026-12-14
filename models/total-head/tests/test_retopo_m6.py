"""M6 tests use only the actual Stage-1 packet, registered topology and exported replay."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import eval_m6_stage2_retopo as ev
from total_head import contracts as c
from total_head.retopo_m6 import assemble_m6 as build
from total_head.retopo_m6 import parametric_organs as organs
from total_head.retopo_m6 import surface_slide_skin as slide


@pytest.fixture(scope="module")
def fixture():
    meta, d = build.load_packet(build.PACKET)
    surf = slide.Surface(d)
    return meta, d, surf, slide.solve(d, surf)


def test_only_registered_graph_and_uv_consumed(fixture, monkeypatch):
    _, d, surf, g = fixture
    cat, a, loops = slide.masters.load_approved(slide.MASTER)
    graph = {k: a[k] for k in ("faces", "face_slot", "uv0")}
    monkeypatch.setattr(slide.masters, "load_approved", lambda _: (cat, graph, loops))
    v = slide.solve(d, surf)["v"]
    np.testing.assert_allclose(v, g["v"], atol=1e-6)
    assert g["f"].shape == (1738, 4)
    assert np.array_equal(g["uv"], graph["uv0"][graph["face_slot"] == 0])
    assert not d["hp_is_eyeball_dome"][surf.tri].any()


def test_semantic_lock(fixture):
    meta, d, surf, g = fixture
    v = g["v"]
    assert np.array_equal(v[g["neck"]], d["neck_socket_ring_3d"])
    np.testing.assert_allclose(v, v[g["mirror"]] * slide.REFLECT, atol=1e-6)
    for j, side in enumerate(("l", "r")):
        for kind in ("upper", "lower"):
            ids = g[kind + "_lid_" + side][:: 1 - 2 * j]
            np.testing.assert_allclose(
                v[ids],
                slide.resample(d["eyelid_" + kind + "_3d"][j], len(ids)),
                atol=1e-6,
            )
        rim = np.r_[g["upper_lid_" + side], g["lower_lid_" + side][-2:0:-1]]
        assert np.all(v[slide.ring_after(g["f"], rim), 1] > v[rim, 1])
    for kind in ("upper", "lower"):
        ids = g[kind + "_lip"]
        arc = slide.resample(d["mouth_" + kind + "_3d"], len(ids))
        assert np.max(np.linalg.norm(v[ids] - arc, axis=1)) < 0.002
        assert (np.diff(v[ids, 0]) > 0).all()
    assert build.surface_error(g, surf, meta)["p95_over_D"] <= 0.015


def test_ear_contour_and_lobe_support(fixture):
    from scipy.spatial import cKDTree

    _, d, surface, g = fixture
    v = g["v"]
    helix = v[slide.HELIX]
    closest, _ = surface.query(helix)
    assert np.linalg.norm(helix - closest, axis=1).max() < 0.007
    attach = slide.resample(d["ear_attach_loop_3d"][0], 200, True)
    distance, _ = cKDTree(attach).query(v[slide.ATTACH])
    assert np.quantile(distance, 0.95) < 0.022
    ear = v[np.unique(g["f"][slide.pocket(g["f"], np.array(slide.ATTACH))])]
    high = surface.h
    source = high[
        (high[:, 0] > attach[:, 0].min())
        & (high[:, 1] > 0)
        & (high[:, 1] < attach[:, 1].max())
    ]
    assert abs(ear[:, 2].max() - d["ear_helix_3d"][0, :, 2].max()) < 0.015
    low = source[:, 2].min()
    assert abs(ear[:, 2].min() - low) < 0.006
    assert np.ptp(ear[ear[:, 2] < low + 0.018, 1]) > 0.02


def test_recessed_returns_and_smile_seal(fixture):
    _, d, _, g = fixture
    v = g["v"]
    for j, side in enumerate("lr"):
        rim = np.r_[g["upper_lid_" + side], g["lower_lid_" + side][-2:0:-1]]
        water = v[slide.ring_after(g["f"], rim)]
        points, _, _, color = organs.fornix(d, j, g)
        assert points[:, 1].min() >= water[np.argmin(abs(water[:, 0])), 1] + 0.015
        assert color[0] > color[1] and color.max() < 0.8
    upper, lower = g["upper_lip"], g["lower_lip"]
    keys = organs.skin_keys(g)
    delta = keys[3] + keys[4]
    for loop in (upper, lower):
        assert delta[loop[len(loop) // 2], 1] <= 0
    closed = v + delta
    np.testing.assert_allclose(closed[upper, :2], closed[lower, :2], atol=1.0e-6)
    assert np.max(abs(closed[upper, 2] - closed[lower, 2])) < 1.0e-4


def test_flush_organ_depths(fixture):
    meta, d, _, g = fixture
    scale_mm = float(meta["scale_m_per_canon"]) * 1000.0
    v_skin = g["v"]
    v_eye_l, _, _ = organs.eye(d, 0)
    lid_mid_y = 0.5 * float(
        np.median(v_skin[g["upper_lid_l"], 1]) + np.median(v_skin[g["lower_lid_l"], 1])
    )
    eye_front_y = float(v_eye_l[:, 1].min())
    assert (eye_front_y - lid_mid_y) * scale_mm <= 6.0

    # Medial sclera must fill up to the inner tear duct without a deep pink curtain
    pts_fornix, _, _, _ = organs.fornix(d, 0, g)
    med_x = float(abs(v_skin[g["upper_lid_l"][0], 0]))
    assert float(pts_fornix[:, 0].max()) <= med_x

    # Oral incisors must sit directly behind the lip cuff (<= 6.0 mm from mean lip Y)
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        v_oral, _, _, _ = organs.oral(g, Path(tmp))
    lip_mean_y = float(v_skin[g["upper_lip"], 1].mean())
    assert (float(v_oral[:, 1].min()) - lip_mean_y) * scale_mm <= 6.0


@pytest.mark.parametrize("eye", [0, 1])
def test_rigid_iris(fixture, eye):
    _, d, _, _ = fixture
    v, f, uv = organs.eye(d, eye)
    assert f.shape[1] == 4 and np.isfinite(uv).all()
    p = v - d["eyeball_center_3d"][eye]
    assert np.linalg.norm(p, axis=1).max() == pytest.approx(
        d["eyeball_radius"][eye], abs=1.0e-6
    )
    assert p[0, 1] > p[5 * 32, 1]
    assert np.linalg.norm(p[5 * 32, [0, 2]]) == pytest.approx(
        d["iris_radius"][eye], abs=1.0e-6
    )
    for k in (6, 7, 8, 9):
        angle = np.deg2rad(18 if k < 8 else 12)
        for t in np.linspace(0, 1, 21):
            weights = ev.coefficients({k: t})
            a, b = weights[k], weights[k ^ 1]
            assert (a - b) * np.sin(angle) == pytest.approx(np.sin(angle * t))
            assert (a + b) * (1 - np.cos(angle)) == pytest.approx(1 - np.cos(angle * t))


@pytest.mark.parametrize("kind", ["blend", "glb"])
def test_delivery(fixture, kind):
    _, d, _, _ = fixture
    folder = ev.OUT
    report = json.loads((folder / "report.json").read_text())
    assert report["passed"] and ev.passed(report)
    assert report["packet_sha256"] == c.sha256_file(build.PACKET / "packet.npz")
    assert report["asset_sha256"] == c.sha256_file(folder / "asset.json")
    for filename, digest in ev.read(folder / "asset.json")["sha256"].items():
        assert c.sha256_file(folder / filename) == digest
    metrics = ev.measure(folder, kind)
    assert metrics["closed_exposed_optics_px"] == metrics["open_gap_px"] == 0
    assert metrics["active_channels"] == list(c.EXPORT_CONTROL_CHANNELS)
    assert report[kind]["poses"] == 62
    for key in ("bilateral_multiview_px", "smile_lr_teeth_px"):
        assert metrics[key] == {str(yaw): 0 for yaw in (-90, -65, -37, 0, 37, 65, 90)}
    assert metrics["profile_white_or_optic_px"] == {"-90": 0, "90": 0}
    assert metrics["mouth_folded_quad_poses"] == 0
    exterior = np.asarray(Image.open(folder / "ILM_Mask_Map.png"))[:, :, 0] == 255
    rgb = np.asarray(Image.open(folder / "Skin.png"))[exterior, :3]
    luma = rgb @ [0.2126, 0.7152, 0.0722] / 255
    assert np.max(abs(luma - np.median(luma))) <= 0.10
    g = np.load(folder / "parts.npz")
    assert (
        np.array_equal(g["u0"], fixture[-1]["uv"])
        if report["uv"]["rollback"]
        else not report["uv"]["new_uv_flips"]
    )
    assert report[kind]["parts"]["Skin"]["boundary"] == 56
    for i, name in enumerate(ev.MAPS):
        img = Image.open(folder / (name + ".png"))
        expected = 512 if i in (1, 2) else (1024 if i in (3, 4) else 2048)
        assert img.size == (expected, expected)
        if i in (1, 2):
            assert np.array_equal(np.asarray(img), d["eye_texture_rgba"][i - 1])
    report[kind]["contacts"]["BilateralBlink"] = {"Skin/Eye_L": [1]}
    assert not ev.passed(report)
