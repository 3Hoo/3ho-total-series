"""Normal-Aware multi-scale Neural Retopology models for local (5070 Ti) and remote (6000 Ada) GPUs."""

from __future__ import annotations

from typing import Literal

import torch
import torch.nn as nn
import torch.nn.functional as F

PRESET_CONFIGS: dict[str, dict] = {
    "lite": {
        "c1": 64,
        "c2": 128,
        "c3": 256,
        "fuse_dim": 256,
        "head_hidden": 128,
        "k_local": 16,
        "k_wide": 32,
        "normal_lambda": 0.35,
        "visual_dim": 0,
    },
    "pro_6000ada": {
        "c1": 128,
        "c2": 256,
        "c3": 512,
        "fuse_dim": 512,
        "head_hidden": 256,
        "k_local": 20,
        "k_wide": 40,
        "normal_lambda": 0.35,
        "visual_dim": 256,
    },
}


class EdgeConvBlock(nn.Module):
    """Residual EdgeConv block operating on precomputed Normal-Aware kNN indices."""

    def __init__(self, in_ch: int, out_ch: int):
        super().__init__()
        self.mlp = nn.Sequential(
            nn.Conv2d(in_ch * 2, out_ch, kernel_size=1, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.GELU(),
            nn.Conv2d(out_ch, out_ch, kernel_size=1, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.GELU(),
        )
        self.proj = nn.Conv1d(in_ch, out_ch, kernel_size=1, bias=False) if in_ch != out_ch else nn.Identity()

    def forward(self, x: torch.Tensor, nn_idx: torch.Tensor) -> torch.Tensor:
        b, c, n = x.shape
        k = nn_idx.shape[-1]
        x_t = x.transpose(1, 2).contiguous()
        flat_idx = nn_idx.reshape(b, n * k)
        batch_off = (torch.arange(b, device=x.device) * n).view(b, 1)
        nbrs = x_t.reshape(b * n, c)[(flat_idx + batch_off).reshape(-1)].view(b, n, k, c)
        center = x_t.unsqueeze(2).expand(-1, -1, k, -1)
        edge = torch.cat([center, nbrs - center], dim=-1).permute(0, 3, 1, 2).contiguous()
        return self.mlp(edge).max(dim=-1).values + self.proj(x)


class MultiViewDINOv2Fusion(nn.Module):
    """Optional multi-view 2D DINOv2 (ViT-B/14) feature projector for 48GB RTX 6000 Ada training."""

    def __init__(self, dino_dim: int = 768, out_dim: int = 256):
        super().__init__()
        self.proj = nn.Sequential(
            nn.Conv1d(dino_dim, out_dim, kernel_size=1, bias=False),
            nn.BatchNorm1d(out_dim),
            nn.GELU(),
        )

    def forward(self, vis_feats: torch.Tensor) -> torch.Tensor:
        """Project `(B, N, dino_dim)` or `(B, dino_dim, N)` aggregated multi-view DINOv2 features."""
        if vis_feats.dim() != 3:
            raise ValueError(f"Expected 3D vis_feats tensor, got shape {tuple(vis_feats.shape)}")
        x = vis_feats.transpose(1, 2).contiguous() if vis_feats.shape[-1] != self.proj[0].in_channels else vis_feats
        if vis_feats.shape[1] != self.proj[0].in_channels:
            x = vis_feats.transpose(1, 2).contiguous()
        else:
            x = vis_feats
        return self.proj(x)


class UnifiedRetopoNet(nn.Module):
    """Multi-task Normal-Aware retopology predictor (4-RoSy, density, hard-edge, loop-cue)."""

    def __init__(
        self,
        in_ch: int = 12,
        preset: Literal["lite", "pro_6000ada"] = "lite",
        use_multiview_dino: bool = False,
        dino_dim: int = 768,
    ):
        super().__init__()
        if preset not in PRESET_CONFIGS:
            raise ValueError(f"Unknown preset '{preset}', expected one of {list(PRESET_CONFIGS)}")
        cfg = PRESET_CONFIGS[preset]
        self.preset = preset
        self.k_local = cfg["k_local"]
        self.k_wide = cfg["k_wide"]
        self.normal_lambda = cfg["normal_lambda"]

        c1, c2, c3 = cfg["c1"], cfg["c2"], cfg["c3"]
        self.ec1 = EdgeConvBlock(in_ch, c1)
        self.ec2 = EdgeConvBlock(c1, c2)
        self.ec3 = EdgeConvBlock(c2, c3)

        self.visual_fusion = MultiViewDINOv2Fusion(dino_dim=dino_dim, out_dim=cfg["visual_dim"]) if (
            use_multiview_dino and cfg["visual_dim"] > 0
        ) else None

        vis_ch = cfg["visual_dim"] if self.visual_fusion is not None else 0
        fuse_in = c1 + c2 + c3 + c3 * 2 + vis_ch
        fuse_dim = cfg["fuse_dim"]
        hh = cfg["head_hidden"]

        self.fuse = nn.Sequential(
            nn.Conv1d(fuse_in, fuse_dim, 1, bias=False),
            nn.BatchNorm1d(fuse_dim),
            nn.GELU(),
            nn.Dropout(0.1),
            nn.Conv1d(fuse_dim, hh, 1, bias=False),
            nn.BatchNorm1d(hh),
            nn.GELU(),
        )
        self.rosy_head = nn.Sequential(nn.Conv1d(hh, hh // 2, 1), nn.GELU(), nn.Conv1d(hh // 2, 2, 1))
        self.density_head = nn.Sequential(nn.Conv1d(hh, hh // 2, 1), nn.GELU(), nn.Conv1d(hh // 2, 1, 1))
        self.hard_edge_head = nn.Sequential(nn.Conv1d(hh, hh // 2, 1), nn.GELU(), nn.Conv1d(hh // 2, 1, 1))
        self.loop_cue_head = nn.Sequential(nn.Conv1d(hh, hh // 2, 1), nn.GELU(), nn.Conv1d(hh // 2, 1, 1))

    def forward(
        self,
        xyz: torch.Tensor,
        normals: torch.Tensor,
        feats: torch.Tensor,
        vis_feats: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        n_pts = xyz.shape[1]
        k_wide = min(self.k_wide, max(1, n_pts - 1))
        k_loc = min(self.k_local, k_wide)
        with torch.no_grad():
            d_xyz = torch.cdist(xyz.float(), xyz.float())
            ndot = torch.bmm(normals.float(), normals.float().transpose(1, 2)).clamp(-1.0, 1.0)
            d_eff = d_xyz + self.normal_lambda * (1.0 - ndot)
            idx_all = torch.topk(d_eff, k=k_wide + 1, dim=-1, largest=False).indices[:, :, 1:]
            idx_loc = idx_all[:, :, :k_loc]
            idx_wide = idx_all[:, :, ::2]

        x = feats.transpose(1, 2).contiguous()
        f1 = self.ec1(x, idx_loc)
        f2 = self.ec2(f1, idx_loc)
        f3 = self.ec3(f2, idx_wide)

        g_max = f3.max(dim=-1, keepdim=True).values
        g_avg = f3.mean(dim=-1, keepdim=True)
        parts = [f1, f2, f3, torch.cat([g_max, g_avg], dim=1).expand(-1, -1, n_pts)]
        if self.visual_fusion is not None:
            if vis_feats is None:
                raise ValueError("Model configured with use_multiview_dino=True requires vis_feats")
            parts.append(self.visual_fusion(vis_feats))

        h = self.fuse(torch.cat(parts, dim=1))
        rosy = F.normalize(self.rosy_head(h), dim=1, eps=1e-6)
        dens = torch.sigmoid(self.density_head(h)).squeeze(1)
        hard_logits = self.hard_edge_head(h).squeeze(1)
        loop_logits = self.loop_cue_head(h).squeeze(1)
        return rosy, dens, hard_logits, loop_logits
