from dataclasses import replace
import hashlib
import json

import numpy as np
import pytest
from scipy.ndimage import distance_transform_edt
from scipy.sparse.csgraph import connected_components

from test_guides import PROPS, ROOT
from total_texture.projection import project
from total_texture.repair import MissingEvidence, _graph, producer_geometry, repair


BLENDS = {
    "jrpg_chest": "bcfcd8cad6851d266d61958840bccbc19cd235137648f5706fa31027009257da",
    "barramundi": "7504707364b325799f5b16996aab2ede3996b75b1220af69cf8312ffdd8f92f5",
}


def original(scene):
    case = next((k for k, v in PROPS.items() if scene.source["glb_sha256"] == v), "styleb_2eye")
    kind = "prop" if case in BLENDS else "head"
    path = ROOT / f"research/legacy-models/total-{kind}/showcase/{case}/{kind}.blend"
    if kind == "prop":
        digest = BLENDS[case]
    else:
        digest = json.loads((path.parent / "asset.json").read_bytes())["sha256"][path.name]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    return dict(blend=path, blend_sha256=digest)


def test_filled_surface_and_bleed(target):
    scene, views, part, surface = target
    projected = project(scene, views, surface, 256)
    observed = projected.weight > 0
    valid = projected.triangle >= 0
    assert (valid & ~observed).any()
    projected.linear_rgb[~valid] = 1
    before = projected.linear_rgb.copy()
    fixed = repair(scene, projected, surface, **original(scene), padding_px=3)
    np.testing.assert_array_equal(fixed.filled, valid & ~observed)
    np.testing.assert_array_equal(fixed.padding, (~valid) & (distance_transform_edt(~valid) <= 3))
    np.testing.assert_array_equal(fixed.linear_rgb[observed], before[observed])
    np.testing.assert_array_equal(projected.linear_rgb, before)
    assert not fixed.linear_rgb[~(valid | fixed.padding)].any()
    expected = before[observed][0]
    assert np.max(np.abs(fixed.linear_rgb[valid | fixed.padding] - expected)) < 1e-6
    if part == "BarramundiFish":
        assert_isolated_components(scene, projected, part, surface)


def assert_isolated_components(scene, p, part, surface):
    source = original(scene)
    vertices = producer_geometry(source["blend"], source["blend_sha256"], part, "UV0", scene.corners)["vertices"]
    nodes, graph = _graph(vertices, scene.corners[..., :3])
    reversed_ids = vertices.copy()
    reversed_ids[0] = reversed_ids[0, ::-1]
    with pytest.raises(ValueError, match="winding"):
        _graph(reversed_ids, scene.corners[..., :3])
    with pytest.raises(ValueError, match="Non-manifold"):
        _graph(np.vstack((vertices, vertices[:1])), scene.corners[..., :3])
    count, labels = connected_components(graph, directed=False)
    assert count == 3
    valid = p.triangle >= 0
    component = labels[nodes[p.triangle, 0]]
    colors = np.eye(3, dtype=np.float32)[component]
    colors[p.weight == 0] = 0
    labeled = replace(p, linear_rgb=colors)
    fixed = repair(scene, labeled, surface, **source)
    assert np.max(abs(fixed.linear_rgb[valid] - np.eye(3)[component[valid]])) < 1e-6
    _, (y, x) = distance_transform_edt(~valid, return_indices=True)
    expected = component[y[fixed.padding], x[fixed.padding]]
    np.testing.assert_array_equal(fixed.linear_rgb[fixed.padding].argmax(axis=1), expected)
    withheld = valid & (component == 1)
    assert withheld.any()
    with pytest.raises(MissingEvidence) as failure:
        repair(scene, replace(labeled, weight=np.where(withheld, 0, p.weight)), surface, **source)
    np.testing.assert_array_equal(failure.value.mask, withheld)


def test_repair_rejects_unbound_data(target):
    scene, views, part, surface = target
    p = project(scene, views, surface, 128)
    source = original(scene)
    if part == "Body":
        other = ROOT / "research/legacy-models/total-prop/showcase/barramundi/prop.blend"
        with pytest.raises(ValueError, match="Topology verification failed"):
            repair(scene, p, surface, blend=other, blend_sha256=BLENDS["barramundi"])
    with pytest.raises(ValueError, match="SHA-256"):
        repair(scene, p, surface, **(source | {"blend_sha256": "0" * 64}))
    with pytest.raises(ValueError, match="ownership"):
        repair(scene, replace(p, triangle=np.flip(p.triangle)), surface, **source)
    for padding in (1, 5, 2.5):
        with pytest.raises(ValueError, match="padding"):
            repair(scene, p, surface, **source, padding_px=padding)


@pytest.mark.parametrize("epsilon", [1e-17, 1e-9, 1e-7])
def test_roundoff_does_not_pin_a_color(epsilon):
    from scipy.sparse import diags
    from total_texture.repair import _interpolate

    graph = diags([1., 1.], [-1, 1], shape=(3, 3)).tocsr()
    nodes = np.broadcast_to([0, 1, 2], (3, 3))
    bary = np.array([[1. - epsilon, epsilon, 0.], [0., 0., 1.], [0., 1., 0.]])
    observed = np.array([True, True, False])
    rgb = np.array([[0., 0., 0.], [1., 1., 1.], [0., 0., 0.]])
    result, _ = _interpolate(graph, nodes, bary, observed, rgb)
    np.testing.assert_allclose(result, 0.5, atol=2e-7)
