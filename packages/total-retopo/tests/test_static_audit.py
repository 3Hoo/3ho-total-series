import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / 'total_retopo' / 'static_audit.py'


@pytest.mark.parametrize(('asset', 'digest', 'triangles', 'intersects'), [
    ('Second/Wake.blend', 'e5b39a4b4bf3e7032674a94b1de37cef9146bf4fad3d0d53fad07ed6873740d4', 27740, True),
    ('Loom/Wake.blend', '72b34b51dce0c3b9a5352abbc3e5dc784d019e4aaea45797ccbae170644a007f', 28212, False),
    ('Loom/Loom.glb', 'e7556e35467b844116b0f23bddc3191adc0c18c892d57235d2eb253473aff779', 28212, False),
])
def test_approved_static_props(tmp_path, asset, digest, triangles, intersects):
    refs = os.environ.get('TOTAL_REFS_DIR')
    blender = os.environ.get('BLENDER_BIN') or os.environ.get('BLENDER_EXE') or shutil.which('blender')
    if not refs or not blender:
        pytest.skip('Requires Blender and the licensed Meridian prop comparison')
    source = Path(refs) / 'meridian' / 'corsair' / 'loom' / asset
    if not source.is_file():
        pytest.skip('Meridian comparison not installed')
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest
    report = tmp_path / 'audit.json'
    env = dict(os.environ, BLENDER_USER_RESOURCES=str(tmp_path / 'resources'),
               BLENDER_USER_CONFIG=str(tmp_path / 'config'), BLENDER_USER_EXTENSIONS=str(tmp_path / 'extensions'))
    cmd = [blender, '-b', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1',
           '-P', str(SCRIPT), '--', str(source), str(report)]
    subprocess.run(cmd, env=env, timeout=120, check=True)
    data = json.loads(report.read_bytes())
    assert data['sha256'] == digest == hashlib.sha256(source.read_bytes()).hexdigest()
    assert data['triangles'] == sum(row['triangles'] for row in data['objects']) == triangles
    assert any(row['nonadjacent_pairs'] for row in data['objects']) is intersects
    assert all(bool(row['example']) == bool(row['nonadjacent_pairs']) for row in data['objects'])
    if intersects:
        assert any(row['name'].startswith('Hawser') and row['nonadjacent_pairs'] for row in data['objects'])
    else:
        assert not any(row['zero_area'] for row in data['objects'])
