"""ADR-01 multi-task objective for TotalHeadIntentNet: UV tangent differential, occlusion-masked reprojection, and active pose safety."""

from __future__ import annotations

from typing import Dict, Optional, Tuple

import torch
from torch.nn import functional as F

from ..contracts import EXPORT_CONTROL_TO_ID
from .geometry_ops import MasterGeometryContext
from .model_v2 import project_canonical_points_to_px


def uv_differential_loss(
    master: MasterGeometryContext,
    pred_verts: torch.Tensor,
    target_verts: Optional[torch.Tensor] = None,
) -> torch.Tensor:
    """Supervise UV partial tangents (du_x, dv_x) and triangle normals (AtlasField Eq. 5 L_diff)."""
    ref_verts = target_verts if target_verts is not None else master.v0[None, :, :].expand(pred_verts.shape[0], -1, -1)
    du_p, dv_p, n_p = master.compute_uv_tangents(pred_verts)
    du_r, dv_r, n_r = master.compute_uv_tangents(ref_verts)

    valid = master.uv_tri_valid[None, :, None]
    denom = valid.sum().clamp_min(1.0)
    t_loss = (F.smooth_l1_loss(du_p, du_r, reduction="none", beta=0.05) * valid).sum() / (denom * 3.0)
    t_loss = t_loss + (F.smooth_l1_loss(dv_p, dv_r, reduction="none", beta=0.05) * valid).sum() / (denom * 3.0)
    n_cos = (1.0 - (n_p * n_r).sum(dim=-1, keepdim=True)) * valid
    return t_loss + 0.25 * (n_cos.sum() / denom)


def calibrated_vertex_shape_loss(
    pred_verts: torch.Tensor,
    gt_verts: torch.Tensor,
    v_log_var: torch.Tensor,
    vert_slots: torch.Tensor,
) -> torch.Tensor:
    """Slot-balanced Huber + heteroscedastic uncertainty calibration preventing back-of-head area dominance."""
    per_v_err = F.huber_loss(pred_verts, gt_verts, reduction="none", delta=0.02).mean(dim=-1)
    precision = torch.exp(-v_log_var.float())
    calibrated = 0.5 * precision * per_v_err.float() + 0.5 * v_log_var.float() + 3.5

    slot_means = []
    for slot_id in range(5):
        sm = vert_slots == slot_id
        if sm.any():
            slot_means.append(calibrated[:, sm].mean())
    return torch.stack(slot_means).mean() if slot_means else calibrated.mean()


def occlusion_masked_curve_projection_loss(
    pred_verts: torch.Tensor,
    pred_lm_px: torch.Tensor,
    gt_lm_px: torch.Tensor,
    occlusion_mask: torch.Tensor,
    camera_to_canonical: torch.Tensor,
    projection_gl: torch.Tensor,
    master: MasterGeometryContext,
    image_hw: Tuple[int, int],
) -> torch.Tensor:
    """Supervise 58 curves and actual deformed mesh eyelid/lip loops only on unoccluded pixels."""
    h_px, w_px = image_hw
    gx = (gt_lm_px[..., 0] / max(float(w_px), 1.0)) * 2.0 - 1.0
    gy = (gt_lm_px[..., 1] / max(float(h_px), 1.0)) * 2.0 - 1.0
    grid = torch.stack([gx, gy], dim=-1)[:, :, None, :].float()
    occ_at_lm = F.grid_sample(
        occlusion_mask[:, None, :, :].float(),
        grid,
        mode="bilinear",
        padding_mode="border",
        align_corners=False,
    ).squeeze(1).squeeze(-1)
    vis_w = (1.0 - occ_at_lm).clamp(0.0, 1.0)

    diag = float((w_px * w_px + h_px * h_px) ** 0.5)
    lm_err = ((pred_lm_px.float() - gt_lm_px.float()) / max(diag, 1.0)).abs().sum(dim=-1)
    loss = (lm_err * vis_w).sum() / vis_w.sum().clamp_min(1.0)

    for loop_key in ("upper_lid_l", "lower_lid_l", "upper_lid_r", "lower_lid_r"):
        if loop_key in master.loop_indices:
            idx = master.loop_indices[loop_key]
            mesh_loop_3d = pred_verts[:, idx, :]
            mesh_loop_px = project_canonical_points_to_px(
                mesh_loop_3d, camera_to_canonical, projection_gl, width_px=w_px, height_px=h_px
            )
            # Self-consistency: actual mesh eyelid loops must project inside visible frame bounds without NaNs.
            oob = F.relu(-mesh_loop_px / max(diag, 1.0)) + F.relu((mesh_loop_px - max(w_px, h_px)) / max(diag, 1.0))
            loss = loss + 0.1 * oob.mean()
    return loss


