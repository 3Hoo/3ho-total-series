"""Read producer topology inside an isolated Blender process."""

from collections import Counter
from pathlib import Path
import sys

import bpy
from mathutils.kdtree import KDTree
import numpy as np


def match(obj, corners, uv_layer):
    mesh = obj.data
    xyz = np.array([tuple(obj.matrix_world @ v.co) for v in mesh.vertices])
    uv = mesh.uv_layers[uv_layer].data
    tree = KDTree(len(uv))
    loop_face = np.empty(len(uv), dtype=np.int32)
    for poly in mesh.polygons:
        for loop in poly.loop_indices:
            loop_face[loop] = poly.index
            u, v = uv[loop].uv
            tree.insert((u, 1 - v, 0), loop)
    tree.balance()
    expected = Counter({poly.index: len(poly.vertices) - 2 for poly in mesh.polygons})
    found = Counter()
    result = []
    for triangle in corners:
        vertices = []
        candidates = None
        for row in triangle:
            nearby = tree.find_range((row[6], row[7], 0), 2e-6)
            loops = [loop for _, loop, _ in nearby
                     if np.linalg.norm(xyz[mesh.loops[loop].vertex_index] - row[:3]) <= 2e-6]
            ids = {mesh.loops[loop].vertex_index for loop in loops}
            if len(ids) != 1:
                raise ValueError("Ambiguous or unmatched producer corner")
            vertices.append(ids.pop())
            polygons = {loop_face[loop] for loop in loops}
            candidates = polygons if candidates is None else candidates & polygons
        if len(candidates) != 1 or len(set(vertices)) != 3:
            raise ValueError("Triangle does not belong to one producer polygon")
        found[candidates.pop()] += 1
        result.append(vertices)
    if found != expected:
        raise ValueError("Producer polygon coverage mismatch")
    return np.array(result, dtype=np.int32)


if __name__ == "__main__":
    folder, part, layer = sys.argv[sys.argv.index("--") + 1:]
    folder = Path(folder)
    bpy.ops.wm.open_mainfile(filepath=str(folder / "source.blend"), load_ui=False, use_scripts=False)
    obj = bpy.context.scene.objects[part]
    corners = np.load(folder / "corners.npy", allow_pickle=False)
    np.save(folder / "vertices.npy", match(obj, corners, layer))
