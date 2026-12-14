from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare_dataset import armature_modifiers, local_vertices, open_source, sha256, write_json


WEIGHT_MIN = 0.5
MOTION_EPSILON_M = 1e-5
AREA_EPSILON_M2 = 1e-12


def mesh_components(mesh) -> list[list[int]]:
    parent = list(range(len(mesh.vertices)))

    def find(v):
        while parent[v] != v:
            parent[v] = parent[parent[v]]
            v = parent[v]
        return v

    for edge in mesh.edges:
        a, b = edge.vertices
        parent[find(b)] = find(a)
    components = defaultdict(list)
    for v in range(len(parent)):
        components[find(v)].append(v)
    return sorted(components.values(), key=lambda c: c[0])


def eye_components(obj, bone_name, islands, points, scale):
    group = obj.vertex_groups.get(bone_name)
    if group is None:
        raise ValueError(f'Missing vertex group for {bone_name}')
    weighted = {v.index for v in obj.data.vertices if any(g.group == group.index and g.weight >= WEIGHT_MIN for g in v.groups)}
    if not weighted:
        raise ValueError(f'No eye vertices over weight threshold: {bone_name}')
    result = []
    for ids in islands:
        members = sorted(weighted.intersection(ids))
        if not members:
            continue
        coords = points[members]
        sv = np.linalg.svd(coords - coords.mean(axis=0), compute_uv=False)
        result.append({'component_vertex_ids': ids, 'eye_weighted_vertex_ids': members,
                       'extent_m': (np.ptp(coords, axis=0) * scale).tolist(),
                       'planarity_ratio': float(sv[-1] / sv[0]) if len(sv) == 3 and sv[0] > 0 else None})
    return result, weighted


def triangle_areas(points, triangles):
    a, b, c = points[triangles].transpose(1, 0, 2)
    return np.linalg.norm(np.cross(b - a, c - a), axis=1) * .5


def capture(source: Path, config: dict):
    digest = sha256(source)
    if digest != config['source_sha256']:
        raise ValueError('Source checksum does not match authored eye mapping')
    open_source(source)
    obj = bpy.context.scene.objects.get(config['object'])
    if obj is None or obj.type != 'MESH':
        raise ValueError(f"No scene mesh {config['object']!r}")
    mesh = obj.data
    keys = mesh.shape_keys
    if keys is None or not keys.use_relative:
        raise ValueError('Requires native relative shape keys')
    mods = armature_modifiers(obj)
    if len(mods) != 1:
        raise ValueError('Requires one source armature modifier')
    rig = mods[0].object
    sides = config['eye_bones']
    if set(sides) != {'left', 'right'} or len(set(sides.values())) != 2:
        raise ValueError('Provide two distinct source eye bones')
    world_scale = bpy.context.scene.unit_settings.scale_length
    if not np.isfinite(world_scale) or world_scale <= 0:
        raise ValueError('Invalid scene unit scale')
    local = local_vertices(mesh).astype(np.float64)
    matrix = np.asarray(obj.matrix_world, dtype=np.float64)
    points = local @ matrix[:3, :3].T + matrix[:3, 3]
    base_key = keys.reference_key
    if not np.isfinite(points).all() or not np.allclose(local, np.asarray([p.co[:] for p in base_key.data]), atol=1e-8, rtol=0):
        raise ValueError('Requires a finite native mesh matching shape-key Basis')
    if not len(mesh.polygons):
        raise ValueError('Missing source faces')
    islands = mesh_components(mesh)
    eyes, masks = {}, {}
    for side, name in sides.items():
        b = rig.data.bones.get(name)
        if b is None or not b.use_deform:
            raise ValueError(f'Missing deform bone: {name}')
        parts, masks[side] = eye_components(obj, name, islands, points, world_scale)
        eyes[side] = {'bone': name, 'head_m': list((rig.matrix_world @ b.head_local) * world_scale),
                      'tail_m': list((rig.matrix_world @ b.tail_local) * world_scale), 'components': parts}
    if masks['left'] & masks['right']:
        raise ValueError('Eye masks overlap; do not invent a side assignment')
    mesh.calc_loop_triangles()
    triangles = np.asarray([tuple(t.vertices) for t in mesh.loop_triangles])
    tri_face = np.asarray([t.polygon_index for t in mesh.loop_triangles])
    base_area = np.bincount(tri_face, triangle_areas(points * world_scale, triangles), minlength=len(mesh.polygons))
    collapsed = base_area <= AREA_EPSILON_M2
    morphs = config['morphs']
    if not morphs or len(set(morphs.values())) != len(morphs):
        raise ValueError('Provide distinct source keys for the annotated controls')
    delta_labels = {}
    for control, key_name in morphs.items():
        key = keys.key_blocks.get(key_name)
        if key is None or key == base_key or key.relative_key != base_key:
            raise ValueError(f'Requires a Basis-relative source key: {key_name}')
        delta = np.asarray([v.co[:] for v in key.data]) - local
        if not np.isfinite(delta).all():
            raise ValueError(f'Nonfinite morph deltas: {key_name}')
        d_m = delta @ matrix[:3, :3].T * world_scale
        moves = set(np.flatnonzero(np.linalg.norm(d_m, axis=1) > MOTION_EPSILON_M).tolist())
        if not moves:
            raise ValueError(f'No measurable displacement: {key_name}')
        area = np.bincount(tri_face, triangle_areas(points * world_scale + d_m, triangles), minlength=len(mesh.polygons))
        active = np.flatnonzero(collapsed & (area > AREA_EPSILON_M2))
        delta_labels[control] = {'source_key': key_name, 'moved_vertices': sorted(moves),
                                 'eye_moved_counts': {side: len(ids & moves) for side, ids in masks.items()},
                                 'activated_faces': [{'face_id': int(i), 'area_m2': float(area[i])} for i in active],
                                 'deltas_world_m': [[int(i), *d_m[i].tolist()] for i in np.flatnonzero(np.any(delta != 0, axis=1))]}
    return {'schema': 1, 'kind': 'native-eye-reference-observations', 'production_approved': False,
            'source': {'file': source.name, 'sha256': digest, 'object': obj.name, 'vertices': len(local),
                       'faces': len(mesh.polygons), 'blender': bpy.app.version_string},
            'thresholds': {'eye_skin_weight_min': WEIGHT_MIN, 'motion_m': MOTION_EPSILON_M, 'collapsed_face_area_m2': AREA_EPSILON_M2},
            'eyes': eyes, 'base_collapsed_faces': np.flatnonzero(collapsed).tolist(), 'morphs': delta_labels}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--source', required=True, type=Path)
    p.add_argument('--config', required=True, type=Path)
    p.add_argument('--output', required=True, type=Path)
    args = p.parse_args(sys.argv[sys.argv.index('--') + 1:])
    data = capture(args.source.resolve(), json.loads(args.config.read_text(encoding='utf-8')))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.output, data)
    print(f"EYE_REFERENCES_OK {data['source']['object']}: {len(data['eyes'])} eyes, {len(data['morphs'])} source controls")


if __name__ == '__main__':
    main()
