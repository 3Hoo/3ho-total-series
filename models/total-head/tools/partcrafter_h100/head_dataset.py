"""Fixed-slot multi-part dataset and symmetric L/R augmentation for TotalHead PartCrafter training.

Contract invariants:
  - `shuffle_parts` is ALWAYS disabled (semantic slot ids never shuffled).
  - Canonical slot ids: 0=Skin, 1=Eye_L (+X), 2=Eye_R (-X), 3=Eyebrow_Eyelash, 4=Oral.
  - Shared-surface coordinates are stored in glTF Y-up space (+Y up, +Z front, +X left),
    jointly normalized by the head's union bbox into [-1, 1]^3.
  - Horizontal flip augmentation mirrors the conditioning image horizontally AND negates X
    on points/normals AND swaps slot 1 (Eye_L) <-> slot 2 (Eye_R) while keeping ascending
    slot_id order.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
from PIL import Image, ImageOps


def apply_horizontal_flip_sample(
    image: Image.Image,
    slot_ids: np.ndarray,
    part_surfaces: np.ndarray,
) -> Tuple[Image.Image, np.ndarray, np.ndarray]:
    """Mirror image left-right, negate X coords/normals, and swap Eye_L (1) <-> Eye_R (2).

    `part_surfaces` has shape `[K, P, 6]` = `[x, y, z, nx, ny, nz]` in glTF Y-up (+X left).
    Re-sorts parts in ascending `slot_id` order after swapping 1 <-> 2.
    """
    flipped_img = ImageOps.mirror(image)
    surf = part_surfaces.copy()
    surf[..., 0] = -surf[..., 0]
    surf[..., 3] = -surf[..., 3]

    swapped_slots = slot_ids.copy()
    mask_l = slot_ids == 1
    mask_r = slot_ids == 2
    swapped_slots[mask_l] = 2
    swapped_slots[mask_r] = 1

    order = np.argsort(swapped_slots, kind="stable")
    return flipped_img, swapped_slots[order], surf[order]


class TotalHeadPartDataset(torch.utils.data.Dataset):
    """Dataset of bare-head renders paired with fixed-slot normalized surface point clouds."""

    def __init__(
        self,
        config_json: str | Path,
        data_root: Optional[str | Path] = None,
        num_pc: int = 20480,
        image_size: int = 512,
        training: bool = True,
        enable_hflip: bool = True,
        hflip_prob: float = 0.5,
        seed: int = 42,
        latent_cache_dir: Optional[str | Path] = None,
        skip_image_load: bool = False,
    ):
        super().__init__()
        self.config_path = Path(config_json).resolve()
        self.data_root = Path(data_root).resolve() if data_root is not None else self.config_path.parent
        self.num_pc = int(num_pc)
        self.image_size = int(image_size)
        self.training = bool(training)
        self.enable_hflip = bool(enable_hflip) and self.training
        self.hflip_prob = float(hflip_prob)
        self.shuffle_parts = False  # Enforced permanently per Astra + C-Raw spec
        self._rng = np.random.default_rng(seed)
        self.latent_cache_dir = Path(latent_cache_dir).resolve() if latent_cache_dir is not None else None
        self.skip_image_load = bool(skip_image_load) and (self.latent_cache_dir is not None)

        raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.items: List[Dict[str, Any]] = [r for r in raw if r.get("valid", True)]
        if not self.items:
            raise ValueError(f"No valid items in dataset config: {self.config_path}")

        self._latent_cache: Dict[str, Dict[str, np.ndarray]] = {}
        if self.latent_cache_dir is not None:
            for rec in self.items:
                fam = str(rec["family_id"])
                if fam not in self._latent_cache:
                    cache_p = self.latent_cache_dir / f"{fam}.npz"
                    if not cache_p.exists():
                        raise FileNotFoundError(f"Missing cached VAE latent file: {cache_p}")
                    with np.load(cache_p, allow_pickle=False) as d:
                        self._latent_cache[fam] = {k: d[k] for k in d.files}
                    if self.enable_hflip and "mean_flip" not in self._latent_cache[fam]:
                        raise KeyError(f"Missing mean_flip in latent cache for training family {fam}")

    def __len__(self) -> int:
        return len(self.items)

    def _resolve_path(self, rel_or_abs: str) -> Path:
        p = Path(rel_or_abs)
        if p.is_absolute():
            return p
        return (self.data_root / p).resolve()

    def __getitem__(self, idx: int) -> Dict[str, Any]:
        rec = self.items[idx]
        do_flip = bool(self.enable_hflip and float(self._rng.random()) < self.hflip_prob)

        if self.latent_cache_dir is not None:
            fam = str(rec["family_id"])
            cached = self._latent_cache[fam]
            if do_flip:
                slot_ids = cached["slot_ids_flip"]
                mean_arr = cached["mean_flip"]
                std_arr = cached["std_flip"]
            else:
                slot_ids = cached["slot_ids"]
                mean_arr = cached["mean"]
                std_arr = cached["std"]

            k = int(slot_ids.shape[0])
            out_item: Dict[str, Any] = {
                "latent_mean": torch.from_numpy(np.ascontiguousarray(mean_arr)),
                "latent_std": torch.from_numpy(np.ascontiguousarray(std_arr)),
                "slot_ids": torch.from_numpy(np.ascontiguousarray(slot_ids, dtype=np.int64)),
                "num_parts": k,
                "family_id": fam,
                "view_id": str(rec.get("view_id", "v00")),
                "is_flipped": do_flip,
            }
            if not self.skip_image_load:
                img_path = self._resolve_path(rec["image_path"])
                image = Image.open(img_path).convert("RGB").resize((self.image_size, self.image_size), Image.BICUBIC)
                if do_flip:
                    image = ImageOps.mirror(image)
                img_np = np.array(image, dtype=np.uint8, copy=True)
                out_item["head_image"] = torch.from_numpy(img_np)
            return out_item

        img_path = self._resolve_path(rec["image_path"])
        image = Image.open(img_path).convert("RGB").resize((self.image_size, self.image_size), Image.BICUBIC)

        surf_path = self._resolve_path(rec["surface_path"])
        npz = np.load(surf_path, allow_pickle=False)
        slot_ids = npz["slot_ids"].astype(np.int64)
        pts = npz["points"].astype(np.float32)    # [K, P_total, 3]
        nrm = npz["normals"].astype(np.float32)   # [K, P_total, 3]

        # Enforce ascending slot order cleanly
        order = np.argsort(slot_ids, kind="stable")
        slot_ids = slot_ids[order]
        pts = pts[order]
        nrm = nrm[order]

        p_avail = pts.shape[1]
        if p_avail >= self.num_pc:
            if p_avail == self.num_pc:
                sel = slice(None)
            else:
                sel = self._rng.choice(p_avail, self.num_pc, replace=False) if self.training else np.arange(self.num_pc)
        else:
            sel = self._rng.choice(p_avail, self.num_pc, replace=True)

        surf = np.concatenate([pts[:, sel, :], nrm[:, sel, :]], axis=-1)  # [K, num_pc, 6]

        if do_flip:
            image, slot_ids, surf = apply_horizontal_flip_sample(image, slot_ids, surf)

        img_np = np.array(image, dtype=np.uint8, copy=True)  # [H, W, 3]
        k = int(slot_ids.shape[0])
        images_t = torch.from_numpy(img_np).unsqueeze(0).expand(k, -1, -1, -1).clone()  # [K, H, W, 3]
        surf_t = torch.from_numpy(np.ascontiguousarray(surf, dtype=np.float32))
        slot_t = torch.from_numpy(np.ascontiguousarray(slot_ids, dtype=np.int64))

        return {
            "images": images_t,
            "part_surfaces": surf_t,
            "slot_ids": slot_t,
            "num_parts": k,
            "family_id": str(rec.get("family_id", rec.get("key", idx))),
            "view_id": str(rec.get("view_id", "v00")),
        }


def collate_totalhead_parts(batch: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Collate variable-part head samples into PartCrafter's packed batch format."""
    slot_ids = torch.cat([b["slot_ids"] for b in batch], dim=0)        # [N_total]
    num_parts = torch.tensor([b["num_parts"] for b in batch], dtype=torch.long)  # [B]
    out: Dict[str, Any] = {
        "slot_ids": slot_ids,
        "num_parts": num_parts,
        "family_ids": [b["family_id"] for b in batch],
        "view_ids": [b["view_id"] for b in batch],
    }
    if "latent_mean" in batch[0]:
        if "head_image" in batch[0]:
            out["head_images"] = torch.stack([b["head_image"] for b in batch], dim=0)     # [B, H, W, 3]
        else:
            out["is_flipped"] = [bool(b["is_flipped"]) for b in batch]
        out["latent_mean"] = torch.cat([b["latent_mean"] for b in batch], dim=0)      # [N_total, T, C]
        out["latent_std"] = torch.cat([b["latent_std"] for b in batch], dim=0)        # [N_total, T, C]
    else:
        out["images"] = torch.cat([b["images"] for b in batch], dim=0)                # [N_total, H, W, 3]
        out["part_surfaces"] = torch.cat([b["part_surfaces"] for b in batch], dim=0)  # [N_total, P, 6]
    return out
