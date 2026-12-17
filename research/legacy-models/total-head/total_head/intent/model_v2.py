"""TotalHeadIntentNet: Single-image camera, 6-channel occlusion/part masks, 58 curves, and Hilbert-RoPE Screened-Poisson deformation."""

from __future__ import annotations

import math
from typing import Any, Dict, Tuple

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from ..contracts import (
    ARCHETYPES,
    EXPORT_CONTROL_CHANNELS,
    INTENT_MASK_CHANNELS,
    INTENT_SCHEMA_V1,
    NUM_LANDMARK_PTS,
    validate_intent_bundle,
)
from ..model import CrossAttentionBlock, EdgeConvBlock, fourier_pos_enc
from .geometry_ops import MasterGeometryContext


def _apply_1d_rope(x: torch.Tensor) -> torch.Tensor:
    """Apply 1D Rotary Positional Embedding along sequence axis 2 of (B, H, L, Dh)."""
    _, _, seq_len, d_head = x.shape
    half = d_head // 2
    pos = torch.arange(seq_len, device=x.device, dtype=torch.float32)[:, None]
    inv_freq = torch.exp(
        torch.arange(0, half, device=x.device, dtype=torch.float32) * (-math.log(10000.0) / max(half, 1))
    )[None, :]
    angles = (pos * inv_freq)[None, None, :, :]
    cos_a = angles.cos().to(x.dtype)
    sin_a = angles.sin().to(x.dtype)
    x1 = x[..., :half]
    x2 = x[..., half : 2 * half]
    rot = torch.cat([x1 * cos_a - x2 * sin_a, x1 * sin_a + x2 * cos_a], dim=-1)
    if 2 * half < d_head:
        rot = torch.cat([rot, x[..., 2 * half :]], dim=-1)
    return rot


class HilbertRoPESelfAttention(nn.Module):
    """Self-attention over master vertices sorted along the 1D UV-Hilbert curve."""

    def __init__(self, dim: int, num_heads: int = 6) -> None:
        super().__init__()
        self.dim = dim
        self.num_heads = num_heads
        self.head_dim = dim // num_heads
        self.norm = nn.LayerNorm(dim)
        self.qkv = nn.Linear(dim, dim * 3)
        self.proj = nn.Linear(dim, dim)

    def forward(self, x: torch.Tensor, hilbert_perm: torch.Tensor, inv_hilbert_perm: torch.Tensor) -> torch.Tensor:
        bsz, n_verts, dim = x.shape
        x_ord = x[:, hilbert_perm, :]
        qkv = self.qkv(self.norm(x_ord)).view(bsz, n_verts, 3, self.num_heads, self.head_dim)
        q = _apply_1d_rope(qkv[:, :, 0].transpose(1, 2))
        k = _apply_1d_rope(qkv[:, :, 1].transpose(1, 2))
        v = qkv[:, :, 2].transpose(1, 2)
        out = F.scaled_dot_product_attention(q, k, v).transpose(1, 2).contiguous().view(bsz, n_verts, dim)
        out_unord = self.proj(out)[:, inv_hilbert_perm, :]
        return x + out_unord