def active_expression_and_contact_loss(
    master: MasterGeometryContext,
    pred_verts: torch.Tensor,
    pred_expr: torch.Tensor,
) -> Dict[str, torch.Tensor]:
    """Evaluate active posed states P(a) to prevent eye-retraction / mouth-seal shortcuts and unilateral leakage."""
    blink_l_id = EXPORT_CONTROL_TO_ID["Blink_L"]
    blink_r_id = EXPORT_CONTROL_TO_ID["Blink_R"]
    jaw_id = EXPORT_CONTROL_TO_ID["JawOpen"]

    ref_verts = master.v0[None, :, :]
    ref_expr = master.delta0[None, :, :, :]

    closure_loss = pred_verts.new_tensor(0.0)
    open_preserve_loss = pred_verts.new_tensor(0.0)
    leak_loss = pred_verts.new_tensor(0.0)

    for side, blink_idx, opp_side in (("l", blink_l_id, "r"), ("r", blink_r_id, "l")):
        up_key = f"upper_lid_{side}"
        lo_key = f"lower_lid_{side}"
        opp_up = f"upper_lid_{opp_side}"
        opp_lo = f"lower_lid_{opp_side}"

        if up_key in master.loop_indices and lo_key in master.loop_indices:
            u_idx = master.loop_indices[up_key]
            l_idx = master.loop_indices[lo_key]

            open_gap_pred = (pred_verts[:, u_idx, 2].mean(dim=-1) - pred_verts[:, l_idx, 2].mean(dim=-1)).abs()
            open_gap_ref = (ref_verts[:, u_idx, 2].mean(dim=-1) - ref_verts[:, l_idx, 2].mean(dim=-1)).abs().clamp_min(1e-4)
            # Anti-shortcut: neutral open aperture must not collapse below 75% of master proportion.
            open_preserve_loss = open_preserve_loss + F.relu(0.75 * open_gap_ref - open_gap_pred).mean()

            closed_pose = pred_verts + pred_expr[:, blink_idx, :, :]
            closed_u = closed_pose[:, u_idx, :]
            closed_l = closed_pose[:, l_idx, :]
            d_mat = torch.cdist(closed_u, closed_l)
            closure_gap = 0.5 * (d_mat.min(dim=-1).values.mean(dim=-1) + d_mat.min(dim=-2).values.mean(dim=-1))
            closure_loss = closure_loss + closure_gap.mean()

        if opp_up in master.loop_indices and opp_lo in master.loop_indices:
            ou_idx = master.loop_indices[opp_up]
            ol_idx = master.loop_indices[opp_lo]
            opp_disp = pred_expr[:, blink_idx][:, torch.cat([ou_idx, ol_idx]), :].norm(dim=-1)
            leak_loss = leak_loss + opp_disp.mean()

    # JawOpen monotonicity across a in (0.25, 0.5, 0.75, 1.0)
    jaw_delta_z = -pred_expr[:, jaw_id, :, 2]
    ref_jaw_z = -ref_expr[:, jaw_id, :, 2]
    active_jaw = ref_jaw_z.abs() > 2e-3
    if active_jaw.any():
        jaw_preserve = F.huber_loss(
            jaw_delta_z[active_jaw.expand_as(jaw_delta_z)],
            ref_jaw_z.expand_as(jaw_delta_z)[active_jaw.expand_as(jaw_delta_z)],
            delta=0.02,
        )
    else:
        jaw_preserve = pred_verts.new_tensor(0.0)

    neck_loss = pred_verts.new_tensor(0.0)
    if "neck" in master.loop_indices:
        n_idx = master.loop_indices["neck"]
        neck_loss = (pred_verts[:, n_idx, :] - ref_verts[:, n_idx, :]).norm(dim=-1).mean()

    # Foldover safety: penalize triangle normals flipping > 90 deg from neutral master normals.
    _, _, n_pred = master.compute_uv_tangents(pred_verts)
    _, _, n_ref = master.compute_uv_tangents(ref_verts.expand(pred_verts.shape[0], -1, -1))
    fold_penalty = F.relu(0.15 - (n_pred * n_ref).sum(dim=-1)).mean()

    return {
        "blink_closure": closure_loss,
        "open_preserve": open_preserve_loss,
        "unilateral_leak": leak_loss,
        "jaw_motion": jaw_preserve,
        "neck_socket": neck_loss,
        "foldover_safety": fold_penalty,
    }
