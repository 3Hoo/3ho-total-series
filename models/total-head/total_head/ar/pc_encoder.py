"""3DShape2VecSet-style Point Cloud (+Normal) Encoder for TotalHead-AR."""

from __future__ import annotations

import math

import torch
from torch import nn
from torch.nn import functional as F


class RMSNorm(nn.Module):
    def __init__(self, dim: int, eps: float = 1e-6) -> None:
        super().__init__()
        self.weight = nn.Parameter(torch.ones(dim))
        self.eps = eps

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        norm = x.float().pow(2).mean(dim=-1, keepdim=True).add(self.eps).rsqrt()
        return (x.float() * norm).to(x.dtype) * self.weight


class SwiGLU(nn.Module):
    def __init__(self, dim: int, hidden_dim: int) -> None:
        super().__init__()
        self.w12 = nn.Linear(dim, hidden_dim * 2, bias=False)
        self.w3 = nn.Linear(hidden_dim, dim, bias=False)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x1, x2 = self.w12(x).chunk(2, dim=-1)
        return self.w3(F.silu(x1) * x2)


class VecSetCrossSelfBlock(nn.Module):
    def __init__(self, dim: int, num_heads: int, cross: bool = False) -> None:
        super().__init__()
        self.cross = cross
        self.num_heads = num_heads
        self.head_dim = dim // num_heads
        self.q_norm = RMSNorm(dim)
        if cross:
            self.kv_norm = RMSNorm(dim)
        self.q_proj = nn.Linear(dim, dim, bias=False)
        self.k_proj = nn.Linear(dim, dim, bias=False)
        self.v_proj = nn.Linear(dim, dim, bias=False)
        self.o_proj = nn.Linear(dim, dim, bias=False)
        self.ffn_norm = RMSNorm(dim)
        self.ffn = SwiGLU(dim, int(dim * 8 / 3))

    def forward(self, q_in: torch.Tensor, kv_in: torch.Tensor | None = None) -> torch.Tensor:
        B, Lq, D = q_in.shape
        q_n = self.q_norm(q_in)
        kv_n = self.kv_norm(kv_in) if (self.cross and kv_in is not None) else q_n
        Lk = kv_n.shape[1]
        q = self.q_proj(q_n).view(B, Lq, self.num_heads, self.head_dim).transpose(1, 2)
        k = self.k_proj(kv_n).view(B, Lk, self.num_heads, self.head_dim).transpose(1, 2)
        v = self.v_proj(kv_n).view(B, Lk, self.num_heads, self.head_dim).transpose(1, 2)
        out = F.scaled_dot_product_attention(q, k, v).transpose(1, 2).contiguous().view(B, Lq, D)
        h = q_in + self.o_proj(out)
        return h + self.ffn(self.ffn_norm(h))


def fourier_pos_enc(xyz: torch.Tensor, num_bands: int = 6) -> torch.Tensor:
    freqs = (2.0 ** torch.arange(num_bands, device=xyz.device, dtype=xyz.dtype)) * math.pi
    scaled = xyz[..., None] * freqs
    return torch.cat([xyz, scaled.sin().flatten(-2), scaled.cos().flatten(-2)], dim=-1)


@torch.no_grad()
def farthest_point_sample(xyz: torch.Tensor, n_sample: int) -> torch.Tensor:
    """Farthest point sampling in pure PyTorch. xyz: (B, N, 3) -> indices: (B, n_sample) int64."""
    B, N, _ = xyz.shape
    n_sample = min(n_sample, N)
    dev = xyz.device
    centroids = torch.zeros(B, n_sample, dtype=torch.long, device=dev)
    distances = torch.full((B, N), 1e10, dtype=torch.float32, device=dev)
    # Deterministic start from lowest-Z front-most point or index 0
    farthest = torch.zeros(B, dtype=torch.long, device=dev)
    b_idx = torch.arange(B, device=dev)
    xyz_f = xyz.float()
    for i in range(n_sample):
        centroids[:, i] = farthest
        c_xyz = xyz_f[b_idx, farthest, :][:, None, :]  # (B, 1, 3)
        dist = (xyz_f - c_xyz).pow(2).sum(dim=-1)
        mask = dist < distances
        distances[mask] = dist[mask]
        farthest = distances.argmax(dim=-1)
    return centroids


class VecSetPointEncoder(nn.Module):
    """Encodes unordered point cloud + normals (B, N, 6) into fixed conditioning tokens (B, M+1, d_model)."""

    def __init__(self, d_model: int = 512, num_latents: int = 256, num_heads: int = 8, self_layers: int = 4) -> None:
        super().__init__()
        self.num_latents = num_latents
        in_dim = 3 + 6 * 6 + 3  # fourier(xyz, 6) + normal = 42
        self.point_mlp = nn.Sequential(
            nn.Linear(in_dim, d_model),
            nn.GELU(),
            nn.Linear(d_model, d_model),
        )
        self.query_cross = VecSetCrossSelfBlock(d_model, num_heads=num_heads, cross=True)
        self.cls_token = nn.Parameter(torch.randn(1, 1, d_model) * 0.02)
        self.self_blocks = nn.ModuleList(
            [VecSetCrossSelfBlock(d_model, num_heads=num_heads, cross=False) for _ in range(self_layers)]
        )
        self.out_norm = RMSNorm(d_model)

    def forward(self, pts_nrms: torch.Tensor) -> torch.Tensor:
        """pts_nrms: (B, N, 6) -> (B, num_latents + 1, d_model)."""
        B = pts_nrms.shape[0]
        xyz = pts_nrms[..., :3]
        nrms = pts_nrms[..., 3:6]
        feat = self.point_mlp(torch.cat([fourier_pos_enc(xyz, num_bands=6), nrms], dim=-1))

        fps_idx = farthest_point_sample(xyz, self.num_latents)
        queries = feat.gather(1, fps_idx[..., None].expand(-1, -1, feat.shape[-1]))
        latents = self.query_cross(queries, feat)
        tokens = torch.cat([self.cls_token.expand(B, -1, -1).to(latents.dtype), latents], dim=1)
        for blk in self.self_blocks:
            tokens = blk(tokens)
        return self.out_norm(tokens)
