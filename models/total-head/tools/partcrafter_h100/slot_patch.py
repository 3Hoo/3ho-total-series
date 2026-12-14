"""Runtime patches for PartCrafter without mutating runs/c_raw_eval/repos/PartCrafter.

Provides:
  1. install_torch_cluster_fps_shim(): pure-PyTorch CUDA FPS shim when torch_cluster
     is unavailable on Windows.
  2. patch_partcrafter_slot_embedding(transformer): injects explicit semantic slot_ids
     (0=Skin, 1=Eye_L, 2=Eye_R, 3=Eyebrow_Eyelash, 4=Oral) into PartCrafterDiTModel's
     part_embedding lookup for both training (variable parts per head) and CFG inference
     (2 * num_parts batch elements).
"""

from __future__ import annotations

import functools
import importlib
import sys
import types
from contextlib import contextmanager
from typing import Optional

import torch


def install_torch_cluster_fps_shim() -> None:
    """Install a lightweight pure-PyTorch CUDA farthest-point-sampling shim if torch_cluster is absent."""
    if "torch_cluster" in sys.modules:
        return
    try:
        importlib.import_module("torch_cluster")
        return
    except ImportError:
        pass

    mod = types.ModuleType("torch_cluster")

    def fps(
        src: torch.Tensor,
        batch: Optional[torch.Tensor] = None,
        ratio: float = 0.25,
        random_start: bool = True,
    ) -> torch.Tensor:
        if batch is None:
            batch = torch.zeros(src.shape[0], dtype=torch.long, device=src.device)

        total_n = int(src.shape[0])
        if total_n == 0:
            return torch.empty(0, dtype=torch.long, device=src.device)

        is_monotonic = total_n <= 1 or bool(torch.all(batch[1:] >= batch[:-1]).item())
        if is_monotonic:
            counts = torch.bincount(batch)
            pos_counts = counts[counts > 0]
            if pos_counts.numel() > 0 and bool(torch.all(pos_counts == pos_counts[0]).item()):
                b_cnt = int(pos_counts.numel())
                n_per = int(pos_counts[0].item())
                if b_cnt * n_per == total_n and int(batch[0].item()) == 0 and int(batch[-1].item()) == b_cnt - 1:
                    k = min(max(1, int(round(n_per * float(ratio)))), n_per)
                    pts = src.float().view(b_cnt, n_per, -1)
                    dim_c = pts.shape[-1]
                    selected = torch.empty((b_cnt, k), dtype=torch.long, device=src.device)
                    if random_start:
                        cur = torch.randint(0, n_per, (b_cnt,), device=src.device, dtype=torch.long)
                    else:
                        cur = torch.zeros(b_cnt, dtype=torch.long, device=src.device)
                    selected[:, 0] = cur
                    dists = torch.full((b_cnt, n_per), float("inf"), device=src.device, dtype=torch.float32)
                    for i in range(1, k):
                        cur_pt = pts.gather(1, cur.view(b_cnt, 1, 1).expand(-1, 1, dim_c))
                        d = torch.sum((pts - cur_pt) ** 2, dim=-1)
                        dists = torch.minimum(dists, d)
                        cur = torch.argmax(dists, dim=1)
                        selected[:, i] = cur
                    offsets = torch.arange(b_cnt, device=src.device, dtype=torch.long).unsqueeze(1) * n_per
                    return (selected + offsets).reshape(-1)

        out_indices = []
        unique_batches = torch.unique(batch, sorted=True)
        for b in unique_batches:
            mask = batch == b
            pts = src[mask]
            idx_global = torch.nonzero(mask, as_tuple=False).squeeze(-1)
            n = pts.shape[0]
            k = max(1, int(round(n * float(ratio))))
            k = min(k, n)
            selected = torch.empty(k, dtype=torch.long, device=src.device)
            cur = int(torch.randint(0, n, (1,), device=src.device).item()) if random_start else 0
            selected[0] = cur
            dists = torch.full((n,), float("inf"), device=src.device, dtype=torch.float32)
            pts_f = pts.float()
            for i in range(1, k):
                d = torch.sum((pts_f - pts_f[cur : cur + 1]) ** 2, dim=-1)
                dists = torch.minimum(dists, d)
                cur = int(torch.argmax(dists).item())
                selected[i] = cur
            out_indices.append(idx_global[selected])
        return torch.cat(out_indices, dim=0)

    mod.fps = fps
    sys.modules["torch_cluster"] = mod


