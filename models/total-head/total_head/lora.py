"""Lightweight LoRA adapters for TotalHead style specialization."""

from __future__ import annotations

import math
from typing import Dict, Iterable, Tuple

import torch
from torch import nn
from torch.nn import functional as F


class LoRALinear(nn.Module):
    """Wraps an nn.Linear layer with optional low-rank adapter (W + (alpha/r) * B @ A)."""

    def __init__(self, base: nn.Linear, rank: int = 0, alpha: float = 16.0, dropout: float = 0.0) -> None:
        super().__init__()
        self.base = base
        self.rank = int(rank)
        self.alpha = float(alpha)
        self.drop = nn.Dropout(dropout) if dropout > 0.0 else nn.Identity()

        if self.rank > 0:
            self.lora_a = nn.Parameter(torch.empty(self.rank, base.in_features))
            self.lora_b = nn.Parameter(torch.zeros(base.out_features, self.rank))
            nn.init.kaiming_uniform_(self.lora_a, a=math.sqrt(5))
            self.scaling = self.alpha / float(self.rank)
        else:
            self.register_parameter("lora_a", None)
            self.register_parameter("lora_b", None)
            self.scaling = 0.0

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out = self.base(x)
        if self.rank > 0 and self.lora_a is not None and self.lora_b is not None:
            delta = F.linear(F.linear(self.drop(x), self.lora_a), self.lora_b) * self.scaling
            out = out + delta
        return out

    @torch.no_grad()
    def merge_into_base(self) -> nn.Linear:
        """Fold LoRA weights directly into base.weight for zero-overhead inference."""
        if self.rank > 0 and self.lora_a is not None and self.lora_b is not None:
            self.base.weight.add_((self.lora_b @ self.lora_a) * self.scaling)
            self.lora_a.zero_()
            self.lora_b.zero_()
        return self.base


def inject_lora(module: nn.Module, rank: int = 16, alpha: float = 16.0, target_names: Tuple[str, ...] = ()) -> int:
    """Replace Linear layers (optionally filtered by name substring) with LoRALinear wrappers."""
    replaced = 0
    for name, child in list(module.named_children()):
        if isinstance(child, LoRALinear):
            continue
        if isinstance(child, nn.Linear) and (not target_names or any(t in name for t in target_names)):
            setattr(module, name, LoRALinear(child, rank=rank, alpha=alpha))
            replaced += 1
        else:
            replaced += inject_lora(child, rank=rank, alpha=alpha, target_names=target_names)
    return replaced


def freeze_non_lora(model: nn.Module) -> Tuple[int, int]:
    """Freeze all non-LoRA parameters; return (trainable_params, total_params)."""
    trainable = 0
    total = 0
    for name, p in model.named_parameters():
        total += p.numel()
        if "lora_a" in name or "lora_b" in name:
            p.requires_grad_(True)
            trainable += p.numel()
        else:
            p.requires_grad_(False)
    return trainable, total


def extract_lora_state(model: nn.Module) -> Dict[str, torch.Tensor]:
    """Return state dict containing only LoRA parameters."""
    return {k: v.detach().cpu() for k, v in model.state_dict().items() if "lora_a" in k or "lora_b" in k}


def merge_all_lora(model: nn.Module) -> None:
    """Merge every LoRALinear in-place so base forward equals merged output."""
    for m in model.modules():
        if isinstance(m, LoRALinear):
            m.merge_into_base()
