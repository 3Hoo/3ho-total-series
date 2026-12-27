"""Read-only, single-frame triangle diagnostics. Run with Blender --python."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

import bpy
from mathutils.bvhtree import BVHTree
import numpy as np


def inspect_object(obj, depsgraph):
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.data
    mesh.calc_loop_triangles()
    triangles = np.empty((len(mesh.loop_triangles), 3), dtype=np.int32)
    mesh.loop_triangles.foreach_get('vertices', triangles.ravel())
    points = np.empty((len(mesh.vertices), 3), dtype=np.float32)
    mesh.vertices.foreach_get('co', points.ravel())
    transform = np.asarray(evaluated.matrix_world)
    points = points @ transform[:3, :3].T + transform[:3, 3]
    if not len(triangles) or not np.isfinite(points).all():
        raise ValueError(f'{obj.name}: empty or non-finite mesh')

    # GLB splits vertices at UV and normal seams. Share only exact positions for adjacency.
    points, index = np.unique(points, axis=0, return_inverse=True)
    triangles = index.ravel()[triangles]
    a, b, c = points[triangles.T]
    valid = np.any(np.cross(b - a, c - a) != 0, axis=1)
    face_ids = np.flatnonzero(valid)
    if not len(face_ids):
        raise ValueError(f'{obj.name}: no nondegenerate faces')
    faces = triangles[valid]
    tree = BVHTree.FromPolygons(points, faces, all_triangles=True)
    count = 0
    example = None
    for i, j in tree.overlap(tree):
        if i < j and set(faces[i]).isdisjoint(faces[j]):
            count += 1
            if example is None:
                example = [int(face_ids[i]), int(face_ids[j])]
    return dict(name=obj.name, triangles=len(triangles), zero_area=len(triangles) - len(faces),
                nonadjacent_pairs=count, example=example)


def inspect_scene(source):
    with source.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if source.suffix.lower() == '.blend':
        bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False)
    elif source.suffix.lower() == '.glb':
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(source))
    else:
        raise ValueError('Expected .blend or .glb')
    dg = bpy.context.evaluated_depsgraph_get()
    rows = [inspect_object(o, dg) for o in bpy.context.view_layer.objects
            if o.type == 'MESH' and not o.hide_render]
    if not rows:
        raise ValueError('No mesh objects to inspect')
    return dict(sha256=digest, frame=bpy.context.scene.frame_current,
                triangles=sum(row['triangles'] for row in rows),
                objects=sorted(rows, key=lambda row: (-row['triangles'], row['name'])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('report', type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    report = inspect_scene(args.source.resolve(strict=True))
    with args.report.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    main()
