"""TotalHeadNet: Two-branch LoRA-ready Cross-Attention Quad & Facial Part Generator."""

from __future__ import annotations

import math
from typing import Dict, Optional, Tuple

import torch
from torch import nn
from torch.nn import functional as F

from .contracts import ARCHETYPES, EXPR_CHANNELS, NUM_LANDMARK_PTS, PART_LABELS


class EdgeConvBlock(nn.Module):
    """Lightweight residual message-passing block over quad mesh edges (keeps topology smooth)."""

    def __init__(self, dim: int) -> None:
        super().__init__()
        self.norm = nn.LayerNorm(dim)
        self.msg = nn.Sequential(
            nn.Linear(dim * 2, dim),
            nn.SiLU(),
            nn.Linear(dim, dim),
        )
        self.gate = nn.Linear(dim, dim)

    def forward(self, x: torch.Tensor, edges: torch.Tensor) -> torch.Tensor:
        """x: (B, V, D), edges: (E, 2) undirected edge indices."""
        B, V, D = x.shape
        h = self.norm(x)
        src, dst = edges[:, 0], edges[:, 1]
        pair_ab = torch.cat([h[:, src], h[:, dst]], dim=-1)
        pair_ba = torch.cat([h[:, dst], h[:, src]], dim=-1)
        m_ab = self.msg(pair_ab)
        m_ba = self.msg(pair_ba)

        agg = torch.zeros(B, V, D, device=x.device, dtype=m_ab.dtype)
        deg = torch.zeros(V, 1, device=x.device, dtype=m_ab.dtype)
        agg.index_add_(1, dst, m_ab)
        agg.index_add_(1, src, m_ba)
        ones = torch.ones(len(src), 1, device=x.device, dtype=m_ab.dtype)
        deg.index_add_(0, dst, ones)
        deg.index_add_(0, src, ones)
        agg = agg / deg.clamp_min(1.0)[None, :, :]
        return x + torch.sigmoid(self.gate(h)) * agg.to(x.dtype)


class CrossAttentionBlock(nn.Module):
    """Multi-head cross-attention using PyTorch SDPA (memory-efficient over 26k+ vertices)."""

    def __init__(self, dim: int, num_heads: int = 6) -> None:
        super().__init__()
        self.dim = dim
        self.num_heads = num_heads
        self.head_dim = dim // num_heads
        self.q_norm = nn.LayerNorm(dim)
        self.kv_norm = nn.LayerNorm(dim)
        self.q_proj = nn.Linear(dim, dim)
        self.k_proj = nn.Linear(dim, dim)
        self.v_proj = nn.Linear(dim, dim)
        self.out_proj = nn.Linear(dim, dim)
        self.ffn = nn.Sequential(
            nn.LayerNorm(dim),
            nn.Linear(dim, dim * 2),
            nn.GELU(),
            nn.Linear(dim * 2, dim),
        )

    def forward(self, q_in: torch.Tensor, kv_in: torch.Tensor) -> torch.Tensor:
        B, V, D = q_in.shape
        _, M, _ = kv_in.shape
        q = self.q_proj(self.q_norm(q_in)).view(B, V, self.num_heads, self.head_dim).transpose(1, 2)
        kv = self.kv_norm(kv_in)
        k = self.k_proj(kv).view(B, M, self.num_heads, self.head_dim).transpose(1, 2)
        v = self.v_proj(kv).view(B, M, self.num_heads, self.head_dim).transpose(1, 2)
        attn = F.scaled_dot_product_attention(q, k, v)
        attn = attn.transpose(1, 2).contiguous().view(B, V, D)
        x = q_in + self.out_proj(attn)
        return x + self.ffn(x)


def fourier_pos_enc(xyz: torch.Tensor, num_bands: int = 6) -> torch.Tensor:
    """NeRF-style sin/cos positional encoding of 3D coordinates (..., 3) -> (..., 3 + 6*num_bands)."""
    freqs = (2.0 ** torch.arange(num_bands, device=xyz.device, dtype=xyz.dtype)) * math.pi
    scaled = xyz[..., None] * freqs  # (..., 3, B)
    return torch.cat([xyz, scaled.sin().flatten(-2), scaled.cos().flatten(-2)], dim=-1)


