from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

import bpy
import numpy as np


SCHEMA = 1


def sha256(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path: Path, data) -> None:
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def source_paths(manifest: Path) -> list[tuple[dict, Path]]:
    sources = json.loads(manifest.read_text(encoding='utf-8'))
    ids = [source['id'] for source in sources]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate asset ID in manifest')
    return [(source, (manifest.parent / source['file']).resolve()) for source in sources]


def source_record(source: dict, path: Path, manifest: Path) -> dict:
    blend_hash = sha256(path)
    if blend_hash != source['expected_blend_sha256']:
        raise ValueError(f'Blend checksum mismatch: {path}')
    result = {**source, 'blend_sha256': blend_hash}
    if 'archive' in source:
        archive_path = manifest.parent / source['archive']
        archive_hash = sha256(archive_path)
        if archive_hash != source['expected_archive_sha256']:
            raise ValueError(f'Archive checksum mismatch: {archive_path}')
        with ZipFile(archive_path) as archive, archive.open(source['archive_member']) as stream:
            member_hash = hashlib.file_digest(stream, 'sha256').hexdigest()
        if member_hash != blend_hash:
            raise ValueError(f'Archive member does not match the extracted .blend: {archive_path}')
        result['archive_sha256'] = archive_hash
    return result


def producer() -> dict:
    return {'blender': bpy.app.version_string, 'blender_build': bpy.app.build_hash.decode('ascii'),
            'numpy': np.__version__, 'script_sha256': sha256(Path(__file__))}


def open_source(path: Path) -> None:
    if path.suffix.lower() != '.blend' or not path.is_file():
        raise ValueError(f'Expected a local .blend: {path}')
    if bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False) != {'FINISHED'}:
        raise RuntimeError(f'Could not open {path}')


def armature_modifiers(obj) -> list:
    return [m for m in obj.modifiers if m.type == 'ARMATURE' and m.object is not None]


def mesh_inventory(obj) -> dict:
    mesh = obj.data
    arities = Counter(len(p.vertices) for p in mesh.polygons)
    rigs = [modifier.object for modifier in armature_modifiers(obj)]
    deform = {bone.name for rig in rigs for bone in rig.data.bones if bone.use_deform}
    groups = {group.index for group in obj.vertex_groups if group.name in deform}
    weighted = sum(any(g.group in groups and g.weight > 0 for g in v.groups) for v in mesh.vertices)
    keys = mesh.shape_keys
    return {
        'object': obj.name,
        'mesh': mesh.name,
        'vertices': len(mesh.vertices),
        'face_arities': dict(sorted(arities.items())),
        'triangles': sum(n * (arity - 2) for arity, n in arities.items()),
        'uv_maps': [layer.name for layer in mesh.uv_layers],
        'custom_normals': mesh.has_custom_normals,
        'shape_keys': [key.name for key in keys.key_blocks if key != keys.reference_key] if keys else [],
        'modifiers': [modifier.type for modifier in obj.modifiers],
        'armatures': [rig.name for rig in rigs],
        'weighted_vertices': weighted,
    }


def audit(args) -> None:
    rows = []
    for source, path in source_paths(args.manifest):
        record = source_record(source, path, args.manifest)
        open_source(path)
        meshes = sorted((obj for obj in bpy.data.objects if obj.type == 'MESH'), key=lambda obj: obj.name)
        rigs = sorted((obj for obj in bpy.data.objects if obj.type == 'ARMATURE'), key=lambda obj: obj.name)
        rows.append({
            'source': record,
            'meshes': [mesh_inventory(obj) for obj in meshes],
            'armatures': {obj.name: [bone.name for bone in obj.data.bones if bone.use_deform] for obj in rigs},
        })
        print(f"{source['id']}: {len(meshes)} meshes, {len(rigs)} armatures", flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.output, {'schema': SCHEMA, 'producer': producer(), 'assets': rows})


def local_vertices(mesh) -> np.ndarray:
    verts = np.empty((len(mesh.vertices), 3), dtype=np.float32)
    mesh.vertices.foreach_get('co', verts.ravel())
    return verts


def transform(points: np.ndarray, matrix) -> np.ndarray:
    matrix = np.asarray(matrix, dtype=np.float64)
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def polygon_buffers(mesh) -> tuple[np.ndarray, np.ndarray]:
    lengths = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get('loop_total', lengths)
    offsets = np.concatenate(([0], np.cumsum(lengths, dtype=np.int32))).astype(np.int32)
    vertices = np.empty(len(mesh.loops), dtype=np.int32)
    mesh.loops.foreach_get('vertex_index', vertices)
    if lengths.size == 0 or lengths.min() < 3 or offsets[-1] != len(vertices):
        raise ValueError('Expected nonempty polygon geometry')
    return offsets, vertices


