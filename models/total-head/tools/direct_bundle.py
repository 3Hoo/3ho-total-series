"""Local, offline, explicit-file bundle. No automatic upload or raw sources."""

import argparse
import hashlib
import io
import json
import tarfile
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--continuous", action="store_true")
parser.add_argument("--identity", action="store_true")
args = parser.parse_args()
ROOT = Path(__file__).resolve().parents[1]
destination = ROOT / "runs/direct/transfer"
destination.mkdir(exist_ok=True, parents=True)
members = [
    "total_head/__init__.py",
    "total_head/contracts.py",
    "total_head/geometry.py",
    "total_head/gpu_lease.py",
    "total_head/lora.py",
    "tools/direct.py",
    "tools/direct_blend.py",
    "tools/direct_review.py",
    "tests/test_direct.py",
    "docs/direct.md",
]
members += sorted(
    p.relative_to(ROOT).as_posix() for p in (ROOT / "total_head/direct").glob("*.py")
)
credits = []
for folder in ("gabby_mid", "einar_groom", "komachi"):
    base = "runs/direct/" + folder + "/"
    source = json.loads((ROOT / base / "source.json").read_text(encoding="utf8"))
    if source["license"] != "CC-BY-4.0" or source["family"] not in {
        "blender-studio-settlers-gabby",
        "studio-charge",
        "keiichiisozaki-komachi",
    }:
        raise ValueError(source["family"])
    credits.append("\n".join(source[k] for k in ("credit", "source_url", "changes")))
    members.extend([base + "pack.npz", base + "source.json"])
if args.continuous or args.identity:
    # Derived training captures only, no other Blender assets or calibration cases.
    for sub in ("", "controls/", "closed/", "facial/"):
        for i in range(224):
            folder = "runs/direct/native_views/" + sub
            stem = f"frame_{i:04d}"
            members.extend(
                [
                    folder + stem + ".npz",
                    folder + stem + ".png",
                    folder + "patches/" + stem + ".npz",
                ]
            )
    members.append("runs/direct/mid_v2/latest.pt")
    members.append("runs/direct/artist_v1/latest.pt")
    credits.append(
        "Gabby native control and camera variations. Derived patch features from frozen DINOv2 ViT-L/14 reg4. https://github.com/facebookresearch/dinov2"
    )
if args.identity:
    members.extend(
        [
            "tools/direct_contacts.py",
            "runs/direct/regional_v2/layered.pt",
            "runs/direct/shape_supervised/best.pt",
            "runs/direct/shape_supervised/brow.pt",
            "runs/direct/shape_policy/best.pt",
        ]
    )
    folder = "runs/direct/identity_clean/"
    members.extend([folder + "capture.json", "runs/direct/artist_controls_v1/best.pt"])
    members.extend(
        [
            "runs/direct/identity_observations/komachi.npz",
            "runs/direct/identity_observations/einar_groom.npz",
        ]
    )
    for i in range(256):
        stem = f"frame_{i:04d}"
        members.extend(
            [
                folder + stem + ".npz",
                folder + stem + ".png",
                folder + "patches/" + stem + ".npz",
            ]
        )
    credits.append(
        "Gabby. Paired head, ear and facial rig settings and optional native hair occlusion."
    )
notice = (
    "\n\n".join(credits)
    + "\n\nCC BY 4.0  https://creativecommons.org/licenses/by/4.0/\n"
).encode()
out = destination / (
    "totalhead_continuous.tar" if args.continuous else "totalhead_direct.tar.gz"
)
if args.identity:
    out = destination / "totalhead_identity.tar"
with tarfile.open(out, "w" if (args.continuous or args.identity) else "w:gz") as tar:
    for name in members:
        file = ROOT / name
        if not file.is_file() or not file.resolve().is_relative_to(ROOT):
            raise ValueError(file)
        tar.add(file, arcname=name, recursive=False)
    info = tarfile.TarInfo("CREDITS.txt")
    info.size = len(notice)
    tar.addfile(info, io.BytesIO(notice))
with tarfile.open(out) as tar:
    if tar.getnames() != members + ["CREDITS.txt"]:
        raise ValueError("Unexpected member")
    for name in members:
        if tar.extractfile(name).read() != (ROOT / name).read_bytes():
            raise ValueError(name)
with out.open("rb") as f:
    checksum = hashlib.file_digest(f, "sha256").hexdigest()
out.with_name(out.name + ".sha256").write_text(
    checksum + "  " + out.name + "\n", encoding="ascii"
)
print(out, checksum, out.stat().st_size)
