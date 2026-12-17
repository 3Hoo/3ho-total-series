"""Geometry, topology, part-aware Chamfer, and eyelid closure losses for TotalHead."""

from __future__ import annotations

from typing import Dict

import torch
from torch import nn
from torch.nn import functional as F


def compute_edge_length_loss(pred_verts: torch.Tensor, ref_verts: torch.Tensor, edges: torch.Tensor) -> torch.Tensor:
    """Preserve relative quad edge lengths of the master archetype to avoid pinched/collapsed faces."""
    src, dst = edges[:, 0], edges[:, 1]
    ref_len = (ref_verts[src] - ref_verts[dst]).norm(dim=-1).clamp_min(1e-5)  # (E,)
    pred_len = (pred_verts[:, src] - pred_verts[:, dst]).norm(dim=-1)  # (B, E)
    rel_err = ((pred_len - ref_len[None, :]) / ref_len[None, :]).abs()
    return rel_err.mean()


def compute_laplacian_smoothness(disp: torch.Tensor, edges: torch.Tensor) -> torch.Tensor:
    """Discrete graph Laplacian smoothness on vertex displacement field."""
    B, V, _ = disp.shape
    src, dst = edges[:, 0], edges[:, 1]
    nbr_sum = torch.zeros_like(disp)
    deg = torch.zeros(V, 1, device=disp.device, dtype=disp.dtype)
    nbr_sum.index_add_(1, dst, disp[:, src])
    nbr_sum.index_add_(1, src, disp[:, dst])
    ones = torch.ones(len(src), 1, device=disp.device, dtype=disp.dtype)
    deg.index_add_(0, dst, ones)
    deg.index_add_(0, src, ones)
    lap = disp - nbr_sum / deg.clamp_min(1.0)[None, :, :]
    return lap.pow(2).mean()


def sample_pred_surface_points(
    pred_verts: torch.Tensor,
    tris: torch.Tensor,
    face_parts: torch.Tensor,
    n_pts: int = 2048,
) -> Dict[str, torch.Tensor]:
    """Differentiably sample surface points & triangle normals from predicted quad-triangulated mesh."""
    B = pred_verts.shape[0]
    dev = pred_verts.device
    v0 = pred_verts[:, tris[:, 0]]
    v1 = pred_verts[:, tris[:, 1]]
    v2 = pred_verts[:, tris[:, 2]]
    fn = torch.cross(v1 - v0, v2 - v0, dim=-1)
    areas = 0.5 * fn.norm(dim=-1).clamp_min(1e-10)
    probs = areas[0] / areas[0].sum()
    idx = torch.multinomial(probs, n_pts, replacement=True)
    r1 = torch.rand(B, n_pts, 1, device=dev, dtype=pred_verts.dtype).sqrt()
    r2 = torch.rand(B, n_pts, 1, device=dev, dtype=pred_verts.dtype)
    b0 = 1.0 - r1
    b1 = r1 * (1.0 - r2)
    b2 = r1 * r2
    pts = b0 * v0[:, idx] + b1 * v1[:, idx] + b2 * v2[:, idx]
    nrms = fn[:, idx] / fn[:, idx].norm(dim=-1, keepdim=True).clamp_min(1e-8)
    parts = face_parts[idx]
    return {"pts": pts, "nrms": nrms, "parts": parts}


def part_chamfer_and_normal_loss(
    pred_pts: torch.Tensor,
    pred_nrms: torch.Tensor,
    pred_parts: torch.Tensor,
    gt_pts: torch.Tensor,
    gt_nrms: torch.Tensor,
    gt_parts: torch.Tensor,
) -> torch.Tensor:
    """Bidirectional Chamfer + cosine normal consistency, evaluated globally and per facial part."""
    d_mat = torch.cdist(pred_pts, gt_pts)  # (B, Np, Ng)
    idx_p2g = d_mat.argmin(dim=-1)  # (B, Np)
    idx_g2p = d_mat.argmin(dim=-2)  # (B, Ng)

    d_p2g = d_mat.gather(-1, idx_p2g.unsqueeze(-1)).squeeze(-1)
    d_g2p = d_mat.gather(-2, idx_g2p.unsqueeze(-2)).squeeze(-2)
    chamfer = d_p2g.mean() + d_g2p.mean()

    # Normal cosine alignment on nearest matches
    matched_gt_n = torch.gather(gt_nrms, 1, idx_p2g.unsqueeze(-1).expand(-1, -1, 3))
    nrm_loss = (1.0 - (pred_nrms * matched_gt_n).sum(dim=-1)).mean()

    # Part-specific matching for eyes (1, 2) and brows/lashes (3) so eyes align to eyes;
    # exclude internal oral (4) so internal teeth/gums are never pulled toward external Chamfer targets.
    part_losses = []
    for pid in (1, 2, 3):
        pm = pred_parts == pid
        if not pm.any():
            continue
        pp = pred_pts[:, pm]
        # Per batch item GT mask
        batch_terms = []
        for b in range(gt_pts.shape[0]):
            gm = gt_parts[b] == pid
            if gm.sum() < 8:
                continue
            dm = torch.cdist(pp[b], gt_pts[b, gm])
            batch_terms.append(dm.min(dim=-1).values.mean() + dm.min(dim=-2).values.mean())
        if batch_terms:
            part_losses.append(torch.stack(batch_terms).mean())

    part_term = torch.stack(part_losses).mean() if part_losses else pred_pts.new_tensor(0.0)
    return chamfer + 0.15 * nrm_loss + 0.75 * part_term


def eyelid_closure_and_clearance_loss(
    pred_verts: torch.Tensor,
    pred_expr: torch.Tensor,
    arch_parts: torch.Tensor,
    arch_lm_indices: torch.Tensor | None = None,
) -> torch.Tensor:
    """Penalize eye vertices poking ahead (-Y) of closed skin during full blink (blink_L=1, blink_R=1)."""
    # Closed-eye deformed state (channel 0 = blink_l, channel 1 = blink_r)
    closed_verts = pred_verts + pred_expr[:, 0] + pred_expr[:, 1]
    skin_m = arch_parts == 0
    loss = pred_verts.new_tensor(0.0)
    for eye_pid in (1, 2):
        em = arch_parts == eye_pid
        if not em.any() or not skin_m.any():
            continue
        eye_c = closed_verts[:, em]  # (B, Ve, 3)
        # Detach skin vertices so ocular clearance pushes eyes behind eyelids without wrinkling skin
        skin_closed = closed_verts[:, skin_m].detach()
        xz_dist = torch.cdist(eye_c[..., [0, 2]], skin_closed[..., [0, 2]])
        nn_idx = xz_dist.argmin(dim=-1)  # (B, Ve)
        skin_y = torch.gather(skin_closed[..., 1], 1, nn_idx)
        # In Blender canonical (-Y front), poking forward means eye_y < skin_y + margin
        poke = F.relu((skin_y + 0.004) - eye_c[..., 1])
        loss = loss + poke.mean()
    return loss
