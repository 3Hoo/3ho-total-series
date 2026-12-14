"""Stage 1B Part Segmentation Face-GNN (5-class: Skin, Eye_L, Eye_R, Brow_Lash, Oral) with Presence Gating."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import torch
from scipy.spatial import cKDTree
from torch import nn
from torch.nn import functional as F

from total_head.contracts import PART_LABELS, fit_canonical_box
from total_head.uv.edge_gnn import _EdgeMPBlock, _EdgeRMSNorm, _GlobalEdgeAttnBlock

FACE_FEAT_DIM = 24
NUM_HEAD_PARTS = 5  # 0: skin, 1: eye_left, 2: eye_right, 3: brow_lash, 4: oral


def _sigmoid_np(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -30.0, 30.0)))


def build_face_graph(
    verts: np.ndarray,
    faces: np.ndarray,
    compute_sym: bool = True,
) -> Dict[str, np.ndarray]:
    """Build dual face adjacency graph and 24-dim geometric + relief + component descriptors.

    Args:
        verts: (V, 3) canonical vertices (+Z up, -Y front, +X anatomical left).
        faces: (F, 3|4) -1-padded face indices.
        compute_sym: Whether to compute X-mirrored nearest face index via KD-tree.
    """
    v = np.asarray(verts, dtype=np.float32)
    f_arr = np.asarray(faces, dtype=np.int32)
    n_v = len(v)
    n_f = len(f_arr)
    if n_v == 0 or n_f == 0:
        return {
            "face_feats": np.zeros((0, FACE_FEAT_DIM), dtype=np.float32),
            "adj_src": np.zeros((0,), dtype=np.int64),
            "adj_dst": np.zeros((0,), dtype=np.int64),
            "centroids": np.zeros((0, 3), dtype=np.float32),
            "sym_face_idx": np.zeros((0,), dtype=np.int64),
            "comp_ids": np.zeros((0,), dtype=np.int32),
            "num_faces": np.asarray([0], dtype=np.int32),
        }

    centroids = np.zeros((n_f, 3), dtype=np.float32)
    f_nrms = np.zeros((n_f, 3), dtype=np.float32)
    f_areas = np.zeros((n_f,), dtype=np.float32)
    edge_faces: Dict[Tuple[int, int], List[int]] = {}

    for fi, row in enumerate(f_arr):
        vs = [int(x) for x in row if int(x) >= 0]
        k = len(vs)
        if k < 3:
            continue
        pts = v[vs]
        centroids[fi] = pts.mean(axis=0)
        fn = np.cross(pts[1] - pts[0], pts[2] - pts[0]) if k == 3 else np.cross(pts[2] - pts[0], pts[3] - pts[1])
        norm = float(np.linalg.norm(fn))
        if norm > 1e-8:
            f_nrms[fi] = fn / norm
        if k == 3:
            f_areas[fi] = 0.5 * norm
        else:
            f_areas[fi] = 0.5 * (
                float(np.linalg.norm(np.cross(pts[1] - pts[0], pts[2] - pts[0])))
                + float(np.linalg.norm(np.cross(pts[2] - pts[0], pts[3] - pts[0])))
            )
        for ci in range(k):
            a, b = vs[ci], vs[(ci + 1) % k]
            if a == b:
                continue
            key = (a, b) if a < b else (b, a)
            edge_faces.setdefault(key, []).append(fi)

    adj_src_l: List[int] = []
    adj_dst_l: List[int] = []
    f_adj_lists: List[List[int]] = [[] for _ in range(n_f)]
    f_dih_sum = np.zeros((n_f,), dtype=np.float32)
    f_dih_cnt = np.zeros((n_f,), dtype=np.int32)
    f_dih_max = np.zeros((n_f,), dtype=np.float32)
    is_bnd_face = np.zeros((n_f,), dtype=np.float32)

    for flist in edge_faces.values():
        if len(flist) == 1:
            is_bnd_face[flist[0]] = 1.0
        elif len(flist) >= 2:
            for i in range(len(flist)):
                fa = flist[i]
                for j in range(i + 1, len(flist)):
                    fb = flist[j]
                    adj_src_l.extend((fa, fb))
                    adj_dst_l.extend((fb, fa))
                    f_adj_lists[fa].append(fb)
                    f_adj_lists[fb].append(fa)
                    cos_t = float(np.clip(np.dot(f_nrms[fa], f_nrms[fb]), -1.0, 1.0))
                    ang = float(np.arccos(cos_t))
                    f_dih_sum[fa] += ang
                    f_dih_sum[fb] += ang
                    f_dih_cnt[fa] += 1
                    f_dih_cnt[fb] += 1
                    if ang > f_dih_max[fa]:
                        f_dih_max[fa] = ang
                    if ang > f_dih_max[fb]:
                        f_dih_max[fb] = ang

    # Connected components & component bounding boxes
    comp_ids = np.full((n_f,), -1, dtype=np.int32)
    comp_sizes: List[int] = []
    comp_extents: List[np.ndarray] = []
    for fi in range(n_f):
        if comp_ids[fi] >= 0:
            continue
        cid = len(comp_sizes)
        members: List[int] = []
        q = deque([fi])
        comp_ids[fi] = cid
        while q:
            cur = q.popleft()
            members.append(cur)
            for nb in f_adj_lists[cur]:
                if comp_ids[nb] < 0:
                    comp_ids[nb] = cid
                    q.append(nb)
        comp_sizes.append(len(members))
        pts_c = centroids[members]
        comp_extents.append((pts_c.max(axis=0) - pts_c.min(axis=0)).astype(np.float32))

    comp_size_arr = np.asarray(comp_sizes, dtype=np.float32)
    comp_ext_arr = np.asarray(comp_extents, dtype=np.float32) if comp_extents else np.zeros((1, 3), dtype=np.float32)

    # Local 1-ring centroid offset (protruding lashes/brows/nose vs recessed sockets)
    ring_offset = np.zeros((n_f, 3), dtype=np.float32)
    if adj_src_l:
        src_np = np.asarray(adj_src_l, dtype=np.int64)
        dst_np = np.asarray(adj_dst_l, dtype=np.int64)
        nb_sum = np.zeros((n_f, 3), dtype=np.float32)
        nb_cnt = np.zeros((n_f, 1), dtype=np.float32)
        np.add.at(nb_sum, dst_np, centroids[src_np])
        np.add.at(nb_cnt, dst_np, 1.0)
        has_nb = nb_cnt[:, 0] > 0
        nb_mean = nb_sum[has_nb] / nb_cnt[has_nb]
        ring_offset[has_nb] = np.clip((centroids[has_nb] - nb_mean) * 10.0, -2.0, 2.0)

    z_min = float(v[:, 2].min())
    z_span = max(float(v[:, 2].max() - z_min), 1e-6)
    cx, cy, cz = centroids[:, 0:1], centroids[:, 1:2], centroids[:, 2:3]
    nx, ny, nz = f_nrms[:, 0:1], f_nrms[:, 1:2], f_nrms[:, 2:3]
    radial = np.sqrt(cx**2 + cy**2)
    z_norm = (cz - z_min) / z_span
    log_area = (np.log1p(np.maximum(f_areas, 0.0) * 1e4) * 0.1)[:, None]
    mean_dih = (f_dih_sum / np.maximum(f_dih_cnt, 1) / np.pi)[:, None]
    max_dih = (f_dih_max / np.pi)[:, None]
    front_vis = _sigmoid_np(-4.0 * (ny + 0.20)) * _sigmoid_np(-4.0 * (cy + 0.15))
    azimuth = np.arctan2(cx, -cy) / np.pi
    elevation = cz
    comp_ratio = (np.log1p(comp_size_arr[comp_ids]) / max(np.log1p(float(n_f)), 1e-6))[:, None]
    comp_ext = comp_ext_arr[comp_ids]

    feats = np.concatenate(
        [
            centroids,                   # 0..2: cx, cy, cz
            np.abs(cx),                  # 3: |cx|
            radial,                      # 4: radial
            z_norm,                      # 5: z_norm
            f_nrms,                      # 6..8: nx, ny, nz
            np.abs(nx),                  # 9: |nx|
            log_area,                    # 10: log_area
            mean_dih,                    # 11: mean_dihedral/pi
            max_dih,                     # 12: max_dihedral/pi
            is_bnd_face[:, None],        # 13: is_boundary_face
            front_vis,                   # 14: front_visibility
            azimuth,                     # 15: azimuth/pi
            elevation,                   # 16: elevation
            ring_offset,                 # 17..19: 1-ring relief offset dx,dy,dz
            comp_ratio,                  # 20: comp_ratio
            comp_ext,                    # 21..23: comp_bbox_extent
        ],
        axis=1,
    ).astype(np.float32)

    if compute_sym and n_f > 0:
        mir = centroids.copy()
        mir[:, 0] = -mir[:, 0]
        dists, nn = cKDTree(centroids).query(mir, k=1)
        sym_idx = np.where(dists < 0.08, nn, -1).astype(np.int64)
    else:
        sym_idx = np.full((n_f,), -1, dtype=np.int64)

    return {
        "face_feats": feats,
        "adj_src": np.asarray(adj_src_l, dtype=np.int64),
        "adj_dst": np.asarray(adj_dst_l, dtype=np.int64),
        "centroids": centroids.astype(np.float32),
        "sym_face_idx": sym_idx,
        "comp_ids": comp_ids,
        "num_faces": np.asarray([n_f], dtype=np.int32),
    }


class PartSegGNN(nn.Module):
    """Hybrid Dual Face-GNN + Global Multi-Head Self-Attention for 5-part Head Segmentation."""

    def __init__(
        self,
        in_dim: int = FACE_FEAT_DIM,
        dim: int = 128,
        n_layers: int = 6,
        n_classes: int = NUM_HEAD_PARTS,
        dropout: float = 0.12,
        global_attn_every: int = 3,
        n_heads: int = 4,
    ) -> None:
        super().__init__()
        self.in_dim = in_dim
        self.dim = dim
        self.n_layers = n_layers
        self.n_classes = n_classes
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
        self.head = nn.Linear(dim, n_classes)

    def config_dict(self) -> Dict:
        return {
            "in_dim": self.in_dim,
            "dim": self.dim,
            "n_layers": self.n_layers,
            "n_classes": self.n_classes,
            "dropout": self.dropout,
            "global_attn_every": self.global_attn_every,
            "n_heads": self.n_heads,
        }

    def forward(
        self,
        face_feats: torch.Tensor,
        adj_src: torch.Tensor,
        adj_dst: torch.Tensor,
    ) -> torch.Tensor:
        h = self.in_proj(face_feats)
        for i, blk in enumerate(self.blocks):
            h = blk(h, adj_src, adj_dst)
            key = str(i)
            if key in self.global_blocks:
                h = self.global_blocks[key](h)
        return self.head(self.out_norm(h))


def predict_head_parts(
    ckpt_path: Path,
    verts: np.ndarray,
    faces: np.ndarray,
    min_cluster_faces: int = 15,
    min_mean_prob: float = 0.62,
    smooth_alpha: float = 0.35,
) -> Dict:
    """Predict per-face part IDs (0..4) with bilateral symmetry fusion and Presence Gating.

    Secondary parts (1=eye_left, 2=eye_right, 3=brow_lash, 4=oral) are emitted only if
    present cleanly (cluster >= min_cluster_faces & mean prob >= min_mean_prob); otherwise
    faces fall back to Skin (0) so missing parts are cleanly omitted.
    """
    n_f = len(faces)
    if n_f == 0 or len(verts) == 0:
        return {
            "face_parts": np.zeros((0,), dtype=np.uint8),
            "probs": np.zeros((0, NUM_HEAD_PARTS), dtype=np.float32),
            "present_parts": [],
        }

    box = fit_canonical_box(verts, margin=1.05)
    v_canon = box.to_canonical(verts).astype(np.float32)
    g = build_face_graph(v_canon, faces, compute_sym=True)

    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ck = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    net = PartSegGNN(**ck["config"]).to(dev).eval()
    net.load_state_dict(ck["model"])

    with torch.no_grad():
        logits = net(
            torch.from_numpy(g["face_feats"]).to(dev),
            torch.from_numpy(g["adj_src"]).to(dev),
            torch.from_numpy(g["adj_dst"]).to(dev),
        )
        probs_t = torch.softmax(logits.float(), dim=-1)

    probs = probs_t.cpu().numpy()

    # Bilateral X-symmetry probability blending (swap Eye_L(1) <-> Eye_R(2) across X=0)
    sym_idx = g["sym_face_idx"]
    valid_sym = sym_idx >= 0
    if float(valid_sym.mean()) > 0.75:
        p_mir = probs[np.maximum(sym_idx, 0)].copy()
        p_mir_swapped = p_mir.copy()
        p_mir_swapped[:, 1] = p_mir[:, 2]
        p_mir_swapped[:, 2] = p_mir[:, 1]
        probs = np.where(valid_sym[:, None], 0.65 * probs + 0.35 * p_mir_swapped, probs)

    # 1-pass graph neighborhood smoothing across adjacent faces
    asrc, adst = g["adj_src"], g["adj_dst"]
    if len(asrc) > 0 and smooth_alpha > 0.0:
        nb_sum = np.zeros_like(probs)
        nb_cnt = np.zeros((n_f, 1), dtype=np.float32)
        np.add.at(nb_sum, adst, probs[asrc])
        np.add.at(nb_cnt, adst, 1.0)
        has_nb = nb_cnt[:, 0] > 0
        probs[has_nb] = (1.0 - smooth_alpha) * probs[has_nb] + smooth_alpha * (nb_sum[has_nb] / nb_cnt[has_nb])

    pred = np.argmax(probs, axis=1).astype(np.uint8)

    # Enforce anatomical X-side consistency for eyes (+X = anatomical left -> Eye_L=1, -X -> Eye_R=2)
    cx = g["centroids"][:, 0]
    eye_mask = (pred == 1) | (pred == 2)
    pred[eye_mask & (cx >= 0.0)] = 1
    pred[eye_mask & (cx < 0.0)] = 2

    # Build adjacency lookup for presence gating on each secondary class
    f_adj: List[List[int]] = [[] for _ in range(n_f)]
    for s, d in zip(asrc.tolist(), adst.tolist()):
        f_adj[s].append(d)

    present_parts: List[str] = ["skin"]
    for cid in (1, 2, 3, 4):
        cmask = pred == cid
        if int(cmask.sum()) < min_cluster_faces:
            pred[cmask] = 0
            continue
        vis = np.zeros(n_f, dtype=bool)
        kept_faces = 0
        for fi in np.flatnonzero(cmask):
            if vis[fi]:
                continue
            comp: List[int] = []
            q = deque([int(fi)])
            vis[fi] = True
            while q:
                u = q.popleft()
                comp.append(u)
                for nb in f_adj[u]:
                    if cmask[nb] and not vis[nb]:
                        vis[nb] = True
                        q.append(nb)
            mean_p = float(probs[comp, cid].mean())
            if len(comp) >= min_cluster_faces and mean_p >= min_mean_prob:
                kept_faces += len(comp)
            else:
                pred[comp] = 0
        if kept_faces >= min_cluster_faces:
            present_parts.append(PART_LABELS[cid])

    return {
        "face_parts": pred,
        "probs": probs.astype(np.float32),
        "present_parts": present_parts,
    }
