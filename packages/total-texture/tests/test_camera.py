import json
from itertools import product
from math import sqrt

import numpy as np
import pytest

from total_texture import OrthographicView, build_views


# jrpg_chest AABB in canonical meters.
CHEST_MIN = (-0.396513, -0.292673, -0.001268)
CHEST_MAX = (0.396491, 0.270507, 0.699704)
CHEST_CENTER = (-0.000011, -0.011083, 0.349218)
CHEST_CORNERS = np.array(list(product(*zip(CHEST_MIN, CHEST_MAX))))
DIAGONAL = 1 / sqrt(2)


@pytest.mark.parametrize("size", [2, 255, 256])
def test_shared_scale_fits_all_corners_and_round_trips(size):
    views = build_views(CHEST_MIN, CHEST_MAX, size)
    assert tuple(view.view_id for view in views) == (
        "front", "back", "left", "right", "top", "bottom",
        "front_left", "front_right", "back_left", "back_right",
    )
    assert len({view.pixels_per_meter for view in views}) == 1
    scale = views[0].pixels_per_meter
    assert scale == pytest.approx((size - 1) / ((0.793004 + 0.563180) * DIAGONAL))
    points = np.concatenate((CHEST_CORNERS, [CHEST_CENTER, (0.18, -0.26, 0.62)]))
    for view in views:
        np.testing.assert_allclose(view.center, CHEST_CENTER, atol=1e-15)
        xy, depths = view.world_to_pixel(points)
        assert np.all((xy >= 0) & (xy <= size - 1))
        assert np.all(depths > 0)
        recovered = view.pixel_to_world(xy, depths)
        assert np.max(np.linalg.norm(recovered - points, axis=1)) * scale < 0.5
        np.testing.assert_allclose(recovered, points, atol=1e-14)


@pytest.mark.parametrize(
    ("view_index", "right", "down", "forward"),
    [
        (0, (1, 0, 0), (0, 0, -1), (0, 1, 0)),
        (1, (-1, 0, 0), (0, 0, -1), (0, -1, 0)),
        (2, (0, 1, 0), (0, 0, -1), (-1, 0, 0)),
        (3, (0, -1, 0), (0, 0, -1), (1, 0, 0)),
        (4, (1, 0, 0), (0, -1, 0), (0, 0, -1)),
        (5, (1, 0, 0), (0, 1, 0), (0, 0, 1)),
        (6, (DIAGONAL, DIAGONAL, 0), (0, 0, -1), (-DIAGONAL, DIAGONAL, 0)),
        (7, (DIAGONAL, -DIAGONAL, 0), (0, 0, -1), (DIAGONAL, DIAGONAL, 0)),
        (8, (-DIAGONAL, DIAGONAL, 0), (0, 0, -1), (-DIAGONAL, -DIAGONAL, 0)),
        (9, (-DIAGONAL, -DIAGONAL, 0), (0, 0, -1), (DIAGONAL, -DIAGONAL, 0)),
    ],
)
def test_view_axes_and_camera_forward_depth(view_index, right, down, forward):
    view = build_views(CHEST_MIN, CHEST_MAX, 256)[view_index]
    scale = view.pixels_per_meter
    rotation = view.world_to_pixel_matrix[:3, :3] / np.array([[scale], [scale], [1]])
    np.testing.assert_allclose(rotation @ rotation.T, np.eye(3), atol=1e-15)
    np.testing.assert_allclose(np.linalg.det(rotation), 1, atol=1e-15)

    points = np.vstack((CHEST_CENTER, CHEST_CENTER + 0.1 * np.array((right, down, forward))))
    xy, depth = view.world_to_pixel(points)
    shift = 0.1 * scale
    np.testing.assert_allclose(xy, 127.5 + np.array(((0, 0), (shift, 0), (0, shift), (0, 0))))
    np.testing.assert_allclose(depth, view.center_depth + np.array((0, 0, 0, 0.1)), atol=1e-15)


