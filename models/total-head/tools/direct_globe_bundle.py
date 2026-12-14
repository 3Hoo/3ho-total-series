"""Build a training-only transfer archive with exact, explicit membership."""

import hashlib
import io
import json
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "runs/direct/vincent"
DEST = ROOT / "runs/direct/transfer/totalhead_globe.tar"


def build():
    source = json.loads((DATA / "source.json").read_text(encoding="utf8"))
    if (
        source["source_sha256"]
        != "4b616d0f39c1e9b7547218d481c2b3486562005b35594ab8488735d47b2b79c0"
        or source["license"] != "CC-BY-4.0"
    ):
        raise ValueError("Source not admitted")
    members = [
        ROOT / file
        for file in (
            "total_head/__init__.py",
            "total_head/contracts.py",
            "total_head/geometry.py",
            "total_head/gpu_lease.py",
            "total_head/lora.py",
            "tools/direct.py",
            "tools/direct_blend.py",
            "tools/direct_review.py",
            "tests/test_direct.py",
            "docs/globe.md",
            "runs/direct/portrait_v1/corners.pt",
            "runs/direct/portrait_v2/best.pt",
            "runs/direct/vincent/source.json",
            "runs/direct/vincent/topology.npz",
        )
    ]
    members.extend(sorted((ROOT / "total_head/direct").glob("*.py")))
    members.extend(DATA / "controls" / f"rig_{i:03d}.npz" for i in range(96))
    for folder, num in [(DATA, 288), (DATA / "actions", 234)]:
        for i in range(num):
            stem = f"frame_{i:04d}"
            members.extend(
                [
                    folder / (stem + ".npz"),
                    folder / (stem + ".png"),
                    folder / "patches" / (stem + ".npz"),
                ]
            )
    credits = "\n".join(
        source[k] for k in ("credit", "license", "license_url", "source_url", "changes")
    )
    credits += "\nIncludes frozen DINOv2 reg4 patch features. https://github.com/facebookresearch/dinov2\n"
    DEST.parent.mkdir(exist_ok=True, parents=True)
    hashes = {}
    with tarfile.open(DEST.with_suffix(".tmp"), "w") as tar:
        for file in members:
            if not file.is_file() or not file.resolve().is_relative_to(ROOT):
                raise ValueError(file)
            name = file.relative_to(ROOT).as_posix()
            with file.open("rb") as f:
                hashes[name] = hashlib.file_digest(f, "sha256").hexdigest()
            tar.add(file, arcname=name, recursive=False)
        for name, content in (
            ("CREDITS.txt", credits),
            ("SHA256.json", json.dumps(hashes, indent=2)),
        ):
            data = content.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    with tarfile.open(DEST.with_suffix(".tmp")) as tar:
        if tar.getnames() != [*hashes, "CREDITS.txt", "SHA256.json"]:
            raise ValueError("Unexpected archive members")
        for name, digest in hashes.items():
            if (
                hashlib.file_digest(tar.extractfile(name), "sha256").hexdigest()
                != digest
            ):
                raise ValueError(name)
    DEST.with_suffix(".tmp").replace(DEST)
    with DEST.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    DEST.with_suffix(".tar.sha256").write_text(
        digest + "  " + DEST.name + "\n", encoding="ascii"
    )
    print(DEST, DEST.stat().st_size, digest, len(hashes) + 2)


if __name__ == "__main__":
    build()
