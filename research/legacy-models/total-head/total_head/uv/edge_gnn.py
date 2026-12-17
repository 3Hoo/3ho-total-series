"""Geometric Edge Graph (22-dim) & Artist-Aligned Edge-GNN (~2.5M params) for Post-AR Skin UV Seam Prediction."""

from __future__ import annotations

from collections import deque
from typing import Dict, Optional, Tuple, Union

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

EDGE_FEAT_DIM = 22


def _sigmoid_np(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -30.0, 30.0)))


def build_edge_graph(verts: np.ndarray, faces: np.ndarray, compute_sym: bool = True) -> Dict[str, np.ndarray]:
    """Build undirected edge graph, 22-dim artist-cue features, and topology descriptors.

    Args:
        verts: (V, 3) float32 canonical Skin vertices (+Z up, -Y front, +X left).
        faces: (F, 4) int32 -1-padded quad/tri Skin faces (or (F, 3) tris).
        compute_sym: Whether to compute O(E^2) mirrored edge indices (skip during geometry aug).
    Returns:
        Dict with:
          edges: (E, 2) int32 sorted vertex index pairs (u < v)
          edge_feats: (E, 22) float32 edge descriptors
          adj_src: (A,) int64 source edge indices
          adj_dst: (A,) int64 destination edge indices (undirected incidence through shared vertices)
          num_verts: (1,) int32
          num_faces: (1,) int32
          edge_face_pairs: (E, 2) int32 adjacent face indices (-1 if boundary/non-manifold)
          is_interior_vert: (V,) bool (True if vertex does not touch any open mesh boundary edge)
          sym_edge_idx: (E,) int64 index of nearest X-mirrored edge (-1 if > 0.08 away)
    """
    v = np.asarray(verts, dtype=np.float32)
    f_arr = np.asarray(faces, dtype=np.int32)
    n_v = len(v)
    n_f = len(f_arr)
    if n_v == 0 or n_f == 0:
        return {
            "edges": np.zeros((0, 2), dtype=np.int32),
            "edge_feats": np.zeros((0, EDGE_FEAT_DIM), dtype=np.float32),
            "adj_src": np.zeros((0,), dtype=np.int64),
            "adj_dst": np.zeros((0,), dtype=np.int64),
            "num_verts": np.asarray([n_v], dtype=np.int32),
            "num_faces": np.asarray([n_f], dtype=np.int32),
            "edge_face_pairs": np.zeros((0, 2), dtype=np.int32),
            "is_interior_vert": np.zeros((n_v,), dtype=bool),
            "sym_edge_idx": np.zeros((0,), dtype=np.int64),
        }

    f_nrms = np.zeros((n_f, 3), dtype=np.float32)
    edge_faces: Dict[Tuple[int, int], list[int]] = {}
    vert_adj: list[list[int]] = [[] for _ in range(n_v)]

    for fi, row in enumerate(f_arr):
        vs = [int(x) for x in row if int(x) >= 0]
        k = len(vs)
        if k < 3:
            continue
        pts = v[vs]
        fn = np.cross(pts[1] - pts[0], pts[2] - pts[0]) if k == 3 else np.cross(pts[2] - pts[0], pts[3] - pts[1])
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
            "num_verts": np.asarray([n_v], dtype=np.int32),
            "num_faces": np.asarray([n_f], dtype=np.int32),
            "edge_face_pairs": np.zeros((0, 2), dtype=np.int32),
            "is_interior_vert": np.zeros((n_v,), dtype=bool),
            "sym_edge_idx": np.zeros((0,), dtype=np.int64),
        }

    edges = np.asarray(edges_list, dtype=np.int32)
    u = v[edges[:, 0]]
    w = v[edges[:, 1]]
    mid = 0.5 * (u + w)
    diff = w - u
    elen = np.linalg.norm(diff, axis=1, keepdims=True)
    edir = diff / np.maximum(elen, 1e-8)
    abs_edir = np.abs(edir)

    z_min = float(v[:, 2].min())
    z_span = max(float(v[:, 2].max() - z_min), 1e-6)
    z_norm = ((mid[:, 2] - z_min) / z_span)[:, None]
    radial = np.sqrt(mid[:, 0] ** 2 + mid[:, 1] ** 2)[:, None]

    cos_th = np.ones((n_e, 1), dtype=np.float32)
    sin_th = np.zeros((n_e, 1), dtype=np.float32)
    is_bnd = np.zeros((n_e, 1), dtype=np.float32)
    avg_n = np.zeros((n_e, 3), dtype=np.float32)
    edge_face_pairs = np.full((n_e, 2), -1, dtype=np.int32)
    is_interior_vert = np.ones(n_v, dtype=bool)
    bnd_verts: list[int] = []

    for ei, key in enumerate(edges_list):
        va, vb = key
        vert_adj[va].append(vb)
        vert_adj[vb].append(va)
        flist = edge_faces[key]
        if len(flist) == 1:
            is_bnd[ei, 0] = 1.0
            avg_n[ei] = f_nrms[flist[0]]
            edge_face_pairs[ei, 0] = flist[0]
            if is_interior_vert[va]:
                is_interior_vert[va] = False
                bnd_verts.append(va)
            if is_interior_vert[vb]:
                is_interior_vert[vb] = False
                bnd_verts.append(vb)
        else:
            edge_face_pairs[ei, 0] = flist[0]
            edge_face_pairs[ei, 1] = flist[1]
            n0 = f_nrms[flist[0]]
            n1 = f_nrms[flist[1]]
            c = float(np.clip(np.dot(n0, n1), -1.0, 1.0))
            cos_th[ei, 0] = c
            sin_th[ei, 0] = float(np.sqrt(max(0.0, 1.0 - c * c)))
            sn = n0 + n1
            sn_norm = float(np.linalg.norm(sn))
            avg_n[ei] = (sn / sn_norm) if sn_norm > 1e-8 else n0

    # BFS hop distance from open mesh boundary vertices (neck/eye/mouth rims)
    v_hop = np.full(n_v, 10, dtype=np.int32)
    if bnd_verts:
        q = deque()
        for bv in bnd_verts:
            v_hop[bv] = 0
            q.append(bv)
        while q:
            cur = q.popleft()
            nd = v_hop[cur] + 1
            if nd >= 10:
                continue
            for nb in vert_adj[cur]:
                if nd < v_hop[nb]:
                    v_hop[nb] = nd
                    q.append(nb)
    dist_to_bnd_norm = (np.minimum(v_hop[edges[:, 0]], v_hop[edges[:, 1]]).astype(np.float32) / 10.0)[:, None]

    # Artist spatial priors: hidden nape centerline vs visible front face
    mx, my, mz = mid[:, 0:1], mid[:, 1:2], mid[:, 2:3]
    centerline_back = np.exp(-((mx / 0.045) ** 2)) * _sigmoid_np(my / 0.15)
    front_visibility = (
        _sigmoid_np((-my - 0.25) / 0.12)
        * np.exp(-((mx / 0.42) ** 2))
        * _sigmoid_np((mz + 0.45) / 0.15)
    )
    signed_x = np.tanh(mx / 0.10)

    # Edge-to-edge incidence + loop collinearity & local crease cues
    vert_to_edges: Dict[int, list[int]] = {}
    for ei, (va, vb) in enumerate(edges_list):
        vert_to_edges.setdefault(va, []).append(ei)
        vert_to_edges.setdefault(vb, []).append(ei)

    src_list = []
    dst_list = []
    loop_collinearity = np.zeros((n_e, 1), dtype=np.float32)
    local_crease = np.zeros((n_e, 1), dtype=np.float32)
    sin_flat = sin_th[:, 0]

    for ei, (va, vb) in enumerate(edges_list):
        inc = set(vert_to_edges[va]) | set(vert_to_edges[vb])
        inc.discard(ei)
        if inc:
            nb_idx = np.fromiter(inc, dtype=np.int64)
            dots = np.abs((edir[nb_idx] * edir[ei : ei + 1]).sum(axis=1))
            loop_collinearity[ei, 0] = float(dots.max())
            local_crease[ei, 0] = float(sin_flat[nb_idx].mean())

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

    # Exact X-mirrored nearest edge index (within 0.08 radius)
    if compute_sym:
        mir_mid = mid.copy()
        mir_mid[:, 0] = -mir_mid[:, 0]
        dm_sym = np.linalg.norm(mir_mid[:, None, :] - mid[None, :, :], axis=-1)
        nn_sym = dm_sym.argmin(axis=1)
        sym_edge_idx = np.where(dm_sym[np.arange(n_e), nn_sym] < 0.08, nn_sym, -1).astype(np.int64)
    else:
        sym_edge_idx = np.full(n_e, -1, dtype=np.int64)

    feats = np.concatenate(
        [
            mid,                 # 0..2: (mx, my, mz)
            np.abs(mx),          # 3: |mx| bilateral distance to centerline
            elen,                # 4: edge length
            abs_edir,            # 5..7: |dx|, |dy|, |dz|
            cos_th,              # 8: dihedral cos(theta)
            sin_th,              # 9: dihedral sin(theta)
            is_bnd,              # 10: mesh boundary indicator
            avg_n,               # 11..13: smoothed surface normal
            z_norm,              # 14: normalized height above neck
            radial,              # 15: cylindrical radius from head axis
            centerline_back,     # 16: hidden nape/crown midline score
            front_visibility,    # 17: front-face visibility penalty prior
            dist_to_bnd_norm,    # 18: normalized hop distance to mesh boundary
            loop_collinearity,   # 19: straight quad loop continuation cue
            local_crease,        # 20: neighborhood dihedral crease cue
            signed_x,            # 21: smooth signed lateral position
        ],
        axis=1,
    ).astype(np.float32)

    return {
        "edges": edges,
        "edge_feats": feats,
        "adj_src": adj_src,
        "adj_dst": adj_dst,
        "num_verts": np.asarray([n_v], dtype=np.int32),
        "num_faces": np.asarray([n_f], dtype=np.int32),
        "edge_face_pairs": edge_face_pairs,
        "is_interior_vert": is_interior_vert,
        "sym_edge_idx": sym_edge_idx,
    }


