"""Geometric Edge Graph & Lightweight Edge-GNN (~1.1M params) for Post-AR Skin UV Seam Prediction."""

from __future__ import annotations

from typing import Dict, Tuple

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

EDGE_FEAT_DIM = 16


def build_edge_graph(verts: np.ndarray, faces: np.ndarray) -> Dict[str, np.ndarray]:
    """Build undirected edge graph, 16-dim geometric features, and vertex-incidence edge adjacency.

    Args:
        verts: (V, 3) float32 canonical Skin vertices (+Z up, -Y front, +X left).
        faces: (F, 4) int32 -1-padded quad/tri Skin faces (or (F, 3) tris).
    Returns:
        Dict with:
          edges: (E, 2) int32 sorted vertex index pairs (u < v)
          edge_feats: (E, 16) float32 geometric edge descriptors
          adj_src: (A,) int64 source edge indices
          adj_dst: (A,) int64 destination edge indices (undirected incidence through shared vertices)
    """
    v = np.asarray(verts, dtype=np.float32)
    f_arr = np.asarray(faces, dtype=np.int32)
    if len(v) == 0 or len(f_arr) == 0:
        return {
            "edges": np.zeros((0, 2), dtype=np.int32),
            "edge_feats": np.zeros((0, EDGE_FEAT_DIM), dtype=np.float32),
            "adj_src": np.zeros((0,), dtype=np.int64),
            "adj_dst": np.zeros((0,), dtype=np.int64),
        }

    # Compute face normals via first 3 valid vertices (or Newell for quads)
    n_f = len(f_arr)
    f_nrms = np.zeros((n_f, 3), dtype=np.float32)
    edge_faces: Dict[Tuple[int, int], list[int]] = {}

    for fi, row in enumerate(f_arr):
        vs = [int(x) for x in row if int(x) >= 0]
        k = len(vs)
        if k < 3:
            continue
        pts = v[vs]
        if k == 3:
            fn = np.cross(pts[1] - pts[0], pts[2] - pts[0])
        else:
            # Diagonal cross product handles slightly non-planar quads smoothly
            fn = np.cross(pts[2] - pts[0], pts[3] - pts[1])
        norm = float(np.linalg.norm(fn))
        if norm > 1e-8:
            f_nrms[fi] = fn / norm
        for ci in range(k):
            a, b = vs[ci], vs[(ci + 1) % k]
            if a == b:
                continue
            key = (a, b) if a < b else (b, a)
            edge_faces.setdefault(key, []).append(fi)

    edges_list = sorted(edge_faces.keys())
    n_e = len(edges_list)
    if n_e == 0:
        return {
            "edges": np.zeros((0, 2), dtype=np.int32),
            "edge_feats": np.zeros((0, EDGE_FEAT_DIM), dtype=np.float32),
            "adj_src": np.zeros((0,), dtype=np.int64),
            "adj_dst": np.zeros((0,), dtype=np.int64),
        }

    edges = np.asarray(edges_list, dtype=np.int32)
    u = v[edges[:, 0]]
    w = v[edges[:, 1]]
    mid = 0.5 * (u + w)
    diff = w - u
    elen = np.linalg.norm(diff, axis=1, keepdims=True)
    edir = diff / np.maximum(elen, 1e-8)
    # Canonicalize edge tangent orientation so flipping u/v yields identical direction features
    abs_edir = np.abs(edir)

    z_min = float(v[:, 2].min())
    z_span = max(float(v[:, 2].max() - z_min), 1e-6)
    z_norm = ((mid[:, 2] - z_min) / z_span)[:, None]
    radial = np.sqrt(mid[:, 0] ** 2 + mid[:, 1] ** 2)[:, None]

    cos_th = np.ones((n_e, 1), dtype=np.float32)
    sin_th = np.zeros((n_e, 1), dtype=np.float32)
    is_bnd = np.zeros((n_e, 1), dtype=np.float32)
    avg_n = np.zeros((n_e, 3), dtype=np.float32)

    for ei, key in enumerate(edges_list):
        flist = edge_faces[key]
        if len(flist) == 1:
            is_bnd[ei, 0] = 1.0
            avg_n[ei] = f_nrms[flist[0]]
        else:
            n0 = f_nrms[flist[0]]
            n1 = f_nrms[flist[1]]
            c = float(np.clip(np.dot(n0, n1), -1.0, 1.0))
            cos_th[ei, 0] = c
            sin_th[ei, 0] = float(np.sqrt(max(0.0, 1.0 - c * c)))
            sn = n0 + n1
            sn_norm = float(np.linalg.norm(sn))
            avg_n[ei] = (sn / sn_norm) if sn_norm > 1e-8 else n0

    feats = np.concatenate(
        [
            mid,                         # 0..2: (mx, my, mz)
            np.abs(mid[:, 0:1]),         # 3: |mx| bilateral distance to centerline
            elen,                        # 4: edge length
            abs_edir,                    # 5..7: |dx|, |dy|, |dz|
            cos_th,                      # 8: dihedral cos(theta)
            sin_th,                      # 9: dihedral sin(theta)
            is_bnd,                      # 10: mesh boundary indicator
            avg_n,                       # 11..13: smoothed surface normal
            z_norm,                      # 14: normalized height above neck
            radial,                      # 15: cylindrical radius from head axis
        ],
        axis=1,
    ).astype(np.float32)

    # Edge-to-edge incidence: edges sharing a vertex interact during message passing
    vert_to_edges: Dict[int, list[int]] = {}
    for ei, (va, vb) in enumerate(edges_list):
        vert_to_edges.setdefault(va, []).append(ei)
        vert_to_edges.setdefault(vb, []).append(ei)

    src_list = []
    dst_list = []
    for inc in vert_to_edges.values():
        k = len(inc)
        if k < 2:
            continue
        for i in range(k):
            ei = inc[i]
            for j in range(k):
                if i != j:
                    src_list.append(inc[j])
                    dst_list.append(ei)

    if not src_list:
        adj_src = np.arange(n_e, dtype=np.int64)
        adj_dst = np.arange(n_e, dtype=np.int64)
    else:
        adj_src = np.asarray(src_list, dtype=np.int64)
        adj_dst = np.asarray(dst_list, dtype=np.int64)

    return {
        "edges": edges,
        "edge_feats": feats,
        "adj_src": adj_src,
        "adj_dst": adj_dst,
    }