def test_front_known_points_and_fractional_inverse_are_unclipped():
    front = build_views(CHEST_MIN, CHEST_MAX, 256)[0]
    scale = front.pixels_per_meter
    xy, depth = front.world_to_pixel(np.array([[CHEST_MIN, CHEST_MAX]]))
    assert xy.shape == (1, 2, 2)
    assert depth.shape == (1, 2)
    expected_offsets = np.array([[[-0.396502, 0.350486], [0.396502, -0.350486]]])
    np.testing.assert_allclose(xy, 127.5 + scale * expected_offsets)
    np.testing.assert_allclose(depth, front.center_depth + np.array([[-0.281590, 0.281590]]))

    pixels = np.array([[[0, 0], [255, 255], [-1.25, 256.25]]])
    depths = np.array([[0.2, 0.8, 1.5]])
    points = front.pixel_to_world(pixels, depths)
    assert points.shape == (1, 3, 3)
    upper_left_offset = [-127.5 / scale, 0.2 - front.center_depth, 127.5 / scale]
    np.testing.assert_allclose(points[0, 0], np.array(CHEST_CENTER) + upper_left_offset)
    actual_xy, actual_depth = front.world_to_pixel(points)
    np.testing.assert_allclose(actual_xy, pixels, atol=1e-12)
    np.testing.assert_allclose(actual_depth, depths, atol=1e-15)


def test_json_preserves_view_ids_and_both_matrices():
    views = build_views(CHEST_MIN, CHEST_MAX, 512)
    assert views == build_views(CHEST_MIN, CHEST_MAX, 512)
    records = json.loads(json.dumps([view.to_dict() for view in views], allow_nan=False))
    point = np.array([0.18, -0.26, 0.62])
    for record, view in zip(records, views, strict=True):
        restored = OrthographicView.from_dict(record)
        assert restored == OrthographicView.from_json(view.to_json()) == view
        assert restored.to_dict() == record

        xy, depth = restored.world_to_pixel(point)
        pixel = np.array([*xy, depth, 1])
        np.testing.assert_allclose(np.array(record["world_to_pixel_matrix"]) @ [*point, 1], pixel)
        np.testing.assert_allclose(np.array(record["pixel_to_world_matrix"]) @ pixel, [*point, 1])
        np.testing.assert_allclose(restored.pixel_to_world(xy, depth), point)


@pytest.mark.parametrize(
    ("lower", "upper", "size"),
    [
        (CHEST_MIN[:2], CHEST_MAX, 256),
        (CHEST_MIN, [CHEST_MAX], 256),
        (CHEST_MAX, CHEST_MIN, 256),
        ((0, 0, 0), (1, 1, 0), 256),
        ((0, 0, 0), (1, 1, np.nan), 256),
        ((0, 0, 0), (1, 1, np.inf), 256),
        ((-1e308, 0, 0), (1e308, 1, 1), 256),
        ((0, 0, 0), (1, 1, 1j), 256),
        (CHEST_MIN, CHEST_MAX, 1),
        (CHEST_MIN, CHEST_MAX, 256.0),
        (CHEST_MIN, CHEST_MAX, True),
        (CHEST_MIN, CHEST_MAX, (256, 256)),
    ],
)
def test_invalid_bounds_or_size(lower, upper, size):
    with pytest.raises(ValueError):
        build_views(lower, upper, size)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("view_id", "unknown"),
        ("center", [0, 0]),
        ("pixels_per_meter", 0),
        ("center_depth", [1]),
        ("depth", "negative_z"),
        ("pixel_to_world_matrix", [[1, 2, 3, 4]]),
        ("world_to_pixel_matrix", np.eye(4).tolist()),
    ],
)
def test_invalid_camera_record(field, value):
    record = build_views(CHEST_MIN, CHEST_MAX, 256)[0].to_dict()
    record[field] = value
    with pytest.raises(ValueError):
        OrthographicView.from_json(json.dumps(record))


def test_invalid_projection_inputs():
    front = build_views(CHEST_MIN, CHEST_MAX, 256)[0]
    for points in ((0, 1), (0, 0, np.inf), (0, -10, 0)):
        with pytest.raises(ValueError):
            front.world_to_pixel(points)
    invalid_pixels = (
        ((0, 0, 0), 1),
        ([(0, 0)], 1),
        ((0, np.nan), 1),
        ((0, 0), 0),
        ((0, 0), -1),
    )
    for xy, depth in invalid_pixels:
        with pytest.raises(ValueError):
            front.pixel_to_world(xy, depth)
