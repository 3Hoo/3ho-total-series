import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen
from zipfile import ZipFile


def put_checked(path: Path, expected: str, open_payload) -> None:
    if path.exists():
        with path.open('rb') as stream:
            actual = hashlib.file_digest(stream, 'sha256').hexdigest()
        if actual != expected:
            raise ValueError(f'Checksum mismatch in existing file: {path}')
        print(f'verified {path}')
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staged = Path(temp.name)
    try:
        with open_payload() as source, staged.open('wb') as out:
            shutil.copyfileobj(source, out)
        with staged.open('rb') as stream:
            actual = hashlib.file_digest(stream, 'sha256').hexdigest()
        if actual != expected:
            raise ValueError(f'Checksum mismatch for downloaded/extracted file: {path}')
        os.link(staged, path)
        print(f'verified {path}')
    finally:
        staged.unlink(missing_ok=True)


def fetch(manifest: Path) -> None:
    for asset in json.loads(manifest.read_text(encoding='utf-8')):
        file = manifest.parent / asset['file']
        request = Request(asset['download'], headers={'User-Agent': 'guided-retopology-dataset-pilot/1'})
        if 'archive' not in asset:
            put_checked(file, asset['expected_blend_sha256'], lambda: urlopen(request, timeout=45))
            continue
        archive_path = manifest.parent / asset['archive']
        put_checked(archive_path, asset['expected_archive_sha256'], lambda: urlopen(request, timeout=45))
        with ZipFile(archive_path) as archive:
            put_checked(file, asset['expected_blend_sha256'], lambda: archive.open(asset['archive_member']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('manifest', type=Path)
    fetch(parser.parse_args().manifest)
