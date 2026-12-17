import numpy as np
import pytest

from test_guides import request_for
from total_texture import build_views
from total_texture.geometry import load_scene
from total_texture.projection import Observation
from total_texture.raster import render_visibility


@pytest.fixture(scope="session", params=[
    ("jrpg_chest", "Body"), ("barramundi", "BarramundiFish"), ("styleb_2eye", "Skin"),
])
def target(request, tmp_path_factory):
    case, part = request.param
    folder = tmp_path_factory.mktemp(case)
    spec = request_for(case, folder)
    scene = load_scene(folder / spec["glb"], spec["glb_sha256"], spec["source_license"],
                       asset_sha256=spec["asset_sha256"], bindings_sha256=spec["bindings_sha256"])
    sid = next(i for i, s in enumerate(scene.surfaces) if s["part"] == part)
    views = []
    for cam in build_views(*scene.bounds, 192):
        ids, depth, _, _ = render_visibility(scene, cam)
        rgb = np.zeros((*ids.shape, 3), np.uint8)
        rgb[:] = [252, 5, 10]
        rgb[(ids >= 0) & (scene.surface_ids[ids] == sid)] = [0, 101, 245]
        views.append(Observation(cam, ids, depth, rgb, ids >= 0))
    return (scene, views, part, scene.surfaces[sid]["slot"])
