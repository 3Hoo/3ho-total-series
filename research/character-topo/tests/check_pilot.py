import hashlib
import json
import sys
from pathlib import Path

import numpy as np
from mathutils.kdtree import KDTree


ROOT = Path(__file__).resolve().parents[1]

INPUT_KEYS = {'points', 'normals', 'joint_center', 'joint_axis', 'angle_degrees', 'target_triangles'}
TARGET_KEYS = {'rest_vertices', 'face_offsets', 'face_vertices', 'joint_pose_vertices', 'moving_weights'}


def load(path):
    with np.load(path, allow_pickle=False) as data:
        return {key: data[key] for key in data.files}


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def check_pair(path):
    meta = json.loads((path / 'metadata.json').read_text(encoding='utf-8'))
    config = json.loads((ROOT / 'data/pilot_cases' / f'{path.name}.json').read_text(encoding='utf-8'))
    assert meta['purpose'] == 'pipeline-smoke' and meta['config'] == config
    assert meta['source']['id'] == config['asset']
    assert meta['source']['blend_sha256'] == meta['source']['expected_blend_sha256']
    assert meta['producer']['script_sha256'] == sha256(ROOT / 'tools/prepare_dataset.py')
    inp, target = (load(path / f'{label}.npz') for label in ('input', 'target'))
    assert set(inp) == INPUT_KEYS and set(target) == TARGET_KEYS
    assert float(inp['angle_degrees']) == config['angle_degrees']
    expected_axis = np.array(config['axis_world'], dtype=np.float64)
    np.testing.assert_allclose(inp['joint_axis'], expected_axis / np.linalg.norm(expected_axis), atol=1e-6)
    for label, arrays in [('input', inp), ('target', target)]:
        assert meta[f'{label}_sha256'] == sha256(path / f'{label}.npz')
        assert all(np.isfinite(values).all() for values in arrays.values()), label
    points, normals = inp['points'], inp['normals']
    rest, posed, w = (target[k] for k in ('rest_vertices', 'joint_pose_vertices', 'moving_weights'))
    offsets, faces = (target[k] for k in ('face_offsets', 'face_vertices'))
    arity = np.diff(offsets)
    assert points.shape == normals.shape == (meta['sample_count'], 3)
    assert rest.shape == posed.shape == (len(w), 3)
    assert offsets[0] == 0 and offsets[-1] == len(faces) and arity.min() >= 3
    assert faces.min() >= 0 and faces.max() < len(rest)
    assert (arity == 4).mean() > 0.5
    assert int(inp['target_triangles']) == int((arity - 2).sum())
    np.testing.assert_allclose(np.linalg.norm(normals, axis=1), 1, atol=1e-6)
    assert ((w >= 0) & (w <= 1)).all()
    fixed, fully = w == 0, w >= 0.999999
    assert fixed.any() and fully.any()
    np.testing.assert_array_equal(posed[fixed], rest[fixed])
    pivot, axis = inp['joint_center'], inp['joint_axis']
    np.testing.assert_allclose(np.linalg.norm(axis), 1, atol=1e-6)
    original, moved = rest[fully] - pivot, posed[fully] - pivot
    np.testing.assert_allclose(original @ axis, moved @ axis, atol=1e-6)
    u = original - np.outer(original @ axis, axis)
    v = moved - np.outer(moved @ axis, axis)
    np.testing.assert_allclose(np.linalg.norm(u, axis=1), np.linalg.norm(v, axis=1), atol=1e-6)
    away = np.linalg.norm(u, axis=1) >= 0.005
    assert away.any()
    angles = np.arctan2(np.cross(u[away], v[away]) @ axis, (u[away] * v[away]).sum(axis=1))
    np.testing.assert_allclose(np.degrees(angles), float(inp['angle_degrees']), atol=1e-2)
    tree = KDTree(len(rest))
    for index, co in enumerate(rest):
        tree.insert(co, index)
    tree.balance()
    distances = np.array([tree.find(co)[2] for co in points])
    assert np.count_nonzero(distances < 1e-7) == 0, 'Sample array must not contain copied source vertices'
    print(f'{path.name}: {len(points)} points, {len(arity)} source faces, '
          f'{int(fixed.sum())} fixed / {int(fully.sum())} fully moving / {int((~(fixed | fully)).sum())} blended')
    return meta, inp, target


def main(args):
    root = Path(args[0])
    paths = sorted(p.parent for p in root.glob('*/input.npz'))
    assert {p.name for p in paths} == {p.stem for p in (ROOT / 'data/pilot_cases').glob('*.json')}, paths
    cases = {p.name: check_pair(p) for p in paths}
    elbow, knee = cases['snow-left-elbow'], cases['snow-left-knee']
    np.testing.assert_array_equal(elbow[1]['points'], knee[1]['points'])
    np.testing.assert_array_equal(elbow[2]['face_vertices'], knee[2]['face_vertices'])
    assert not np.array_equal(elbow[1]['joint_center'], knee[1]['joint_center'])
    assert not np.array_equal(elbow[2]['joint_pose_vertices'], knee[2]['joint_pose_vertices'])
    if len(args) > 1:
        replay = check_pair(Path(args[1]))
        assert elbow[0] == replay[0], 'Replay metadata or binary hashes differ'
        for expected, actual in zip(elbow[1:], replay[1:]):
            for key in expected:
                np.testing.assert_array_equal(expected[key], actual[key])
        print('Replay: identical arrays, metadata and binary hashes')
    print('PILOT_OK')


if __name__ == '__main__':
    main(sys.argv[sys.argv.index('--') + 1:])