class TotalHeadNet(nn.Module):
    """Predicts archetype mode + 3D landmarks (Branch 1) and per-vertex quad/part deformation + rig deltas (Branch 2)."""

    def __init__(self, dino_dim: int = 1024, d_model: int = 192, num_heads: int = 6) -> None:
        super().__init__()
        self.d_model = d_model

        # Image feature projection + yaw conditioning
        self.patch_proj = nn.Sequential(
            nn.LayerNorm(dino_dim),
            nn.Linear(dino_dim, d_model),
            nn.GELU(),
            nn.Linear(d_model, d_model),
        )
        self.cls_proj = nn.Sequential(
            nn.LayerNorm(dino_dim),
            nn.Linear(dino_dim, d_model),
            nn.GELU(),
            nn.Linear(d_model, d_model),
        )
        self.yaw_mlp = nn.Sequential(
            nn.Linear(2, d_model // 2),
            nn.SiLU(),
            nn.Linear(d_model // 2, d_model),
        )
        # Learnable 16x16 spatial grid pos embedding for 256 DINOv2 patches
        self.patch_pos = nn.Parameter(torch.randn(1, 256, d_model) * 0.02)
        self.img_self = CrossAttentionBlock(d_model, num_heads=num_heads)

        # Branch 1: Semantic Router & 3D Facial Boundary Landmarks
        self.router_head = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, d_model),
            nn.SiLU(),
            nn.Linear(d_model, len(ARCHETYPES)),
        )
        self.lm_queries = nn.Parameter(torch.randn(1, NUM_LANDMARK_PTS, d_model) * 0.02)
        self.lm_attn = CrossAttentionBlock(d_model, num_heads=num_heads)
        self.lm_head = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, d_model),
            nn.SiLU(),
            nn.Linear(d_model, 3),
        )

        # Branch 2: Archetype-Conditioned Cross-Attention + Quad-Edge Message Passing
        pos_dim = 3 + 6 * 6  # 39
        self.part_emb = nn.Embedding(len(PART_LABELS), 24)
        self.arch_emb = nn.Embedding(len(ARCHETYPES), 16)
        in_v_dim = pos_dim + 3 + 24 + 16 + 3  # xyz_enc + normal + part + arch + nearest_lm_offset = 85
        self.vert_in = nn.Sequential(
            nn.Linear(in_v_dim, d_model),
            nn.GELU(),
            nn.Linear(d_model, d_model),
        )
        self.global_film = nn.Linear(d_model, d_model * 2)

        self.cross1 = CrossAttentionBlock(d_model, num_heads=num_heads)
        self.edge1 = EdgeConvBlock(d_model)
        self.cross2 = CrossAttentionBlock(d_model, num_heads=num_heads)
        self.edge2 = EdgeConvBlock(d_model)

        # Heads: neutral vertex displacement + eye rigid/scale parameters + expression corrective residuals
        self.neutral_head = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, d_model // 2),
            nn.SiLU(),
            nn.Linear(d_model // 2, 3),
        )
        # Small init so initial predictions stay right around the master archetype
        nn.init.normal_(self.neutral_head[-1].weight, std=1e-3)
        nn.init.zeros_(self.neutral_head[-1].bias)

        # Rigid+scale eye-part preservation head (per-eye translation 3 + uniform log-scale 1)
        self.eye_rigid_head = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, 64),
            nn.SiLU(),
            nn.Linear(64, 4),
        )
        nn.init.zeros_(self.eye_rigid_head[-1].weight)
        nn.init.zeros_(self.eye_rigid_head[-1].bias)

        # Expression corrective residual head (10 channels * 3)
        self.expr_head = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, d_model // 2),
            nn.SiLU(),
            nn.Linear(d_model // 2, len(EXPR_CHANNELS) * 3),
        )
        nn.init.normal_(self.expr_head[-1].weight, std=1e-4)
        nn.init.zeros_(self.expr_head[-1].bias)

    def encode_image(self, patches: torch.Tensor, cls_tok: torch.Tensor, yaw_deg: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        """patches: (B, 256, 1024), cls_tok: (B, 1024), yaw_deg: (B,) -> (img_tokens (B, 257, D), global_ctx (B, D))."""
        rad = yaw_deg * (math.pi / 180.0)
        y_emb = self.yaw_mlp(torch.stack([rad.sin(), rad.cos()], dim=-1))[:, None, :]
        p = self.patch_proj(patches) + self.patch_pos + y_emb
        g = (self.cls_proj(cls_tok)[:, None, :] + y_emb)
        tokens = torch.cat([g, p], dim=1)
        tokens = self.img_self(tokens, tokens)
        return tokens, tokens[:, 0]

    def predict_branch1(self, img_tokens: torch.Tensor, global_ctx: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        arch_logits = self.router_head(global_ctx)
        B = img_tokens.shape[0]
        q = self.lm_queries.expand(B, -1, -1) + global_ctx[:, None, :]
        lm_feat = self.lm_attn(q, img_tokens)
        landmarks = self.lm_head(lm_feat)
        return arch_logits, landmarks

    def deform_archetype(
        self,
        img_tokens: torch.Tensor,
        global_ctx: torch.Tensor,
        pred_landmarks: torch.Tensor,
        arch_verts: torch.Tensor,
        arch_normals: torch.Tensor,
        arch_parts: torch.Tensor,
        arch_edges: torch.Tensor,
        arch_landmarks: torch.Tensor,
        arch_id: int,
        arch_expr: Optional[torch.Tensor] = None,
    ) -> Dict[str, torch.Tensor]:
        """Deform a master quad archetype (V, 3) conditioned on image tokens & predicted 3D landmarks."""
        B = img_tokens.shape[0]
        V = arch_verts.shape[0]

        # Compute smooth landmark-guided hint per vertex via Gaussian RBF from arch_landmarks -> pred_landmarks
        lm_disp = pred_landmarks - arch_landmarks[None, :, :]  # (B, 58, 3)
        d2 = torch.cdist(arch_verts[None, :, :], arch_landmarks[None, :, :]).squeeze(0).pow(2)  # (V, 58)
        rbf_w = torch.softmax(-d2 / 0.035, dim=-1)  # (V, 58)
        lm_hint = torch.einsum("vl,blc->bvc", rbf_w, lm_disp)  # (B, V, 3)

        pos_enc = fourier_pos_enc(arch_verts, num_bands=6)[None, :, :].expand(B, -1, -1)
        nrm = arch_normals[None, :, :].expand(B, -1, -1)
        p_emb = self.part_emb(arch_parts)[None, :, :].expand(B, -1, -1)
        a_id = torch.full((B, V), arch_id, device=arch_verts.device, dtype=torch.long)
        a_emb = self.arch_emb(a_id)

        v_feat = self.vert_in(torch.cat([pos_enc, nrm, p_emb, a_emb, lm_hint], dim=-1))
        scale_shift = self.global_film(global_ctx)[:, None, :]
        gamma, beta = scale_shift.chunk(2, dim=-1)
        v_feat = v_feat * (1.0 + 0.1 * torch.tanh(gamma)) + 0.1 * beta

        h = self.cross1(v_feat, img_tokens)
        h = self.edge1(h, arch_edges)
        h = self.cross2(h, img_tokens)
        h = self.edge2(h, arch_edges)

        raw_disp = self.neutral_head(h) + 0.25 * lm_hint

        # Rigid+scale preservation for eye_left (1) and eye_right (2) so eyeballs stay spherical & cards planar!
        disp = raw_disp.clone()
        eye_transforms: Dict[int, Tuple[torch.Tensor, torch.Tensor, torch.Tensor]] = {}
        for eye_pid in (1, 2):
            em = arch_parts == eye_pid
            if em.any():
                eye_center = arch_verts[em].mean(dim=0, keepdim=True)  # (1, 3)
                eye_feat = h[:, em].mean(dim=1)  # (B, D)
                rig = self.eye_rigid_head(eye_feat)  # (B, 4): (tx, ty, tz, log_s)
                t = rig[:, None, :3]
                s = torch.exp(rig[:, None, 3:4].clamp(-0.5, 0.5)) - 1.0
                eye_transforms[eye_pid] = (t, s, eye_center)
                # Combine rigid+scale eye transform with tiny non-rigid residual (0.15x) for eye shape fitting
                rigid_disp = (arch_verts[em][None, :, :] - eye_center[None, :, :]) * s + t
                disp[:, em] = (rigid_disp + 0.15 * raw_disp[:, em]).to(disp.dtype)

        # Oral part (4 = teeth/gums/tongue) is internal: subordinate rigidly to surrounding mouth-skin + mouth width scale
        om = arch_parts == 4
        skin_mask = arch_parts == 0
        if om.any() and skin_mask.any():
            mouth_center = arch_landmarks[46:58].mean(dim=0, keepdim=True)  # (1, 3)
            skin_idx = torch.nonzero(skin_mask, as_tuple=False).squeeze(-1)
            d_skin = (arch_verts[skin_idx] - mouth_center).norm(dim=-1)
            near_m = d_skin <= 0.28
            if int(near_m.sum().item()) >= 16:
                anchor_idx = skin_idx[near_m]
            else:
                k_top = min(64, len(skin_idx))
                anchor_idx = skin_idx[torch.topk(d_skin, k=k_top, largest=False).indices]
            mouth_skin_t = disp[:, anchor_idx].mean(dim=1, keepdim=True)  # (B, 1, 3)
            arch_mw = (arch_landmarks[46] - arch_landmarks[52]).norm().clamp_min(1e-4)
            pred_mw = (pred_landmarks[:, 46] - pred_landmarks[:, 52]).norm(dim=-1, keepdim=True).clamp_min(1e-4)
            s_oral = (pred_mw / arch_mw - 1.0).clamp(-0.20, 0.20).unsqueeze(-1)  # (B, 1, 1)
            oral_center = arch_verts[om].mean(dim=0, keepdim=True)  # (1, 3)
            disp[:, om] = (mouth_skin_t + (arch_verts[om][None, :, :] - oral_center[None, :, :]) * s_oral).to(disp.dtype)

        # Other part (5 = eye overlays / tearline): keep locked to corresponding left/right eyeball transform
        oth = arch_parts == 5
        if oth.any() and eye_transforms:
            for eye_pid, is_left in ((1, True), (2, False)):
                if eye_pid not in eye_transforms:
                    continue
                side_m = oth & (arch_verts[:, 0] >= 0.0 if is_left else arch_verts[:, 0] < 0.0)
                if side_m.any():
                    t, s, ec = eye_transforms[eye_pid]
                    disp[:, side_m] = ((arch_verts[side_m][None, :, :] - ec[None, :, :]) * s + t).to(disp.dtype)

        pred_verts = arch_verts[None, :, :] + disp
        expr_res = self.expr_head(h).view(B, V, len(EXPR_CHANNELS), 3).permute(0, 2, 1, 3)  # (B, 10, V, 3)
        if arch_expr is not None:
            expr_mag = arch_expr.norm(dim=-1, keepdim=True)  # (10, V, 1)
            motion_env = ((expr_mag - 1.5e-3).clamp_min(0.0) / 0.025).clamp_max(1.0).to(expr_res.dtype)
            expr_res = 0.08 * torch.tanh(expr_res) * motion_env[None, :, :, :]
            pred_expr = arch_expr[None, :, :, :] + expr_res
        else:
            pred_expr = expr_res
        return {
            "pred_verts": pred_verts,
            "pred_disp": disp,
            "pred_expr": pred_expr,
            "expr_residual": expr_res,
        }

    def forward(
        self,
        patches: torch.Tensor,
        cls_tok: torch.Tensor,
        yaw_deg: torch.Tensor,
        arch_verts: torch.Tensor,
        arch_normals: torch.Tensor,
        arch_parts: torch.Tensor,
        arch_edges: torch.Tensor,
        arch_landmarks: torch.Tensor,
        arch_id: int,
        arch_expr: Optional[torch.Tensor] = None,
    ) -> Dict[str, torch.Tensor]:
        img_tokens, global_ctx = self.encode_image(patches, cls_tok, yaw_deg)
        arch_logits, pred_landmarks = self.predict_branch1(img_tokens, global_ctx)
        deform = self.deform_archetype(
            img_tokens=img_tokens,
            global_ctx=global_ctx,
            pred_landmarks=pred_landmarks,
            arch_verts=arch_verts,
            arch_normals=arch_normals,
            arch_parts=arch_parts,
            arch_edges=arch_edges,
            arch_landmarks=arch_landmarks,
            arch_id=arch_id,
            arch_expr=arch_expr,
        )
        deform["arch_logits"] = arch_logits
        deform["pred_landmarks"] = pred_landmarks
        return deform
