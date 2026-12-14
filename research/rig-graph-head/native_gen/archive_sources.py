import argparse
import hashlib
import json
from pathlib import Path
import shutil


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("corpus", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    root = Path(__file__).resolve().parents[1]
    index = []
    for row in json.loads((a.corpus / "index.json").read_text("utf8")):
        cid = row["id"]
        c = json.loads((a.corpus / cid / "case.json").read_text("utf8"))
        origin = Path(row["extracted_from"])
        dst = a.out / cid
        dst.mkdir()
        files = []
        if c.get("source_evidence", {}).get("source_file"):
            sandbox = origin.parents[1]
            s = c["source_evidence"]
            files.append((sandbox / s["source_file"], c["source_sha256"]))
            files.append((sandbox / s["official_page_snapshot"], None))
            if s.get("archive"):
                files.append((sandbox / s["archive"], s["archive_sha256"]))
        elif cid == "vitruvian":
            files.append(
                (
                    root.parent / "face-head/data/raw/vitruvian/source-head.glb",
                    c["source_sha256"],
                )
            )
            files.append(
                (
                    root.parent / "face-head/data/raw/vitruvian/NOTICE.md",
                    "1f0203c80876f83f1a83ca397ff9919bfa1705bbaf95caa86d0cf6699d68326d",
                )
            )
            files.extend(
                (root / "data/raw/vitruvian" / k, v)
                for k, v in c["texture_sha256"].items()
            )
        else:
            files.append(((origin / c["source_file"]).resolve(), c["source_sha256"]))
            files.append(
                (
                    (origin / c["rights_evidence"]["creator_page_snapshot"]).resolve(),
                    None,
                )
            )
        records = []
        for path, h in files:
            actual = digest(path)
            assert h is None or actual == h, (path, h, actual)
            destination = dst / path.name
            shutil.copyfile(path, destination)
            assert digest(destination) == actual
            records.append(
                {"name": path.name, "bytes": path.stat().st_size, "sha256": actual}
            )
        index.append(
            {
                "id": cid,
                "url": c["source_url"],
                "credit": c["credit"],
                "license": c["license"],
                "files": records,
            }
        )
    (a.out / "manifest.json").write_text(
        json.dumps(index, indent=2, ensure_ascii=False), encoding="utf8"
    )
    print(
        len(index),
        "source records;",
        sum(f["bytes"] for c in index for f in c["files"]),
        "bytes",
    )


if __name__ == "__main__":
    main()
