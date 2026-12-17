"""Zero-leakage RTX 5070 Ti trainer for TotalHeadIntentNet (total.head.intent/1)."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import random
import struct
import sys
import time
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image
from scipy.spatial.transform import Rotation as R
import torch
from torch.nn import functional as F

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head import contracts as c  # noqa: E402
from total_head.gpu_lease import acquire_gpu_lease  # noqa: E402
from total_head.losses import part_chamfer_and_normal_loss, sample_pred_surface_points  # noqa: E402
from total_head.intent.geometry_ops import MasterGeometryContext  # noqa: E402
from total_head.intent.losses_v2 import (  # noqa: E402
    active_expression_and_contact_loss,
    uv_differential_loss,
)
from total_head.intent.model_v2 import TotalHeadIntentNet, build_weak_perspective_camera_matrices, project_canonical_points_to_px  # noqa: E402


def load_master_context(master_dir: Path, device: torch.device) -> Tuple[Dict[str, Any], MasterGeometryContext, torch.Tensor]:
    catalog = json.loads((master_dir / "catalog.json").read_text(encoding="utf-8"))
    arrays = c.load_npz_strict(master_dir / "master.npz")
    c.validate_master_bundle(catalog, arrays)

    loops: Dict[str, np.ndarray] = {}
    loop_names = catalog.get("loop_names", [])
    offsets = arrays["loop_offsets"]
    loop_vid = arrays["loop_vid"]
    for idx, name in enumerate(loop_names):
        loops[str(name)] = loop_vid[offsets[idx] : offsets[idx + 1]]

    ctx = MasterGeometryContext(
        master_id=str(catalog["master_id"]),
        topology_sha256=str(catalog["topology_sha256"]),
        v0=arrays["V0"],
        faces=arrays["faces"],
        face_slot=arrays["face_slot"],
        uv0=arrays["uv0"],
        delta0=arrays["delta0"],
        loops=loops,
    ).to(device)

    if "landmarks_58" in arrays:
        arch_lm = torch.as_tensor(arrays["landmarks_58"], dtype=torch.float32, device=device)
    else:
        arch_lm = derive_canonical_58_landmarks(ctx.v0, ctx.vert_slots, loops)
    return catalog, ctx, arch_lm


def _resample_sorted(pts: torch.Tensor, order_vals: torch.Tensor, target_k: int, descending: bool = False) -> torch.Tensor:
    order = torch.argsort(order_vals, descending=descending)
    ordered = pts[order]
    idx = torch.linspace(0, max(len(ordered) - 1, 0), target_k, device=pts.device).round().long()
    return ordered[idx]


def derive_canonical_58_landmarks(
    v0: torch.Tensor,
    vert_slots: torch.Tensor,
    loops: Dict[str, np.ndarray],
) -> torch.Tensor:
    """Resample master loops & slot-3 eyebrows into the exact 58 canonical landmark order (medial->lateral |x| ascending)."""
    out = torch.zeros((c.NUM_LANDMARK_PTS, 3), dtype=torch.float32, device=v0.device)

    for key in ("upper_lid_l", "lower_lid_l", "upper_lid_r", "lower_lid_r"):
        sl = c.LANDMARK_SLICES[key]
        target_k = sl.stop - sl.start
        if key in loops and len(loops[key]) > 0:
            pts = v0[torch.as_tensor(loops[key], dtype=torch.long, device=v0.device)]
            out[sl] = _resample_sorted(pts, pts[:, 0].abs(), target_k, descending=False)

    lid_z_top = float(out[:36, 2].max().item()) if out[:36].abs().sum() > 0 else -0.02
    brow_thresh_z = lid_z_top + 0.02
    slot3_mask = vert_slots == 3
    for brow_key, is_left in (("brow_l", True), ("brow_r", False)):
        sl = c.LANDMARK_SLICES[brow_key]
        target_k = sl.stop - sl.start
        if brow_key in loops and len(loops[brow_key]) > 0:
            pts = v0[torch.as_tensor(loops[brow_key], dtype=torch.long, device=v0.device)]
            out[sl] = _resample_sorted(pts, pts[:, 0].abs(), target_k, descending=False)
        else:
            side_m = slot3_mask & (v0[:, 2] > brow_thresh_z) & (v0[:, 0] > 0.02 if is_left else v0[:, 0] < -0.02)
            if not side_m.any():
                side_m = slot3_mask & (v0[:, 0] > 0.02 if is_left else v0[:, 0] < -0.02)
            if side_m.any():
                pts = v0[side_m]
                out[sl] = _resample_sorted(pts, pts[:, 0].abs(), target_k, descending=False)

    sl_mouth = c.LANDMARK_SLICES["mouth_outer"]
    if "upper_lip" in loops and "lower_lip" in loops and len(loops["upper_lip"]) > 0 and len(loops["lower_lip"]) > 0:
        up_pts = v0[torch.as_tensor(loops["upper_lip"], dtype=torch.long, device=v0.device)]
        lo_pts = v0[torch.as_tensor(loops["lower_lip"], dtype=torch.long, device=v0.device)]
        up_6 = _resample_sorted(up_pts, up_pts[:, 0], 6, descending=False)
        lo_6 = _resample_sorted(lo_pts, lo_pts[:, 0], 6, descending=True)
        out[sl_mouth] = torch.cat([up_6, lo_6], dim=0)
    elif "mouth_outer" in loops and len(loops["mouth_outer"]) > 0:
        pts = v0[torch.as_tensor(loops["mouth_outer"], dtype=torch.long, device=v0.device)]
        idx = torch.linspace(0, max(len(pts) - 1, 0), 12, device=v0.device).round().long()
        out[sl_mouth] = pts[idx]
    return out


def _read_vrm_head_z(sid: str, fallback_z: float) -> float:
    """Read exact VRM head-bone world Y (Blender Z-up) from GLB JSON chunk for sub-pixel camera calibration."""
    vrm_p = ROOT / "data" / "raw" / "vipe" / f"{sid}.vrm"
    if not vrm_p.exists() or vrm_p.stat().st_size < 64:
        return fallback_z
    try:
        header = vrm_p.read_bytes()[:20]
        j_len = struct.unpack_from("<I", header, 12)[0]
        with vrm_p.open("rb") as fh:
            fh.seek(20)
            gltf = json.loads(fh.read(j_len).decode("utf-8"))
        nodes = gltf.get("nodes", [])
        parent = {c_i: i for i, n in enumerate(nodes) for c_i in n.get("children", [])}

        def local_mat(n: Dict[str, Any]) -> np.ndarray:
            if "matrix" in n:
                return np.array(n["matrix"], dtype=np.float64).reshape(4, 4).T
            m = np.eye(4, dtype=np.float64)
            if "scale" in n:
                m[:3, :3] = np.diag(n["scale"])
            if "rotation" in n:
                m[:3, :3] = R.from_quat(n["rotation"]).as_matrix() @ m[:3, :3]
            if "translation" in n:
                m[:3, 3] = n["translation"]
            return m

        for i, n in enumerate(nodes):
            if str(n.get("name", "")).lower() == "head":
                chain, cur = [], i
                while cur is not None:
                    chain.append(cur)
                    cur = parent.get(cur)
                mat = np.eye(4, dtype=np.float64)
                for idx in reversed(chain):
                    mat = mat @ local_mat(nodes[idx])
                return float(mat[1, 3])
    except Exception:
        return fallback_z
    return fallback_z


def _compute_vipe_view_camera_params(
    box_center: np.ndarray,
    box_scale: float,
    landmarks_canon: np.ndarray,
    head_z: float,
    yaw_deg: float,
) -> Tuple[float, float, float]:
    """Compute sub-pixel weak-perspective (s_ndc, tx_ndc, ty_ndc) matching VIPE 50mm/36mm Blender camera."""
    p_post = landmarks_canon.astype(np.float64) * float(box_scale) + box_center[None, :].astype(np.float64)
    p_pre = np.stack([-p_post[:, 0], -p_post[:, 1], p_post[:, 2]], axis=-1)
    rad = math.radians(float(yaw_deg))
    cam_center = np.array([0.0, 0.0, float(head_z) + 0.09], dtype=np.float64)
    cam_loc = cam_center + np.array([-0.65 * math.sin(rad), 0.65 * math.cos(rad), 0.0], dtype=np.float64)
    fwd = (cam_center - cam_loc) / np.linalg.norm(cam_center - cam_loc)
    right = np.cross(fwd, np.array([0.0, 0.0, 1.0], dtype=np.float64))
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)

    f_ndc = 2.0 * 50.0 / 36.0
    z_mean = float(((p_pre - cam_loc[None, :]) @ fwd).mean())
    half_span = max(z_mean / f_ndc, 1e-4)
    s_ndc = float(np.clip(box_scale / half_span, 0.35, 1.5))

    bc_pre = np.array([-box_center[0], -box_center[1], box_center[2]], dtype=np.float64)
    rel_c = bc_pre - cam_loc
    tx_ndc = float(np.clip((rel_c @ right) / half_span, -0.45, 0.45))
    ty_ndc = float(np.clip((rel_c @ up) / half_span, -0.45, 0.45))
    return s_ndc, tx_ndc, ty_ndc


def _build_view_target_masks_128(
    render_paths: List[str],
    surf_pts: np.ndarray,
    surf_parts: np.ndarray,
    yaws_deg: np.ndarray,
    view_cam_params: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray]:
    """Build (V_views, 6, 128, 128) float16 target masks and (V_views, 3, 128, 128) float16 RGB crops."""
    num_views = len(yaws_deg)
    masks_all = np.zeros((num_views, 6, 128, 128), dtype=np.float16)
    rgbs_all = np.zeros((num_views, 3, 128, 128), dtype=np.float16)
    pts_t = torch.as_tensor(surf_pts, dtype=torch.float32)[None]

    for v_idx in range(num_views):
        yaw_r = torch.tensor([float(yaws_deg[v_idx]) * (math.pi / 180.0)], dtype=torch.float32)
        z0 = torch.zeros(1, dtype=torch.float32)
        s_val, tx_val, ty_val = [float(x) for x in view_cam_params[v_idx]]
        s_t = torch.tensor([s_val], dtype=torch.float32)
        tx_t = torch.tensor([tx_val], dtype=torch.float32)
        ty_t = torch.tensor([ty_val], dtype=torch.float32)
        c2w, proj = build_weak_perspective_camera_matrices(yaw_r, z0, z0, s_t, tx_t, ty_t)
        px = project_canonical_points_to_px(pts_t, c2w, proj, 128, 128)[0].numpy()
        xs = np.clip(np.round(px[:, 0]).astype(np.int32), 0, 127)
        ys = np.clip(np.round(px[:, 1]).astype(np.int32), 0, 127)

        raw_part_grid = np.zeros((5, 128, 128), dtype=np.float32)
        for slot_id in range(5):
            sm = surf_parts == slot_id
            if np.any(sm):
                raw_part_grid[slot_id, ys[sm], xs[sm]] = 1.0
        dilated = F.max_pool2d(torch.from_numpy(raw_part_grid)[None], kernel_size=5, stride=1, padding=2)[0].numpy()

        fg = np.zeros((128, 128), dtype=np.float32)
        skin_color_ref = None
        if v_idx < len(render_paths):
            rp = ROOT / str(render_paths[v_idx]).replace("\\", "/")
            if rp.exists():
                im = np.asarray(Image.open(rp).convert("RGB").resize((128, 128)), dtype=np.float32) / 255.0
                rgbs_all[v_idx] = im.transpose(2, 0, 1).astype(np.float16)
                bg = im[0, 0]
                fg = (np.linalg.norm(im - bg[None, None, :], axis=-1) > 0.045).astype(np.float32)
                skin_pts_m = (dilated[0] > 0.5) & (fg > 0.5)
                non_eye_oral = (dilated[1] < 0.5) & (dilated[2] < 0.5) & (dilated[3] < 0.5) & (dilated[4] < 0.5)
                # Sample skin tone from lower half of projected skin mask (cheek/chin), away from upper hair bangs.
                sy_idx = np.where(dilated[0] > 0.5)[0]
                mid_y = int(np.median(sy_idx)) if len(sy_idx) > 0 else 72
                lower_face = np.zeros((128, 128), dtype=bool)
                lower_face[mid_y : min(mid_y + 36, 128), :] = True
                ref_m = skin_pts_m & non_eye_oral & lower_face
                if np.sum(ref_m) >= 8:
                    skin_color_ref = np.median(im[ref_m], axis=0)

                head_union = np.clip(dilated.max(axis=0), 0.0, 1.0)
                occ = np.clip(fg - head_union, 0.0, 1.0)
                if skin_color_ref is not None:
                    # Upper-head pixels inside bare-head silhouette whose color strongly diverges from skin & eyes are hair bangs.
                    non_eye_oral = (dilated[1] < 0.5) & (dilated[2] < 0.5) & (dilated[3] < 0.5) & (dilated[4] < 0.5)
                    color_dist = np.linalg.norm(im - skin_color_ref[None, None, :], axis=-1)
                    bangs = (dilated[0] > 0.5) & non_eye_oral & (fg > 0.5) & (color_dist > 0.14)
                    occ = np.maximum(occ, bangs.astype(np.float32))
                vis_gate = 1.0 - occ
                for slot_id in range(5):
                    masks_all[v_idx, slot_id] = (dilated[slot_id] * vis_gate).astype(np.float16)
                masks_all[v_idx, 5] = occ.astype(np.float16)
                continue

        for slot_id in range(5):
            masks_all[v_idx, slot_id] = dilated[slot_id].astype(np.float16)
    return masks_all, rgbs_all


def load_clean_vipe_records(
    clean_manifest_path: Path,
    split_name: str,
    archetype: str = "anime_sheet",
) -> List[Dict[str, Any]]:
    manifest = json.loads(clean_manifest_path.read_text(encoding="utf-8"))
    records: List[Dict[str, Any]] = []
    for row in manifest["entries"]:
        if row["assigned_split"] != split_name or row["archetype"] != archetype:
            continue
        if row["source"] != "vipe":
            continue
        sid = row["id"]
        sample_p = ROOT / str(row["npz"]).replace("\\", "/")
        tok_p = ROOT / "data" / "vipe" / "tokens" / f"{sid}.npz"
        aug_p = ROOT / "data" / "vipe" / "tokens_aug" / f"{sid}.npz"
        if not sample_p.exists() or not tok_p.exists():
            continue
        sp = c.load_npz_strict(sample_p)
        tk = c.load_npz_strict(tok_p)
        box_scale = float(np.asarray(sp.get("box_scale", 0.1305)).reshape(-1)[0])
        box_center = np.asarray(sp.get("box_center", np.array([0.0, 0.0, 1.41], dtype=np.float32)), dtype=np.float32).reshape(3)
        surf_pts = sp["surf_pts"].astype(np.float32)
        surf_parts = sp["surf_parts"].astype(np.int64)
        landmarks = sp["landmarks"].astype(np.float32)
        yaws = tk["yaws"].astype(np.float32)
        head_z = _read_vrm_head_z(sid, fallback_z=float(box_center[2] - 0.04))
        view_cam_params = np.array(
            [_compute_vipe_view_camera_params(box_center, box_scale, landmarks, head_z, float(yd)) for yd in yaws],
            dtype=np.float32,
        )
        target_masks, view_rgbs = _build_view_target_masks_128(
            row.get("renders", []),
            surf_pts,
            surf_parts,
            yaws,
            view_cam_params,
        )
        rec: Dict[str, Any] = {
            "id": sid,
            "family_id": row["family_id"],
            "surf_pts": surf_pts,
            "surf_nrms": sp["surf_nrms"].astype(np.float32),
            "surf_parts": surf_parts,
            "landmarks": landmarks,
            "box_center": box_center,
            "box_scale": box_scale,
            "head_z": head_z,
            "view_cam_params": view_cam_params,
            "target_masks": target_masks,
            "view_rgbs": view_rgbs,
            "patches": tk["patches"].astype(np.float32),
            "cls": tk["cls"].astype(np.float32),
            "yaws": yaws,
        }
        if split_name == "train" and aug_p.exists():
            atk = c.load_npz_strict(aug_p)
            rec["aug_patches"] = atk["patches"].astype(np.float32)
            rec["aug_cls"] = atk["cls"].astype(np.float32)
            rec["aug_yaws"] = atk["yaws"].astype(np.float32)
            rec["aug_cam_params"] = np.array(
                [_compute_vipe_view_camera_params(box_center, box_scale, landmarks, head_z, float(yd)) for yd in rec["aug_yaws"]],
                dtype=np.float32,
            )
        records.append(rec)
    return records


def sample_vipe_minibatch(
    records: List[Dict[str, Any]],
    batch_size: int,
    device: torch.device,
    use_aug: bool,
    rng: random.Random,
) -> Dict[str, torch.Tensor]:
    chosen = [records[rng.randrange(len(records))] for _ in range(batch_size)]
    patches_l, cls_l, yaws_l, cam3_l, masks_l, mask_valid_l, rgbs_l, pts_l, nrms_l, parts_l, lm_l = (
        [],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
    )
    for item in chosen:
        used_aug = bool(use_aug and "aug_patches" in item and rng.random() < 0.5)
        if used_aug:
            p_src, c_src, y_src, cp_src = item["aug_patches"], item["aug_cls"], item["aug_yaws"], item["aug_cam_params"]
        else:
            p_src, c_src, y_src, cp_src = item["patches"], item["cls"], item["yaws"], item["view_cam_params"]
        v_idx = rng.randrange(len(y_src))
        patches_l.append(p_src[v_idx])
        cls_l.append(c_src[v_idx])
        yaws_l.append(y_src[v_idx])
        cam3_l.append(cp_src[v_idx])
        if not used_aug and v_idx < len(item["target_masks"]):
            masks_l.append(item["target_masks"][v_idx].astype(np.float32))
            rgbs_l.append(item["view_rgbs"][v_idx].astype(np.float32))
            mask_valid_l.append(1.0)
        else:
            masks_l.append(np.zeros((6, 128, 128), dtype=np.float32))
            rgbs_l.append(np.zeros((3, 128, 128), dtype=np.float32))
            mask_valid_l.append(0.0)
        pts_l.append(item["surf_pts"])
        nrms_l.append(item["surf_nrms"])
        parts_l.append(item["surf_parts"])
        lm_l.append(item["landmarks"])

    cam3_np = np.stack(cam3_l)
    return {
        "patches": torch.as_tensor(np.stack(patches_l), dtype=torch.float32, device=device),
        "cls": torch.as_tensor(np.stack(cls_l), dtype=torch.float32, device=device),
        "yaw_deg": torch.as_tensor(np.array(yaws_l), dtype=torch.float32, device=device),
        "ortho_scale": torch.as_tensor(cam3_np[:, 0], dtype=torch.float32, device=device),
        "tx_ndc": torch.as_tensor(cam3_np[:, 1], dtype=torch.float32, device=device),
        "ty_ndc": torch.as_tensor(cam3_np[:, 2], dtype=torch.float32, device=device),
        "gt_masks": torch.as_tensor(np.stack(masks_l), dtype=torch.float32, device=device),
        "rgb_128": torch.as_tensor(np.stack(rgbs_l), dtype=torch.float32, device=device),
        "mask_has_gt": torch.as_tensor(np.array(mask_valid_l), dtype=torch.float32, device=device),
        "gt_pts": torch.as_tensor(np.stack(pts_l), dtype=torch.float32, device=device),
        "gt_nrms": torch.as_tensor(np.stack(nrms_l), dtype=torch.float32, device=device),
        "gt_parts": torch.as_tensor(np.stack(parts_l), dtype=torch.long, device=device),
        "gt_lm": torch.as_tensor(np.stack(lm_l), dtype=torch.float32, device=device),
    }


def compute_batch_objective(
    net: TotalHeadIntentNet,
    master: MasterGeometryContext,
    arch_lm: torch.Tensor,
    batch: Dict[str, torch.Tensor],
    arch_id: int = 0,
    n_surf_samples: int = 2048,
) -> Tuple[torch.Tensor, Dict[str, float]]:
    out = net(
        patches=batch["patches"],
        cls_tok=batch["cls"],
        master=master,
        arch_landmarks=arch_lm,
        arch_id=arch_id,
        image_hw=(512, 512),
        mask_hw=(128, 128),
        rgb_128=batch.get("rgb_128"),
    )
    bsz = batch["patches"].shape[0]
    target_arch = torch.full((bsz,), arch_id, dtype=torch.long, device=batch["patches"].device)
    l_route = F.cross_entropy(out["arch_logits"], target_arch)

    gt_yaw_rad = batch["yaw_deg"] * (math.pi / 180.0)
    pred_scale = out["projection_gl"][:, 0, 0]
    pred_tx = out["projection_gl"][:, 0, 3]
    pred_ty = out["projection_gl"][:, 1, 3]
    gt_scale = batch["ortho_scale"]
    gt_tx = batch["tx_ndc"]
    gt_ty = batch["ty_ndc"]
    l_cam = F.smooth_l1_loss(
        torch.stack([out["yaw_rad"].sin(), out["yaw_rad"].cos(), pred_scale, pred_tx, pred_ty], dim=-1),
        torch.stack([gt_yaw_rad.sin(), gt_yaw_rad.cos(), gt_scale, gt_tx, gt_ty], dim=-1),
        beta=0.03,
    )

    l_lm3d = F.huber_loss(out["lm_xyz"], batch["gt_lm"], delta=0.025)
    gt_c2w, gt_proj = build_weak_perspective_camera_matrices(
        gt_yaw_rad,
        torch.zeros_like(gt_yaw_rad),
        torch.zeros_like(gt_yaw_rad),
        gt_scale,
        gt_tx,
        gt_ty,
    )
    gt_lm_px = project_canonical_points_to_px(batch["gt_lm"], gt_c2w, gt_proj, 512, 512)
    l_proj = F.smooth_l1_loss(out["lm_px"] / 512.0, gt_lm_px / 512.0, beta=0.02)

    l_mask = out["mask_logits"].new_tensor(0.0)
    if "gt_masks" in batch and "mask_has_gt" in batch and float(batch["mask_has_gt"].sum().item()) > 0:
        valid_b = batch["mask_has_gt"] > 0.5
        pred_ml = out["mask_logits"][valid_b]
        tgt_m = batch["gt_masks"][valid_b]
        bce = F.binary_cross_entropy_with_logits(pred_ml, tgt_m)
        probs = torch.sigmoid(pred_ml)
        inter = (probs * tgt_m).sum(dim=(-2, -1))
        denom = probs.sum(dim=(-2, -1)) + tgt_m.sum(dim=(-2, -1)) + 1.0
        dice = (1.0 - (2.0 * inter + 1.0) / denom).mean()
        l_mask = 0.5 * bce + 0.5 * dice

    sampled = sample_pred_surface_points(out["pred_verts"], master.tris, master.tri_slots, n_pts=n_surf_samples)
    l_chamfer = part_chamfer_and_normal_loss(
        sampled["pts"],
        sampled["nrms"],
        sampled["parts"],
        batch["gt_pts"],
        batch["gt_nrms"],
        batch["gt_parts"],
    )
    l_uv_diff = uv_differential_loss(master, out["pred_verts"], None)
    motion = active_expression_and_contact_loss(master, out["pred_verts"], out["pred_expr"])

    # ADR-01 starting weights: route=1, shape=1, proj/cam=1, motion=2, contact=1, reg=0.25
    l_shape = l_chamfer + 2.0 * l_lm3d
    l_feat_proj = l_cam + l_proj + l_mask
    l_motion = motion["blink_closure"] + motion["jaw_motion"] + motion["unilateral_leak"]
    l_contact = motion["open_preserve"] + motion["foldover_safety"]
    l_reg = l_uv_diff + 0.5 * motion["neck_socket"]

    total = (
        1.0 * l_route
        + 1.0 * l_shape
        + 1.0 * l_feat_proj
        + 2.0 * l_motion
        + 1.0 * l_contact
        + 0.25 * l_reg
    )
    metrics = {
        "total": float(total.detach().item()),
        "chamfer": float(l_chamfer.detach().item()),
        "lm3d": float(l_lm3d.detach().item()),
        "cam": float(l_cam.detach().item()),
        "mask": float(l_mask.detach().item()),
        "uv_diff": float(l_uv_diff.detach().item()),
        "blink_closure": float(motion["blink_closure"].detach().item()),
        "open_preserve": float(motion["open_preserve"].detach().item()),
    }
    return total, metrics


@torch.no_grad()
def evaluate_oof_dev(
    net: TotalHeadIntentNet,
    master: MasterGeometryContext,
    arch_lm: torch.Tensor,
    dev_records: List[Dict[str, Any]],
    device: torch.device,
    arch_id: int = 0,
) -> Dict[str, float]:
    net.eval()
    agg: Dict[str, List[float]] = {}
    for rec in dev_records:
        for v_idx in range(len(rec["yaws"])):
            s_v, tx_v, ty_v = [float(x) for x in rec["view_cam_params"][v_idx]]
            batch = {
                "patches": torch.as_tensor(rec["patches"][v_idx : v_idx + 1], dtype=torch.float32, device=device),
                "cls": torch.as_tensor(rec["cls"][v_idx : v_idx + 1], dtype=torch.float32, device=device),
                "yaw_deg": torch.as_tensor(rec["yaws"][v_idx : v_idx + 1], dtype=torch.float32, device=device),
                "ortho_scale": torch.tensor([s_v], dtype=torch.float32, device=device),
                "tx_ndc": torch.tensor([tx_v], dtype=torch.float32, device=device),
                "ty_ndc": torch.tensor([ty_v], dtype=torch.float32, device=device),
                "gt_masks": torch.as_tensor(rec["target_masks"][v_idx : v_idx + 1], dtype=torch.float32, device=device),
                "rgb_128": torch.as_tensor(rec["view_rgbs"][v_idx : v_idx + 1], dtype=torch.float32, device=device),
                "mask_has_gt": torch.ones(1, dtype=torch.float32, device=device),
                "gt_pts": torch.as_tensor(rec["surf_pts"][None], dtype=torch.float32, device=device),
                "gt_nrms": torch.as_tensor(rec["surf_nrms"][None], dtype=torch.float32, device=device),
                "gt_parts": torch.as_tensor(rec["surf_parts"][None], dtype=torch.long, device=device),
                "gt_lm": torch.as_tensor(rec["landmarks"][None], dtype=torch.float32, device=device),
            }
            _, m = compute_batch_objective(net, master, arch_lm, batch, arch_id=arch_id, n_surf_samples=2048)
            for k, val in m.items():
                agg.setdefault(k, []).append(val)
    return {k: float(np.mean(vals)) for k, vals in agg.items()}


def main() -> int:
    parser = argparse.ArgumentParser(description="Train TotalHeadIntentNet on zero-leakage clean_training_manifest_v1.")
    parser.add_argument("--master-dir", type=Path, required=True, help="Approved master directory (catalog.json + master.npz)")
    parser.add_argument(
        "--clean-manifest",
        type=Path,
        default=ROOT / "runs" / "m0_lineage_audit" / "clean_training_manifest_v1.json",
    )
    parser.add_argument("--out-dir", type=Path, default=ROOT / "runs" / "intent_v1_anime_sheet")
    parser.add_argument("--resume", type=Path, default=None, help="Optional warm-start checkpoint path")
    parser.add_argument("--steps", type=int, default=1200)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--grad-accum", type=int, default=2)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--eval-every", type=int, default=150)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    if not args.clean_manifest.exists():
        raise FileNotFoundError(f"Run tools/audit_lineage.py first: missing {args.clean_manifest}")

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    rng = random.Random(args.seed)

    train_recs = load_clean_vipe_records(args.clean_manifest, "train", archetype="anime_sheet")
    dev_recs = load_clean_vipe_records(args.clean_manifest, "out_of_family_dev", archetype="anime_sheet")
    if not train_recs or not dev_recs:
        raise RuntimeError(f"Insufficient anime_sheet records: train={len(train_recs)}, oof_dev={len(dev_recs)}")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    manifest_sha = c.sha256_file(args.clean_manifest)

    with acquire_gpu_lease("intent_train_v1"):
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        catalog, master_ctx, arch_lm = load_master_context(args.master_dir, device)
        arch_id = c.ARCHETYPE_TO_ID[str(catalog["archetype"])]

        net = TotalHeadIntentNet(dino_dim=1024, d_model=192, num_heads=6, num_patches=256).to(device)
        if args.resume is not None and args.resume.exists():
            warm = torch.load(args.resume, map_location=device, weights_only=False)
            net.load_state_dict(warm["model_state"], strict=False)
        optimizer = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=1e-4)
        scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(args.steps, 1), eta_min=1e-5)

        best_dev = float("inf")
        log_path = args.out_dir / "metrics.jsonl"
        t0 = time.time()

        optimizer.zero_grad(set_to_none=True)
        for step in range(1, args.steps + 1):
            net.train()
            step_metrics: Dict[str, float] = {}
            for _ in range(args.grad_accum):
                batch = sample_vipe_minibatch(train_recs, args.batch_size, device, use_aug=True, rng=rng)
                loss, m = compute_batch_objective(net, master_ctx, arch_lm, batch, arch_id=arch_id)
                (loss / float(args.grad_accum)).backward()
                for k, v in m.items():
                    step_metrics[k] = step_metrics.get(k, 0.0) + v / float(args.grad_accum)

            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad(set_to_none=True)

            if step == 1 or step % args.eval_every == 0 or step == args.steps:
                dev_m = evaluate_oof_dev(net, master_ctx, arch_lm, dev_recs, device, arch_id=arch_id)
                peak_gib = (
                    float(torch.cuda.max_memory_allocated(device) / (1024**3))
                    if device.type == "cuda"
                    else 0.0
                )
                row = {
                    "step": step,
                    "elapsed_s": round(time.time() - t0, 2),
                    "peak_vram_gib": round(peak_gib, 3),
                    "train": step_metrics,
                    "oof_dev": dev_m,
                }
                with log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row) + "\n")
                print(
                    f"[step {step}/{args.steps}] train_total={step_metrics['total']:.4f} "
                    f"oof_dev_total={dev_m['total']:.4f} oof_chamfer={dev_m['chamfer']:.4f} "
                    f"vram={peak_gib:.2f}GiB"
                )

                ckpt_payload = {
                    "step": step,
                    "model_state": net.state_dict(),
                    "optimizer_state": optimizer.state_dict(),
                    "scheduler_state": scheduler.state_dict(),
                    "torch_rng_state": torch.get_rng_state(),
                    "master_id": catalog["master_id"],
                    "topology_sha256": catalog["topology_sha256"],
                    "clean_manifest_sha256": manifest_sha,
                    "oof_dev_metrics": dev_m,
                }
                torch.save(ckpt_payload, args.out_dir / "latest.pt")
                if dev_m["total"] < best_dev:
                    best_dev = dev_m["total"]
                    torch.save(ckpt_payload, args.out_dir / "best.pt")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