class _EdgeRMSNorm(nn.Module):
    def __init__(self, dim: int, eps: float = 1e-6) -> None:
        super().__init__()
        self.weight = nn.Parameter(torch.ones(dim))
        self.eps = eps

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x * torch.rsqrt(x.pow(2).mean(dim=-1, keepdim=True) + self.eps) * self.weight


class _EdgeMPBlock(nn.Module):
    """Residual Gated Edge Message-Passing Block + SwiGLU FFN."""

    def __init__(self, dim: int, dropout: float = 0.05) -> None:
        super().__init__()
        self.norm1 = _EdgeRMSNorm(dim)
        self.msg_lin = nn.Linear(dim * 2, dim, bias=False)
        self.gate_lin = nn.Linear(dim * 2, dim, bias=True)
        self.out_lin = nn.Linear(dim, dim, bias=False)
        self.drop = nn.Dropout(dropout)

        self.norm2 = _EdgeRMSNorm(dim)
        ffn_h = int(dim * 2)
        self.w_gate = nn.Linear(dim, ffn_h, bias=False)
        self.w_up = nn.Linear(dim, ffn_h, bias=False)
        self.w_down = nn.Linear(ffn_h, dim, bias=False)

    def forward(self, h: torch.Tensor, adj_src: torch.Tensor, adj_dst: torch.Tensor) -> torch.Tensor:
        x = self.norm1(h)
        if len(adj_src) > 0:
            src_feat = x[adj_src]
            dst_feat = x[adj_dst]
            pair = torch.cat([dst_feat, src_feat - dst_feat], dim=-1)
            msg = torch.sigmoid(self.gate_lin(pair)) * self.msg_lin(pair)
            agg = torch.zeros_like(x)
            deg = torch.zeros((x.shape[0], 1), device=x.device, dtype=x.dtype)
            agg.index_add_(0, adj_dst, msg)
            ones = torch.ones((len(adj_dst), 1), device=x.device, dtype=x.dtype)
            deg.index_add_(0, adj_dst, ones)
            agg = agg / deg.clamp_min(1.0)
        else:
            agg = torch.zeros_like(x)
        h = h + self.drop(self.out_lin(agg))

        y = self.norm2(h)
        h = h + self.drop(self.w_down(F.silu(self.w_gate(y)) * self.w_up(y)))
        return h


class UVSeamEdgeGNN(nn.Module):
    """Lightweight (~1.1M param) Edge Graph Neural Network predicting binary Skin UV seam probabilities."""

    def __init__(self, in_dim: int = EDGE_FEAT_DIM, dim: int = 192, n_layers: int = 6, dropout: float = 0.05) -> None:
        super().__init__()
        self.in_dim = in_dim
        self.dim = dim
        self.n_layers = n_layers
        self.dropout = dropout
        self.in_proj = nn.Sequential(
            nn.Linear(in_dim, dim),
            nn.SiLU(),
            nn.Linear(dim, dim),
        )
        self.blocks = nn.ModuleList([_EdgeMPBlock(dim, dropout=dropout) for _ in range(n_layers)])
        self.out_norm = _EdgeRMSNorm(dim)
        self.head = nn.Linear(dim, 1)

    def config_dict(self) -> Dict:
        return {
            "in_dim": self.in_dim,
            "dim": self.dim,
            "n_layers": self.n_layers,
            "dropout": self.dropout,
        }

    def forward(self, edge_feats: torch.Tensor, adj_src: torch.Tensor, adj_dst: torch.Tensor) -> torch.Tensor:
        h = self.in_proj(edge_feats)
        for blk in self.blocks:
            h = blk(h, adj_src, adj_dst)
        return self.head(self.out_norm(h)).squeeze(-1)
