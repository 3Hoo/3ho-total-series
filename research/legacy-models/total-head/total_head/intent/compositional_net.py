"""M4 Multi-Hypothesis Compositional & Same-Face Identity Networks (H1, H2, H3) for total.head.compositional/1."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from .. import contracts as c
from ..model import CrossAttentionBlock
from .geometry_ops import MasterGeometryContext
from .model_v2 import (
    MaskFPNHead,
    TotalHeadIntentNet,
    build_weak_perspective_camera_matrices,
    project_canonical_points_to_px,
)


def compute_projected_identity_ratios_torch(
    lm_px_norm: torch.Tensor,
    face_width_norm: Optional[torch.Tensor] = None,
    face_height_norm: Optional[torch.Tensor] = None,
) -> torch.Tensor:
    """Differentiably compute the 6 SAME_FACE_IDENTITY_METRICS from normalized 2D landmarks (B, 58, 2) in [0, 1]^2.

    Order:
      0: canthal_tilt_deg (positive = upward lateral eye corner / tsurime)
      1: upper_arch_skew in [0, 1] (medial->lateral peak of upper lid arch)
      2: eye_aspect_ratio (H_eye / W_eye)
      3: eye_to_face_width (W_eye / W_face)
      4: interocular_to_face_width (|cx_L - cx_R| / W_face)
      5: eye_to_mouth_vertical (|cy_mouth - cy_eyes| / H_face)
    """
    # Left eye (+X canon, viewer right): upper 0..9 (medial->lateral), lower 9..18 (medial->lateral)
    # Right eye (-X canon, viewer left): upper 18..27 (medial->lateral), lower 27..36 (medial->lateral)
    up_l, lo_l = lm_px_norm[:, 0:9, :], lm_px_norm[:, 9:18, :]
    up_r, lo_r = lm_px_norm[:, 18:27, :], lm_px_norm[:, 27:36, :]
    eye_l = torch.cat([up_l, lo_l], dim=1)
    eye_r = torch.cat([up_r, lo_r], dim=1)
    mouth = lm_px_norm[:, 46:58, :]

    # Medial = index 0, Lateral = index 8 on upper_lid (sorted ascending |x| in canonical!)
    med_l, lat_l = up_l[:, 0, :], up_l[:, 8, :]
    med_r, lat_r = up_r[:, 0, :], up_r[:, 8, :]

    dx_l = (lat_l[:, 0] - med_l[:, 0]).abs().clamp_min(1e-3)
    dy_up_l = med_l[:, 1] - lat_l[:, 1]
    tilt_l = torch.atan2(dy_up_l, dx_l) * (180.0 / math.pi)

    dx_r = (lat_r[:, 0] - med_r[:, 0]).abs().clamp_min(1e-3)
    dy_up_r = med_r[:, 1] - lat_r[:, 1]
    tilt_r = torch.atan2(dy_up_r, dx_r) * (180.0 / math.pi)
    canthal_tilt = 0.5 * (tilt_l + tilt_r)

    # Differentiable softmin temperature over y (smaller image y = higher arch peak) along normalized arc parameter s in [0, 1]
    arc_s = torch.linspace(0.0, 1.0, 9, device=lm_px_norm.device, dtype=lm_px_norm.dtype)[None, :]
    w_peak_l = F.softmax(-up_l[:, :, 1] * 40.0, dim=-1)
    w_peak_r = F.softmax(-up_r[:, :, 1] * 40.0, dim=-1)
    arch_skew = 0.5 * ((w_peak_l * arc_s).sum(dim=-1) + (w_peak_r * arc_s).sum(dim=-1))

    w_l = (eye_l[:, :, 0].max(dim=-1).values - eye_l[:, :, 0].min(dim=-1).values).clamp_min(1e-3)
    h_l = (eye_l[:, :, 1].max(dim=-1).values - eye_l[:, :, 1].min(dim=-1).values).clamp_min(1e-3)
    w_r = (eye_r[:, :, 0].max(dim=-1).values - eye_r[:, :, 0].min(dim=-1).values).clamp_min(1e-3)
    h_r = (eye_r[:, :, 1].max(dim=-1).values - eye_r[:, :, 1].min(dim=-1).values).clamp_min(1e-3)
    aspect = 0.5 * (h_l / w_l + h_r / w_r)

    eye_w_mean = 0.5 * (w_l + w_r)
    fw = face_width_norm if face_width_norm is not None else lm_px_norm.new_full((lm_px_norm.shape[0],), 0.42)
    fh = face_height_norm if face_height_norm is not None else lm_px_norm.new_full((lm_px_norm.shape[0],), 0.52)
    fw = fw.clamp_min(0.15)
    fh = fh.clamp_min(0.15)

    eye_to_fw = eye_w_mean / fw
    cx_l = eye_l[:, :, 0].mean(dim=-1)
    cx_r = eye_r[:, :, 0].mean(dim=-1)
    interocular = (cx_l - cx_r).abs() / fw

    cy_eyes = 0.5 * (eye_l[:, :, 1].mean(dim=-1) + eye_r[:, :, 1].mean(dim=-1))
    cy_mouth = mouth[:, :, 1].mean(dim=-1)
    vert_ratio = (cy_mouth - cy_eyes).abs() / fh

    return torch.stack([canthal_tilt, arch_skew, aspect, eye_to_fw, interocular, vert_ratio], dim=-1)


def sam3_contour_dt_and_ratio_loss(
    lm_px_norm: torch.Tensor,
    dt_fields: torch.Tensor,
    hair_occ_mask: torch.Tensor,
    gt_ratios: torch.Tensor,
    ratio_valid: torch.Tensor,
    face_w_norm: Optional[torch.Tensor] = None,
    face_h_norm: Optional[torch.Tensor] = None,
) -> Dict[str, torch.Tensor]:
    """Differentiable SAM 3 unoccluded 2D boundary distance-field loss + 6 perceptual facial identity ratio loss.

    Args:
      lm_px_norm: (B, 58, 2) in [0, 1]^2
      dt_fields: (B, 4, 128, 128) for (0=eye, 1=eyebrow, 2=mouth, 3=nose)
      hair_occ_mask: (B, 1, 128, 128) in [0, 1]
      gt_ratios: (B, 6)
      ratio_valid: (B, 6)
    """
    grid = (lm_px_norm * 2.0 - 1.0).clamp(-1.0, 1.0)[:, :, None, :]  # (B, 58, 1, 2)
    occ_at_lm = F.grid_sample(hair_occ_mask.float(), grid, mode="bilinear", padding_mode="border", align_corners=False)
    vis_w = (1.0 - occ_at_lm.squeeze(-1).squeeze(1)).clamp(0.0, 1.0)  # (B, 58)

    dt_sampled = F.grid_sample(dt_fields.float(), grid, mode="bilinear", padding_mode="border", align_corners=False).squeeze(-1)
    # dt_sampled: (B, 4, 58) -> slice 0..36 on ch 0 (eyes), 36..46 on ch 1 (brows), 46..58 on ch 2 (mouth)
    eye_has = (dt_fields[:, 0].amax(dim=(-2, -1)) > 1e-3).float()[:, None]
    brow_has = (dt_fields[:, 1].amax(dim=(-2, -1)) > 1e-3).float()[:, None]
    mouth_has = (dt_fields[:, 2].amax(dim=(-2, -1)) > 1e-3).float()[:, None]

    eye_dt = dt_sampled[:, 0, 0:36] * vis_w[:, 0:36] * eye_has
    brow_dt = dt_sampled[:, 1, 36:46] * vis_w[:, 36:46] * brow_has
    mouth_dt = dt_sampled[:, 2, 46:58] * vis_w[:, 46:58] * mouth_has

    denom = (
        (vis_w[:, 0:36] * eye_has).sum()
        + (vis_w[:, 36:46] * brow_has).sum()
        + (vis_w[:, 46:58] * mouth_has).sum()
    ).clamp_min(1.0)
    l_dt = (eye_dt.sum() + brow_dt.sum() + mouth_dt.sum()) / denom

    pred_ratios = compute_projected_identity_ratios_torch(lm_px_norm, face_w_norm, face_h_norm)
    # Normalize tilt degrees by 15.0 deg so all 6 ratio terms have balanced ~O(0.1) scale
    scale_vec = lm_px_norm.new_tensor([15.0, 1.0, 1.0, 1.0, 1.0, 1.0])[None, :]
    diff_r = F.smooth_l1_loss(pred_ratios / scale_vec, gt_ratios.float() / scale_vec, reduction="none", beta=0.04)
    rv = ratio_valid.float()
    l_ratios = (diff_r * rv).sum() / rv.sum().clamp_min(1.0)

    tilt_mae_deg = ((pred_ratios[:, 0] - gt_ratios[:, 0]).abs() * rv[:, 0]).sum() / rv[:, 0].sum().clamp_min(1.0)
    return {
        "dt": l_dt,
        "ratios": l_ratios,
        "tilt_mae_deg": tilt_mae_deg,
        "pred_ratios": pred_ratios,
    }


class BlockCholeskyModuleBasis(nn.Module):
    """Pre-factored 1D ring/grid Screened-Poisson Cholesky basis (M_nodes=16) for fast per-slot smooth contour/module morphing."""

    def __init__(self, m_nodes: int = 16, lam: float = 0.25) -> None:
        super().__init__()
        self.m_nodes = m_nodes
        lap = np.zeros((m_nodes, m_nodes), dtype=np.float64)
        for i in range(m_nodes):
            lap[i, i] = 2.0
            lap[i, (i - 1) % m_nodes] = -1.0
            lap[i, (i + 1) % m_nodes] = -1.0
        sys_m = np.eye(m_nodes, dtype=np.float64) + lam * (lap.T @ lap)
        chol = np.linalg.cholesky(sys_m).astype(np.float32)
        self.register_buffer("chol", torch.from_numpy(chol))
        self.register_buffer("lap_t", torch.from_numpy(lap.T.astype(np.float32)))
        self.lam = float(lam)

        angles = torch.linspace(-math.pi, math.pi * (1.0 - 2.0 / m_nodes), m_nodes)
        unit_ring = torch.stack([angles.cos() * 0.5, angles.sin() * 0.32], dim=-1)  # canonical ellipse in [-0.5, 0.5]^2
        self.register_buffer("unit_ring_2d", unit_ring)

    def solve_smooth(self, anchor: torch.Tensor, lap_res: torch.Tensor) -> torch.Tensor:
        """Solve (I + lam L^T L) x = anchor + sqrt(lam) L^T lap_res in FP32 for shape (..., M, D)."""
        orig_shape = anchor.shape
        d_dim = orig_shape[-1]
        a_flat = anchor.float().reshape(-1, self.m_nodes, d_dim)
        r_flat = lap_res.float().reshape(-1, self.m_nodes, d_dim)
        rhs = a_flat + math.sqrt(self.lam) * torch.einsum("ij,bjd->bid", self.lap_t, r_flat)
        sol = torch.cholesky_solve(rhs, self.chol.unsqueeze(0))
        return sol.reshape(orig_shape).to(anchor.dtype)


class NeuralContourDTHead(nn.Module):
    """Predicts 4-channel (eye, brow, mouth, nose) 2D boundary distance & gradient fields from 64x64 features for H3."""

    def __init__(self, in_ch: int = 48) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(in_ch, 48, kernel_size=3, padding=1),
            nn.GroupNorm(6, 48),
            nn.GELU(),
            nn.Upsample(scale_factor=2, mode="bilinear", align_corners=False),  # 128x128
            nn.Conv2d(48, 32, kernel_size=3, padding=1),
            nn.GroupNorm(4, 32),
            nn.GELU(),
            nn.Conv2d(32, 4 * 3, kernel_size=1),  # 4 parts x (D, grad_u, grad_v)
        )

    def forward(self, feat64: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        raw = self.net(feat64)
        bsz = raw.shape[0]
        raw = raw.view(bsz, 4, 3, 128, 128)
        dt_pred = torch.sigmoid(raw[:, :, 0])
        grad_pred = torch.tanh(raw[:, :, 1:3])
        return dt_pred, grad_pred


class CompositionalTotalHeadNet(nn.Module):
    """Dynamic & Promptable Slot-Query Network supporting H2 (1-stage RoI Compositional) and H3 (+ 2-stage DT-Gradient Refiner).

    Reuses 78.9% pretrained v3 vision/camera/highres-stem weights while generalizing from 5 fixed slots to:
      - Q_max = 16 dynamic slots (Slot 0 = Cranium, Slots 1..15 = variable 0..K eyes/brows/mouths/ears/appendages)
      - Arbitrary user-injected promptable slots: list of dicts {part_type, subtype, box_2d=[x0,y0,x1,y1], rot_deg}
      - Rotation-equivariant RoI 6x6 local feature grid (handles 90-deg vertical 3rd eyes zero-shot!)
      - Multi-style morphology routing (anime_sheet, globe_anatomical, furry_muzzle)
      - Per-slot Block-Cholesky contour/module deformation & 6 instance-local action channels.
    """

    def __init__(
        self,
        q_max: int = 16,
        dino_dim: int = 1024,
        d_model: int = 192,
        num_heads: int = 6,
        num_patches: int = 256,
        use_stage2_dt_refiner: bool = False,
    ) -> None:
        super().__init__()
        self.q_max = q_max
        self.d_model = d_model
        self.use_stage2_dt_refiner = use_stage2_dt_refiner

        # --- Shared Pretrained Backbone (exact parameter names matching TotalHeadIntentNet v3 for warm-start!) ---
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
        self.camera_head = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, d_model // 2),
            nn.SiLU(),
            nn.Linear(d_model // 2, 7),
        )
        self.mask_head = MaskFPNHead(d_model=d_model)
        self.highres_rgb_stem = nn.Sequential(
            nn.Conv2d(3, 32, kernel_size=3, stride=2, padding=1),
            nn.GroupNorm(4, 32),
            nn.GELU(),
            nn.Conv2d(32, 48, kernel_size=3, padding=1),
            nn.GroupNorm(6, 48),
            nn.GELU(),
        )
        self.rgb_patch_fuse = nn.Linear(48, d_model)
        nn.init.zeros_(self.rgb_patch_fuse.weight)
        nn.init.zeros_(self.rgb_patch_fuse.bias)
        self.dino_up64 = nn.Sequential(
            nn.Conv2d(d_model, 48, kernel_size=1),
            nn.GroupNorm(6, 48),
            nn.GELU(),
        )

        # --- New Dynamic & Promptable Compositional Slot Decoder ---
        self.slot_queries = nn.Parameter(torch.randn(1, q_max, d_model) * 0.02)
        self.part_type_emb = nn.Embedding(len(c.DYNAMIC_PART_TYPES), 32)
        self.subtype_emb = nn.Embedding(len(c.MORPHOLOGY_SUBTYPES), 16)
        self.user_prompt_proj = nn.Sequential(
            nn.Linear(32 + 16 + 5, d_model),
            nn.GELU(),
            nn.Linear(d_model, d_model),
        )

        self.slot_self1 = CrossAttentionBlock(d_model, num_heads=num_heads)
        self.slot_cross1 = CrossAttentionBlock(d_model, num_heads=num_heads)
        self.slot_self2 = CrossAttentionBlock(d_model, num_heads=num_heads)
        self.slot_cross2 = CrossAttentionBlock(d_model, num_heads=num_heads)

        # Coarse slot header: exist(1) + part_type(5) + subtype(3) + box_cxcywh(4) + rot_sin_cos(2) + depth_scale(2) = 17
        self.slot_coarse_head = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, d_model),
            nn.SiLU(),
            nn.Linear(d_model, 1 + len(c.DYNAMIC_PART_TYPES) + len(c.MORPHOLOGY_SUBTYPES) + 4 + 2 + 2),
        )

        # Rotation-equivariant 6x6 RoI grid encoder -> per-slot 16-node Block-Cholesky contour & 3D local morph + 6 actions
        self.roi_proj = nn.Sequential(
            nn.LayerNorm(48 * 36),
            nn.Linear(48 * 36, d_model),
            nn.GELU(),
            nn.Linear(d_model, d_model),
        )
        self.block_chol = BlockCholeskyModuleBasis(m_nodes=16, lam=0.20)
        # Predicts 16x(anchor_2d[2] + lap_2d[2] + local_3d[3]) + 6 actions x 16 x 3
        self.module_morph_head = nn.Sequential(
            nn.LayerNorm(d_model * 2),
            nn.Linear(d_model * 2, d_model),
            nn.SiLU(),
            nn.Linear(d_model, 16 * 7 + c.MAX_INSTANCE_LOCAL_ACTIONS * 16 * 3),
        )
        nn.init.normal_(self.module_morph_head[-1].weight, std=1e-3)
        nn.init.zeros_(self.module_morph_head[-1].bias)

        # H3 Stage-2 Neural Distance-Gradient Refiner
        if use_stage2_dt_refiner:
            self.dt_head = NeuralContourDTHead(in_ch=48)
            # Samples (48ch feat + 3ch [D, grad_u, grad_v]) at each of the 16 Stage-1 contour points -> refines 16x2 contour & box/tilt
            self.stage2_point_mlp = nn.Sequential(
                nn.LayerNorm(48 + 3 + 2),
                nn.Linear(48 + 3 + 2, 96),
                nn.GELU(),
                nn.Linear(96, 4),  # (d_anchor_2d[2], d_lap_2d[2])
            )
            nn.init.zeros_(self.stage2_point_mlp[-1].weight)
            nn.init.zeros_(self.stage2_point_mlp[-1].bias)

    def load_pretrained_v3_backbone(self, v3_state_dict: Dict[str, torch.Tensor]) -> List[str]:
        own = self.state_dict()
        loaded = []
        for k, v in v3_state_dict.items():
            if k in own and own[k].shape == v.shape:
                own[k].copy_(v)
                loaded.append(k)
        self.load_state_dict(own, strict=False)
        return loaded

    def encode_image(
        self,
        patches: torch.Tensor,
        cls_tok: torch.Tensor,
        rgb_feat64: Optional[torch.Tensor] = None,
    ) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        p = self.patch_proj(patches) + self.patch_pos
        if rgb_feat64 is not None:
            rgb_tok16 = F.adaptive_avg_pool2d(rgb_feat64, (16, 16)).flatten(2).transpose(1, 2)
            p = p + self.rgb_patch_fuse(rgb_tok16)
        g = self.cls_proj(cls_tok)[:, None, :]
        tokens = torch.cat([g, p], dim=1)
        tokens = self.img_self(tokens, tokens)
        return tokens, tokens[:, 0], tokens[:, 1:]

    def _sample_rotated_roi_6x6(
        self,
        feat64: torch.Tensor,
        boxes_xyxy: torch.Tensor,
        rot_rad: torch.Tensor,
    ) -> torch.Tensor:
        """Sample rotation-aligned 6x6 grid inside each slot's 2D box (B, Q, 48*36) for SE(2) instance equivariance."""
        bsz, q_num, _ = boxes_xyxy.shape
        cx = 0.5 * (boxes_xyxy[..., 0] + boxes_xyxy[..., 2])
        cy = 0.5 * (boxes_xyxy[..., 1] + boxes_xyxy[..., 3])
        bw = (boxes_xyxy[..., 2] - boxes_xyxy[..., 0]).clamp_min(0.03)
        bh = (boxes_xyxy[..., 3] - boxes_xyxy[..., 1]).clamp_min(0.03)

        lin = torch.linspace(-0.5, 0.5, 6, device=feat64.device, dtype=feat64.dtype)
        gy, gx = torch.meshgrid(lin, lin, indexing="ij")
        local_xy = torch.stack([gx.reshape(-1), gy.reshape(-1)], dim=-1)[None, None, :, :]  # (1, 1, 36, 2)

        scaled_x = local_xy[..., 0] * bw[:, :, None]
        scaled_y = local_xy[..., 1] * bh[:, :, None]
        ca = rot_rad.cos()[:, :, None]
        sa = rot_rad.sin()[:, :, None]
        rx = cx[:, :, None] + ca * scaled_x - sa * scaled_y
        ry = cy[:, :, None] + sa * scaled_x + ca * scaled_y

        grid = torch.stack([rx * 2.0 - 1.0, ry * 2.0 - 1.0], dim=-1).clamp(-1.0, 1.0)  # (B, Q, 36, 2)
        sampled = F.grid_sample(feat64, grid, mode="bilinear", padding_mode="border", align_corners=False)  # (B, 48, Q, 36)
        return sampled.permute(0, 2, 1, 3).contiguous().view(bsz, q_num, 48 * 36)

    def forward(
        self,
        patches: torch.Tensor,
        cls_tok: torch.Tensor,
        rgb_128: Optional[torch.Tensor] = None,
        user_injected_slots: Optional[List[List[Dict[str, Any]]]] = None,
        external_dt_fields: Optional[torch.Tensor] = None,
        external_dt_grads: Optional[torch.Tensor] = None,
    ) -> Dict[str, torch.Tensor]:
        bsz = patches.shape[0]
        dev = patches.device

        rgb_feat64 = self.highres_rgb_stem(rgb_128) if rgb_128 is not None else None
        img_tokens, global_ctx, spatial_tokens = self.encode_image(patches, cls_tok, rgb_feat64=rgb_feat64)
        cam_raw = self.camera_head(global_ctx)
        yaw_rad = 1.45 * torch.tanh(cam_raw[:, 0])
        pitch_rad = 0.65 * torch.tanh(cam_raw[:, 1])
        roll_rad = 0.45 * torch.tanh(cam_raw[:, 2])
        ortho_scale = torch.exp(0.45 * torch.tanh(cam_raw[:, 3]))
        tx = 0.35 * torch.tanh(cam_raw[:, 4])
        ty = 0.35 * torch.tanh(cam_raw[:, 5])
        cam_conf = torch.sigmoid(cam_raw[:, 6])
        c2w, proj_gl = build_weak_perspective_camera_matrices(yaw_rad, pitch_rad, roll_rad, ortho_scale, tx, ty)

        mask_logits = self.mask_head(spatial_tokens, out_hw=(128, 128))

        side = int(round(math.sqrt(spatial_tokens.shape[1])))
        dino_grid = spatial_tokens.transpose(1, 2).contiguous().view(bsz, self.d_model, side, side)
        feat64 = F.interpolate(self.dino_up64(dino_grid), size=(64, 64), mode="bilinear", align_corners=False)
        if rgb_feat64 is not None:
            feat64 = feat64 + rgb_feat64

        # Build initial Q_max queries; if user_injected_slots are given, probe auto exist_logits first to pick inactive slots!
        q_base = self.slot_queries.expand(bsz, -1, -1).clone() + global_ctx[:, None, :]
        q = q_base.clone()
        user_flag = torch.zeros((bsz, self.q_max), dtype=torch.uint8, device=dev)
        user_box_override = torch.zeros((bsz, self.q_max, 4), dtype=torch.float32, device=dev)
        user_rot_override = torch.zeros((bsz, self.q_max), dtype=torch.float32, device=dev)
        user_type_override = torch.zeros((bsz, self.q_max), dtype=torch.long, device=dev)
        user_sub_override = torch.zeros((bsz, self.q_max), dtype=torch.long, device=dev)

        if user_injected_slots is not None and any(len(s) > 0 for s in user_injected_slots):
            with torch.no_grad():
                qa = self.slot_self1(q_base, q_base)
                qa = self.slot_cross1(qa, img_tokens)
                qa = self.slot_self2(qa, qa)
                qa = self.slot_cross2(qa, img_tokens)
                auto_exist = self.slot_coarse_head(qa)[..., 0]
            for b_i, slot_list in enumerate(user_injected_slots):
                n_u = min(len(slot_list), max(self.q_max - 4, 1))
                if n_u <= 0:
                    continue
                free_slots = torch.argsort(auto_exist[b_i, 1:], descending=False)[:n_u] + 1
                for u_i, u_spec in enumerate(slot_list[:n_u]):
                    target_slot = int(free_slots[u_i].item())
                    pt_id = int(
                        c.DYNAMIC_PART_TYPE_TO_ID[u_spec["part_type"]]
                        if isinstance(u_spec["part_type"], str)
                        else u_spec["part_type"]
                    )
                    st_id = int(
                        c.MORPHOLOGY_SUBTYPE_TO_ID[u_spec.get("subtype", "anime_sheet")]
                        if isinstance(u_spec.get("subtype", "anime_sheet"), str)
                        else u_spec.get("subtype", 0)
                    )
                    bx = torch.tensor(u_spec["box_2d"], dtype=torch.float32, device=dev)
                    r_rad = math.radians(float(u_spec.get("rot_deg", 0.0)))
                    pose5 = torch.cat([bx, torch.tensor([r_rad], dtype=torch.float32, device=dev)], dim=0)
                    emb = torch.cat(
                        [
                            self.part_type_emb(torch.tensor(pt_id, device=dev)),
                            self.subtype_emb(torch.tensor(st_id, device=dev)),
                            pose5,
                        ],
                        dim=-1,
                    )
                    q[b_i, target_slot] = q[b_i, target_slot] + self.user_prompt_proj(emb)
                    user_flag[b_i, target_slot] = 1
                    user_box_override[b_i, target_slot] = bx
                    user_rot_override[b_i, target_slot] = r_rad
                    user_type_override[b_i, target_slot] = pt_id
                    user_sub_override[b_i, target_slot] = st_id

        q = self.slot_self1(q, q)
        q = self.slot_cross1(q, img_tokens)
        q = self.slot_self2(q, q)
        q = self.slot_cross2(q, img_tokens)

        n_pt = len(c.DYNAMIC_PART_TYPES)
        n_st = len(c.MORPHOLOGY_SUBTYPES)
        coarse = self.slot_coarse_head(q)
        exist_logits = coarse[..., 0]
        type_logits = coarse[..., 1 : 1 + n_pt]
        sub_logits = coarse[..., 1 + n_pt : 1 + n_pt + n_st]
        box_raw = coarse[..., 1 + n_pt + n_st : 1 + n_pt + n_st + 4]
        rot_sc = coarse[..., 1 + n_pt + n_st + 4 : 1 + n_pt + n_st + 6]
        depth_scale_raw = coarse[..., 1 + n_pt + n_st + 6 :]

        # Slot 0 is always the base Cranium!
        exist_prob = torch.sigmoid(exist_logits)
        exist_prob = exist_prob.clone()
        exist_prob[:, 0] = 1.0

        cx = torch.sigmoid(box_raw[..., 0])
        cy = torch.sigmoid(box_raw[..., 1])
        bw = 0.04 + 0.70 * torch.sigmoid(box_raw[..., 2])
        bh = 0.03 + 0.70 * torch.sigmoid(box_raw[..., 3])
        boxes_xyxy = torch.stack(
            [
                (cx - 0.5 * bw).clamp(0.0, 0.98),
                (cy - 0.5 * bh).clamp(0.0, 0.98),
                (cx + 0.5 * bw).clamp(0.02, 1.0),
                (cy + 0.5 * bh).clamp(0.02, 1.0),
            ],
            dim=-1,
        )
        slot_rot_rad = torch.atan2(rot_sc[..., 0], rot_sc[..., 1] + 1.0)  # biased near 0 rad initially

        # Apply exact user overrides on user-injected slots
        if user_flag.any():
            uf_bool = user_flag > 0
            exist_prob = torch.where(uf_bool, torch.ones_like(exist_prob), exist_prob)
            boxes_xyxy = torch.where(uf_bool[..., None], user_box_override, boxes_xyxy)
            slot_rot_rad = torch.where(uf_bool, user_rot_override, slot_rot_rad)
            type_one_hot = F.one_hot(user_type_override, num_classes=n_pt).float() * 20.0 - 10.0
            sub_one_hot = F.one_hot(user_sub_override, num_classes=n_st).float() * 20.0 - 10.0
            type_logits = torch.where(uf_bool[..., None], type_one_hot, type_logits)
            sub_logits = torch.where(uf_bool[..., None], sub_one_hot, sub_logits)

        roi_feat = self.roi_proj(self._sample_rotated_roi_6x6(feat64, boxes_xyxy, slot_rot_rad))
        fused_slot = torch.cat([q, roi_feat], dim=-1)
        morph_raw = self.module_morph_head(fused_slot)

        node_part = morph_raw[..., : 16 * 7].view(bsz, self.q_max, 16, 7)
        actions_local = 0.15 * torch.tanh(
            morph_raw[..., 16 * 7 :].view(bsz, self.q_max, c.MAX_INSTANCE_LOCAL_ACTIONS, 16, 3)
        )

        # Smooth 16-point local 2D contour offset via Block-Cholesky
        local_2d_delta = 0.25 * torch.tanh(
            self.block_chol.solve_smooth(node_part[..., 0:2], node_part[..., 2:4])
        )
        local_3d_dv = 0.20 * torch.tanh(node_part[..., 4:7])

        base_ring = self.block_chol.unit_ring_2d[None, None, :, :] + local_2d_delta  # (B, Q, 16, 2)
        b_cx = 0.5 * (boxes_xyxy[..., 0] + boxes_xyxy[..., 2])[:, :, None]
        b_cy = 0.5 * (boxes_xyxy[..., 1] + boxes_xyxy[..., 3])[:, :, None]
        b_w = (boxes_xyxy[..., 2] - boxes_xyxy[..., 0]).clamp_min(0.02)[:, :, None]
        b_h = (boxes_xyxy[..., 3] - boxes_xyxy[..., 1]).clamp_min(0.02)[:, :, None]
        ca = slot_rot_rad.cos()[:, :, None]
        sa = slot_rot_rad.sin()[:, :, None]
        sx = base_ring[..., 0] * b_w
        sy = base_ring[..., 1] * b_h
        c16_x = (b_cx + ca * sx - sa * sy).clamp(0.0, 1.0)
        c16_y = (b_cy + sa * sx + ca * sy).clamp(0.0, 1.0)
        contour_stage1 = torch.stack([c16_x, c16_y], dim=-1)  # (B, Q, 16, 2)

        contour_final = contour_stage1
        dt_pred, grad_pred = None, None

        # --- H3: Stage-2 Reprojected SAM-3 Distance-Gradient Residual Refiner ---
        if self.use_stage2_dt_refiner:
            dt_pred, grad_pred = self.dt_head(feat64)
            dt_use = external_dt_fields.float() if external_dt_fields is not None else dt_pred.detach()
            gr_use = external_dt_grads.float() if external_dt_grads is not None else grad_pred.detach()

            # Map each slot's predicted part_type to DT channel (eye_socket->0, brow_card->1, oral_nasal->2, else->0)
            pt_idx = type_logits.argmax(dim=-1)  # (B, Q)
            dt_ch = torch.where(pt_idx == 1, 0, torch.where(pt_idx == 2, 1, torch.where(pt_idx == 3, 2, 0)))

            grid_pts = (contour_stage1 * 2.0 - 1.0).clamp(-1.0, 1.0)  # (B, Q, 16, 2)
            f_pts = F.grid_sample(feat64, grid_pts, mode="bilinear", padding_mode="border", align_corners=False)  # (B, 48, Q, 16)
            f_pts = f_pts.permute(0, 2, 3, 1)  # (B, Q, 16, 48)

            d_all = F.grid_sample(dt_use, grid_pts, mode="bilinear", padding_mode="border", align_corners=False)  # (B, 4, Q, 16)
            gr_flat = gr_use.view(bsz, 8, 128, 128)
            g_all = F.grid_sample(gr_flat, grid_pts, mode="bilinear", padding_mode="border", align_corners=False).view(bsz, 4, 2, self.q_max, 16)

            ch_gather_d = dt_ch[:, None, :, None].expand(bsz, 1, self.q_max, 16)
            d_sel = torch.gather(d_all, 1, ch_gather_d).squeeze(1)[..., None]  # (B, Q, 16, 1)
            ch_gather_g = dt_ch[:, None, None, :, None].expand(bsz, 1, 2, self.q_max, 16)
            g_sel = torch.gather(g_all, 1, ch_gather_g).squeeze(1).permute(0, 2, 3, 1)  # (B, Q, 16, 2)

            ref_in = torch.cat([f_pts, d_sel, g_sel, grid_pts], dim=-1)
            ref_raw = self.stage2_point_mlp(ref_in)
            ref_delta = 0.08 * torch.tanh(self.block_chol.solve_smooth(ref_raw[..., 0:2], ref_raw[..., 2:4]))
            contour_final = (contour_stage1 + ref_delta).clamp(0.0, 1.0)

        # Lift 2D box center + predicted depth/scale through inverse weak-perspective camera into canonical 3D SIM(3) pose!
        ndc_x = (0.5 * (boxes_xyxy[..., 0] + boxes_xyxy[..., 2])) * 2.0 - 1.0
        ndc_y = 1.0 - (0.5 * (boxes_xyxy[..., 1] + boxes_xyxy[..., 3])) * 2.0
        s_cam = ortho_scale[:, None].clamp_min(0.35)
        cam_x = (ndc_x - tx[:, None]) / s_cam
        cam_y = (ndc_y - ty[:, None]) / s_cam
        cam_depth_offset = -0.38 + 0.25 * torch.tanh(depth_scale_raw[..., 0])  # front surface sits around Y_canon ~ -0.45
        # At front view: x_canon = cam_x, z_canon = cam_y, y_canon = cam_depth_offset; rotate by yaw_rad around Z
        cy_w = yaw_rad.cos()[:, None]
        sy_w = yaw_rad.sin()[:, None]
        x_can = cy_w * cam_x - sy_w * cam_depth_offset
        y_can = sy_w * cam_x + cy_w * cam_depth_offset
        z_can = cam_y
        log_slot_scale = 0.5 * torch.tanh(depth_scale_raw[..., 1])
        sim3_pose = torch.stack(
            [
                x_can,
                y_can,
                z_can,
                log_slot_scale,
                torch.zeros_like(slot_rot_rad),
                slot_rot_rad,
                yaw_rad[:, None].expand_as(slot_rot_rad),
            ],
            dim=-1,
        )

        return {
            "yaw_rad": yaw_rad,
            "pitch_rad": pitch_rad,
            "roll_rad": roll_rad,
            "cam_conf": cam_conf,
            "camera_to_canonical": c2w,
            "projection_gl": proj_gl,
            "mask_logits": mask_logits,
            "slot_exist_logits": exist_logits,
            "slot_exist_prob": exist_prob,
            "slot_type_logits": type_logits,
            "slot_subtype_logits": sub_logits,
            "slot_box_2d": boxes_xyxy,
            "slot_rot_rad": slot_rot_rad,
            "slot_contour_stage1": contour_stage1,
            "slot_contour_2d": contour_final,
            "slot_sim3_pose": sim3_pose,
            "slot_local_dv": local_3d_dv,
            "slot_local_actions": actions_local,
            "slot_user_injected": user_flag,
            "dt_pred": dt_pred,
            "grad_pred": grad_pred,
        }


