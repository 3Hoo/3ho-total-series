"""Run only inside a clean Blender process."""

import json
from pathlib import Path
import sys

import bpy
import numpy as np


def attribute(collection, key, width, dtype=np.float32):
    values = np.empty(len(collection) * width, dtype)
    collection.foreach_get(key, values)
    return values.reshape(-1, width)


def extract(obj, surface, graph):
    evaluated = obj.evaluated_get(graph)
    mesh = evaluated.data
    if len(mesh.materials) != 1 or mesh.materials[0].name != surface["slot"]:
        raise ValueError(f"{obj.name}: unexpected material assignment")
    matrix = np.asarray(evaluated.matrix_world, dtype=np.float64)
    basis = matrix[:3, :3]
    triangles = attribute(mesh.loop_triangles, "loops", 3, np.int32)
    if np.linalg.det(basis) < 0:
        triangles = triangles[:, ::-1]
    indices = attribute(mesh.loops, "vertex_index", 1, np.int32).ravel()
    position = attribute(mesh.vertices, "co", 3) @ basis.T + matrix[:3, 3]
    normal = attribute(mesh.corner_normals, "vector", 3) @ np.linalg.inv(basis)
    normal /= np.linalg.norm(normal, axis=1, keepdims=True)
    uv = attribute(mesh.uv_layers[surface["uv_index"]].data, "uv", 2).astype(np.float64)
    uv[:, 1] = 1 - uv[:, 1]
    return np.column_stack((position[indices], normal, uv))[triangles]


def main(folder):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(folder / "source.glb"), disable_bone_shape=True,
                              merge_vertices=False)
    surfaces = json.loads((folder / "surfaces.json").read_bytes())
    objects = {obj.name: obj for obj in bpy.context.scene.objects if obj.type == "MESH"}
    if set(objects) != {item["part"] for item in surfaces}:
        raise ValueError("Imported meshes differ from the declared parts")
    graph = bpy.context.evaluated_depsgraph_get()
    for index, surface in enumerate(surfaces):
        triangles = extract(objects[surface["part"]], surface, graph)
        if len(triangles) != surface["triangles"] or not np.isfinite(triangles).all():
            raise ValueError("Invalid evaluated triangle data")
        np.save(folder / f"{index}.npy", triangles)


if __name__ == "__main__":
    main(Path(sys.argv[sys.argv.index("--") + 1]))
