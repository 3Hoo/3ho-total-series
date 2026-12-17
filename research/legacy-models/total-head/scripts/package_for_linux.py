"""Package TotalHead code, tokenized datasets, and optional checkpoints for Linux RTX 3090 / Google Drive transfer.

Strictly excludes data/raw/, renders/, .blend, .vrm, and any private diagnostic files.
Produces deterministic .tar.gz archives, standard .sha256 checksums, and gdrive_manifest-<tag>.json.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import tarfile
from pathlib import Path
from typing import Iterable, List, Tuple

ROOT = Path(__file__).resolve().parents[1]

CODE_TOP_FILES = ("AGENTS.md", "README.md", "requirements-linux.txt", ".gitignore", ".gitattributes")
CODE_DIRS = {
    "total_head": {".py"},
    "tools": {".py"},
    "tests": {".py"},
    "scripts": {".py", ".sh"},
    "docs": {".md"},
}


def _add_file_deterministic(
    archive: tarfile.TarFile,
    src_path: Path,
    arcname: str,
    normalize_lf: bool = False,
) -> None:
    if src_path.is_symlink():
        raise ValueError(f"Unexpected symlink: {src_path}")
    raw = src_path.read_bytes()
    if normalize_lf:
        raw = raw.replace(b"\r\n", b"\n")
    info = tarfile.TarInfo(name=arcname)
    info.size = len(raw)
    info.uid = 0
    info.gid = 0
    info.mtime = 0
    info.uname = ""
    info.gname = ""
    info.mode = 0o755 if src_path.suffix == ".sh" else 0o644
    archive.addfile(info, io.BytesIO(raw))


def _write_tar_gz(out_path: Path, entries: Iterable[Tuple[Path, str, bool]]) -> Tuple[str, int]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sorted_entries = sorted(entries, key=lambda x: x[1])
    with out_path.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w|") as tf:
            for src_path, arcname, norm_lf in sorted_entries:
                _add_file_deterministic(tf, src_path, arcname, normalize_lf=norm_lf)
    digest = hashlib.sha256()
    with out_path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest(), out_path.stat().st_size


def collect_code_entries() -> List[Tuple[Path, str, bool]]:
    entries: List[Tuple[Path, str, bool]] = []
    for fname in CODE_TOP_FILES:
        p = ROOT / fname
        if p.is_file():
            entries.append((p, p.relative_to(ROOT).as_posix(), True))
    for folder, suffixes in CODE_DIRS.items():
        d = ROOT / folder
        if not d.exists():
            continue
        for p in d.rglob("*"):
            if p.is_file() and p.suffix in suffixes:
                norm_lf = p.suffix in {".sh", ".py", ".md", ".txt"}
                entries.append((p, p.relative_to(ROOT).as_posix(), norm_lf))
    return entries


def _is_forbidden_data(rel_posix: str) -> bool:
    low = rel_posix.lower()
    if any(seg in low for seg in ("/raw/", "/renders/", "/raw_extract/", "/meshes/", "witch_diag", "broadside")):
        return True
    if low.endswith((".blend", ".blend1", ".vrm", ".png", ".jpg", ".jpeg", ".glb")):
        return True
    return False


def collect_data_entries(mode: str = "v3") -> List[Tuple[Path, str, bool]]:
    entries: List[Tuple[Path, str, bool]] = []
    v3_patterns = [
        "data/archetypes/*.npz",
        "data/ict/ict_basis.npz",
        "data/ict/manifest.json",
        "data/ict/samples/*.npz",
        "data/ict/tokens/*.npz",
        "data/ict/tokens_aug/*.npz",
        "data/vipe/manifest.json",
        "data/vipe/samples/*.npz",
        "data/vipe/tokens/*.npz",
        "data/vipe/tokens_aug/*.npz",
        "data/warped_anime/manifest.json",
        "data/warped_anime/samples/*.npz",
        "data/warped_anime/tokens/*.npz",
        "data/eval/manifest.json",
        "data/eval/samples/*.npz",
        "data/eval/tokens/*.npz",
    ]
    ar_v1_patterns = [
        "data/ar_corpus/manifest.json",
        "data/ar_corpus/samples/*.npz",
    ]
    ar_patterns = [
        "data/ar_corpus_v2/manifest.json",
        "data/ar_corpus_v2/samples/*.npz",
    ]
    if mode == "ar":
        allow_patterns = ar_patterns
    elif mode == "ar-v1":
        allow_patterns = ar_v1_patterns
    elif mode == "all":
        allow_patterns = v3_patterns + ar_patterns
    else:
        allow_patterns = v3_patterns
    seen = set()
    for pat in allow_patterns:
        for p in sorted(ROOT.glob(pat)):
            if not p.is_file():
                continue
            rel = p.relative_to(ROOT).as_posix()
            if rel in seen or _is_forbidden_data(rel):
                continue
            seen.add(rel)
            entries.append((p, rel, p.suffix == ".json"))
    return entries


def collect_ckpt_entries(ckpts: List[Path], lora: Path | None) -> List[Tuple[Path, str, bool]]:
    entries: List[Tuple[Path, str, bool]] = []
    used_names = set()
    for p in ckpts:
        rp = p.resolve()
        if not rp.is_file():
            raise FileNotFoundError(f"Checkpoint not found: {rp}")
        parent_tag = rp.parent.name
        arc = f"checkpoints/{parent_tag}_{rp.name}"
        if arc in used_names:
            arc = f"checkpoints/{len(used_names)}_{rp.name}"
        used_names.add(arc)
        entries.append((rp, arc, False))
    if lora is not None:
        rp = lora.resolve()
        if not rp.is_file():
            raise FileNotFoundError(f"LoRA file not found: {rp}")
        entries.append((rp, f"checkpoints/{rp.parent.name}_{rp.name}", False))
    return entries


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", type=str, default="v3")
    ap.add_argument("--mode", choices=("v3", "ar", "ar-v1", "all"), default="v3")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "transfer")
    ap.add_argument("--include-ckpt", type=Path, action="append", default=[])
    ap.add_argument("--include-lora", type=Path, default=None)
    args = ap.parse_args()

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    artifacts = []

    code_entries = collect_code_entries()
    code_tar = out_dir / f"totalhead-code-{args.tag}.tar.gz"
    sha, sz = _write_tar_gz(code_tar, code_entries)
    artifacts.append({"filename": code_tar.name, "sha256": sha, "size_bytes": sz, "files": len(code_entries)})
    print(f"{sha}  {code_tar.name} ({sz / 1024:.1f} KiB, {len(code_entries)} files)")

    data_entries = collect_data_entries(mode=args.mode)
    data_tar = out_dir / f"totalhead-data-{args.tag}.tar.gz"
    sha, sz = _write_tar_gz(data_tar, data_entries)
    artifacts.append({"filename": data_tar.name, "sha256": sha, "size_bytes": sz, "files": len(data_entries)})
    print(f"{sha}  {data_tar.name} ({sz / (1024 * 1024):.2f} MiB, {len(data_entries)} files)")

    ckpt_entries = collect_ckpt_entries(args.include_ckpt, args.include_lora)
    if ckpt_entries:
        ckpt_tar = out_dir / f"totalhead-ckpt-{args.tag}.tar.gz"
        sha, sz = _write_tar_gz(ckpt_tar, ckpt_entries)
        artifacts.append({"filename": ckpt_tar.name, "sha256": sha, "size_bytes": sz, "files": len(ckpt_entries)})
        print(f"{sha}  {ckpt_tar.name} ({sz / (1024 * 1024):.2f} MiB, {len(ckpt_entries)} files)")

    sha_path = out_dir / f"manifest-{args.tag}.sha256"
    sha_lines = [f"{a['sha256']}  {a['filename']}\n" for a in artifacts]
    sha_path.write_bytes("".join(sha_lines).encode("utf-8"))

    gdrive_manifest = {
        "tag": args.tag,
        "instructions": "Upload the .tar.gz and manifest .sha256 files to a Google Drive folder, or paste each file's Drive ID into gdrive_id.",
        "files": [
            {
                "filename": a["filename"],
                "sha256": a["sha256"],
                "size_bytes": a["size_bytes"],
                "gdrive_id": "PASTE_GOOGLE_DRIVE_FILE_ID_HERE",
            }
            for a in artifacts
        ],
    }
    gm_path = out_dir / f"gdrive_manifest-{args.tag}.json"
    gm_path.write_bytes((json.dumps(gdrive_manifest, indent=2) + "\n").encode("utf-8"))
    print(f"Wrote {sha_path} and {gm_path}")


if __name__ == "__main__":
    main()
