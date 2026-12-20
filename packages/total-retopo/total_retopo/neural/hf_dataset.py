"""Storage-safe HuggingFace Hub dataset sharding, license gating, and streaming loader."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from total_retopo.guides import parse_obj_vf
from total_retopo.neural.features import (
    canonicalize_points,
    extract_artist_targets,
    is_license_allowed,
    sample_surface_biased,
)


def upload_shard_to_hf(
    local_shard_path: str | Path,
    repo_id: str,
    path_in_repo: str,
    repo_type: str = "dataset",
    private: bool = True,
    token: str | None = None,
) -> str:
    """Create repo if needed and upload a single file/shard to HuggingFace Hub."""
    from huggingface_hub import HfApi

    api = HfApi(token=token or os.environ.get("HF_TOKEN"))
    api.create_repo(repo_id=repo_id, repo_type=repo_type, private=private, exist_ok=True)
    return api.upload_file(
        path_or_fileobj=str(local_shard_path),
        path_in_repo=path_in_repo,
        repo_id=repo_id,
        repo_type=repo_type,
    )


def curate_folder_to_hf_shards(
    raw_dir: str | Path,
    metadata_jsonl: str | Path,
    repo_id: str,
    n_points: int = 16384,
    shard_size: int = 64,
    min_quad_ratio: float = 0.90,
    private: bool = True,
    delete_local_after_upload: bool = True,
) -> dict[str, Any]:
    """Filter raw meshes by commercial license + quad ratio, pack NPZ shards, upload to HF, and prune local temp."""
    raw_root = Path(raw_dir)
    entries = [json.loads(ln) for ln in Path(metadata_jsonl).read_text(encoding="utf-8").splitlines() if ln.strip()]

    accepted_samples: list[dict[str, np.ndarray]] = []
    manifest: dict[str, Any] = {"repo_id": repo_id, "n_points": n_points, "shards": [], "skipped": []}

    with tempfile.TemporaryDirectory(prefix="retopo_shards_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        shard_idx = 0

        def flush_shard() -> None:
            nonlocal shard_idx, accepted_samples
            if not accepted_samples:
                return
            shard_name = f"shards/shard_{shard_idx:04d}.npz"
            local_npz = tmp_path / f"shard_{shard_idx:04d}.npz"
            packed = {k: np.stack([s[k] for s in accepted_samples]) for k in accepted_samples[0]}
            np.savez_compressed(local_npz, **packed)
            upload_shard_to_hf(local_npz, repo_id=repo_id, path_in_repo=shard_name, repo_type="dataset", private=private)
            manifest["shards"].append({"path": shard_name, "count": len(accepted_samples)})
            if delete_local_after_upload and local_npz.exists():
                local_npz.unlink()
            accepted_samples = []
            shard_idx += 1

        for idx, meta in enumerate(entries):
            lic = meta.get("license")
            if not is_license_allowed(lic):
                manifest["skipped"].append({"file": meta.get("file"), "reason": f"license={lic}"})
                continue
            obj_path = raw_root / meta["file"]
            if not obj_path.exists():
                manifest["skipped"].append({"file": meta.get("file"), "reason": "missing"})
                continue
            verts, faces = parse_obj_vf(obj_path)
            if not faces:
                manifest["skipped"].append({"file": meta.get("file"), "reason": "empty_faces"})
                continue
            quad_ratio = sum(1 for f in faces if len(f) == 4) / len(faces)
            if quad_ratio < min_quad_ratio:
                manifest["skipped"].append({"file": meta.get("file"), "reason": f"quad_ratio={quad_ratio:.2f}"})
                continue

            v_can = canonicalize_points(verts)
            targets = extract_artist_targets(v_can, faces)
            samp = sample_surface_biased(v_can, faces, targets, n_samples=n_points, seed=42 + idx)
            accepted_samples.append(samp)
            if len(accepted_samples) >= shard_size:
                flush_shard()

        flush_shard()
        man_path = tmp_path / "manifest.json"
        man_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        upload_shard_to_hf(man_path, repo_id=repo_id, path_in_repo="manifest.json", repo_type="dataset", private=private)
    return manifest


class HFShardedRetopoDataset:
    """Lazy shard downloader/streamer reading `.npz` shards from HuggingFace Hub (or local cache)."""

    def __init__(
        self,
        repo_id: str,
        split: str = "train",
        local_cache_dir: str | Path | None = None,
        token: str | None = None,
    ):
        from huggingface_hub import hf_hub_download

        self.repo_id = repo_id
        self.split = split
        self.cache_dir = Path(local_cache_dir) if local_cache_dir else None
        self.token = token or os.environ.get("HF_TOKEN")

        manifest_file = hf_hub_download(
            repo_id=repo_id,
            filename="manifest.json",
            repo_type="dataset",
            local_dir=str(self.cache_dir) if self.cache_dir else None,
            token=self.token,
        )
        self.manifest = json.loads(Path(manifest_file).read_text(encoding="utf-8"))
        all_shards = self.manifest.get("shards", [])
        self.shards = [s for s in all_shards if s.get("split", "train") == split] or all_shards

    def iter_shards(self):
        """Yield loaded shard dicts one shard at a time to protect disk/RAM."""
        from huggingface_hub import hf_hub_download

        for s in self.shards:
            local_npz = hf_hub_download(
                repo_id=self.repo_id,
                filename=s["path"],
                repo_type="dataset",
                local_dir=str(self.cache_dir) if self.cache_dir else None,
                token=self.token,
            )
            with np.load(local_npz) as data:
                yield {k: data[k] for k in data.files}
