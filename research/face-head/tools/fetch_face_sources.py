import argparse
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen


HOSTS = {"raw.githubusercontent.com", "media.githubusercontent.com", "studio.blender.org"}


def valid(path, spec):
    if path.stat().st_size != spec['bytes']:
        return False
    checksum = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            checksum.update(chunk)
    return checksum.hexdigest() == spec['sha256']


def fetch(root, entry, verify):
    rel = Path(entry['path'])
    url = urlparse(entry['url'])
    if rel.is_absolute() or '..' in rel.parts or url.scheme != 'https' or url.hostname not in HOSTS:
        raise ValueError(f'Unsupported path or origin: {entry}')
    if entry['bytes'] < 1 or not re.fullmatch('[a-f0-9]{64}', entry['sha256']):
        raise ValueError(f'Missing source pin: {rel}')
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f'Path escapes candidate root: {rel}')
    if path.exists() or verify:
        if not path.is_file() or not valid(path, entry):
            raise ValueError(f'Missing or mismatched source: {path}')
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.facehead-') as directory:
        temp = Path(directory) / 'download'
        request = Request(entry['url'], headers={'User-Agent': 'FaceHead source intake/1.0'})
        with temp.open('xb') as fh, urlopen(request, timeout=30) as source:
            expected = entry['bytes']
            written = 0
            while data := source.read(min(1024 * 1024, expected - written + 1)):
                written += len(data)
                if written > expected:
                    raise ValueError(f'Download exceeds pinned size: {rel}')
                fh.write(data)
        if not valid(temp, entry):
            raise ValueError(f'Download does not match pinned size and SHA: {rel}')
        os.link(temp, path)


def main():
    model = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description='Fetch reviewed-source candidates, not training pairs')
    parser.add_argument('--manifest', type=Path, default=model / 'data/source_candidates.json')
    parser.add_argument('--out', type=Path, default=model / 'data/raw')
    parser.add_argument('--family', action='append')
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding='utf-8'))
    if manifest['schema'] != 1 or manifest['scope'] != 'candidate-source-acquisition-only; not a training manifest':
        raise ValueError('Invalid candidate source manifest')
    requested = set(args.family or manifest['credits'])
    if not requested or not requested <= manifest['credits'].keys():
        raise ValueError(f'Unknown candidate family: {requested - manifest["credits"].keys()}')
    for item in manifest['files']:
        if item['family'] in requested:
            fetch(args.out.resolve(), item, args.verify_only)
            print(f'SOURCE_PIN_OK {item["path"]} {item["sha256"]}', flush=True)


if __name__ == '__main__':
    main()
