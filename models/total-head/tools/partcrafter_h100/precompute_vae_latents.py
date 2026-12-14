"""Precompute frozen TripoSGVAEModel posteriors (orig + hflip) for fast local LoRA training."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Dict, List

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from slot_patch import install_torch_cluster_fps_shim

install_torch_cluster_fps_shim()

import numpy as np
import torch
from PIL import Image

from head_dataset import apply_horizontal_flip_sample


def _select_points(pts: np.ndarray, nrm: np.ndarray, num_pc: int, rng: np.random.Generator) -> np.ndarray:
    p_avail = pts.shape[1]
    if p_avail >= num_pc:
        sel = slice(None) if p_avail == num_pc else np.arange(num_pc)
    else:
        sel = rng.choice(p_avail, num_pc, replace=True)
    return np.concatenate([pts[:, sel, :], nrm[:, sel, :]], axis=-1).astype(np.float32)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data_root", type=Path, required=True)
    ap.add_argument("--pretrained_dir", type=Path, required=True)
    ap.add_argument("--partcrafter_repo", type=Path, required=True)
    ap.add_argument("--out_dir", type=Path, required=True)
    ap.add_argument("--num_tokens", type=int, default=1024)
    ap.add_argument("--num_pc", type=int, default=20480)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--dtype", type=str, default="bf16", choices=["bf16", "fp16"])
    args = ap.parse_args()

    repo_str = str(args.partcrafter_repo.resolve())
    if repo_str not in sys.path:
        sys.path.insert(0, repo_str)

    from src.models.autoencoders import TripoSGVAEModel

    data_root = args.data_root.resolve()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    train_rows = json.loads((data_root / "train_configs.json").read_text(encoding="utf-8"))
    val_rows = json.loads((data_root / "val_configs.json").read_text(encoding="utf-8"))

    train_fams: Dict[str, str] = {}
    val_fams: Dict[str, str] = {}
    for r in train_rows:
        if r.get("valid", True):
            train_fams[str(r["family_id"])] = str(r["surface_path"])
    for r in val_rows:
        if r.get("valid", True):
            val_fams[str(r["family_id"])] = str(r["surface_path"])

    overlap = sorted(set(train_fams) & set(val_fams))
    if overlap:
        raise RuntimeError(f"Train/Val family overlap detected: {overlap[:5]}")

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    weight_dtype = torch.bfloat16 if (args.dtype == "bf16" and torch.cuda.is_bf16_supported()) else torch.float16
    if device.type == "cpu":
        weight_dtype = torch.float32

    vae = TripoSGVAEModel.from_pretrained(str(args.pretrained_dir), subfolder="vae")
    vae.requires_grad_(False).eval().to(device=device, dtype=weight_dtype)

    all_items: List[tuple[str, str, bool]] = (
        [(fam, sp, True) for fam, sp in sorted(train_fams.items())]
        + [(fam, sp, False) for fam, sp in sorted(val_fams.items())]
    )

    dummy_img = Image.new("RGB", (4, 4), (255, 255, 255))
    rng = np.random.default_rng(args.seed)
    t0 = time.perf_counter()

    with torch.no_grad():
        for idx, (fam, rel_surf, is_train) in enumerate(all_items, start=1):
            surf_p = Path(rel_surf)
            if not surf_p.is_absolute():
                surf_p = (data_root / surf_p).resolve()
            npz = np.load(surf_p, allow_pickle=False)
            slot_ids = npz["slot_ids"].astype(np.int64)
            pts = npz["points"].astype(np.float32)
            nrm = npz["normals"].astype(np.float32)

            order = np.argsort(slot_ids, kind="stable")
            slot_ids = slot_ids[order]
            surf_orig = _select_points(pts[order], nrm[order], args.num_pc, rng)

            t_orig = torch.from_numpy(surf_orig).to(device=device, dtype=weight_dtype)
            dist_orig = vae.encode(t_orig, num_tokens=int(args.num_tokens), seed=int(args.seed)).latent_dist
            mean_orig = dist_orig.mean.detach().float().cpu().numpy().astype(np.float16)
            std_orig = dist_orig.std.detach().float().cpu().numpy().astype(np.float16)
            if not (np.all(np.isfinite(mean_orig)) and np.all(np.isfinite(std_orig))):
                raise ValueError(f"Non-finite latent values for {fam}")

            payload: Dict[str, np.ndarray] = {
                "slot_ids": slot_ids.astype(np.int64),
                "mean": mean_orig,
                "std": std_orig,
            }

            if is_train:
                _, slot_flip, surf_flip = apply_horizontal_flip_sample(dummy_img, slot_ids, surf_orig)
                t_flip = torch.from_numpy(np.ascontiguousarray(surf_flip)).to(device=device, dtype=weight_dtype)
                dist_flip = vae.encode(t_flip, num_tokens=int(args.num_tokens), seed=int(args.seed)).latent_dist
                mean_flip = dist_flip.mean.detach().float().cpu().numpy().astype(np.float16)
                std_flip = dist_flip.std.detach().float().cpu().numpy().astype(np.float16)
                if not (np.all(np.isfinite(mean_flip)) and np.all(np.isfinite(std_flip))):
                    raise ValueError(f"Non-finite flipped latent values for {fam}")
                payload["slot_ids_flip"] = slot_flip.astype(np.int64)
                payload["mean_flip"] = mean_flip
                payload["std_flip"] = std_flip

            np.savez(out_dir / f"{fam}.npz", **payload)
            if idx % 20 == 0 or idx == len(all_items):
                print(
                    f"[VAE Cache {idx}/{len(all_items)}] {fam} shape={mean_orig.shape} "
                    f"elapsed={time.perf_counter() - t0:.1f}s",
                    flush=True,
                )

    manifest = {
        "num_tokens": int(args.num_tokens),
        "num_pc": int(args.num_pc),
        "seed": int(args.seed),
        "dtype_compute": str(weight_dtype),
        "storage_dtype": "float16",
        "train_families": len(train_fams),
        "val_families": len(val_fams),
        "total_families": len(all_items),
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }
    (out_dir / "cache_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Precomputed VAE latents for {len(all_items)} families in {manifest['elapsed_sec']}s -> {out_dir}")


if __name__ == "__main__":
    main()
