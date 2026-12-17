"""Package curated dataset, H100 training scripts, and stage1 schema into a portable tar.gz bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
import tarfile
from pathlib import Path
from typing import List


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset_dir", type=Path, default=root / "runs/partcrafter_dataset_v1")
    ap.add_argument("--out_tar", type=Path, default=root / "runs/partcrafter_h100_bundle.tar.gz")
    args = ap.parse_args()

    ds = args.dataset_dir.resolve()
    required_files = [
        ds / "train_configs.json",
        ds / "val_configs.json",
        ds / "dataset_summary.json",
        ds / "curated_families.json",
    ]
    for rf in required_files:
        if not rf.exists():
            raise FileNotFoundError(f"Missing required dataset file: {rf}")

    tools_dir = root / "tools/partcrafter_h100"
    schema_path = root / "runs/evaluator_alignment_v1/stage1_result.schema.json"
    if not schema_path.exists():
        raise FileNotFoundError(f"Missing schema file: {schema_path}")

    args.out_tar.parent.mkdir(parents=True, exist_ok=True)
    added: List[str] = []

    def _add_path(tf: tarfile.TarFile, src: Path, arcname: str) -> None:
        tf.add(src, arcname=arcname)
        added.append(arcname)

    with tarfile.open(args.out_tar, "w:gz") as tf:
        # Dataset configs, summaries, surfaces (.npz), and 6-view PNG renders
        for name in ("train_configs.json", "val_configs.json", "dataset_summary.json", "curated_families.json", "curation_report.json"):
            p = ds / name
            if p.exists():
                _add_path(tf, p, f"partcrafter_dataset_v1/{name}")
        for sub in ("surfaces", "renders"):
            sdir = ds / sub
            if not sdir.exists():
                raise FileNotFoundError(f"Missing dataset subdir: {sdir}")
            for fp in sorted(sdir.rglob("*")):
                if fp.is_file():
                    rel = fp.relative_to(ds).as_posix()
                    _add_path(tf, fp, f"partcrafter_dataset_v1/{rel}")

        # Training & eval scripts
        for fp in sorted(tools_dir.rglob("*")):
            if fp.is_file() and "__pycache__" not in fp.parts:
                rel = fp.relative_to(tools_dir).as_posix()
                _add_path(tf, fp, f"tools/partcrafter_h100/{rel}")

        # Evaluator schema contract
        _add_path(tf, schema_path, "runs/evaluator_alignment_v1/stage1_result.schema.json")

    bundle_sha = _sha256(args.out_tar)
    size_mb = args.out_tar.stat().st_size / (1024 * 1024)
    summary = json.loads((ds / "dataset_summary.json").read_text(encoding="utf-8"))
    manifest = {
        "bundle_path": str(args.out_tar),
        "bundle_sha256": bundle_sha,
        "bundle_size_mb": round(size_mb, 2),
        "file_count": len(added),
        "dataset_summary": summary,
        "h100_commands": [
            "mkdir -p ~/totalhead_h100 && cd ~/totalhead_h100",
            "tar -xzf partcrafter_h100_bundle.tar.gz",
            "bash tools/partcrafter_h100/setup_h100.sh",
            "bash tools/partcrafter_h100/run_h100_train.sh lora runs/totalhead_h100_lora",
            "# Optional full DiT fine-tune after LoRA verification:",
            "bash tools/partcrafter_h100/run_h100_train.sh full runs/totalhead_h100_full",
        ],
    }
    manifest_p = args.out_tar.parent / "bundle_manifest.json"
    manifest_p.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Packed H100 bundle: {args.out_tar} ({size_mb:.2f} MB, {len(added)} files, sha256={bundle_sha[:16]}...)")
    print(f"Manifest saved: {manifest_p}")


if __name__ == "__main__":
    main()
