"""Numerical kernel tests. No proxy asset or generated test scene."""

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from total_head.assembly import solve as s


def test_weak_perspective_roundtrip_pixels():
    camera = {
        "width_px": 128,
        "height_px": 64,
        "camera_to_canonical": [[1, 0, 0, 0], [0, 0, -1, -3], [0, 1, 0, 0], [0, 0, 0, 1]],
        "projection_gl": np.eye(4),
    }
    pixel, depth = s.project(np.array([[0.0, 0.0, 0.0], [0.25, 0.1, -0.5]]), camera)
    np.testing.assert_allclose(pixel, [[64, 32], [80, 48]])
    np.testing.assert_allclose(depth, [3.0, 3.1])
    camera["projection_gl"][3, 3] = 0
    with pytest.raises(ValueError):
        s.project(np.zeros((1, 3)), camera)


def test_occlusion_precedes_slot_confidence():
    masks = np.zeros((6, 8, 12), np.float16)
    masks[1, :, :] = 0.75
    masks[5, 1, 1] = 1
    masks[5, 1, 2] = 0.5
    intent = {"mask_valid": np.ones(6, np.uint8), "masks": masks}
    xy = np.array([[1.5, 1.5], [2.5, 1.5], [8.5, 1.5], [15.0, 1.0]])
    slots = np.array([1, 1, 2, 1])
    np.testing.assert_allclose(s.visibility(intent, xy, slots), [0, 0.375, 0, 0])
    intent["mask_valid"][2] = 0
    np.testing.assert_allclose(s.visibility(intent, xy, slots), [0, 0.375, 1, 0])


def test_cubic_weights_constant_and_affine_precision():
    rng = np.random.default_rng(31)
    x = rng.uniform(-1, 1, (70, 3))
    B = s.spline(x)
    lattice = (np.indices((12, 12, 12)).reshape(3, -1).T - 5) * 0.36
    np.testing.assert_allclose(B @ np.ones(12**3), 1, atol=1e-12)
    np.testing.assert_allclose(B @ lattice, x, atol=1e-12)
    displacement = rng.uniform(-0.08, 0.08, x.shape)
    np.testing.assert_allclose((s.spline(x + displacement) - B) @ lattice, displacement, atol=1e-12)


def test_shared_dyadic_indices_and_corner_ownership():
    indices = np.array([[5, 7, 3, 8], [7, 5, 11, -1]], np.int32)
    S, p = s.subdivision(indices, np.array([0, 0], np.uint8), 12)
    assert S.shape == (25 + 15 - 5, 12)
    assert len(p["tri"]) == 48
    np.testing.assert_allclose(S.sum(axis=1), 1)
    assert np.min(S.data) > 0
    for row, (owner, (u, v)) in enumerate(zip(p["parent_face"], p["parent_uv"], strict=True)):
        expected = np.zeros(12)
        if owner == 0:
            expected[indices[0]] = [(1 - u) * (1 - v), u * (1 - v), u * v, (1 - u) * v]
        else:
            expected[indices[1, :3]] = [1 - u - v, u, v]
        np.testing.assert_allclose(S.getrow(row).toarray()[0], expected)


def test_contact_backtracking_without_geometry():
    x = np.array([[0.0, 0.0, 0.0], [0.01, 0.0, 0.0]])
    incidence = np.empty((0, 3), np.int32)
    witness = np.array([[0, 1]])
    assert s.safe_fraction(x, x, incidence, witness) == 1
    assert s.safe_fraction(x, x[::-1], incidence, witness) == 0.25
    assert s.safe_fraction(x, -100 * x, incidence, witness) == 0


def test_tps_zero_confidence_is_not_a_target():
    rng = np.random.default_rng(83)
    x = rng.normal(size=(128, 3))
    result = s.tps(
        x, np.arange(58), np.ones((58, 3)), np.zeros(58), x.copy(), np.zeros(128), np.arange(60, 68)
    )
    np.testing.assert_array_equal(result, np.zeros_like(x))


def test_no_depth_is_exact_zero_residual():
    x = np.random.default_rng(5).normal(size=(22, 3))
    np.testing.assert_array_equal(s.depth_detail(x, {}, None, {}, {}), np.zeros_like(x))
