"""Read producer topology inside an isolated Blender process."""

from collections import Counter
from pathlib import Path
import sys

import bmesh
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


def tangent_frames(obj, layer, vertices, corners):
    mesh = obj.data
    basis = np.asarray(obj.matrix_world, dtype=np.float64)[:3, :3]
    if not np.allclose(basis.T @ basis, np.eye(3), atol=1e-6) or np.linalg.det(basis) < 0:
        raise ValueError("Apply object scale and reflection before tangent baking")
    mesh.calc_tangents(uvmap=layer)
    triangles = {}
    for tri in mesh.loop_triangles:
        key = tuple(sorted(tri.vertices))
        if key in triangles:
            raise ValueError("Ambiguous producer triangle")
        triangles[key] = dict(zip(tri.vertices, tri.loops, strict=True))
    frames = np.empty((*vertices.shape, 4), dtype=np.float64)
    for i, face in enumerate(vertices):
        loops = triangles.pop(tuple(sorted(face)), None)
        if loops is None:
            raise ValueError("Producer and guide triangulations disagree")
        uv = corners[i, :, 6:]
        det = np.linalg.det(uv[1:] - uv[0])
        if abs(det) < 1e-14:
            raise ValueError("Degenerate tangent UV")
        for j, vertex in enumerate(face):
            idx = loops[vertex]
            loop = mesh.loops[idx]
            u, v = mesh.uv_layers[layer].data[idx].uv
            n = basis @ mesh.corner_normals[idx].vector
            if (np.linalg.norm(n - corners[i, j, 3:6]) > 0.01
                    or np.linalg.norm(uv[j] - (u, 1 - v)) > 2e-6
                    or loop.bitangent_sign != -np.sign(det)):
                raise ValueError("Tangent frame differs from the baked UV or normal")
            frames[i, j, :3] = basis @ loop.tangent
            frames[i, j, 3] = loop.bitangent_sign
    if triangles or not np.allclose(np.linalg.norm(frames[..., :3], axis=-1), 1, atol=1e-5):
        raise ValueError("Missing or invalid tangent frame")
    return frames


def curvature(obj):
    mesh = bmesh.new()
    mesh.from_mesh(obj.data)
    mesh.transform(obj.matrix_world)
    mesh.normal_update()
    mesh.verts.index_update()
    value = np.zeros(len(mesh.verts))
    weight = np.zeros_like(value)
    for edge in mesh.edges:
        if len(edge.link_faces) > 2 or (edge.is_manifold and not edge.is_contiguous):
            raise ValueError("Invalid edge orientation or incidence")
        if not edge.is_manifold:
            continue
        angle = edge.calc_face_angle_signed()
        length = edge.calc_length()
        for v in edge.verts:
            value[v.index] += length * angle
            weight[v.index] += length
    mesh.free()
    return np.divide(value, weight, out=np.zeros_like(value), where=weight > 0)


def bake_ao(obj, layer, size):
    scene = bpy.context.scene
    for other in scene.objects:
        other.hide_render = True
    mesh = obj.data.copy()
    mesh.transform(obj.matrix_world)
    mesh.uv_layers.active = mesh.uv_layers[layer]
    mesh.uv_layers[layer].active_render = True
    local = bpy.data.objects.new("Isolated", mesh)
    scene.collection.objects.link(local)
    bpy.ops.object.select_all(action="DESELECT")
    local.select_set(True)
    bpy.context.view_layer.objects.active = local
    image = bpy.data.images.new("AO", size, size, alpha=True, float_buffer=True, is_data=True)
    image.generated_color = (0, 0, 0, 0)
    mat = bpy.data.materials.new("AO")
    node = mat.node_tree.nodes.new("ShaderNodeTexImage")
    node.image = image
    mat.node_tree.nodes.active = node
    mesh.materials.clear()
    mesh.materials.append(mat)
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 64
    scene.cycles.seed = 0
    scene.render.bake.target = "IMAGE_TEXTURES"
    result = bpy.ops.object.bake(type="AO", margin=3, margin_type="EXTEND", use_clear=True,
                                 use_selected_to_active=False, uv_layer=layer)
    if "FINISHED" not in result:
        raise ValueError("Isolated AO bake did not finish")
    pixels = np.empty(size * size * 4, np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(size, size, 4)[::-1]
    return pixels[..., 0], pixels[..., 3] > 0


def indexed_mesh(corners, indices):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    _, first, inverse = np.unique(indices.ravel(), return_index=True, return_inverse=True)
    xyz = corners[..., :3].reshape(-1, 3)[first]
    faces = inverse.reshape(-1, 3)
    mesh = bpy.data.meshes.new("Surface")
    mesh.from_pydata(xyz.tolist(), [], faces.tolist(), shade_flat=False)
    mesh.update()
    if mesh.validate() or len(mesh.loops) != indices.size:
        raise ValueError("Invalid indexed surface")
    mesh.normals_split_custom_set(corners[..., 3:6].reshape(-1, 3).tolist())
    layer = mesh.uv_layers.new()
    uv = corners[..., 6:].reshape(-1, 2).copy()
    uv[:, 1] = 1 - uv[:, 1]
    layer.data.foreach_set("uv", uv.astype(np.float32).ravel())
    obj = bpy.data.objects.new("Surface", mesh)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.update()
    return obj, layer.name, faces


if __name__ == "__main__":
    folder, part, layer, dihedrals, ao_size, tangents = sys.argv[sys.argv.index("--") + 1:]
    folder = Path(folder)
    corners = np.load(folder / "corners.npy", allow_pickle=False)
    if (folder / "source.blend").exists():
        bpy.ops.wm.open_mainfile(filepath=str(folder / "source.blend"), load_ui=False, use_scripts=False)
        obj = bpy.context.scene.objects[part]
        if layer.startswith("TEXCOORD_"):
            layer = obj.data.uv_layers[int(layer.removeprefix("TEXCOORD_"))].name
        vertices = match(obj, corners, layer)
    else:
        obj, layer, vertices = indexed_mesh(corners, np.load(folder / "vertices.npy", allow_pickle=False))
    data = {"vertices": vertices}
    if int(tangents):
        data["tangents"] = tangent_frames(obj, layer, data["vertices"], corners)
    if int(dihedrals):
        data["curvature"] = curvature(obj)
    if int(ao_size) > 0:
        data["ao"], data["ao_valid"] = bake_ao(obj, layer, int(ao_size))
    np.savez(folder / "surface.npz", **data)