def build_compositional_packet_from_output(
    out: Dict[str, torch.Tensor],
    run_id: str,
    sample_id: str,
    image_sha256: str,
    checkpoint_sha256: str | None,
    image_hw: Tuple[int, int],
    batch_index: int = 0,
) -> Tuple[Dict[str, Any], Dict[str, np.ndarray]]:
    """Serialize batch item into validated total.head.compositional/1 JSON + NPZ dict."""
    h_px, w_px = image_hw
    q_max = int(out["slot_exist_prob"].shape[1])
    arrays: Dict[str, np.ndarray] = {
        "slot_exist_prob": out["slot_exist_prob"][batch_index].detach().float().cpu().numpy(),
        "slot_part_type": out["slot_type_logits"][batch_index].argmax(dim=-1).detach().cpu().numpy().astype(np.int32),
        "slot_subtype": out["slot_subtype_logits"][batch_index].argmax(dim=-1).detach().cpu().numpy().astype(np.int32),
        "slot_sim3_pose": out["slot_sim3_pose"][batch_index].detach().float().cpu().numpy(),
        "slot_box_2d": out["slot_box_2d"][batch_index].detach().float().cpu().numpy(),
        "slot_contour_2d": out["slot_contour_2d"][batch_index].detach().float().cpu().numpy(),
        "slot_user_injected": out["slot_user_injected"][batch_index].detach().cpu().numpy().astype(np.uint8),
        "slot_local_dv": out["slot_local_dv"][batch_index].detach().float().cpu().numpy(),
        "slot_local_actions": out["slot_local_actions"][batch_index].detach().float().cpu().numpy(),
        "masks": torch.sigmoid(out["mask_logits"][batch_index]).detach().cpu().numpy().astype(np.float16),
    }
    meta: Dict[str, Any] = {
        "schema": c.COMPOSITIONAL_SCHEMA_V1,
        "run_id": run_id,
        "sample_id": sample_id,
        "image_sha256": image_sha256,
        "checkpoint_sha256": checkpoint_sha256,
        "num_max_slots": q_max,
        "camera": {
            "width_px": int(w_px),
            "height_px": int(h_px),
            "model": "weak_perspective_gl_v1",
            "camera_to_canonical": out["camera_to_canonical"][batch_index].detach().float().cpu().tolist(),
            "projection_gl": out["projection_gl"][batch_index].detach().float().cpu().tolist(),
            "confidence": float(out["cam_conf"][batch_index].detach().float().cpu().item()),
        },
        "active_slots_summary": [
            {
                "slot_index": int(k),
                "part_type": c.DYNAMIC_PART_TYPES[int(arrays["slot_part_type"][k])],
                "subtype": c.MORPHOLOGY_SUBTYPES[int(arrays["slot_subtype"][k])],
                "exist_prob": round(float(arrays["slot_exist_prob"][k]), 4),
                "user_injected": bool(arrays["slot_user_injected"][k]),
            }
            for k in range(q_max)
            if float(arrays["slot_exist_prob"][k]) >= 0.5 or bool(arrays["slot_user_injected"][k])
        ],
    }
    c.validate_compositional_slot_packet(meta, arrays)
    return meta, arrays
