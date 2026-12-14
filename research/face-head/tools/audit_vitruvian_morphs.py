import argparse
import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np


ROLES = {
    'blink_l': 'Eyes_Closed_Left',
    'blink_r': 'Eyes_Closed_Right',
    'jaw_open': 'Mouth_Large_Opened',
    'smile': 'Smile_Lips_Closed',
}


def digest(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def inspect(root):
    source = root / 'native-char.blend'
    bpy.ops.wm.open_mainfile(filepath=str(source.resolve()), use_scripts=False)
    native = bpy.data.objects['cm_vitruvian']
    raw = np.empty(len(native.data.vertices) * 3, dtype=np.float32)
    native.data.vertices.foreach_get('co', raw)
    points = raw.reshape(-1, 3)
    labels = {}
    affected = {}
    for role, name in ROLES.items():
        path = root / f'{name}.npz'
        with np.load(path, allow_pickle=False) as data:
            idx, delta = data['idx'], data['delta']
        if idx.ndim != 1 or not np.issubdtype(idx.dtype, np.unsignedinteger) or idx.size == 0 or idx.max() >= len(points) or len(np.unique(idx)) != idx.size:
            raise ValueError(f'{path.name}: vertex index mismatch')
        if delta.shape != (idx.size, 3) or not np.isfinite(delta).all():
            raise ValueError(f'{path.name}: malformed deltas')
        moved = np.linalg.norm(delta, axis=1)
        active = moved > 1e-5
        if not active.any():
            raise ValueError(f'{path.name}: no motion beyond 0.01 mm in object coordinates')
        affected[role] = set(map(int, idx[active]))
        original = points[idx[active]]
        labels[role] = {
            'native_label': name,
            'sha256': digest(path),
            'indexed_vertices': len(idx),
            'moved_vertices': int(active.sum()),
            'max_delta_local': float(moved.max()),
            'affected_bounds_local': [original.min(0).tolist(), original.max(0).tolist()],
        }
    return {
        'scope': 'native provenance and displacement audit only; not a training pack',
        'source_sha256': digest(source),
        'object': native.name,
        'source_vertices': len(points),
        'roles': labels,
        'blink_moved_vertex_overlap': len(affected['blink_l'] & affected['blink_r']),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args(sys.argv[sys.argv.index('--') + 1:])
    data = inspect(args.root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open('x', encoding='utf-8') as handle:
        json.dump(data, handle, indent=2, allow_nan=False)
    print(f'VITRUVIAN_MORPH_AUDIT_OK {args.out}')


if __name__ == '__main__':
    main()
