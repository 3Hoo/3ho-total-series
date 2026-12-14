import argparse
import gzip
import hashlib
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILENAMES = ("AGENTS.md", "README.md", "pyproject.toml", "uv.lock")
DIRECTORIES = {
    "face_head": {".py"},
    "scripts": {".py", ".sh"},
    "tools": {".py"},
    "tests": {".py"},
    "docs": {".md"},
}


def make(output):
    paths = [ROOT / name for name in FILENAMES]
    for folder, suffixes in DIRECTORIES.items():
        paths.extend(p for p in (ROOT / folder).rglob("*") if p.is_file() and p.suffix in suffixes)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w|") as archive:
            for path in sorted(paths):
                if path.is_symlink():
                    raise ValueError(f"Unexpected symlink: {path}")
                name = ROOT.name + "/" + path.relative_to(ROOT).as_posix()
                info = archive.gettarinfo(str(path), arcname=name)
                info.uid = info.gid = info.mtime = 0
                info.uname = info.gname = ""
                info.mode = 0o755 if path.suffix == ".sh" else 0o644
                with path.open("rb") as contents:
                    archive.addfile(info, contents)
    with output.open("rb") as handle:
        checksum = hashlib.file_digest(handle, "sha256").hexdigest()
    print(f"{checksum}  {output.name}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    make(p.parse_args().out)
