"""Replay an approved studio source in headless Blender without changing the corpus."""

import hashlib
import json
import os
import runpy
import shutil
import sys
from pathlib import Path

import bpy
import numpy as np


def main():
    intake, case, output = map(lambda x: Path(x).resolve(), sys.argv[sys.argv.index('--') + 1:])
    meta = json.loads((case / 'case.json').read_text('utf8'))
    cfg = json.loads((intake / 'cases_config.json').read_text('utf8'))[case.name]
    source = Path(bpy.data.filepath).resolve()
    with source.open('rb') as file:
        if hashlib.file_digest(file, 'sha256').hexdigest() != meta['source_sha256']:
            raise ValueError('Source hash mismatch')
    cfg['source'] = str(source)
    replay = runpy.run_path(str(intake / 'extract.py'))['export']
    replay.__globals__['ROOT'] = output
    (output / 'sources').mkdir(parents=True, exist_ok=True)
    (output / 'logs').mkdir(exist_ok=True)
    shutil.copyfile(intake / 'sources' / f'{case.name}.url', output / 'sources' / f'{case.name}.url')
    os.environ['INTAKE_POSE_REVIEW'] = '1'
    replay(case.name, cfg, 448)
    out = output / 'staging' / case.name
    data = np.load(out / 'target.npz', allow_pickle=False)
    v, f, d = (data[k] for k in ('vertices', 'faces', 'delta'))
    parts = meta['quality_evidence']['target_parts']
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for name, ranges in parts.items():
        start, stop = ranges['vertices']
        faces = f[slice(*ranges['faces'])]
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(v[start:stop].tolist(), [], [(face[face >= 0] - start).tolist() for face in faces])
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        obj.shape_key_add(name='Basis')
        for k, label in enumerate(meta['channel_order']):
            if data['mask'][start:stop, k].any():
                key = obj.shape_key_add(name=label)
                key.data.foreach_set('co', (v[start:stop] + d[start:stop, k]).ravel())
    glb = out / 'evaluated-cage-morphs.glb'
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format='GLB', export_animations=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    blocks = {}
    objects = {obj.name: obj for obj in bpy.context.scene.objects if obj.type == 'MESH'}
    if objects.keys() != parts.keys():
        raise ValueError(f'Round-trip part mismatch: {objects.keys() ^ parts.keys()}')
    for label in ['neutral', *meta['channel_order']]:
        for obj in objects.values():
            keys = obj.data.shape_keys
            if keys:
                for key in list(keys.key_blocks)[1:]:
                    key.value = float(key.name == label)
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        for name, obj in objects.items():
            evaluated = obj.evaluated_get(dg)
            mesh = evaluated.data
            xyz = np.empty((len(mesh.vertices), 3), np.float32)
            mesh.vertices.foreach_get('co', xyz.ravel())
            mat = np.array(evaluated.matrix_world)
            blocks[f'{name}/{label}'] = xyz @ mat[:3, :3].T + mat[:3, 3]
            if label == 'neutral':
                mesh.calc_loop_triangles()
                blocks[f'{name}/triangles'] = np.array([tuple(t.vertices) for t in mesh.loop_triangles], dtype=np.int32)
    np.savez_compressed(out / 'reimport.npz', **blocks)


if __name__ == '__main__':
    main()
