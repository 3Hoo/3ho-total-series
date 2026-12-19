import json
import sys
from pathlib import Path

import numpy as np


def geometry(meshes, rig):
    points, triangles, weights, parts = [], [], [], []
    for mesh in meshes:
        if mesh.find_armature() != rig or mesh.data.shape_keys:
            raise ValueError("expected skinned meshes without morph targets")
        mesh.animation_data_clear()
        groups = [g.name for g in mesh.vertex_groups]
        bones = set(rig.pose.bones.keys())
        offset = len(points)
        parts.append({"name": mesh.name, "first_triangle": len(triangles)})
        for vertex in mesh.data.vertices:
            row = {groups[g.group]: g.weight for g in vertex.groups if g.weight > 0}
            if abs(sum(row.values()) - 1) > 0.001 or not row.keys() <= bones:
                raise ValueError("invalid skin weights")
            weights.append(row)
            points.append((mesh.name, tuple(vertex.co), tuple(sorted(row.items()))))
        mesh.data.calc_loop_triangles()
        triangles.extend(tuple(offset + i for i in t.vertices) for t in mesh.data.loop_triangles)
    if not triangles:
        raise ValueError("no skin triangles")
    # A render seam is adjacent only for identical positions and skin weights within the same mesh.
    ids = {}
    shared = [ids.setdefault(key, len(ids)) for key in points]
    adjacent = [{shared[i] for i in t} for t in triangles]
    return triangles, adjacent, weights, parts


def positions(meshes):
    import bpy

    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    arrays = []
    for mesh in meshes:
        evaluated = mesh.evaluated_get(deps)
        matrix = np.asarray(evaluated.matrix_world)
        points = np.empty(3 * len(mesh.data.vertices), np.float32)
        evaluated.data.vertices.foreach_get("co", points)
        arrays.append(points.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3])
    result = np.concatenate(arrays)
    if not np.isfinite(result).all():
        raise ValueError("invalid vertex position")
    return result


def intersections(points, triangles, adjacent):
    from mathutils.bvhtree import BVHTree

    tree = BVHTree.FromPolygons(points.tolist(), triangles, all_triangles=True)
    return {tuple(sorted((i, j))) for i, j in tree.overlap(tree) if adjacent[i].isdisjoint(adjacent[j])}


class Support:
    def __init__(self, item, weights):
        self.first = item["first"]
        self.last = item["last"]
        self.ids = np.flatnonzero([sum(row.get(n, 0) for n in item["bones"]) > 0.5 for row in weights])
        if not self.ids.size:
            raise ValueError("no skin vertices for support bones")
        self.drift = []
        self.gap = []
        self.vertical = []

    def sample(self, i, points, shift, floor):
        if self.first <= i <= self.last:
            if i == self.first:
                z = points[self.ids, 2]
                self.patch = self.ids[z <= z.min() + 0.005]
                self.start = points[self.patch, :2] + shift
                self.start_z = points[self.patch, 2]
            delta = points[self.patch, :2] + shift - self.start
            self.drift.append(float(np.linalg.norm(delta, axis=1).max()))
            height = points[self.patch, 2]
            self.vertical.append(float(np.abs(height - self.start_z).max()))
            self.gap.append(float(height.min() - floor))

    def report(self):
        return {
            "vertices": len(self.patch), "max_drift_m": max(self.drift), "max_gap_m": max(self.gap),
            "drift_sample": int(np.argmax(self.drift)) + self.first, "gap_sample": int(np.argmax(self.gap)) + self.first,
            "max_vertical_change_m": max(self.vertical), "vertical_sample": int(np.argmax(self.vertical)) + self.first,
            "passed": max(self.drift) <= 0.01 and max(self.gap) <= 0.01 and max(self.vertical) <= 0.01,
        }


def replay(folder):
    import bpy
    from mathutils import Matrix, Quaternion

    clip, rules = json.loads((folder / "job.json").read_bytes())
    expected = np.load(folder / "world.npy", allow_pickle=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(folder / "skin.glb"), disable_bone_shape=True, merge_vertices=False)
    objects = bpy.context.scene.objects
    rig, = [o for o in objects if o.type == "ARMATURE"]
    meshes = [o for o in objects if o.type == "MESH"]
    rig.animation_data_clear()
    names = clip["skeleton"]["names"]
    bones = [rig.pose.bones[n] for n in names]
    if len(bones) != len(rig.pose.bones):
        raise ValueError("unexpected rig layout")
    basis = [b.bone.matrix_local.inverted() @ (b.parent.bone.matrix_local if b.parent else rig.matrix_world.inverted())
             for b in bones]
    for bone in bones:
        bone.matrix_basis = Matrix.Identity(4)
    triangles, adjacent, weights, parts = geometry(meshes, rig)
    baseline = intersections(positions(meshes), triangles, adjacent)
    supports = [Support(s, weights) for s in rules["supports"]]
    times = clip["time_s"]
    local = clip["local"]
    floor = rules["floor_m"]
    travel = np.asarray(rules["travel_xy_m"], dtype=float)
    crossings, heights = [], []
    max_error = max_angle = 0.0
    for i, time in enumerate(times):
        for bone, rest, tr, (x, y, z, w) in zip(bones, basis, local["translation_m"][i],
                                               local["rotation_xyzw"][i], strict=True):
            bone.matrix_basis = rest @ Matrix.LocRotScale(tr, Quaternion((w, x, y, z)).normalized(), None)
        points = positions(meshes)
        for bone, pose in zip(bones, expected[i], strict=True):
            actual = rig.matrix_world @ bone.matrix
            x, y, z, w = pose[3:]
            target = Quaternion((w, x, y, z)).to_matrix()
            error = np.linalg.norm(np.asarray(actual.translation) - pose[:3])
            chord = np.linalg.norm(np.asarray(target) - np.asarray(actual.to_3x3()))
            if not (error <= 0.0001 and chord <= 0.00024):
                raise ValueError(f"FK mismatch at sample {i}: {bone.name}")
            max_error = max(max_error, float(error))
            max_angle = max(max_angle, float(chord))
        hits = intersections(points, triangles, adjacent)
        if hits:
            crossings.append({"sample": i, "time_s": time, "pairs": sorted(hits), "new": len(hits - baseline)})
        heights.append(float(points[:, 2].min() - floor))
        shift = travel * ((time - times[0]) / (times[-1] - times[0]))
        for support in supports:
            support.sample(i, points, shift, floor)
    feet = [s.report() for s in supports]
    return {
        "blender": bpy.app.version_string, "samples": len(times), "triangles": len(triangles), "parts": parts,
        "rest_pairs": sorted(baseline), "crossings": crossings, "supports": feet,
        "min_height_m": min(heights), "lowest_sample": int(np.argmin(heights)),
        "max_fk_error_m": max_error, "max_rotation_matrix_error": max_angle,
        "passed": not baseline and not crossings and min(heights) >= -0.0001 and all(s["passed"] for s in feet),
    }


if __name__ == "__main__":
    directory = Path(sys.argv[-1])
    report = replay(directory)
    (directory / "skin.json").write_text(json.dumps(report, allow_nan=False), encoding="utf-8")
