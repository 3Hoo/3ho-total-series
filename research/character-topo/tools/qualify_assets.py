import argparse
import hashlib
import json
import re
from pathlib import Path

PURPOSES = ('private-eval', 'train')
QUALITY = {'shortlist', 'screened-out', 'unreviewed', 'reference-only', 'accepted'}
RIGHTS = {'unverified', 'restricted', 'confirmed'}


def require_text(value):
    return isinstance(value, str) and bool(value.strip())


def qualify(manifest, purpose):
    payload = json.loads(manifest.read_text(encoding='utf-8'))
    if payload['schema'] != 1 or not isinstance(payload['candidates'], list):
        raise ValueError('Unsupported candidate manifest')
    rows = payload['candidates']
    ids = set()
    partitions = {}
    decisions = []
    for row in rows:
        asset_id = row['id']
        if not require_text(asset_id) or asset_id in ids:
            raise ValueError(f'Missing or duplicate asset ID: {asset_id!r}')
        ids.add(asset_id)
        quality, rights = row['quality'], row['rights']
        if quality['status'] not in QUALITY or any(rights[key] not in RIGHTS for key in PURPOSES):
            raise ValueError(f'{asset_id}: unknown quality or rights status')
        if not all(map(require_text, (row['source'], quality['evidence'], rights['source'], rights['evidence']))):
            raise ValueError(f'{asset_id}: missing source or review evidence')
        partition, family = row.get('partition'), row.get('family')
        if partition is not None:
            if partition not in PURPOSES or not require_text(family):
                raise ValueError(f'{asset_id}: a reserved partition requires a verified asset family')
            if partitions.setdefault(family, partition) != partition:
                raise ValueError(f'{family}: shared asset family crosses train/private-eval')
        reasons = []
        if quality['status'] != 'accepted':
            reasons.append(f"quality:{quality['status']}")
        if rights[purpose] != 'confirmed':
            reasons.append(f"rights:{rights[purpose]}")
        if not reasons and partition != purpose:
            reasons.append('partition:not-reserved' if partition is None else 'partition:other-purpose')
        if not reasons:
            source = row.get('local_source') or {}
            path, digest = source.get('path'), source.get('sha256')
            if not require_text(path) or not isinstance(digest, str) or re.fullmatch('[a-fA-F0-9]{64}', digest) is None:
                reasons.append('source:not-pinned')
            else:
                local_file = manifest.parent / path
                if not local_file.is_file():
                    reasons.append('source:missing-file')
                else:
                    with local_file.open('rb') as f:
                        if hashlib.file_digest(f, 'sha256').hexdigest() != digest.lower():
                            reasons.append('source:checksum-mismatch')
        decisions.append({'id': asset_id, 'ready': not reasons, 'reasons': reasons})
    return {'purpose': purpose, 'ready': sum(row['ready'] for row in decisions), 'decisions': decisions}


def main():
    parser = argparse.ArgumentParser(description='Preflight production assets for one intended use without importing geometry.')
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--purpose', choices=PURPOSES, required=True)
    parser.add_argument('--inspect-only', action='store_true', help='Report blocked candidates without failing the command')
    args = parser.parse_args()
    try:
        result = qualify(args.manifest, args.purpose)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f'Invalid manifest: {exc}\n')
    print(json.dumps(result, indent=2))
    return 0 if result['ready'] or args.inspect_only else 2


if __name__ == '__main__':
    raise SystemExit(main())
