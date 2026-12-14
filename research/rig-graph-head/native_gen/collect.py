"""Snapshot reviewed, named case directories only. No discovery-as-approval or private-eval import."""

import argparse
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from codec import read_case, sha


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--case", nargs="+", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    index = []
    for case in a.case:
        m, _, views = read_case(case)
        cid = m["id"]
        assert Path(cid).name == cid and not any(
            k in cid.lower() for k in ("akane", "witch", "snow")
        )
        dst = a.out / cid
        dst.mkdir()
        files = [case / "target.npz", case / "case.json", *views]
        files.extend(case.glob("target_extra.npz"))
        for src in files:
            shutil.copyfile(src, dst / src.name)
        index.append(
            {
                "id": cid,
                "family": m["family"],
                "license": m["license"],
                "credit": m["credit"],
                "url": m["source_url"],
                "native_sha256": m["source_sha256"],
                "extracted_from": str(case.resolve()),
                "files": {f.name: sha(dst / f.name) for f in files},
            }
        )
    (a.out / "index.json").write_text(
        json.dumps(index, indent=2, ensure_ascii=False), encoding="utf8"
    )


if __name__ == "__main__":
    main()
