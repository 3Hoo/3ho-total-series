from dataclasses import replace

import numpy as np
import pytest

from test_guides import first_hit
from total_texture.projection import project


def test_no_other_part_contributes(target):
    scene, views, part, slot = target
    result = project(scene, views, part, slot, 128)
    observed = result.weight > 0
    assert observed.sum() > 1000 and not observed[result.triangle < 0].any()
    np.testing.assert_allclose(result.linear_rgb[observed, 0], 0)
    np.testing.assert_allclose(result.linear_rgb[observed, 1], ((101 / 255 + 0.055) / 1.055) ** 2.4)
    np.testing.assert_allclose(result.linear_rgb[observed, 2], ((245 / 255 + 0.055) / 1.055) ** 2.4)


def test_subpixel_first_hit_and_fourth_power(target):
    scene, views, part, slot = target
    rng = np.random.default_rng(45)
    checked = blocked = 0
    for view in views:
        cam = view.camera
        result = project(scene, [view], part, slot, 128)
        observed = np.flatnonzero(result.weight > 0)
        chosen = rng.choice(observed, min(6, len(observed)), replace=False)
        unknown = np.flatnonzero((result.triangle >= 0) & (result.weight == 0))
        controls = rng.choice(unknown, min(16, len(unknown)), replace=False)
        for y, x in zip(*np.unravel_index(np.r_[chosen, controls], result.weight.shape)):
            index = result.triangle[y, x]
            corners = scene.corners[index]
            matrix = np.column_stack((corners[:, 6:], np.ones(3)))
            point = [(x + 0.5) / 128, (y + 0.5) / 128, 1]
            weights = np.linalg.solve(matrix.T, point)
            xyz = weights @ corners[:, :3]
            normal = weights @ corners[:, 3:6]
            v = -cam.pixel_to_world_matrix[:3, 2]
            face = np.cross(corners[1, :3] - corners[0, :3], corners[2, :3] - corners[0, :3])
            if face @ v <= 0 or normal @ v <= 0:
                assert result.weight[y, x] == 0
                continue
            xy, depth = cam.world_to_pixel(xyz)
            nearest, actual, _ = first_hit(scene.corners, cam, *xy)
            if actual < depth - 1e-9:
                assert result.weight[y, x] == 0
                blocked += 1
                continue
            if result.weight[y, x] == 0:
                continue
            assert nearest == index and abs(actual - depth) < 1e-9
            expected = (normal @ v / np.linalg.norm(normal)) ** 4
            assert result.weight[y, x] == pytest.approx(expected)
            checked += 1
    assert checked >= 24 and blocked > 0


def test_black_mask_depth_and_duplicate_views(target):
    scene, views, part, slot = target
    cam = views[0]
    black = replace(cam, rgb=np.zeros_like(cam.rgb))
    result = project(scene, [black], part, slot, 128)
    assert result.weight.any() and not result.linear_rgb.any()
    for invalid in (replace(cam, mask=np.zeros_like(cam.mask)), replace(cam, depth_m=cam.depth_m + 0.001)):
        assert not project(scene, [invalid], part, slot, 128).weight.any()
    with pytest.raises(ValueError, match="duplicate"):
        project(scene, [cam, cam], part, slot, 128)


def test_linear_mixture(target):
    scene, views, part, slot = target
    left = replace(views[0], rgb=np.zeros_like(views[0].rgb))
    right = replace(views[6], rgb=np.full_like(views[6].rgb, 255))
    a = project(scene, [left], part, slot, 128)
    b = project(scene, [right], part, slot, 128)
    both = project(scene, [left, right], part, slot, 128)
    shared = (a.weight > 0) & (b.weight > 0)
    assert shared.any()
    np.testing.assert_allclose(both.linear_rgb[shared, 0],
                               b.weight[shared] / (a.weight[shared] + b.weight[shared]), rtol=2e-7)
    if part == "Skin":
        eye = next(s for s in scene.surfaces if s["part"] == "Eye_L")
        with pytest.raises(ValueError, match="Overlapping UV"):
            project(scene, views, eye["part"], eye["slot"], 128)