def unit(vector: np.ndarray) -> np.ndarray:
    length = float(np.linalg.norm(vector))
    if not np.isfinite(length) or length <= 1e-10:
        raise ValueError('Expected a finite nonzero direction')
    return vector / length


def normalize_surface(vertices: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    if not len(vertices) or not np.isfinite(vertices).all():
        raise ValueError('Expected finite nonempty vertices')
    low, high = vertices.min(axis=0), vertices.max(axis=0)
    scale = float((high - low).max())
    if scale <= 1e-10:
        raise ValueError('Collapsed surface')
    center = (low + high) / 2
    return (vertices - center) / scale, center, scale


def sample_surface(vertices: np.ndarray, triangles: np.ndarray, count: int, seed: int):
    tris = vertices[triangles]
    cross = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    area2 = np.linalg.norm(cross, axis=1).astype(np.float64)
    if not np.isfinite(area2).all() or area2.sum() <= 0:
        raise ValueError('No finite positive-area surface to sample')
    rng = np.random.default_rng(seed)
    chosen = rng.choice(len(tris), size=count, p=area2 / area2.sum())
    uv = rng.random((count, 2))
    uv[uv.sum(axis=1) > 1] = 1 - uv[uv.sum(axis=1) > 1]
    abc = np.column_stack((1 - uv.sum(axis=1), uv))
    xyz = np.einsum('ij,ijk->ik', abc, tris[chosen])
    normals = cross[chosen] / area2[chosen, None]
    return xyz.astype(np.float32), normals.astype(np.float32)


def proxy_samples(rest, offsets, indices, count, seed):
    mesh = bpy.data.meshes.new('__pilot_proxy_mesh')
    proxy = bpy.data.objects.new('__pilot_proxy', mesh)
    bpy.context.scene.collection.objects.link(proxy)
    try:
        faces = [indices[i:j].tolist() for i, j in zip(offsets[:-1], offsets[1:])]
        mesh.from_pydata(rest.tolist(), [], faces)
        subdivision = proxy.modifiers.new('Synthetic proxy surface', 'SUBSURF')
        subdivision.levels = 2
        depsgraph = bpy.context.evaluated_depsgraph_get()
        evaluated = proxy.evaluated_get(depsgraph)
        surface = evaluated.to_mesh()
        try:
            surface.calc_loop_triangles()
            tri = np.empty((len(surface.loop_triangles), 3), dtype=np.int32)
            surface.loop_triangles.foreach_get('vertices', tri.ravel())
            pts, nrm = sample_surface(local_vertices(surface), tri, count, seed)
            return pts, nrm, {'vertices': len(surface.vertices), 'triangles': len(tri)}
        finally:
            evaluated.to_mesh_clear()
    finally:
        bpy.data.objects.remove(proxy, do_unlink=True)
        bpy.data.meshes.remove(mesh)


def moving_weights(obj, rig, moving: list[str]) -> np.ndarray:
    if not moving or len(moving) != len(set(moving)):
        raise ValueError('Moving bone names must be a nonempty unique list')
    deform = {bone.name for bone in rig.data.bones if bone.use_deform}
    indices = {group.name: group.index for group in obj.vertex_groups if group.name in deform}
    unknown = set(moving) - indices.keys()
    if unknown:
        raise ValueError(f'Missing deform groups: {sorted(unknown)}')
    deform_indices, moving_indices = set(indices.values()), {indices[name] for name in moving}
    weights = np.empty(len(obj.data.vertices), dtype=np.float32)
    for vertex in obj.data.vertices:
        weights_all = [g for g in vertex.groups if g.group in deform_indices]
        denom = sum(g.weight for g in weights_all)
        if denom <= 1e-8:
            raise ValueError(f'Unweighted vertex {vertex.index} in {obj.name}')
        weights[vertex.index] = sum(g.weight for g in weights_all if g.group in moving_indices) / denom
    if not np.isfinite(weights).all() or weights.min() != 0 or weights.max() < 0.999999:
        raise ValueError('Expected finite weights with both fixed and fully moving vertices')
    return weights


def hinge_pose(rest: np.ndarray, pivot: np.ndarray, axis: np.ndarray, degrees: float, weights: np.ndarray):
    centered = rest - pivot
    rad = np.deg2rad(degrees)
    rotated = centered * np.cos(rad) + np.cross(axis, centered) * np.sin(rad)
    rotated += np.outer(centered @ axis, axis) * (1 - np.cos(rad))
    return (rest + (rotated - centered) * weights[:, None]).astype(np.float32)


def pair(args) -> None:
    config = json.loads(args.config.read_text(encoding='utf-8'))
    sources = {source['id']: (source, path) for source, path in source_paths(args.manifest)}
    source, path = sources[config['asset']]
    if args.output.exists():
        raise FileExistsError(f'Output already exists: {args.output}')
    if not 1 <= args.samples <= 1_000_000 or args.seed < 0:
        raise ValueError('Expected 1 to 1000000 samples and a nonnegative seed')
    degrees = float(config['angle_degrees'])
    if not 0 < abs(degrees) < 180:
        raise ValueError('Synthetic hinge angle must be nonzero and smaller than 180°')
    record = source_record(source, path, args.manifest)
    open_source(path)
    obj = bpy.data.objects[config['mesh']]
    if obj.type != 'MESH':
        raise ValueError('Expected a mesh object')
    armatures = armature_modifiers(obj)
    if len(armatures) != 1 or not armatures[0].use_vertex_groups or armatures[0].vertex_group:
        raise ValueError('Expected exactly one unmasked vertex-group armature modifier')
    rig = armatures[0].object
    moving = config['moving_bones']
    bone = rig.data.bones[config['pivot_bone']]
    if bone.name not in moving:
        raise ValueError('The pivot bone must be in the moving set')
    world = transform(local_vertices(obj.data), obj.matrix_world)
    rest, origin, scale = normalize_surface(world)
    offsets, indices = polygon_buffers(obj.data)
    arities = np.diff(offsets)
    if np.count_nonzero(arities == 4) <= len(arities) / 2:
        raise ValueError('The pilot requires a native quad-dominant target, not recovered quads')
    pivot_world, tail_world = transform(np.array((bone.head_local, bone.tail_local)), rig.matrix_world)
    pivot = (pivot_world - origin) / scale
    axis = unit(np.asarray(config['axis_world'], dtype=np.float64))
    if axis.shape != (3,) or abs(float(axis @ unit(tail_world - pivot_world))) > 0.35:
        raise ValueError('Hinge axis must be a 3D direction roughly transverse to its bone')
    weights = moving_weights(obj, rig, moving)
    posed = hinge_pose(rest, pivot, axis, degrees, weights)
    points, normals, proxy = proxy_samples(rest, offsets, indices, args.samples, args.seed)
    triangles = int((arities - 2).sum())
    args.output.mkdir(parents=True, exist_ok=False)
    np.savez_compressed(args.output / 'input.npz', points=points, normals=normals,
                        joint_center=pivot.astype(np.float32), joint_axis=axis.astype(np.float32),
                        angle_degrees=np.float32(degrees), target_triangles=np.int32(triangles))
    np.savez_compressed(args.output / 'target.npz', rest_vertices=rest.astype(np.float32),
                        face_offsets=offsets, face_vertices=indices, joint_pose_vertices=posed, moving_weights=weights)
    write_json(args.output / 'metadata.json', {
        'schema': SCHEMA, 'purpose': 'pipeline-smoke', 'source': record, 'config': config,
        'producer': producer(), 'seed': args.seed, 'sample_count': args.samples,
        'coordinate_frame': {'world_origin': origin.tolist(), 'world_units_per_normalized_unit': scale},
        'input_surface': {'method': 'catmull-clark-2-area-sampled', **proxy},
        'target_topology': 'source-polygons', 'target_triangles': triangles,
        'pose_label': 'synthetic-single-hinge-normalized-deform-groups-not-authored-pose',
        'input_sha256': sha256(args.output / 'input.npz'), 'target_sha256': sha256(args.output / 'target.npz'),
    })
    print(f"{source['id']}/{config['mesh']}: proxy {proxy['triangles']} tris -> {args.samples} samples; target {len(arities)} polygons / {triangles} tris", flush=True)


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(required=True)
    audit_cmd = commands.add_parser('audit')
    audit_cmd.add_argument('--manifest', type=Path, required=True)
    audit_cmd.add_argument('--output', type=Path, required=True)
    audit_cmd.set_defaults(run=audit)
    pair_cmd = commands.add_parser('pair')
    pair_cmd.add_argument('--manifest', type=Path, required=True)
    pair_cmd.add_argument('--config', type=Path, required=True)
    pair_cmd.add_argument('--output', type=Path, required=True)
    pair_cmd.add_argument('--samples', type=int, default=32768)
    pair_cmd.add_argument('--seed', type=int, default=42)
    pair_cmd.set_defaults(run=pair)
    args = parser.parse_args(argv)
    args.run(args)


if __name__ == '__main__':
    main(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