def compute_face_chart_embeddings(
    edge_h: torch.Tensor,
    edge_face_pairs: torch.Tensor,
    num_faces: int,
) -> torch.Tensor:
    """Pool edge chart embeddings onto incident faces and L2-normalize -> (F, C)."""
    dim = edge_h.shape[1]
    z_f = torch.zeros((num_faces, dim), device=edge_h.device, dtype=edge_h.dtype)
    for col in (0, 1):
        f_idx = edge_face_pairs[:, col]
        valid = f_idx >= 0
        if bool(valid.any()):
            z_f.index_add_(0, f_idx[valid].long(), edge_h[valid])
    return F.normalize(z_f, p=2, dim=-1, eps=1e-6)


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
            agg = torch.zeros(x.shape, device=x.device, dtype=msg.dtype)
            deg = torch.zeros((x.shape[0], 1), device=x.device, dtype=msg.dtype)
            agg.index_add_(0, adj_dst, msg)
            ones = torch.ones((len(adj_dst), 1), device=x.device, dtype=msg.dtype)
            deg.index_add_(0, adj_dst, ones)
            agg = (agg / deg.clamp_min(1.0)).to(x.dtype)
        else:
            agg = torch.zeros_like(x)
        h = h + self.drop(self.out_lin(agg))

        y = self.norm2(h)
        h = h + self.drop(self.w_down(F.silu(self.w_gate(y)) * self.w_up(y)))
        return h


