import numpy as np
import pytest
from scipy.spatial.transform import Rotation
from total_core import evaluate_poses


def arrays():
    t = np.array([[[1., 0, 0], [0, 0, 0], [1., 0, 0], [0, 0, 0]]])
    q = np.tile([0., 0, 0, 1], (1, 4, 1))
    return [2, -1, 3, 1], t, q


def test_full_extension_needs_no_bend_plane():
    a, b = 0.10883537968578386, 0.4230284729987052
    t = np.zeros((1, 4, 3))
    t[0, 2:, 0] = [a, b]
    q = np.tile([0., 0, 0, 1], (1, 4, 1))
    for distance in (a + b, b - a):
        goal = [[[distance, 0, 0, 1, 0, 0]]]
        world, _ = evaluate_poses([-1, 0, 1, 2], t, q, chains=[[1, 2, 3]], goals=goal)
        np.testing.assert_allclose(world[0, 3, :3], [distance, 0, 0], atol=1e-9)


@pytest.mark.parametrize("noise", [1e-8, -1e-8])
def test_pole_near_axis_does_not_choose_a_side(noise):
    parents, t, q = arrays()
    with pytest.raises(ValueError, match="pole"):
        evaluate_poses(parents, t, q, chains=[[3, 2, 0]], goals=[[[1, 1, 0, 2, 2, noise]]])


def test_parent_order_and_sign():
    parents, t, q = arrays()
    t[0, 1] = [1, 2, 3]
    q[0, 1] = Rotation.from_euler("z", 90, degrees=True).as_quat()
    world, solved = evaluate_poses(parents, t, q)
    assert solved is None
    np.testing.assert_allclose(world[0, 0, :3], [1, 4, 3])
    other, _ = evaluate_poses(parents, t, -q)
    np.testing.assert_allclose(other[..., :3], world[..., :3])
    np.testing.assert_allclose(np.abs((other[..., 3:] * world[..., 3:]).sum(-1)), 1)


@pytest.mark.parametrize("target", [[1, 1, 0], [2, 0, 0], [-2, 0, 0], [0, 0, 1]])
def test_straight_limb(target):
    parents, t, q = arrays()
    goal = np.array([[target + [0, 1, 0]]], float)
    world, solved = evaluate_poses(parents, t, q, chains=[[3, 2, 0]], goals=goal)
    np.testing.assert_allclose(world[0, 0, :3], target, atol=1e-8)
    np.testing.assert_allclose(world[0, 0, 3:], q[0, 0], atol=1e-8)
    np.testing.assert_allclose(np.linalg.norm(solved, axis=2), 1)
    for a, b in [(3, 2), (2, 0)]:
        assert np.linalg.norm(world[0, a, :3] - world[0, b, :3]) == pytest.approx(1)
    if target == [1, 1, 0]:
        assert world[0, 2, 1] == pytest.approx(1)


@pytest.mark.parametrize("case", [
    "cycle", "roots", "parent", "nan", "zero_quat", "zero_link", "pole", "zero_reach",
    "unreachable", "inner", "nonadjacent", "index", "negative", "overlap", "nested", "root_control",
])
def test_rejected_chains(case):
    parents, t, q = arrays()
    goals = np.array([[[1., 1, 0, 0, 1, 0]]])
    chains = [[3, 2, 0]]
    if case == "cycle":
        parents[3] = 0
    elif case == "roots":
        parents[3] = -1
    elif case == "parent":
        parents[3] = 9
    elif case == "nan":
        goals[0, 0, 0] = np.nan
    elif case == "zero_quat":
        q[0, 0] = 0
    elif case == "zero_link":
        t[0, 0] = 0
    elif case == "pole":
        goals[0, 0, 3:] = [2, 2, 0]
    elif case == "zero_reach":
        goals[0, 0, :3] = 0
    elif case == "unreachable":
        goals[0, 0, 0] = 9
    elif case == "inner":
        t[0, 0, 0] = 5
    elif case == "nonadjacent":
        chains = [[2, 0, 3]]
    elif case == "negative":
        chains = [[3, 2, -1]]
    elif case == "index":
        chains = [[3, 2, 99]]
    elif case in ("overlap", "nested"):
        parents.extend([0, 4, 5])
        t = np.pad(t, ((0, 0), (0, 3), (0, 0)))
        q = np.tile([0., 0, 0, 1], (1, 7, 1))
        chains.append([0, 4, 5] if case == "overlap" else [4, 5, 6])
        goals = np.repeat(goals, 2, axis=1)
    elif case == "root_control":
        chains = [[1, 3, 2]]
    with pytest.raises(ValueError):
        evaluate_poses(parents, t, q, chains=chains, goals=goals)
