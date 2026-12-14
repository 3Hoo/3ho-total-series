"""Horizontal geometric visibility sweep. R = +X light, G = -X light."""

import itertools

import numpy as np
from embreex.mesh_construction import TriangleMesh
from embreex.rtcore_scene import EmbreeScene
from PIL import Image
from scipy import sparse

from total_head.texture.albedo import gutter, project_skin, uv_raster


def sweep(h):
    v = h["V"]
    tri = h["tri"][h["slot"] == 0]
    ids = np.unique(tri)
    scene = EmbreeScene()
    mesh = TriangleMesh(scene, np.ascontiguousarray(v, np.float32), np.ascontiguousarray(tri, np.int32))
    x, y, z = v[tri].transpose(1, 0, 2)
    fn = np.cross(y - x, z - x)
    normals = np.zeros_like(v)
    for col in tri.T:
        np.add.at(normals, col, fn)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    start = np.ascontiguousarray(v[ids] + normals[ids] * 0.00025, np.float32)
    angles = np.deg2rad(np.arange(0, 181, 2))
    thresholds = np.zeros((len(v), 2), np.float32)
    changes = []
    for side, sign in enumerate((1, -1)):
        light = []
        for theta in angles:
            direction = np.array([sign * np.sin(theta), -np.cos(theta), 0], np.float32)
            test = normals[ids] @ direction > 0
            rays = np.broadcast_to(direction, (test.sum(), 3)).copy()
            lit = np.zeros(len(ids), bool)
            lit[test] = scene.run(start[test], rays) < 0
            light.append(lit)
        light = np.array(light)
        # Integrate the visible solid angle into a single monotone transition per hemisphere.
        thresholds[ids, side] = np.trapezoid(light.astype(np.float32), axis=0) / (len(angles) - 1)
        changes.append(int((light[1:] & ~light[:-1]).sum()))
    del mesh
    edges = np.vstack((tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]))
    graph = sparse.csr_matrix((np.ones(len(edges), np.float32), edges.T), shape=(len(v), len(v)))
    graph = graph + graph.T
    scale = np.maximum(1, np.array(graph.sum(axis=1)))
    for _ in range(3):
        thresholds = 0.55 * thresholds + 0.45 * (graph @ thresholds) / scale
    return thresholds, {
        "directions_per_side": len(angles),
        "sculpt_skin_triangles": len(tri),
        "sample_vertices": len(ids),
        "raw_off_to_on_transitions": changes,
        "sweep": "Embree horizontal ±X from -Y, integrated visibility / pi",
    }


def high_uv(h, skin_uv):
    # M1 quads are dyadic row-major grids; evaluate each face independently across seams.
    count = len(h["tri"][h["slot"] == 0])
    k = round(np.sqrt(count / (len(skin_uv) * 2)))
    if count != len(skin_uv) * 2 * k * k:
        raise ValueError("Invalid Skin parent grid")
    y, x = np.indices((k, k))
    offsets = np.array([[[0, 0], [1, 0], [0, 1]], [[1, 0], [1, 1], [0, 1]]])
    xy = (np.stack([x, y], axis=-1).reshape(-1, 1, 1, 2) + offsets) / k
    u, v = xy.reshape(-1, 2).T
    weights = np.stack([(1 - u) * (1 - v), u * (1 - v), u * v, (1 - u) * v], axis=1)
    return (weights.astype(np.float32) @ skin_uv).reshape(-1, 3, 2)


def shade(threshold, angle):
    t = np.clip(0.5 + (threshold - abs(angle) / 180) * 20, 0, 1)
    return t * t * (3 - 2 * t)


def check_sweep(values):
    drops = []
    for side in (0, 1):
        last = shade(values[:, side], 0)
        worst = 0.0
        for angle in range(1, 181):
            new = shade(values[:, side], angle)
            if np.any(new > last + 1e-6):
                raise ValueError("Reversed shadow transition")
            worst = max(worst, float(np.max(last - new)))
            last = new
        drops.append(worst)
    if max(drops) > 0.18 or min(np.ptp(values, axis=0)) < 0.2:
        raise ValueError("Degenerate or stepped shadow")
    return {"monotonic_violations": 0, "max_one_degree_change": drops}


def lip_accent(points, arcs):
    line = np.zeros(len(points), np.float32)
    for arc in arcs:
        width = np.ptp(arc[:, 0])
        radius = 0.021 * width
        mask = np.all((points >= arc.min(0) - radius) & (points <= arc.max(0) + radius), axis=1)
        p = points[mask]
        for start, end in itertools.pairwise(arc):
            edge = end - start
            t = np.clip((p - start) @ edge / (edge @ edge), 0, 1)
            dist = np.linalg.norm(p - start - t[:, None] * edge, axis=1)
            line[mask] = np.maximum(line[mask], np.clip(1.3 - dist / radius, 0, 1))
    return line


def bake(directory, h, skin_uv, mouth, obs, rgb, cam, oral_color, arcs):
    size = 2048
    thresholds, stats = sweep(h)
    tri = h["tri"][h["slot"] == 0]
    owner, bary = uv_raster(high_uv(h, skin_uv), size)
    valid = owner >= 0
    per_face = len(tri) // len(mouth)
    inside = valid & mouth[owner // per_face]
    y, x = np.where(valid & ~inside)
    f = owner[y, x]

    def interp(src):
        return np.einsum("ij,ijk->ik", bary[y, x], src[tri[f]])

    points = interp(h["V"])
    albedo, source = project_skin(directory.parent, obs, rgb, cam, points)
    skin = np.empty((size, size, 3), np.uint8)
    skin[:] = obs[1]
    accent = lip_accent(points, arcs)[:, None]
    source["lip_rim_texels"] = int(np.count_nonzero(accent))
    skin[y, x] = np.rint(albedo * (1 - accent) + accent * oral_color).astype(np.uint8)
    skin[inside] = oral_color
    Image.fromarray(gutter(skin, valid)).save(directory / "Skin.png")
    sdf = np.zeros_like(skin)
    sdf[y, x, :2] = np.rint(np.clip(interp(thresholds), 0, 1) * 255).astype(np.uint8)
    sdf[y, x, 2] = 255
    Image.fromarray(gutter(sdf, valid)).save(directory / "FaceSDF_Map.png")
    ilm = np.zeros_like(skin)
    ilm[y, x, 0] = 255
    ilm[y, x, 1] = np.rint(np.clip(-points[:, 1] * 3, 0, 1) * 255).astype(np.uint8)
    ilm[y, x, 2] = np.rint(accent[:, 0] * 255).astype(np.uint8)
    ilm[inside, 2] = 255
    Image.fromarray(gutter(ilm, valid)).save(directory / "ILM_Mask_Map.png")
    stats.update(check_sweep(sdf[y[::32], x[::32], :2].astype(float) / 255))
    return stats, source
