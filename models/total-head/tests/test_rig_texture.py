import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from total_head.rig.assembly_blender import neck_weights
from total_head.texture.albedo import normalized_masks, skin_samples
from total_head.texture.face_sdf import check_sweep, shade
from total_head.uv.relax_blender import reject


def test_slim_no_change():
    corners = np.eye(3, 2)[None]
    assert not any(reject(corners, corners, np.ones((1, 3), bool), 1, 1).values())


@pytest.mark.parametrize(
    "reason", ["boundary_drift", "density_loss", "new_uv_flips", "new_zero_uv", "nonfinite"]
)
def test_slim_rollback(reason):
    original = np.eye(3, 2)[None]
    trial = original.copy()
    if reason == "new_uv_flips":
        trial = trial[:, ::-1]
    if reason == "new_zero_uv":
        trial[:] = 0
    if reason == "boundary_drift":
        trial += 1e-7
    if reason == "nonfinite":
        trial[0, 0, 0] = np.nan
    assert reject(original, trial, np.ones((1, 3), bool), 1, 0.9 if reason == "density_loss" else 1)[reason]


def test_occluder_and_rival_masks_preempt_color():
    rgb = np.full((12, 12, 3), 177, np.uint8)
    masks = np.zeros((6, 12, 12))
    masks[0] = 1
    masks[5, 1:3] = 1
    masks[3, 4] = 1
    visible = np.ones((12, 12), bool)
    visible[6] = False
    rgb[8] = [250, 0, 150]
    support, palette = skin_samples(rgb, masks, visible)
    np.testing.assert_array_equal(palette, [177] * 3)
    assert not np.any(support[[1, 2, 4, 6, 7, 8, 9]])
    assert support[10].all()


def test_no_clean_support_is_not_a_skin_palette():
    with pytest.raises(ValueError, match="unoccluded"):
        skin_samples(np.zeros((8, 8, 3)), np.ones((6, 8, 8)), np.ones((8, 8), bool))


def test_no_occlusion_channel_is_not_clear():
    with pytest.raises(ValueError, match="occlusion"):
        normalized_masks({"mask_valid": np.array([1, 1, 1, 1, 1, 0])}, (16, 16))


def test_mask_to_camera_pixel_centers():
    masks = np.broadcast_to(np.array([[0.0, 1.0], [0.0, 1.0]]), (6, 2, 2))
    result = normalized_masks({"mask_valid": np.ones(6), "masks": masks}, (4, 4))
    np.testing.assert_allclose(result[0, 0], [0, 0.25, 0.75, 1])


def test_signed_light_thresholds():
    t = np.linspace(0, 1, 256)
    values = np.stack([t, 1 - t], axis=1)
    assert check_sweep(values)["monotonic_violations"] == 0
    assert shade(0.5, 90) == 0.5
    assert shade(0.4, -90) < shade(0.6, 90)
    with pytest.raises(ValueError, match="Degenerate"):
        check_sweep(np.ones((4, 2)))


def test_socket_geodesic_influence_does_not_cross_disconnected_ids():
    xyz = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 0.1], [0.0, 0.0, 0.1], [0.0, 0.0, 1.0]])
    weights = neck_weights(xyz, [(0, 1), (2, 3)], [0])
    assert weights[0] == 1 and 0 < weights[1] < 1
    np.testing.assert_array_equal(weights[2:], 0)
