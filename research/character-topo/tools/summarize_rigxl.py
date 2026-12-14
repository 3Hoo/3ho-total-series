import argparse
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit


def summarize(directory: Path) -> dict:
    rows = json.loads((directory / 'mapping.json').read_text(encoding='utf-8'))
    types = Counter(row['type'] for row in rows.values())
    hosts = Counter(urlsplit(row['url']).hostname or 'unparsed' for row in rows.values())
    split_counts, seen = {}, {}
    for path in sorted((directory / 'datalist').glob('*.txt')):
        ids = path.read_text(encoding='utf-8').split()
        split_counts[path.stem] = len(ids)
        for asset_id in ids:
            if asset_id in seen or asset_id not in rows:
                raise ValueError(f'Duplicate or unknown Rig-XL split ID: {asset_id}')
            if rows[asset_id]['type'] != path.stem.rsplit('_', 1)[0]:
                raise ValueError(f'Grade does not match split file for {asset_id}')
            seen[asset_id] = path.stem
    return {
        'status': 'candidate-index-only',
        'mapping_entries': len(rows),
        'unique_url_strings': len({row['url'] for row in rows.values()}),
        'indexed_in_splits': len(seen),
        'entries_by_type': dict(sorted(types.items())),
        'entries_by_host': dict(sorted(hosts.items())),
        'published_splits': split_counts,
        'cleared_for_training_by_this_audit': 0,
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('rigxl_dir', type=Path)
    print(json.dumps(summarize(parser.parse_args().rigxl_dir), indent=2))
