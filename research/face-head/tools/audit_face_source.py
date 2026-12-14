import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

import bpy
import numpy as np


def coordinates(collection):
    array = np.empty(len(collection) * 3, dtype=np.float32)
    collection.foreach_get('co', array)
    return array.reshape(-1, 3)


def inventory(obj):
    mesh = obj.data
    keys = mesh.shape_keys
    table = []
    if keys:
        basis = coordinates(keys.reference_key.data)
        for key in keys.key_blocks:
            delta = coordinates(key.data) - basis
            finite = np.isfinite(delta).all()
            table.append({
                'name': key.name,
                'finite': bool(finite),
                'max_displacement_m_in_object_space': float(np.linalg.norm(delta, axis=1).max()) if finite else None,
                'relative': key.relative_key.name if key.relative_key else None,
                'authored_weight': key.value,
                'vertex_group': key.vertex_group,
            })
    faces = np.fromiter((i for p in mesh.polygons for i in (len(p.vertices), *p.vertices)), dtype='<i4')
    coords = coordinates(mesh.vertices)
    matrix = np.asarray(obj.matrix_world, dtype=np.float64)
    world = coords @ matrix[:3, :3].T + matrix[:3, 3]
    seen = set()
    adj = [[] for _ in coords]
    for edge in mesh.edges:
        a, b = edge.vertices
        adj[a].append(b)
        adj[b].append(a)
    components = []
    for i in range(len(adj)):
        if i in seen:
            continue
        todo = [i]
        seen.add(i)
        n = 0
        while todo:
            n += 1
            for j in adj[todo.pop()]:
                if j not in seen:
                    seen.add(j)
                    todo.append(j)
        components.append(n)
    return {
        'object': obj.name,
        'vertices': len(coords),
        'polygons_by_corners': dict(sorted(Counter(len(p.vertices) for p in mesh.polygons).items())),
        'connectivity_sha256': hashlib.sha256(faces.tobytes()).hexdigest(),
        'world_bounds_m': [world.min(0).tolist(), world.max(0).tolist()],
        'modifiers': [{'name': m.name, 'type': m.type} for m in obj.modifiers],
        'connected_components_by_vertex_count': sorted(components, reverse=True),
        'materials': [slot.material.name if slot.material else None for slot in obj.material_slots],
        'shape_key_drivers': [f.data_path for f in keys.animation_data.drivers] if keys and keys.animation_data else [],
        'shape_keys': table,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--object', type=str, default='.')
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    with args.input.open('rb') as handle:
        checksum = hashlib.file_digest(handle, 'sha256').hexdigest()
    if args.input.suffix.lower() == '.blend':
        bpy.ops.wm.open_mainfile(filepath=str(args.input.resolve()), use_scripts=False)
        if bpy.context.object and bpy.context.object.mode == 'EDIT':
            bpy.ops.object.mode_set(mode='OBJECT')
    elif args.input.suffix.lower() == '.glb':
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(args.input.resolve()))
    else:
        raise ValueError('Only original Blender or GLB assets can be inspected')
    bpy.context.view_layer.update()
    meshes = [ob for ob in bpy.data.objects if ob.type == 'MESH' and len(ob.data.vertices)]
    selected = [ob for ob in meshes if re.search(args.object, ob.name, flags=re.I)]
    if not selected:
        raise ValueError(f'No matching mesh; source mesh names: {[ob.name for ob in meshes]}')
    data = {
        'scope': 'read-only candidate inspection, not training approval',
        'blender': bpy.app.version_string,
        'asset_sha256': checksum,
        'native_meshes': [ob.name for ob in meshes],
        'mesh_audit': [inventory(ob) for ob in selected],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open('x', encoding='utf-8') as handle:
        json.dump(data, handle, indent=2, allow_nan=False)
    print(f'FACE_SOURCE_AUDIT_OK {args.out}')


if __name__ == '__main__':
    main()
