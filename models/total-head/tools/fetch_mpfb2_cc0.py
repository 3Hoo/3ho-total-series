"""Fetch MakeHuman/MPFB2 CC0-1.0 base mesh (base.obj) and facial morph targets via sparse git checkout."""

from __future__ import annotations

import gzip
import json
import subprocess
import sys
from pathlib import Path
from typing import Dict

ROOT = Path(__file__).resolve().parents[1]
MPFB_DIR = ROOT / "data/raw/mpfb2"

HEAD_TARGET_DIRS = (
    "head",
    "cheek",
    "chin",
    "ears",
    "eyebrows",
    "eyes",
    "forehead",
    "mouth",
    "nose",
    "macrodetails",
    "expression",
)


def main() -> None:
    if not (MPFB_DIR / "src/mpfb/data/3dobjs/base.obj").exists():
        MPFB_DIR.parent.mkdir(parents=True, exist_ok=True)
        if MPFB_DIR.exists():
            # Ensure clean clone if partial dir exists
            import shutil

            shutil.rmtree(MPFB_DIR)
        print("Sparse-cloning makehumancommunity/mpfb2 (CC0 data assets)...")
        subprocess.run(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "--filter=blob:none",
                "--sparse",
                "https://github.com/makehumancommunity/mpfb2.git",
                str(MPFB_DIR),
            ],
            check=True,
        )
        sparse_paths = ["LICENSE", "src/mpfb/data/3dobjs"] + [
            f"src/mpfb/data/targets/{d}" for d in HEAD_TARGET_DIRS
        ]
        subprocess.run(
            ["git", "-C", str(MPFB_DIR), "sparse-checkout", "set", "--no-cone", *sparse_paths],
            check=True,
        )
    else:
        print(f"MPFB2 sparse clone already present at {MPFB_DIR}")

    base_obj = MPFB_DIR / "src/mpfb/data/3dobjs/base.obj"
    if not base_obj.exists():
        raise FileNotFoundError(f"Missing {base_obj}")

    counts: Dict[str, int] = {}
    targets_root = MPFB_DIR / "src/mpfb/data/targets"
    for d in HEAD_TARGET_DIRS:
        p = targets_root / d
        counts[d] = len(list(p.rglob("*.target.gz"))) if p.exists() else 0

    # Parse sample target to verify ASCII format: "<vert_idx> <dx> <dy> <dz>"
    sample_targets = list((targets_root / "head").rglob("*.target.gz"))
    sample_lines = []
    if sample_targets:
        with gzip.open(sample_targets[0], "rt", encoding="utf-8", errors="ignore") as f:
            for _ in range(5):
                line = f.readline()
                if line:
                    sample_lines.append(line.strip())

    # Inspect OBJ group names in base.obj
    groups = []
    for line in base_obj.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("g ") or line.startswith("usemtl "):
            groups.append(line.strip())

    summary = {
        "base_obj": str(base_obj),
        "license_exists": (MPFB_DIR / "LICENSE").exists(),
        "target_counts": counts,
        "total_head_targets": sum(counts.values()),
        "obj_groups": groups[:30],
        "sample_target": sample_targets[0].name if sample_targets else None,
        "sample_target_lines": sample_lines,
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
