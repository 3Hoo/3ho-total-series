import numpy as np
import pytest

from total_texture.ramp import apply_ramps


def _ramp(signal="z", **overrides):
    return {"signal": signal, "stops": [[-2, [0, 0, 0]], [2, [1, 1, 1]]],
            "strength": 1, **overrides}


def test_clamping_endpoints_and_linear_mid_gray():
    z = np.array([[-20, -10, -6, -2, 6, 20]])
    base = np.zeros((*z.shape, 3), dtype=np.uint8)
    ramp = _ramp(stops=[[-10, [0, 0, 0]], [-2, [1, 0, 1]], [6, [1, 1, 0]]])
    result = apply_ramps(base, {"z": z}, np.ones(z.shape, dtype=bool), [ramp])
    np.testing.assert_array_equal(result, [[[0, 0, 0], [0, 0, 0], [188, 0, 188],
                                           [255, 0, 255], [255, 255, 0], [255, 255, 0]]])
    assert result.dtype == np.uint8


def test_linear_blend_preserves_bytes_outside_mask_and_inputs():
    base = np.array([[[8, 128, 255], [91, 23, 184]]], dtype=np.uint8)
    valid = np.array([[True, False]])
    z = np.array([[-2.0, 2.0]])
    result = apply_ramps(base, {"z": z}, valid, [_ramp(strength=0.5)])
    np.testing.assert_array_equal(result, [[[4, 92, 188], [91, 23, 184]]])
    np.testing.assert_array_equal(base, [[[8, 128, 255], [91, 23, 184]]])
    np.testing.assert_array_equal(valid, [[True, False]])
    np.testing.assert_array_equal(z, [[-2.0, 2.0]])
    assert not np.shares_memory(base, result)


def test_zero_strength_keeps_every_byte():
    base = np.repeat(np.arange(256, dtype=np.uint8)[None, :, None], 3, axis=2)
    valid = np.ones(base.shape[:2], dtype=bool)
    result = apply_ramps(base, {"z": np.zeros(valid.shape)}, valid, [_ramp(strength=0)])
    np.testing.assert_array_equal(result, base)
    assert not np.shares_memory(base, result)


def test_ramps_blend_in_listed_order():
    base = np.zeros((1, 1, 3), dtype=np.uint8)
    signals = {"ao": np.array([[0.5]]), "curvature": np.array([[-1.0]])}
    valid = np.ones((1, 1), dtype=bool)
    red = _ramp("ao", stops=[[0, [1, 0, 0]], [1, [1, 0, 0]]], strength=0.5)
    blue = _ramp("curvature", stops=[[-2, [0, 0, 1]], [0, [0, 0, 1]]], strength=0.5)
    np.testing.assert_array_equal(apply_ramps(base, signals, valid, [red, blue]), [[[137, 0, 188]]])
    np.testing.assert_array_equal(apply_ramps(base, signals, valid, [blue, red]), [[[188, 0, 137]]])


def test_wide_finite_interval():
    base = np.zeros((1, 1, 3), dtype=np.uint8)
    ramp = _ramp(stops=[[-1.7e308, [0, 0, 0]], [1.7e308, [1, 1, 1]]])
    with np.errstate(over="raise", invalid="raise"):
        result = apply_ramps(base, {"z": np.array([[0.0]])}, np.array([[True]]), [ramp])
    np.testing.assert_array_equal(result, [[[188, 188, 188]]])


@pytest.mark.parametrize("positions", [[2**63, 2**63 + 2], [float(2**63), 2**63 + 2]])
def test_interpolation_preserves_large_integer_spacing(positions):
    base = np.zeros((1, 1, 3), dtype=np.uint8)
    signal = np.array([[2**63 + 1]], dtype=np.uint64)
    ramp = _ramp(stops=[[positions[0], [0, 0, 0]], [positions[1], [1, 1, 1]]])
    result = apply_ramps(base, {"z": signal}, np.array([[True]]), [ramp])
    np.testing.assert_array_equal(result, [[[188, 188, 188]]])


@pytest.mark.parametrize("ramps", [
    [], (_ramp(),), [None], [{}], [_ramp(extra=0)], [_ramp([])],
    [_ramp("depth")], [_ramp("ao", strength=0)], [_ramp(), _ramp(strength=0)],
    *([_ramp(strength=x)] for x in (True, np.bool_(False), "0.5", -0.1, 1.1, np.nan, np.inf)),
    *([_ramp(stops=x)] for x in (
        [], [[0, [0, 0, 0]]], ((0, [0, 0, 0]), (1, [1, 1, 1])),
        [[0, [0, 0, 0]], [1]], [[0, [0, 0, 0]], [1, [1, 1]]],
        [[0, [0, 0, 0]], [1, [1, 1, 2]]], [[0, [0, 0, 0]], [1, [1, np.nan, 1]]],
        [[0, [0, 0, 0]], [1, [1, True, 1]]], [[0, [0, 0, 0]], [1, [1, "0", 1]]],
        [[0, [0, 0, 0]], [1, (1, 1, 1)]], [[0, [0, 0, 0]], (1, [1, 1, 1])],
        [[0, [0, 0, 0]], [0, [1, 1, 1]]], [[0, [0, 0, 0]], [-1, [1, 1, 1]]],
        [[0, [0, 0, 0]], [True, [1, 1, 1]]], [[0, [0, 0, 0]], [np.inf, [1, 1, 1]]],
    )),
])
def test_rejects_invalid_ramps(ramps):
    with pytest.raises(ValueError):
        apply_ramps(np.zeros((1, 1, 3), dtype=np.uint8), {"z": np.zeros((1, 1))},
                    np.array([[True]]), ramps)


@pytest.mark.parametrize("override", [
    {"base_rgb": np.zeros((1, 1, 3), dtype=float)},
    {"base_rgb": np.zeros((1, 1, 4), dtype=np.uint8)},
    {"valid": np.array([[0]], dtype=np.uint8)},
    {"valid": np.array([False])},
    {"signals": []},
    {"signals": {"z": np.zeros((1,))}},
    {"signals": {"z": [[0.0]]}},
    {"signals": {"z": np.array([[0j]])}},
    {"signals": {"z": np.array([[True]])}},
    {"signals": {"z": np.array([["0"]])}},
    {"signals": {"z": np.array([[np.inf]])}},
    {"signals": {"z": np.zeros((1, 1)), "ao": np.array([[np.nan]])}},
    {"signals": {"z": np.zeros((1, 1)), "depth": np.zeros((1, 1))}},
])
def test_rejects_invalid_arrays_even_without_valid_pixels(override):
    inputs = dict(base_rgb=np.zeros((1, 1, 3), dtype=np.uint8), signals={"z": np.zeros((1, 1))},
                  valid=np.array([[False]]), ramps=[_ramp()])
    with pytest.raises(ValueError):
        apply_ramps(**(inputs | override))
