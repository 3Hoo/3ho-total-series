from dataclasses import replace

import numpy as np

from test_guides import first_hit
from test_repair import original
from total_texture.camera import build_views
from total_texture.continuity import _links, adjacent_taps
from total_texture.decal import _composite
from total_texture.detail import Detail
from total_texture.projection import Observation, _surface, _visible_samples
from total_texture.raster import render_visibility
from total_texture.repair import producer_geometry


def assert_seam_directions(scene, triangles, geometry):
    corners = scene.corners[triangles]
    pending, pairs = {}, []
    for i, face in enumerate(geometry["vertices"]):
        for start in range(3):
            end = (start + 1) % 3
            edge = face[start], face[end]
            reverse = pending.pop(edge[::-1], None)
            if reverse is None:
                pending[edge] = i, end, start
                continue
            j, a, b = reverse
            if not np.allclose(corners[i, [start, end], 6:], corners[j, [a, b], 6:], atol=1e-6, rtol=0):
                pairs.append(((i, start, end), reverse))
    assert len(pairs) > 300
    rows = np.arange(len(pairs))
    cameras = build_views(*scene.bounds, 512)
    facing = np.stack([-cam.pixel_to_world_matrix[:3, 2] for cam in cameras])
    neutral = np.full((len(pairs), 1, 3), [128, 128, 255], np.uint8)
    detail = Detail(b"", neutral, np.empty(0), geometry["tangents"], triangles)
    world = []
    for side in range(2):
        faces, a, b = np.asarray(pairs)[:, side].T
        bary = np.zeros((len(pairs), 3))
        bary[rows, a] = bary[rows, b] = .5
        n = corners[faces, a, 3:6] + corners[faces, b, 3:6]
        n /= np.linalg.norm(n, axis=1, keepdims=True)
        if side == 0:
            selected = (n @ facing.T).argmax(axis=1)
        pixels = neutral.copy()
        for k, cam in enumerate(cameras):
            ids = rows[selected == k]
            rgb = detail.apply(cam, ids, triangles[faces[ids]], bary[ids], n[ids], np.tile([.25, .3], (len(ids), 1)))
            pixels[ids] = rgb[ids]
        decoded = pixels[:, 0] / 127.5 - 1
        decoded /= np.linalg.norm(decoded, axis=1, keepdims=True)
        frame = detail.frames[faces, a] + detail.frames[faces, b]
        tangent = frame[:, :3]
        tangent -= n * np.sum(tangent*n, axis=1, keepdims=True)
        tangent /= np.linalg.norm(tangent, axis=1, keepdims=True)
        bitangent = np.cross(n, tangent) * np.sign(frame[:, 3:])
        world.append(tangent*decoded[:, :1] + bitangent*decoded[:, 1:2] + n*decoded[:, 2:])
    assert np.min(np.sum(world[0]*world[1], axis=1)) >= np.cos(np.deg2rad(.5))


def test_visible_surface_trace_and_split_uv(target):
    scene, _, part, slot = target
    sid = next(i for i, s in enumerate(scene.surfaces) if s["part"] == part)
    triangles = np.flatnonzero(scene.surface_ids == sid)
    ref = original(scene)
    layer = "BakeUV" if part == "Skin" else "UV0"
    geometry = producer_geometry(ref["blend"], ref["blend_sha256"], part, layer, scene.corners[triangles],
                                 tangents=part != "Skin")
    if part != "Skin":
        assert_seam_directions(scene, triangles, geometry)
    topology = triangles, geometry["vertices"]
    links = _links(scene, *topology)
    assert np.all(links[scene.surface_ids != sid] < 0)
    view_id = "left" if part == "BarramundiFish" else "front"
    cam = next(v for v in build_views(*scene.bounds, 512) if v.view_id == view_id)
    ids, depth, _, back = render_visibility(scene, cam)
    mask = (ids >= 0) & ~back & (scene.surface_ids[ids] == sid)
    rgb = np.full((*ids.shape, 3), (255, 0, 0), np.uint8)
    obs = Observation(cam, ids, depth, rgb, mask)
    alpha = np.full(ids.shape, 255, np.uint8)
    base = np.zeros((512, 512, 3), np.uint8)
    _, valid, faces, points, normals, _ = _surface(scene, part, slot, 512)
    sel, samples, xy, z, _ = _visible_samples(scene, faces, points, normals, cam)
    hits = 0
    for idx, x, y, _ in adjacent_taps(scene, topology, obs, samples, faces[sel], xy, z):
        assert np.all(ids[y, x] != faces[sel[idx]])
        assert np.all(scene.surface_ids[ids[y, x]] == sid)
        hits += len(idx)
        for j in np.linspace(0, len(idx)-1, min(len(idx), 12), dtype=int):
            i = idx[j]
            mid = (samples[i] + [x[j], y[j]]) / 2
            nearest, _, _ = first_hit(scene.corners, cam, *mid)
            assert nearest >= 0 and scene.surface_ids[nearest] == sid
    assert hits > 100
    _, opacity, _, _ = _composite(scene, part, slot, base, obs, alpha, 3, topology=topology)
    allowed = np.zeros(len(faces), bool)
    allowed[sel] = True
    assert not opacity[valid][~allowed].any()
    assert not opacity[~valid].any() and opacity.max() <= 1
    if part == "BarramundiFish":
        # The fin silhouette and the flank overlap in this view; only the flank is continuous.
        x, y = samples.T
        flank = (x > 265) & (x < 300) & (y > 197) & (y < 211)
        u, v = np.floor(samples).astype(int).T
        support = np.stack([ids[v+dy, u+dx] for dy in (0, 1) for dx in (0, 1)], axis=1)
        verts = geometry["vertices"]
        shared = (verts[support][:, :, :, None] == verts[faces[sel]][:, None, None, :]).sum(axis=(2, 3))
        unbroken = flank & np.all((support >= 0) & (shared >= 2), axis=1)
        assert np.count_nonzero(unbroken & (shared == 2).any(axis=1)) > 250
        np.testing.assert_allclose(opacity[valid][sel[unbroken]], 1, atol=1/255)
        silhouette = flank & np.any(support < 0, axis=1)
        assert silhouette.any() and np.all(opacity[valid][sel[silhouette]] < 1)
    blocked = replace(obs, mask=np.zeros_like(mask))
    _, opacity, _, _ = _composite(scene, part, slot, base, blocked, alpha, 3, topology=topology)
    assert not opacity.any()