class _GlobalEdgeAttnBlock(nn.Module):
    """Global Multi-Head Self-Attention + SwiGLU FFN connecting all edges (head-level loops & symmetry)."""

    def __init__(self, dim: int, n_heads: int = 4, dropout: float = 0.15) -> None:
        super().__init__()
        if dim % n_heads != 0:
            raise ValueError(f"dim ({dim}) must be divisible by n_heads ({n_heads})")
        self.dim = dim
        self.n_heads = n_heads
        self.head_dim = dim // n_heads
        self.dropout = dropout
        self.norm1 = _EdgeRMSNorm(dim)
        self.qkv = nn.Linear(dim, dim * 3, bias=False)
        self.proj = nn.Linear(dim, dim, bias=False)
        self.drop = nn.Dropout(dropout)

        self.norm2 = _EdgeRMSNorm(dim)
        ffn_h = int(dim * 2)
        self.w_gate = nn.Linear(dim, ffn_h, bias=False)
        self.w_up = nn.Linear(dim, ffn_h, bias=False)
        self.w_down = nn.Linear(ffn_h, dim, bias=False)

    def forward(self, h: torch.Tensor) -> torch.Tensor:
        e_cnt, dim = h.shape
        if e_cnt > 0:
            x = self.norm1(h)
            qkv = self.qkv(x).view(1, e_cnt, 3, self.n_heads, self.head_dim).permute(2, 0, 3, 1, 4)
            q, k, v = qkv[0], qkv[1], qkv[2]
            out = F.scaled_dot_product_attention(q, k, v, dropout_p=self.dropout if self.training else 0.0)
            out = out.transpose(1, 2).contiguous().view(e_cnt, dim)
            h = h + self.drop(self.proj(out))
        y = self.norm2(h)
        h = h + self.drop(self.w_down(F.silu(self.w_gate(y)) * self.w_up(y)))
        return h