class MaskFPNHead(nn.Module):
    """Upsample 16x16 spatial image patch features to 6-channel (0..4 visible parts + 5 occlusion) masks."""

    def __init__(self, d_model: int, out_channels: int = len(INTENT_MASK_CHANNELS)) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(d_model, d_model // 2, kernel_size=3, padding=1),
            nn.GroupNorm(8, d_model // 2),
            nn.GELU(),
            nn.Upsample(scale_factor=2, mode="bilinear", align_corners=False),
            nn.Conv2d(d_model // 2, d_model // 4, kernel_size=3, padding=1),
            nn.GroupNorm(4, d_model // 4),
            nn.GELU(),
            nn.Upsample(scale_factor=2, mode="bilinear", align_corners=False),
            nn.Conv2d(d_model // 4, out_channels, kernel_size=1),
        )

    def forward(self, patch_tokens: torch.Tensor, out_hw: Tuple[int, int] = (128, 128)) -> torch.Tensor:
        bsz, num_p, dim = patch_tokens.shape
        side = int(round(math.sqrt(num_p)))
        if side * side != num_p:
            raise ValueError(f"Expected square patch grid, got {num_p} tokens.")
        feat = patch_tokens.transpose(1, 2).contiguous().view(bsz, dim, side, side)
        logits = self.net(feat)
        if logits.shape[-2:] != out_hw:
            logits = F.interpolate(logits, size=out_hw, mode="bilinear", align_corners=False)
        return logits


def build_weak_perspective_camera_matrices(
    yaw_rad: torch.Tensor,
    pitch_rad: torch.Tensor,
    roll_rad: torch.Tensor,
    ortho_scale: torch.Tensor,
    tx: torch.Tensor,
    ty: torch.Tensor,
) -> Tuple[torch.Tensor, torch.Tensor]:
    """Build row-major camera_to_canonical[B,4,4] and OpenGL projection_gl[B,4,4] for Blender canonical (+Z up, -Y front)."""
    bsz = yaw_rad.shape[0]
    dev = yaw_rad.device
    dt = torch.float32

    cy, sy = yaw_rad.float().cos(), yaw_rad.float().sin()
    cp, sp = pitch_rad.float().cos(), pitch_rad.float().sin()
    cr, sr = roll_rad.float().cos(), roll_rad.float().sin()

    # At yaw=pitch=roll=0: camera sits at -Y looking toward +Y, so camera -Z = +Y_canon, camera +Y = +Z_canon, camera +X = +X_canon.
    base_c2w = torch.tensor(
        [
            [1.0, 0.0, 0.0],
            [0.0, 0.0, -1.0],
            [0.0, 1.0, 0.0],
        ],
        device=dev,
        dtype=dt,
    ).expand(bsz, 3, 3)

    rz = torch.stack(
        [
            torch.stack([cy, -sy, torch.zeros_like(cy)], dim=-1),
            torch.stack([sy, cy, torch.zeros_like(cy)], dim=-1),
            torch.stack([torch.zeros_like(cy), torch.zeros_like(cy), torch.ones_like(cy)], dim=-1),
        ],
        dim=-2,
    )
    rx = torch.stack(
        [
            torch.stack([torch.ones_like(cp), torch.zeros_like(cp), torch.zeros_like(cp)], dim=-1),
            torch.stack([torch.zeros_like(cp), cp, -sp], dim=-1),
            torch.stack([torch.zeros_like(cp), sp, cp], dim=-1),
        ],
        dim=-2,
    )
    ry_cam = torch.stack(
        [
            torch.stack([cr, -sr, torch.zeros_like(cr)], dim=-1),
            torch.stack([sr, cr, torch.zeros_like(cr)], dim=-1),
            torch.stack([torch.zeros_like(cr), torch.zeros_like(cr), torch.ones_like(cr)], dim=-1),
        ],
        dim=-2,
    )

    rot_c2w = torch.bmm(torch.bmm(rz, rx), torch.bmm(base_c2w, ry_cam))
    cam_dist = 3.0
    cam_origin = rot_c2w[:, :, 2] * cam_dist

    c2w = torch.zeros((bsz, 4, 4), device=dev, dtype=dt)
    c2w[:, :3, :3] = rot_c2w
    c2w[:, :3, 3] = cam_origin
    c2w[:, 3, 3] = 1.0

    s = ortho_scale.float().clamp(0.35, 3.0)
    proj = torch.zeros((bsz, 4, 4), device=dev, dtype=dt)
    proj[:, 0, 0] = s
    proj[:, 1, 1] = s
    proj[:, 2, 2] = -0.2
    proj[:, 0, 3] = tx.float().clamp(-0.75, 0.75)
    proj[:, 1, 3] = ty.float().clamp(-0.75, 0.75)
    proj[:, 2, 3] = -0.6
    proj[:, 3, 3] = 1.0
    return c2w, proj


def project_canonical_points_to_px(
    pts_canon: torch.Tensor,
    camera_to_canonical: torch.Tensor,
    projection_gl: torch.Tensor,
    width_px: int,
    height_px: int,
) -> torch.Tensor:
    """Project canonical 3D points (B, K, 3) into top-left image pixel coordinates (B, K, 2)."""
    rot_c2w = camera_to_canonical[:, :3, :3]
    t_c2w = camera_to_canonical[:, :3, 3]
    pts_cam = torch.bmm(pts_canon.float() - t_c2w[:, None, :], rot_c2w)
    ones = torch.ones((*pts_cam.shape[:2], 1), device=pts_cam.device, dtype=torch.float32)
    pts_h = torch.cat([pts_cam, ones], dim=-1)
    clip = torch.bmm(pts_h, projection_gl.transpose(1, 2))
    ndc_xy = clip[..., :2] / clip[..., 3:4].clamp_min(1e-6)
    px_x = (ndc_xy[..., 0] * 0.5 + 0.5) * float(width_px)
    px_y = (0.5 - ndc_xy[..., 1] * 0.5) * float(height_px)
    return torch.stack([px_x, px_y], dim=-1).to(pts_canon.dtype)


class TotalHeadIntentNet(nn.Module):
    """Zero-cheat single-image Intent model producing total.head.intent/1 predictions."""

    def __init__(self, dino_dim: int = 1024, d_model: int = 192, num_heads: int = 6, num_patches: int = 256) -> None:
        super().__init__()
        self.d_model = d_model
        self.num_patches = num_patches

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
        self.patch_pos = nn.Parameter(torch.randn(1, num_patches, d_model) * 0.02)
        self.img_self = CrossAttentionBlock(d_model, num_heads=num_heads)

        self.router_head = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, d_model),
            nn.SiLU(),
            nn.Linear(d_model, len(ARCHETYPES)),
        )
        # Camera head: (yaw, pitch, roll, log_scale, tx, ty, logit_conf)
        self.camera_head = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, d_model // 2),
            nn.SiLU(),
            nn.Linear(d_model // 2, 7),
        )
        nn.init.zeros_(self.camera_head[-1].weight)
        nn.init.zeros_(self.camera_head[-1].bias)

        self.mask_head = MaskFPNHead(d_model=d_model)

        self.lm_queries = nn.Parameter(torch.randn(1, NUM_LANDMARK_PTS, d_model) * 0.02)
        self.lm_attn = CrossAttentionBlock(d_model, num_heads=num_heads)
        self.lm_head = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, d_model),
            nn.SiLU(),
            nn.Linear(d_model, 4),
        )

        pos_dim = 3 + 6 * 6
        self.slot_emb = nn.Embedding(5, 24)
        self.arch_emb = nn.Embedding(len(ARCHETYPES), 16)
        in_v_dim = pos_dim + 3 + 24 + 16 + 3
        self.vert_in = nn.Sequential(
            nn.Linear(in_v_dim, d_model),
            nn.GELU(),
            nn.Linear(d_model, d_model),
        )
        self.global_film = nn.Linear(d_model, d_model * 2)

        self.cross1 = CrossAttentionBlock(d_model, num_heads=num_heads)
        self.hilbert_attn1 = HilbertRoPESelfAttention(d_model, num_heads=num_heads)
        self.edge1 = EdgeConvBlock(d_model)
        self.cross2 = CrossAttentionBlock(d_model, num_heads=num_heads)

        # Projective high-res (64x64) local feature & 2D spatial-gradient sampler gated by non-occlusion (1 - masks[5]).
        self.highres_rgb_stem = nn.Sequential(
            nn.Conv2d(3, 32, kernel_size=3, stride=2, padding=1),  # 128x128 -> 64x64
            nn.GroupNorm(4, 32),
            nn.GELU(),
            nn.Conv2d(32, 48, kernel_size=3, padding=1),
            nn.GroupNorm(6, 48),
            nn.GELU(),
        )
        self.dino_up64 = nn.Sequential(
            nn.Conv2d(d_model, 48, kernel_size=1),
            nn.GroupNorm(6, 48),
            nn.GELU(),
        )
        # 5-point cardinal neighborhood (center, +dx, -dx, +dy, -dy) x 48ch + 2D projected NDC + visibility gate = 243D
        self.proj_local_out = nn.Sequential(
            nn.LayerNorm(48 * 5 + 3),
            nn.Linear(48 * 5 + 3, d_model),
            nn.GELU(),
            nn.Linear(d_model, d_model),
        )
        nn.init.zeros_(self.proj_local_out[-1].weight)
        nn.init.zeros_(self.proj_local_out[-1].bias)

        self.hilbert_attn2 = HilbertRoPESelfAttention(d_model, num_heads=num_heads)
        self.edge2 = EdgeConvBlock(d_model)

        # Predicts (anchor_disp[3], diff_lap_res[3], log_var_conf[1])
        self.poisson_head = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, d_model // 2),
            nn.SiLU(),
            nn.Linear(d_model // 2, 7),
        )
        nn.init.normal_(self.poisson_head[-1].weight, std=1e-3)
        nn.init.zeros_(self.poisson_head[-1].bias)

        self.eye_rigid_head = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, 64),
            nn.SiLU(),
            nn.Linear(64, 4),
        )
        nn.init.zeros_(self.eye_rigid_head[-1].weight)
        nn.init.zeros_(self.eye_rigid_head[-1].bias)

        self.expr_head = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, d_model // 2),
            nn.SiLU(),
            nn.Linear(d_model // 2, len(EXPORT_CONTROL_CHANNELS) * 3),
        )
        nn.init.normal_(self.expr_head[-1].weight, std=1e-4)
        nn.init.zeros_(self.expr_head[-1].bias)

    def encode_image(self, patches: torch.Tensor, cls_tok: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        p = self.patch_proj(patches) + self.patch_pos
        g = self.cls_proj(cls_tok)[:, None, :]
        tokens = torch.cat([g, p], dim=1)
        tokens = self.img_self(tokens, tokens)
        return tokens, tokens[:, 0], tokens[:, 1:]

    def _sample_projective_local_features(
        self,
        spatial_tokens: torch.Tensor,
        rgb_128: torch.Tensor | None,
        mask_logits: torch.Tensor,
        v_query_3d: torch.Tensor,
        v_normals_3d: torch.Tensor,
        c2w: torch.Tensor,
        proj_gl: torch.Tensor,
    ) -> torch.Tensor:
        """Project 3D vertices via predicted camera onto 64x64 spatial map, sample 5-tap local features, and gate by non-occlusion."""
        bsz, num_p, dim = spatial_tokens.shape
        side = int(round(math.sqrt(num_p)))
        dino_grid = spatial_tokens.transpose(1, 2).contiguous().view(bsz, dim, side, side)
        feat64 = F.interpolate(self.dino_up64(dino_grid), size=(64, 64), mode="bilinear", align_corners=False)
        if rgb_128 is not None:
            feat64 = feat64 + self.highres_rgb_stem(rgb_128)

        px = project_canonical_points_to_px(v_query_3d, c2w, proj_gl, width_px=128, height_px=128)
        grid_x = (px[..., 0] / 128.0) * 2.0 - 1.0
        grid_y = (px[..., 1] / 128.0) * 2.0 - 1.0
        base_grid = torch.stack([grid_x, grid_y], dim=-1)  # (B, N, 2) in [-1, 1] top-left grid_sample coords

        step = 2.0 / 64.0
        offsets = [
            (0.0, 0.0),
            (step, 0.0),
            (-step, 0.0),
            (0.0, step),
            (0.0, -step),
        ]
        taps = []
        for ox, oy in offsets:
            g = (base_grid + base_grid.new_tensor([ox, oy])).clamp(-1.05, 1.05)[:, :, None, :]
            sampled = F.grid_sample(feat64, g, mode="bilinear", padding_mode="border", align_corners=False)
            taps.append(sampled.squeeze(-1).transpose(1, 2))
        local_5tap = torch.cat(taps, dim=-1)  # (B, N, 240)

        # Sample predicted hair/clothing occlusion probability masks[5] at each projected vertex
        occ_prob_map = torch.sigmoid(mask_logits[:, 5:6, :, :].detach())
        occ_at_v = F.grid_sample(
            occ_prob_map, base_grid.clamp(-1.0, 1.0)[:, :, None, :], mode="bilinear", padding_mode="border", align_corners=False
        ).squeeze(-1).transpose(1, 2)  # (B, N, 1)

        # Camera forward ray in canonical space is -c2w[:, :3, 2]; visible front-facing vertices have dot(normal, cam_z_axis) > 0
        cam_back_axis = c2w[:, :3, 2][:, None, :]  # points from subject toward camera
        facing = (v_normals_3d * cam_back_axis).sum(dim=-1, keepdim=True).clamp(0.0, 1.0)
        in_frame = ((base_grid.abs() <= 0.98).all(dim=-1, keepdim=True)).float()
        vis_gate = (1.0 - occ_at_v) * facing * in_frame

        proj_in = torch.cat([local_5tap * vis_gate, base_grid.clamp(-1.0, 1.0), vis_gate], dim=-1)
        return self.proj_local_out(proj_in)

    def forward(
        self,
        patches: torch.Tensor,
        cls_tok: torch.Tensor,
        master: MasterGeometryContext,
        arch_landmarks: torch.Tensor,
        arch_id: int = 0,
        image_hw: Tuple[int, int] = (512, 512),
        mask_hw: Tuple[int, int] = (128, 128),
        rgb_128: torch.Tensor | None = None,
    ) -> Dict[str, torch.Tensor]:
        bsz = patches.shape[0]
        n_verts = master.meta.num_vertices
        height_px, width_px = image_hw

        img_tokens, global_ctx, spatial_tokens = self.encode_image(patches, cls_tok)
        arch_logits = self.router_head(global_ctx)
        route_p = torch.softmax(arch_logits.float(), dim=-1)

        cam_raw = self.camera_head(global_ctx)
        yaw_rad = 1.45 * torch.tanh(cam_raw[:, 0])
        pitch_rad = 0.65 * torch.tanh(cam_raw[:, 1])
        roll_rad = 0.45 * torch.tanh(cam_raw[:, 2])
        ortho_scale = torch.exp(0.45 * torch.tanh(cam_raw[:, 3]))
        tx = 0.35 * torch.tanh(cam_raw[:, 4])
        ty = 0.35 * torch.tanh(cam_raw[:, 5])
        cam_conf = torch.sigmoid(cam_raw[:, 6])
        c2w, proj_gl = build_weak_perspective_camera_matrices(yaw_rad, pitch_rad, roll_rad, ortho_scale, tx, ty)

        mask_logits = self.mask_head(spatial_tokens, out_hw=mask_hw)

        lm_q = self.lm_queries.expand(bsz, -1, -1) + global_ctx[:, None, :]
        lm_out = self.lm_head(self.lm_attn(lm_q, img_tokens))
        lm_xyz = arch_landmarks[None, :, :] + 0.45 * torch.tanh(lm_out[..., :3])
        lm_conf = torch.sigmoid(lm_out[..., 3])
        lm_px = project_canonical_points_to_px(lm_xyz, c2w, proj_gl, width_px=width_px, height_px=height_px)

        lm_disp = lm_xyz - arch_landmarks[None, :, :]
        d2 = torch.cdist(master.v0[None, :, :], arch_landmarks[None, :, :]).squeeze(0).pow(2)
        rbf_w = torch.softmax(-d2 / 0.035, dim=-1)
        lm_hint = torch.einsum("vl,blc->bvc", rbf_w, lm_disp)

        pos_enc = fourier_pos_enc(master.v0, num_bands=6)[None, :, :].expand(bsz, -1, -1)
        nrm = master.v_normals[None, :, :].expand(bsz, -1, -1)
        s_emb = self.slot_emb(master.vert_slots)[None, :, :].expand(bsz, -1, -1)
        a_id = torch.full((bsz, n_verts), arch_id, device=patches.device, dtype=torch.long)
        a_emb = self.arch_emb(a_id)

        v_feat = self.vert_in(torch.cat([pos_enc, nrm, s_emb, a_emb, lm_hint], dim=-1))
        gamma, beta = self.global_film(global_ctx)[:, None, :].chunk(2, dim=-1)
        v_feat = v_feat * (1.0 + 0.1 * torch.tanh(gamma)) + 0.1 * beta

        h = self.cross1(v_feat, img_tokens)
        h = self.hilbert_attn1(h, master.hilbert_perm, master.inv_hilbert_perm)
        h = self.edge1(h, master.edges)
        h = self.cross2(h, img_tokens)
        h = h + self._sample_projective_local_features(
            spatial_tokens=spatial_tokens,
            rgb_128=rgb_128,
            mask_logits=mask_logits,
            v_query_3d=master.v0[None, :, :] + 0.5 * lm_hint,
            v_normals_3d=nrm,
            c2w=c2w,
            proj_gl=proj_gl,
        )
        h = self.hilbert_attn2(h, master.hilbert_perm, master.inv_hilbert_perm)
        h = self.edge2(h, master.edges)

        p_raw = self.poisson_head(h)
        anchor_disp = p_raw[..., :3] + 0.35 * lm_hint
        diff_lap_res = p_raw[..., 3:6]
        v_log_var = p_raw[..., 6].clamp(-6.0, 4.0)
        v_conf = torch.sigmoid(-v_log_var)

        solved_dv = master.solve_screened_poisson(anchor_disp, diff_lap_res)

        dv = solved_dv.clone()
        for eye_slot in (1, 2):
            em = master.vert_slots == eye_slot
            if em.any():
                eye_center = master.v0[em].mean(dim=0, keepdim=True)
                rig = self.eye_rigid_head(h[:, em].mean(dim=1))
                t_eye = rig[:, None, :3]
                s_eye = torch.exp(rig[:, None, 3:4].clamp(-0.45, 0.45)) - 1.0
                rigid_disp = (master.v0[em][None, :, :] - eye_center[None, :, :]) * s_eye + t_eye
                dv[:, em] = (rigid_disp + 0.10 * solved_dv[:, em]).to(dv.dtype)

        om = master.vert_slots == 4
        skin_m = master.vert_slots == 0
        if om.any() and skin_m.any():
            mouth_center = arch_landmarks[46:58].mean(dim=0, keepdim=True)
            skin_idx = torch.nonzero(skin_m, as_tuple=False).squeeze(-1)
            d_skin = (master.v0[skin_idx] - mouth_center).norm(dim=-1)
            k_top = min(64, int(skin_idx.numel()))
            anchor_idx = skin_idx[torch.topk(d_skin, k=k_top, largest=False).indices]
            mouth_t = dv[:, anchor_idx].mean(dim=1, keepdim=True)
            arch_mw = (arch_landmarks[46] - arch_landmarks[52]).norm().clamp_min(1e-4)
            pred_mw = (lm_xyz[:, 46] - lm_xyz[:, 52]).norm(dim=-1, keepdim=True).clamp_min(1e-4)
            s_oral = (pred_mw / arch_mw - 1.0).clamp(-0.20, 0.20).unsqueeze(-1)
            oral_center = master.v0[om].mean(dim=0, keepdim=True)
            dv[:, om] = (mouth_t + (master.v0[om][None, :, :] - oral_center[None, :, :]) * s_oral).to(dv.dtype)

        pred_verts = master.v0[None, :, :] + dv

        raw_expr = self.expr_head(h).view(bsz, n_verts, len(EXPORT_CONTROL_CHANNELS), 3).permute(0, 2, 1, 3)
        expr_mag = master.delta0.norm(dim=-1, keepdim=True)
        motion_env = ((expr_mag - 1.0e-3).clamp_min(0.0) / 0.025).clamp_max(1.0).to(raw_expr.dtype)
        expr_res = 0.08 * torch.tanh(raw_expr) * motion_env[None, :, :, :]
        pred_expr = master.delta0[None, :, :, :] + expr_res

        return {
            "arch_logits": arch_logits,
            "route_p": route_p,
            "camera_to_canonical": c2w,
            "projection_gl": proj_gl,
            "camera_conf": cam_conf,
            "yaw_rad": yaw_rad,
            "pitch_rad": pitch_rad,
            "mask_logits": mask_logits,
            "lm_xyz": lm_xyz,
            "lm_px": lm_px,
            "lm_conf": lm_conf,
            "dv": dv,
            "v_log_var": v_log_var,
            "v_conf": v_conf,
            "pred_verts": pred_verts,
            "expr_res": expr_res,
            "pred_expr": pred_expr,
        }


def build_intent_packet_from_output(
    out: Dict[str, torch.Tensor],
    master: MasterGeometryContext,
    run_id: str,
    sample_id: str,
    image_sha256: str,
    checkpoint_sha256: str,
    image_hw: Tuple[int, int],
    archetype: str = "anime_sheet",
    batch_index: int = 0,
) -> Tuple[Dict[str, Any], Dict[str, np.ndarray]]:
    """Serialize batch item from TotalHeadIntentNet into validated (intent.json, intent.npz) payloads."""
    h_px, w_px = image_hw
    mask_probs = torch.sigmoid(out["mask_logits"][batch_index : batch_index + 1].float())
    if mask_probs.shape[-2:] != (h_px, w_px):
        mask_probs = F.interpolate(mask_probs, size=(h_px, w_px), mode="bilinear", align_corners=False)

    arrays: Dict[str, np.ndarray] = {
        "route_p": out["route_p"][batch_index].detach().cpu().float().numpy(),
        "masks": mask_probs[0].detach().cpu().to(torch.float16).numpy(),
        "mask_valid": np.ones((len(INTENT_MASK_CHANNELS),), dtype=np.uint8),
        "lm_px": out["lm_px"][batch_index].detach().cpu().float().numpy(),
        "lm_xyz": out["lm_xyz"][batch_index].detach().cpu().float().numpy(),
        "lm_conf": out["lm_conf"][batch_index].detach().cpu().float().numpy(),
        "dv": out["dv"][batch_index].detach().cpu().float().numpy(),
        "v_conf": out["v_conf"][batch_index].detach().cpu().float().numpy(),
        "expr_res": out["expr_res"][batch_index].detach().cpu().float().numpy(),
        "expr_valid": np.ones((len(EXPORT_CONTROL_CHANNELS),), dtype=np.uint8),
    }
    meta: Dict[str, Any] = {
        "schema": INTENT_SCHEMA_V1,
        "run_id": run_id,
        "sample_id": sample_id,
        "image_sha256": image_sha256,
        "checkpoint_sha256": checkpoint_sha256,
        "master_id": master.meta.master_id,
        "topology_sha256": master.meta.topology_sha256,
        "archetype": archetype,
        "camera": {
            "width_px": int(w_px),
            "height_px": int(h_px),
            "model": "weak_perspective_gl_v1",
            "camera_to_canonical": out["camera_to_canonical"][batch_index].detach().cpu().float().tolist(),
            "projection_gl": out["projection_gl"][batch_index].detach().cpu().float().tolist(),
            "confidence": float(out["camera_conf"][batch_index].detach().cpu().item()),
        },
        "scale_source": "uncalibrated",
        "center_m": None,
        "scale_m": None,
        "status": "preview",
        "reasons": [],
    }
    validate_intent_bundle(
        meta,
        arrays,
        expected_num_vertices=master.meta.num_vertices,
        expected_topology_sha256=master.meta.topology_sha256,
    )
    return meta, arrays
