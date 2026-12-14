import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from blender_bridge import evaluated_frames, face_arrays, standalone_shapes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--object', required=True)
    parser.add_argument('--rig', required=True)
    parser.add_argument('--action', required=True)
    parser.add_argument('--frames', type=int, nargs=2, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    scene = bpy.context.scene
    head = scene.objects[args.object]
    rig = scene.objects[args.rig]
    action = bpy.data.actions[args.action]
    animation = rig.animation_data_create()
    animation.action = action
    if len(action.slots) == 1:
        animation.action_slot = action.slots[0]
    offsets, indices = face_arrays(head.data)
    a, b = args.frames
    rest, poses = evaluated_frames(scene, head, {'neutral': a, 'blink_l': b}, offsets, indices)
    magnitudes = np.linalg.norm(poses['blink_l'] - rest, axis=1)
    if not np.isfinite(magnitudes).all() or not np.any(magnitudes > 1e-5):
        raise ValueError('Authored source action did not produce a finite evaluated deformation')
    rejected = False
    try:
        key = next(k.name for k in head.data.shape_keys.key_blocks if k.name != 'Basis')
        standalone_shapes(head, {'blink_l': key})
    except ValueError as error:
        if 'rig correctives' not in str(error):
            raise
        rejected = True
    if not rejected:
        raise ValueError('Driven source shapes must not pass the standalone-shape path')
    result = {
        'scope': 'source action evaluation, not a labeled training target',
        'object': head.name,
        'action': action.name,
        'frames': args.frames,
        'evaluated_vertices': len(rest),
        'moved_vertices_over_0_01_mm': int(np.count_nonzero(magnitudes > 1e-5)),
        'max_delta_mm': float(magnitudes.max() * 1000),
        'connectivity_unchanged': True,
        'direct_driven_shape_extraction_rejected': rejected,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open('x', encoding='utf-8') as handle:
        json.dump(result, handle, indent=2, allow_nan=False)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