class UVSeamEdgeGNN(nn.Module):
    """Hybrid Local Edge-GNN + Global Self-Attention predicting Skin UV seam logits and chart embeddings."""

    def __init__(
        self,
        in_dim: int = EDGE_FEAT_DIM,
        dim: int = 160,
        n_layers: int = 6,
        dropout: float = 0.15,
        global_attn_every: int = 3,
        n_heads: int = 4,
    ) -> None:
        super().__init__()
        self.in_dim = in_dim
        self.dim = dim
        self.n_layers = n_layers
        self.dropout = dropout
        self.global_attn_every = global_attn_every
        self.n_heads = n_heads
        self.in_proj = nn.Sequential(
            nn.Linear(in_dim, dim),
            nn.SiLU(),
            nn.Linear(dim, dim),
        )
        self.blocks = nn.ModuleList([_EdgeMPBlock(dim, dropout=dropout) for _ in range(n_layers)])
        self.global_blocks = nn.ModuleDict(
            {
                str(i): _GlobalEdgeAttnBlock(dim, n_heads=n_heads, dropout=dropout)
                for i in range(n_layers)
                if global_attn_every > 0 and (i + 1) % global_attn_every == 0
            }
        )
        self.out_norm = _EdgeRMSNorm(dim)
        self.head = nn.Linear(dim, 1)
        self.chart_proj = nn.Linear(dim, 32)

    def config_dict(self) -> Dict:
        return {
            "in_dim": self.in_dim,
            "dim": self.dim,
            "n_layers": self.n_layers,
            "dropout": self.dropout,
            "global_attn_every": self.global_attn_every,
            "n_heads": self.n_heads,
        }

    def forward(
        self,
        edge_feats: torch.Tensor,
        adj_src: torch.Tensor,
        adj_dst: torch.Tensor,
        edge_face_pairs: Optional[torch.Tensor] = None,
        num_faces: int = 0,
        return_chart_sim: bool = False,
    ) -> Union[torch.Tensor, Tuple[torch.Tensor, torch.Tensor, torch.Tensor]]:
        h = self.in_proj(edge_feats)
        for i, blk in enumerate(self.blocks):
            h = blk(h, adj_src, adj_dst)
            key = str(i)
            if key in self.global_blocks:
                h = self.global_blocks[key](h)
        h_out = self.out_norm(h)
        logits = self.head(h_out).squeeze(-1)
        if not return_chart_sim:
            return logits
        if edge_face_pairs is None or num_faces <= 0:
            raise ValueError("edge_face_pairs and num_faces > 0 required when return_chart_sim=True")
        z_f = compute_face_chart_embeddings(self.chart_proj(h_out), edge_face_pairs, num_faces)
        interior_e = (edge_face_pairs[:, 0] >= 0) & (edge_face_pairs[:, 1] >= 0)
        f0 = edge_face_pairs[interior_e, 0].long()
        f1 = edge_face_pairs[interior_e, 1].long()
        adj_cos = (z_f[f0] * z_f[f1]).sum(dim=-1)
        return logits, adj_cos, interior_e