def _resolve_base_transformer(model: torch.nn.Module) -> torch.nn.Module:
    """Unwrap DDP / PEFT PeftModel wrappers to reach the underlying PartCrafterDiTModel."""
    cur = model
    if hasattr(cur, "module"):
        cur = cur.module
    if hasattr(cur, "base_model") and hasattr(cur.base_model, "model"):
        cur = cur.base_model.model
    return cur


class _SlotEmbeddingContext:
    def __init__(self, slot_ids: Optional[torch.Tensor]):
        self.slot_ids = slot_ids
        self.offset = 0

    def consume(self, count: int, device: torch.device) -> Optional[torch.Tensor]:
        if self.slot_ids is None:
            return None
        if self.offset + count > self.slot_ids.numel():
            raise RuntimeError(
                f"slot_ids exhausted: offset={self.offset}, count={count}, total={self.slot_ids.numel()}"
            )
        chunk = self.slot_ids[self.offset : self.offset + count].to(device=device, dtype=torch.long)
        self.offset += count
        return chunk


def patch_partcrafter_slot_embedding(transformer: torch.nn.Module) -> torch.nn.Module:
    """Attach forward + part_embedding pre-hook so attention_kwargs['slot_ids'] drives part_embedding.

    Note: Attach directly to the underlying PartCrafterDiTModel (`base`) even when wrapped in
    PEFT (`PeftModel`) or DDP so both `transformer(...)` and `peft_model.base_model(...)` honor
    `slot_ids` consistently.
    """
    base = _resolve_base_transformer(transformer)
    if getattr(base, "_totalhead_slot_patched", False):
        return transformer

    if not hasattr(base, "part_embedding") or base.part_embedding is None:
        raise ValueError("Target transformer does not define `part_embedding`.")

    base._totalhead_slot_ctx = None  # type: ignore[attr-defined]

    def _part_embed_pre_hook(_mod, args):
        ctx: Optional[_SlotEmbeddingContext] = getattr(base, "_totalhead_slot_ctx", None)
        if ctx is None or not args:
            return args
        idx_tensor = args[0]
        if not torch.is_tensor(idx_tensor):
            return args
        mapped = ctx.consume(int(idx_tensor.numel()), idx_tensor.device)
        if mapped is None:
            return args
        return (mapped,) + tuple(args[1:])

    base.part_embedding.register_forward_pre_hook(_part_embed_pre_hook)

    orig_forward = base.forward

    @functools.wraps(orig_forward)
    def _patched_forward(*args, **kwargs):
        # Extract hidden_states batch size and attention_kwargs regardless of positional/kw calling convention
        hidden_states = kwargs.get("hidden_states", args[0] if len(args) > 0 else None)
        attn_kw = kwargs.get("attention_kwargs", args[4] if len(args) > 4 else None)

        slot_ids = None
        clean_attn_kw = attn_kw
        if isinstance(attn_kw, dict) and "slot_ids" in attn_kw:
            clean_attn_kw = dict(attn_kw)
            slot_ids = clean_attn_kw.pop("slot_ids")
            if "attention_kwargs" in kwargs or len(args) <= 4:
                kwargs["attention_kwargs"] = clean_attn_kw
            else:
                args = tuple(args[:4]) + (clean_attn_kw,) + tuple(args[5:])

        if slot_ids is not None and hidden_states is not None:
            slot_t = torch.as_tensor(slot_ids, dtype=torch.long)
            bs = int(hidden_states.shape[0])
            if slot_t.numel() * 2 == bs:
                # Classifier-free guidance concatenates [uncond, cond] along dim 0
                slot_t = torch.cat([slot_t, slot_t], dim=0)
            elif slot_t.numel() != bs:
                raise ValueError(
                    f"slot_ids length ({slot_t.numel()}) does not match hidden_states batch ({bs}) or bs//2."
                )
            prev_ctx = getattr(base, "_totalhead_slot_ctx", None)
            base._totalhead_slot_ctx = _SlotEmbeddingContext(slot_t)
            try:
                return orig_forward(*args, **kwargs)
            finally:
                base._totalhead_slot_ctx = prev_ctx
        return orig_forward(*args, **kwargs)

    base.forward = _patched_forward  # type: ignore[method-assign]
    base._totalhead_slot_patched = True  # type: ignore[attr-defined]
    return transformer


@contextmanager
def temporary_slot_ids_enabled(model: torch.nn.Module):
    """Ensure model (or PEFT-wrapped model) has slot embedding patch active."""
    patch_partcrafter_slot_embedding(model)
    yield model
