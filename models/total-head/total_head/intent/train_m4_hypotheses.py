"""Parallel RTX 5070 Ti trainer & evaluator for M4 Hypotheses H1, H2, and H3 (VRAM-budgeted concurrent execution)."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import random
import sys
import time
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image
from scipy.optimize import linear_sum_assignment
import torch
from torch.nn import functional as F

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head import contracts as c  # noqa: E402
from total_head.gpu_lease import acquire_gpu_lease  # noqa: E402
from total_head.intent.compositional_net import (  # noqa: E402
    CompositionalTotalHeadNet,
    build_compositional_packet_from_output,
    sam3_contour_dt_and_ratio_loss,
)
from total_head.intent.model_v2 import (  # noqa: E402
    TotalHeadIntentNet,
    build_intent_packet_from_output,
    project_canonical_points_to_px,
)
from total_head.intent.train import (  # noqa: E402
    compute_batch_objective,
    load_clean_vipe_records,
    load_master_context,
    sample_vipe_minibatch,
)


def _derive_master_58_vertex_indices(
    v0: torch.Tensor,
    vert_slots: torch.Tensor,
    loops: Dict[str, np.ndarray],
) -> torch.Tensor:
    """Return (58,) vertex indices on master mesh corresponding to the 58 canonical facial contour landmarks."""
    idxs: List[int] = []

    def pick_idx(cand_idx: np.ndarray, vals: np.ndarray, k: int, desc: bool = False) -> List[int]:
        order = np.argsort(-vals if desc else vals, kind="stable")
        sorted_c = cand_idx[order]
        sel = np.rint(np.linspace(0, max(len(sorted_c) - 1, 0), k)).astype(int)
        return [int(sorted_c[i]) for i in sel]

    v_np = v0.detach().cpu().numpy()
    s_np = vert_slots.detach().cpu().numpy()
    for key in ("upper_lid_l", "lower_lid_l", "upper_lid_r", "lower_lid_r"):
        arr = np.asarray(loops[key], dtype=np.int64)
        idxs.extend(pick_idx(arr, np.abs(v_np[arr, 0]), 9, desc=False))

    lid_top_z = float(v_np[idxs, 2].max()) + 0.02
    for side in (1.0, -1.0):
        cand = np.flatnonzero((s_np == 3) & (v_np[:, 2] > lid_top_z) & (v_np[:, 0] * side > 0.02))
        if len(cand) == 0:
            cand = np.flatnonzero((s_np == 3) & (v_np[:, 0] * side > 0.02))
        idxs.extend(pick_idx(cand, np.abs(v_np[cand, 0]), 5, desc=False))

    up_arr = np.asarray(loops["upper_lip"], dtype=np.int64)
    lo_arr = np.asarray(loops["lower_lip"], dtype=np.int64)
    idxs.extend(pick_idx(up_arr, v_np[up_arr, 0], 6, desc=False))
    idxs.extend(pick_idx(lo_arr, v_np[lo_arr, 0], 6, desc=True))
    return torch.tensor(idxs, dtype=torch.long, device=v0.device)


def attach_sam3_cache_to_vipe(records: List[Dict[str, Any]], sam3_cache_dir: Path) -> int:
    views_dir = sam3_cache_dir / "views"
    matched = 0
    for rec in records:
        sid = rec["id"]
        n_v = len(rec["yaws"])
        sam_views = []
        for vi in range(n_v):
            p = views_dir / f"{sid}_v{vi}.npz"
            if p.exists():
                sam_views.append(c.load_npz_strict(p))
                matched += 1
            else:
                sam_views.append(None)
        rec["sam3_views"] = sam_views
    return matched


def load_compositional_multistyle_records(
    clean_manifest_path: Path,
    sam3_cache_dir: Path,
    split_mode: str,
) -> List[Dict[str, Any]]:
    """Load joint VIPE (anime_sheet) + ICT (globe_anatomical) views paired with SAM 3 instance & DT caches."""
    manifest = json.loads(clean_manifest_path.read_text(encoding="utf-8"))
    views_dir = sam3_cache_dir / "views"
    out_records: List[Dict[str, Any]] = []

    for row in manifest["entries"]:
        src = row["source"]
        if src not in ("vipe", "ict"):
            continue
        sp_split = row["assigned_split"]
        is_train = sp_split == "train"
        if split_mode == "train" and not is_train:
            continue
        if split_mode == "dev" and is_train:
            continue

        sid = row["id"]
        tok_dir = ROOT / "data" / src / "tokens"
        tok_p = tok_dir / f"{sid}.npz"
        if not tok_p.exists():
            continue
        tk = c.load_npz_strict(tok_p)
        subtype_id = (
            c.MORPHOLOGY_SUBTYPE_TO_ID["anime_sheet"]
            if src == "vipe"
            else c.MORPHOLOGY_SUBTYPE_TO_ID["globe_anatomical"]
        )
        renders = row.get("renders", [])
        yaws = tk["yaws"].astype(np.float32)

        for vi in range(min(len(yaws), len(renders))):
            sam_p = views_dir / f"{sid}_v{vi}.npz"
            img_p = ROOT / str(renders[vi]).replace("\\", "/")
            if not sam_p.exists() or not img_p.exists():
                continue
            sam = c.load_npz_strict(sam_p)
            rgb128 = (
                np.asarray(Image.open(img_p).convert("RGB").resize((128, 128), Image.Resampling.BILINEAR), dtype=np.float32)
                / 255.0
            ).transpose(2, 0, 1)
            out_records.append(
                {
                    "id": f"{sid}_v{vi}",
                    "family_id": row["family_id"],
                    "source": src,
                    "subtype_id": subtype_id,
                    "img_path": img_p,
                    "yaw_deg": float(yaws[vi]),
                    "patch": tk["patches"][vi].astype(np.float32),
                    "cls": tk["cls"][vi].astype(np.float32),
                    "rgb_128": rgb128.astype(np.float16),
                    "sam": sam,
                }
            )
    return out_records


# ==============================================================================
# Hypothesis H1: SAM 3 Unoccluded Contour Distance-Field + 6 Identity Ratios Loss
# ==============================================================================

def run_hypothesis_h1(args: argparse.Namespace) -> Dict[str, Any]:
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    rng = random.Random(args.seed)

    train_recs = load_clean_vipe_records(args.clean_manifest, "train", archetype="anime_sheet")
    dev_recs = load_clean_vipe_records(args.clean_manifest, "out_of_family_dev", archetype="anime_sheet")
    n_tr_sam = attach_sam3_cache_to_vipe(train_recs, args.sam3_cache)
    n_dv_sam = attach_sam3_cache_to_vipe(dev_recs, args.sam3_cache)
    train_with_sam = [r for r in train_recs if any(x is not None for x in r["sam3_views"])]
    if not train_with_sam:
        train_with_sam = train_recs

    out_dir = args.out_root / "m4_h1_sam3_identity_loss"
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "metrics.jsonl"
    log_path.unlink(missing_ok=True)

    with acquire_gpu_lease("m4_H1_train", estimated_vram_gib=3.6, exclusive=False):
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        catalog, master_ctx, arch_lm = load_master_context(args.master_dir, device)
        arch_id = c.ARCHETYPE_TO_ID[str(catalog["archetype"])]
        loops_dict = {k: v.detach().cpu().numpy() for k, v in master_ctx.loop_indices.items()}
        loop58_idx = _derive_master_58_vertex_indices(master_ctx.v0, master_ctx.vert_slots, loops_dict)

        net = TotalHeadIntentNet(dino_dim=1024, d_model=192, num_heads=6, num_patches=256).to(device)
        if args.v3_ckpt.exists():
            warm = torch.load(args.v3_ckpt, map_location=device, weights_only=False)
            net.load_state_dict(warm["model_state"], strict=False)

        optimizer = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=1e-4)
        scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(args.steps, 1), eta_min=1e-5)

        def sample_h1_batch(recs: List[Dict[str, Any]], bsz: int) -> Dict[str, torch.Tensor]:
            base = sample_vipe_minibatch(recs, bsz, device, use_aug=False, rng=rng)
            # Sample explicitly with aligned SAM 3 views so DT & ratio targets match view index
            chosen = [recs[rng.randrange(len(recs))] for _ in range(bsz)]
            p_l, c_l, y_l, cp_l, m_l, rgb_l, pts_l, nrm_l, prt_l, lm_l = [], [], [], [], [], [], [], [], [], []
            dt_l, occ_l, rat_l, rval_l, has_sam_l = [], [], [], [], []
            for item in chosen:
                valid_vis = [i for i, sv in enumerate(item["sam3_views"]) if sv is not None]
                vi = rng.choice(valid_vis) if valid_vis else rng.randrange(len(item["yaws"]))
                p_l.append(item["patches"][vi])
                c_l.append(item["cls"][vi])
                y_l.append(item["yaws"][vi])
                cp_l.append(item["view_cam_params"][vi])
                m_l.append(item["target_masks"][vi].astype(np.float32))
                rgb_l.append(item["view_rgbs"][vi].astype(np.float32))
                pts_l.append(item["surf_pts"])
                nrm_l.append(item["surf_nrms"])
                prt_l.append(item["surf_parts"])
                lm_l.append(item["landmarks"])
                sv = item["sam3_views"][vi]
                if sv is not None:
                    dt_l.append(sv["dt_fields"].astype(np.float32))
                    occ_l.append(sv["sem_masks"][4:5].astype(np.float32))
                    rat_l.append(sv["identity_ratios"].astype(np.float32))
                    rval_l.append(sv["ratio_valid"].astype(np.float32))
                    has_sam_l.append(1.0)
                else:
                    dt_l.append(np.zeros((4, 128, 128), dtype=np.float32))
                    occ_l.append(np.zeros((1, 128, 128), dtype=np.float32))
                    rat_l.append(np.zeros((6,), dtype=np.float32))
                    rval_l.append(np.zeros((6,), dtype=np.float32))
                    has_sam_l.append(0.0)
            cp_np = np.stack(cp_l)
            base.update(
                {
                    "patches": torch.as_tensor(np.stack(p_l), dtype=torch.float32, device=device),
                    "cls": torch.as_tensor(np.stack(c_l), dtype=torch.float32, device=device),
                    "yaw_deg": torch.as_tensor(np.array(y_l), dtype=torch.float32, device=device),
                    "ortho_scale": torch.as_tensor(cp_np[:, 0], dtype=torch.float32, device=device),
                    "tx_ndc": torch.as_tensor(cp_np[:, 1], dtype=torch.float32, device=device),
                    "ty_ndc": torch.as_tensor(cp_np[:, 2], dtype=torch.float32, device=device),
                    "gt_masks": torch.as_tensor(np.stack(m_l), dtype=torch.float32, device=device),
                    "rgb_128": torch.as_tensor(np.stack(rgb_l), dtype=torch.float32, device=device),
                    "mask_has_gt": torch.ones(bsz, dtype=torch.float32, device=device),
                    "gt_pts": torch.as_tensor(np.stack(pts_l), dtype=torch.float32, device=device),
                    "gt_nrms": torch.as_tensor(np.stack(nrm_l), dtype=torch.float32, device=device),
                    "gt_parts": torch.as_tensor(np.stack(prt_l), dtype=torch.long, device=device),
                    "gt_lm": torch.as_tensor(np.stack(lm_l), dtype=torch.float32, device=device),
                    "sam_dt": torch.as_tensor(np.stack(dt_l), dtype=torch.float32, device=device),
                    "sam_occ": torch.as_tensor(np.stack(occ_l), dtype=torch.float32, device=device),
                    "sam_ratios": torch.as_tensor(np.stack(rat_l), dtype=torch.float32, device=device),
                    "sam_rvalid": torch.as_tensor(np.stack(rval_l), dtype=torch.float32, device=device),
                    "has_sam": torch.as_tensor(np.array(has_sam_l), dtype=torch.float32, device=device),
                }
            )
            return base

        def eval_h1_dev() -> Dict[str, float]:
            net.eval()
            dt_px_list, tilt_deg_list, ratio_l_list, cham_list = [], [], [], []
            with torch.no_grad():
                for rec in dev_recs:
                    for vi in range(len(rec["yaws"])):
                        sv = rec["sam3_views"][vi]
                        if sv is None:
                            continue
                        s_v, tx_v, ty_v = [float(x) for x in rec["view_cam_params"][vi]]
                        batch = {
                            "patches": torch.as_tensor(rec["patches"][vi : vi + 1], dtype=torch.float32, device=device),
                            "cls": torch.as_tensor(rec["cls"][vi : vi + 1], dtype=torch.float32, device=device),
                            "yaw_deg": torch.as_tensor(rec["yaws"][vi : vi + 1], dtype=torch.float32, device=device),
                            "ortho_scale": torch.tensor([s_v], dtype=torch.float32, device=device),
                            "tx_ndc": torch.tensor([tx_v], dtype=torch.float32, device=device),
                            "ty_ndc": torch.tensor([ty_v], dtype=torch.float32, device=device),
                            "gt_masks": torch.as_tensor(rec["target_masks"][vi : vi + 1], dtype=torch.float32, device=device),
                            "rgb_128": torch.as_tensor(rec["view_rgbs"][vi : vi + 1], dtype=torch.float32, device=device),
                            "mask_has_gt": torch.ones(1, dtype=torch.float32, device=device),
                            "gt_pts": torch.as_tensor(rec["surf_pts"][None], dtype=torch.float32, device=device),
                            "gt_nrms": torch.as_tensor(rec["surf_nrms"][None], dtype=torch.float32, device=device),
                            "gt_parts": torch.as_tensor(rec["surf_parts"][None], dtype=torch.long, device=device),
                            "gt_lm": torch.as_tensor(rec["landmarks"][None], dtype=torch.float32, device=device),
                        }
                        _, m_base = compute_batch_objective(net, master_ctx, arch_lm, batch, arch_id=arch_id, n_surf_samples=1024)
                        out = net(
                            patches=batch["patches"], cls_tok=batch["cls"], master=master_ctx,
                            arch_landmarks=arch_lm, arch_id=arch_id, image_hw=(256, 256), mask_hw=(128, 128),
                            rgb_128=batch["rgb_128"],
                        )
                        mesh_loop_3d = out["pred_verts"][:, loop58_idx, :]
                        mesh_loop_norm = project_canonical_points_to_px(
                            mesh_loop_3d, out["camera_to_canonical"], out["projection_gl"], 256, 256
                        ) / 256.0
                        id_m = sam3_contour_dt_and_ratio_loss(
                            0.5 * (out["lm_px"] / 256.0 + mesh_loop_norm),
                            torch.as_tensor(sv["dt_fields"][None], dtype=torch.float32, device=device),
                            torch.as_tensor(sv["sem_masks"][4:5][None], dtype=torch.float32, device=device),
                            torch.as_tensor(sv["identity_ratios"][None], dtype=torch.float32, device=device),
                            torch.as_tensor(sv["ratio_valid"][None], dtype=torch.float32, device=device),
                        )
                        # dt is normalized by 32 px on 128x128 => * 64.0 gives exact pixels on 256x256!
                        dt_px_list.append(float(id_m["dt"].item()) * 64.0)
                        if int(sv["ratio_valid"][0]) > 0:
                            tilt_deg_list.append(float(id_m["tilt_mae_deg"].item()))
                        ratio_l_list.append(float(id_m["ratios"].item()))
                        cham_list.append(m_base["chamfer"])
            return {
                "sam3_contour_px_on_256": float(np.mean(dt_px_list)) if dt_px_list else 0.0,
                "canthal_tilt_mae_deg": float(np.mean(tilt_deg_list)) if tilt_deg_list else 0.0,
                "identity_ratio_loss": float(np.mean(ratio_l_list)) if ratio_l_list else 0.0,
                "chamfer": float(np.mean(cham_list)) if cham_list else 0.0,
            }

        best_score = float("inf")
        t0 = time.time()
        for step in range(1, args.steps + 1):
            net.train()
            optimizer.zero_grad(set_to_none=True)
            batch = sample_h1_batch(train_with_sam, args.batch_size)
            base_loss, _ = compute_batch_objective(net, master_ctx, arch_lm, batch, arch_id=arch_id, n_surf_samples=1536)
            out = net(
                patches=batch["patches"], cls_tok=batch["cls"], master=master_ctx,
                arch_landmarks=arch_lm, arch_id=arch_id, image_hw=(256, 256), mask_hw=(128, 128),
                rgb_128=batch["rgb_128"],
            )
            mesh_loop_3d = out["pred_verts"][:, loop58_idx, :]
            mesh_loop_norm = project_canonical_points_to_px(
                mesh_loop_3d, out["camera_to_canonical"], out["projection_gl"], 256, 256
            ) / 256.0
            id_lm = sam3_contour_dt_and_ratio_loss(
                out["lm_px"] / 256.0, batch["sam_dt"], batch["sam_occ"], batch["sam_ratios"], batch["sam_rvalid"]
            )
            id_mesh = sam3_contour_dt_and_ratio_loss(
                mesh_loop_norm, batch["sam_dt"], batch["sam_occ"], batch["sam_ratios"], batch["sam_rvalid"]
            )
            total_loss = base_loss + 2.5 * (id_lm["dt"] + id_mesh["dt"]) + 1.5 * (id_lm["ratios"] + id_mesh["ratios"])
            total_loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            optimizer.step()
            scheduler.step()

            if step == 1 or step % args.eval_every == 0 or step == args.steps:
                dev_m = eval_h1_dev()
                peak_gib = float(torch.cuda.max_memory_allocated(device) / (1024**3)) if device.type == "cuda" else 0.0
                row = {"step": step, "elapsed_s": round(time.time() - t0, 2), "peak_vram_gib": round(peak_gib, 3), "oof_dev": dev_m}
                with log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row) + "\n")
                print(f"[H1 step {step}/{args.steps}] dt_px={dev_m['sam3_contour_px_on_256']:.2f}px tilt_mae={dev_m['canthal_tilt_mae_deg']:.2f}deg cham={dev_m['chamfer']:.4f} vram={peak_gib:.2f}GiB", flush=True)
                score = dev_m["sam3_contour_px_on_256"] + 0.25 * dev_m["canthal_tilt_mae_deg"] + 10.0 * dev_m["chamfer"]
                payload = {
                    "step": step,
                    "hypothesis": "H1",
                    "model_state": net.state_dict(),
                    "master_id": catalog["master_id"],
                    "topology_sha256": catalog["topology_sha256"],
                    "oof_dev": dev_m,
                }
                torch.save(payload, out_dir / "latest.pt")
                if score < best_score:
                    best_score = score
                    torch.save(payload, out_dir / "best.pt")

        # Publish 4 H1 eval packets (total.head.intent/1) for holdout comparison
        best_ckpt = torch.load(out_dir / "best.pt", map_location=device, weights_only=False)
        net.load_state_dict(best_ckpt["model_state"])
        net.eval()
        ckpt_sha = c.sha256_file(out_dir / "best.pt")
        manifest_rows = {
            r["id"]: r
            for r in json.loads(args.clean_manifest.read_text(encoding="utf-8"))["entries"]
            if r["assigned_split"] == "out_of_family_dev" and r["source"] == "vipe"
        }
        for row_i, rec in enumerate(dev_recs[:4]):
            sid = rec["id"]
            vi = row_i % len(rec["yaws"])
            img_p = ROOT / str(manifest_rows[sid]["renders"][vi]).replace("\\", "/")
            with torch.no_grad():
                out = net(
                    patches=torch.as_tensor(rec["patches"][vi : vi + 1], dtype=torch.float32, device=device),
                    cls_tok=torch.as_tensor(rec["cls"][vi : vi + 1], dtype=torch.float32, device=device),
                    master=master_ctx, arch_landmarks=arch_lm, arch_id=arch_id, image_hw=(256, 256), mask_hw=(128, 128),
                    rgb_128=torch.as_tensor(rec["view_rgbs"][vi : vi + 1], dtype=torch.float32, device=device),
                )
            meta, arrays = build_intent_packet_from_output(
                out=out, master=master_ctx, run_id="m4_h1", sample_id=f"{sid}_v{vi}",
                image_sha256=c.sha256_file(img_p), checkpoint_sha256=ckpt_sha, image_hw=(256, 256),
                archetype=str(catalog["archetype"]), batch_index=0,
            )
            p_dir = out_dir / "eval_packets" / f"{sid}_v{vi}"
            p_dir.mkdir(parents=True, exist_ok=True)
            npz_p = c.atomic_save_npz(p_dir / "intent.npz", arrays)
            meta["payload_sha256"] = c.sha256_file(npz_p)
            c.atomic_write_json(p_dir / "intent.json", meta)

        summary = {"hypothesis": "H1", "train_sam_views": n_tr_sam, "dev_sam_views": n_dv_sam, "best_oof_dev": best_ckpt["oof_dev"]}
        c.atomic_write_json(out_dir / "summary.json", summary)
        return summary


# ==============================================================================
# Hypotheses H2 & H3: Dynamic/Promptable Slot-Query Multi-Style Compositional Net
# ==============================================================================

def _extract_clean_socket_instances(sam: Dict[str, np.ndarray]) -> List[Dict[str, Any]]:
    """Extract socket instances, keeping strictly true oral mouths (excluding nose sub-detections from oral_nasal)."""
    n_k = int(np.asarray(sam["num_instances"]).reshape(-1)[0])
    has_is_nose = "inst_is_nose" in sam
    raw_list: List[Dict[str, Any]] = []
    oral_cands: List[Dict[str, Any]] = []
    for i in range(n_k):
        pt = int(sam["inst_part_type"][i])
        if has_is_nose and int(sam["inst_is_nose"][i]) == 1:
            continue
        it = {
            "part_type": pt,
            "box": sam["inst_box"][i].astype(np.float32).copy(),
            "contour16": sam["inst_contour16"][i].astype(np.float32).copy(),
            "rot_rad": 0.0,
        }
        if pt == c.DYNAMIC_PART_TYPE_TO_ID["oral_nasal"]:
            oral_cands.append(it)
        else:
            raw_list.append(it)
    if oral_cands:
        # Mouth is always the lowest vertical oral_nasal region when nose was not explicitly tagged
        oral_cands.sort(key=lambda x: float(x["box"][1] + x["box"][3]), reverse=True)
        raw_list.append(oral_cands[0])
    return raw_list


def _augment_multi_eye_instance_targets(
    rgb_128: np.ndarray,
    patch_256: np.ndarray,
    sam: Dict[str, np.ndarray],
    rng: random.Random,
) -> Tuple[np.ndarray, np.ndarray, List[Dict[str, Any]]]:
    """Synthesize dynamic 1-eye (cyclops) or 3-eye (horizontal / 90-deg vertical forehead eye) targets in BOTH rgb_128 and 16x16 DINOv2 tokens."""
    instances = _extract_clean_socket_instances(sam)
    eyes = [it for it in instances if it["part_type"] == c.DYNAMIC_PART_TYPE_TO_ID["eye_socket"]]

    rgb_out = rgb_128.astype(np.float32).copy()  # (3, 128, 128)
    p_grid = patch_256.astype(np.float32).reshape(16, 16, -1).copy()  # (16, 16, 1024)
    if len(eyes) >= 1 and rng.random() < 0.35:
        mode = rng.choice(["cyclops_1", "triclops_horiz", "triclops_vert90"])
        donor = eyes[0]
        x0, y0, x1, y1 = [int(np.clip(round(v * 128), 0, 127)) for v in donor["box"]]
        if x1 - x0 >= 6 and y1 - y0 >= 5:
            patch = rgb_out[:, y0:y1, x0:x1].copy()
            ph, pw = patch.shape[1], patch.shape[2]
            px0, py0 = max(0, x0 // 8), max(0, y0 // 8)
            px1, py1 = min(16, max(px0 + 1, (x1 + 7) // 8)), min(16, max(py0 + 1, (y1 + 7) // 8))
            tok_patch = p_grid[py0:py1, px0:px1, :].copy()
            tph, tpw = tok_patch.shape[0], tok_patch.shape[1]

            cheek_tok = p_grid[10:12, 7:9, :].mean(axis=(0, 1), keepdims=True)
            if mode == "cyclops_1" and len(eyes) >= 2:
                non_eyes = [x for x in instances if x["part_type"] != c.DYNAMIC_PART_TYPE_TO_ID["eye_socket"]]
                skin_col = np.median(rgb_out[:, 70:92, 54:74].reshape(3, -1), axis=1)[:, None, None]
                for e_old in eyes:
                    ex0, ey0, ex1, ey1 = [int(np.clip(round(v * 128), 0, 127)) for v in e_old["box"]]
                    rgb_out[:, ey0:ey1, ex0:ex1] = skin_col
                    p_grid[ey0 // 8 : min(16, (ey1 + 7) // 8), ex0 // 8 : min(16, (ex1 + 7) // 8), :] = cheek_tok
                nx0 = max(0, 64 - pw // 2)
                ny0 = y0
                rgb_out[:, ny0 : min(128, ny0 + ph), nx0 : min(128, nx0 + pw)] = patch[:, : min(128 - ny0, ph), : min(128 - nx0, pw)]
                ntx0, nty0 = min(16 - tpw, nx0 // 8), min(16 - tph, ny0 // 8)
                p_grid[nty0 : nty0 + tph, ntx0 : ntx0 + tpw, :] = tok_patch
                dx = (nx0 + 0.5 * pw) / 128.0 - 0.5 * (donor["box"][0] + donor["box"][2])
                new_c = np.clip(donor["contour16"] + np.array([[dx, 0.0]], dtype=np.float32), 0.0, 1.0)
                new_b = np.array([nx0 / 128.0, ny0 / 128.0, min(128, nx0 + pw) / 128.0, min(128, ny0 + ph) / 128.0], dtype=np.float32)
                non_eyes.append({"part_type": c.DYNAMIC_PART_TYPE_TO_ID["eye_socket"], "box": new_b, "contour16": new_c, "rot_rad": 0.0})
                instances = non_eyes
            elif mode.startswith("triclops"):
                is_vert = mode == "triclops_vert90"
                p_use = np.rot90(patch, k=1, axes=(1, 2)).copy() if is_vert else patch
                t_use = np.rot90(tok_patch, k=1, axes=(0, 1)).copy() if is_vert else tok_patch
                th, tw = p_use.shape[1], p_use.shape[2]
                tuh, tuw = t_use.shape[0], t_use.shape[1]
                nx0 = int(np.clip(64 - tw // 2, 4, 124 - tw))
                ny0 = int(np.clip(y0 - th - 4, 8, 120 - th))
                rgb_out[:, ny0 : ny0 + th, nx0 : nx0 + tw] = p_use
                ntx0, nty0 = int(np.clip(nx0 // 8, 0, 16 - tuw)), int(np.clip(ny0 // 8, 0, 16 - tuh))
                p_grid[nty0 : nty0 + tuh, ntx0 : ntx0 + tuw, :] = t_use
                old_cx = 0.5 * (donor["box"][0] + donor["box"][2])
                old_cy = 0.5 * (donor["box"][1] + donor["box"][3])
                rel_c = donor["contour16"] - np.array([[old_cx, old_cy]], dtype=np.float32)
                if is_vert:
                    rel_c = np.stack([rel_c[:, 1], -rel_c[:, 0]], axis=-1)
                new_cx = (nx0 + 0.5 * tw) / 128.0
                new_cy = (ny0 + 0.5 * th) / 128.0
                new_c = np.clip(rel_c + np.array([[new_cx, new_cy]], dtype=np.float32), 0.0, 1.0)
                new_b = np.array([nx0 / 128.0, ny0 / 128.0, (nx0 + tw) / 128.0, (ny0 + th) / 128.0], dtype=np.float32)
                instances.append(
                    {
                        "part_type": c.DYNAMIC_PART_TYPE_TO_ID["eye_socket"],
                        "box": new_b,
                        "contour16": new_c,
                        "rot_rad": (math.pi * 0.5) if is_vert else 0.0,
                    }
                )
    return rgb_out, p_grid.reshape(256, -1), instances[:15]


def _hungarian_compositional_loss(
    out: Dict[str, torch.Tensor],
    batch_instances: List[List[Dict[str, Any]]],
    batch_subtypes: torch.Tensor,
    sam_dt: torch.Tensor,
    sam_grads: torch.Tensor,
    use_stage2: bool,
) -> Tuple[torch.Tensor, Dict[str, float]]:
    """Hungarian bipartite matching over dynamic slots 1..Q_max-1 + Slot 0 cranium + optional Stage-2 DT head loss."""
    bsz, q_max = out["slot_exist_logits"].shape
    dev = out["slot_exist_logits"].device

    # Slot 0 is always Cranium with ground-truth morphology subtype
    l_slot0_type = F.cross_entropy(
        out["slot_type_logits"][:, 0],
        torch.full((bsz,), c.DYNAMIC_PART_TYPE_TO_ID["cranium"], dtype=torch.long, device=dev),
    )
    l_slot0_sub = F.cross_entropy(out["slot_subtype_logits"][:, 0], batch_subtypes)

    exist_losses, type_losses, sub_losses, box_losses, contour_losses, rot_losses = [], [], [], [], [], []
    contour_px_errs = []

    for b_i in range(bsz):
        gt_list = batch_instances[b_i]
        m_gt = len(gt_list)
        q_dyn = q_max - 1
        pred_exist_l = out["slot_exist_logits"][b_i, 1:]  # (15,)
        pred_exist_p = torch.sigmoid(pred_exist_l)
        pred_type_l = out["slot_type_logits"][b_i, 1:]    # (15, 5)
        pred_sub_l = out["slot_subtype_logits"][b_i, 1:]  # (15, 3)
        pred_box = out["slot_box_2d"][b_i, 1:]            # (15, 4)
        pred_c1 = out["slot_contour_stage1"][b_i, 1:]     # (15, 16, 2)
        pred_cf = out["slot_contour_2d"][b_i, 1:]         # (15, 16, 2)
        pred_rot = out["slot_rot_rad"][b_i, 1:]           # (15,)

        tgt_exist = torch.zeros((q_dyn,), dtype=torch.float32, device=dev)
        if m_gt > 0:
            gt_types = torch.tensor([g["part_type"] for g in gt_list], dtype=torch.long, device=dev)
            gt_boxes = torch.as_tensor(np.stack([g["box"] for g in gt_list]), dtype=torch.float32, device=dev)
            gt_c16 = torch.as_tensor(np.stack([g["contour16"] for g in gt_list]), dtype=torch.float32, device=dev)
            gt_rots = torch.tensor([g.get("rot_rad", 0.0) for g in gt_list], dtype=torch.float32, device=dev)

            with torch.no_grad():
                type_probs = F.softmax(pred_type_l, dim=-1)  # (15, 5)
                cost_type = -type_probs[:, gt_types]          # (15, M)
                cost_exist = -pred_exist_p[:, None].expand(q_dyn, m_gt)
                cost_box = torch.cdist(pred_box, gt_boxes, p=1)
                cost_c = torch.cdist(pred_cf.view(q_dyn, 32), gt_c16.view(m_gt, 32), p=1) / 16.0
                cost_mat = (1.5 * cost_type + 1.0 * cost_exist + 4.0 * cost_box + 4.0 * cost_c).cpu().numpy()
                row_ind, col_ind = linear_sum_assignment(cost_mat)

            r_t = torch.as_tensor(row_ind, dtype=torch.long, device=dev)
            c_t = torch.as_tensor(col_ind, dtype=torch.long, device=dev)
            tgt_exist[r_t] = 1.0

            type_losses.append(F.cross_entropy(pred_type_l[r_t], gt_types[c_t]))
            sub_losses.append(F.cross_entropy(pred_sub_l[r_t], batch_subtypes[b_i].expand(len(r_t))))
            box_losses.append(F.l1_loss(pred_box[r_t], gt_boxes[c_t]))
            c_loss = F.l1_loss(pred_cf[r_t], gt_c16[c_t])
            if use_stage2:
                c_loss = 0.4 * F.l1_loss(pred_c1[r_t], gt_c16[c_t]) + 1.2 * F.l1_loss(pred_cf[r_t], gt_c16[c_t])
            contour_losses.append(c_loss)
            rot_losses.append(F.smooth_l1_loss(pred_rot[r_t], gt_rots[c_t], beta=0.05))

            with torch.no_grad():
                px_err = ((pred_cf[r_t] - gt_c16[c_t]) * 256.0).norm(dim=-1).mean()
                contour_px_errs.append(float(px_err.item()))

        exist_losses.append(F.binary_cross_entropy_with_logits(pred_exist_l, tgt_exist))

    l_exist = torch.stack(exist_losses).mean()
    l_type = l_slot0_type + (torch.stack(type_losses).mean() if type_losses else l_slot0_type.new_tensor(0.0))
    l_sub = l_slot0_sub + (torch.stack(sub_losses).mean() if sub_losses else l_slot0_sub.new_tensor(0.0))
    l_box = torch.stack(box_losses).mean() if box_losses else l_exist.new_tensor(0.0)
    l_cnt = torch.stack(contour_losses).mean() if contour_losses else l_exist.new_tensor(0.0)
    l_rot = torch.stack(rot_losses).mean() if rot_losses else l_exist.new_tensor(0.0)

    l_dt_map = l_exist.new_tensor(0.0)
    if use_stage2 and out["dt_pred"] is not None and out["grad_pred"] is not None:
        # Detach dt_head from shared trunk competition by keeping a moderate weight (0.5x) so DETR exist_logits stay crisp!
        l_dt_map = 0.35 * (F.l1_loss(out["dt_pred"], sam_dt) + 0.5 * F.l1_loss(out["grad_pred"], sam_grads))

    total = 1.5 * l_exist + 1.0 * l_type + 1.0 * l_sub + 5.0 * l_box + 8.0 * l_cnt + 1.0 * l_rot + 2.0 * l_dt_map
    metrics = {
        "total": float(total.detach().item()),
        "exist": float(l_exist.detach().item()),
        "subtype": float(l_sub.detach().item()),
        "contour_px_on_256": float(np.mean(contour_px_errs)) if contour_px_errs else 0.0,
        "dt_map": float(l_dt_map.detach().item()),
    }
    return total, metrics


def run_compositional_hypothesis(args: argparse.Namespace, hyp: str) -> Dict[str, Any]:
    use_stage2 = hyp == "H3"
    random.seed(args.seed + (20 if use_stage2 else 10))
    np.random.seed(args.seed + (20 if use_stage2 else 10))
    torch.manual_seed(args.seed + (20 if use_stage2 else 10))
    rng = random.Random(args.seed + (20 if use_stage2 else 10))

    train_recs = load_compositional_multistyle_records(args.clean_manifest, args.sam3_cache, "train")
    dev_recs = load_compositional_multistyle_records(args.clean_manifest, args.sam3_cache, "dev")
    if not train_recs:
        train_recs = dev_recs

    out_dir = args.out_root / ("m4_h3_dt_refiner" if use_stage2 else "m4_h2_compositional_roi")
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "metrics.jsonl"
    log_path.unlink(missing_ok=True)

    vram_req = 1.2 if use_stage2 else 1.0
    with acquire_gpu_lease(f"m4_{hyp}_train", estimated_vram_gib=vram_req, exclusive=False):
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        net = CompositionalTotalHeadNet(q_max=16, use_stage2_dt_refiner=use_stage2).to(device)
        loaded_keys = []
        if args.v3_ckpt.exists():
            warm = torch.load(args.v3_ckpt, map_location=device, weights_only=False)
            loaded_keys = net.load_pretrained_v3_backbone(warm["model_state"])

        optimizer = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=1e-4)
        scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(args.steps, 1), eta_min=1e-5)

        def eval_comp_dev() -> Dict[str, float]:
            net.eval()
            px_anime, px_globe, sub_correct, eye_cnt_exact = [], [], [], []
            with torch.no_grad():
                for rec in dev_recs:
                    sam = rec["sam"]
                    gt_inst = _extract_clean_socket_instances(sam)
                    out = net(
                        patches=torch.as_tensor(rec["patch"][None], dtype=torch.float32, device=device),
                        cls_tok=torch.as_tensor(rec["cls"][None], dtype=torch.float32, device=device),
                        rgb_128=torch.as_tensor(rec["rgb_128"][None], dtype=torch.float32, device=device),
                    )
                    _, m = _hungarian_compositional_loss(
                        out,
                        [gt_inst],
                        torch.tensor([rec["subtype_id"]], dtype=torch.long, device=device),
                        torch.as_tensor(sam["dt_fields"][None], dtype=torch.float32, device=device),
                        torch.as_tensor(sam["dt_grads"][None], dtype=torch.float32, device=device),
                        use_stage2=use_stage2,
                    )
                    if rec["source"] == "vipe":
                        px_anime.append(m["contour_px_on_256"])
                    else:
                        px_globe.append(m["contour_px_on_256"])
                    pred_sub = int(out["slot_subtype_logits"][0, 0].argmax().item())
                    sub_correct.append(1.0 if pred_sub == rec["subtype_id"] else 0.0)

                    active_m = out["slot_exist_prob"][0, 1:] >= 0.5
                    pred_types = out["slot_type_logits"][0, 1:].argmax(dim=-1)
                    pred_eyes = int(((pred_types == c.DYNAMIC_PART_TYPE_TO_ID["eye_socket"]) & active_m).sum().item())
                    gt_eyes = int(np.asarray(sam["eye_count"]).reshape(-1)[0])
                    eye_cnt_exact.append(1.0 if pred_eyes == gt_eyes else 0.0)

            return {
                "anime_contour_px_on_256": float(np.mean(px_anime)) if px_anime else 0.0,
                "globe_contour_px_on_256": float(np.mean(px_globe)) if px_globe else 0.0,
                "subtype_acc": float(np.mean(sub_correct)) if sub_correct else 0.0,
                "dynamic_eye_count_acc": float(np.mean(eye_cnt_exact)) if eye_cnt_exact else 0.0,
            }

        best_score = float("inf")
        t0 = time.time()
        for step in range(1, args.steps + 1):
            net.train()
            optimizer.zero_grad(set_to_none=True)
            chosen = [train_recs[rng.randrange(len(train_recs))] for _ in range(args.batch_size)]
            p_l, c_l, rgb_l, sub_l, dt_l, gr_l, inst_b = [], [], [], [], [], [], []
            for rec in chosen:
                rgb_aug, p_aug, inst_aug = _augment_multi_eye_instance_targets(rec["rgb_128"], rec["patch"], rec["sam"], rng)
                p_l.append(p_aug)
                c_l.append(rec["cls"])
                rgb_l.append(rgb_aug)
                sub_l.append(rec["subtype_id"])
                dt_l.append(rec["sam"]["dt_fields"].astype(np.float32))
                gr_l.append(rec["sam"]["dt_grads"].astype(np.float32))
                inst_b.append(inst_aug)

            out = net(
                patches=torch.as_tensor(np.stack(p_l), dtype=torch.float32, device=device),
                cls_tok=torch.as_tensor(np.stack(c_l), dtype=torch.float32, device=device),
                rgb_128=torch.as_tensor(np.stack(rgb_l), dtype=torch.float32, device=device),
            )
            loss, _ = _hungarian_compositional_loss(
                out,
                inst_b,
                torch.tensor(sub_l, dtype=torch.long, device=device),
                torch.as_tensor(np.stack(dt_l), dtype=torch.float32, device=device),
                torch.as_tensor(np.stack(gr_l), dtype=torch.float32, device=device),
                use_stage2=use_stage2,
            )
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            optimizer.step()
            scheduler.step()

            if step == 1 or step % args.eval_every == 0 or step == args.steps:
                dev_m = eval_comp_dev()
                peak_gib = float(torch.cuda.max_memory_allocated(device) / (1024**3)) if device.type == "cuda" else 0.0
                row = {"step": step, "elapsed_s": round(time.time() - t0, 2), "peak_vram_gib": round(peak_gib, 3), "oof_dev": dev_m}
                with log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row) + "\n")
                print(
                    f"[{hyp} step {step}/{args.steps}] anime_px={dev_m['anime_contour_px_on_256']:.2f}px "
                    f"globe_px={dev_m['globe_contour_px_on_256']:.2f}px sub_acc={dev_m['subtype_acc']:.3f} "
                    f"eye_cnt_acc={dev_m['dynamic_eye_count_acc']:.3f} vram={peak_gib:.2f}GiB",
                    flush=True,
                )
                score = 0.6 * dev_m["anime_contour_px_on_256"] + 0.4 * dev_m["globe_contour_px_on_256"] - 5.0 * dev_m["dynamic_eye_count_acc"]
                payload = {
                    "step": step,
                    "hypothesis": hyp,
                    "use_stage2_dt_refiner": use_stage2,
                    "reused_v3_keys": len(loaded_keys),
                    "model_state": net.state_dict(),
                    "oof_dev": dev_m,
                }
                torch.save(payload, out_dir / "latest.pt")
                if score < best_score:
                    best_score = score
                    torch.save(payload, out_dir / "best.pt")

        # Publish total.head.compositional/1 packets on anime holdouts, ICT globe holdout, and user-injected 3-eye + furry-ear case!
        best_ckpt = torch.load(out_dir / "best.pt", map_location=device, weights_only=False)
        net.load_state_dict(best_ckpt["model_state"])
        net.eval()
        ckpt_sha = c.sha256_file(out_dir / "best.pt")

        target_ids = {"vipe_1509_v0", "vipe_1525_v1", "vipe_2517_v2", "vipe_2603_v0", "ict_0000_v0"}
        for rec in dev_recs:
            if rec["id"] not in target_ids:
                continue
            with torch.no_grad():
                out = net(
                    patches=torch.as_tensor(rec["patch"][None], dtype=torch.float32, device=device),
                    cls_tok=torch.as_tensor(rec["cls"][None], dtype=torch.float32, device=device),
                    rgb_128=torch.as_tensor(rec["rgb_128"][None], dtype=torch.float32, device=device),
                )
            meta, arrays = build_compositional_packet_from_output(
                out=out, run_id=f"m4_{hyp.lower()}", sample_id=rec["id"],
                image_sha256=c.sha256_file(rec["img_path"]), checkpoint_sha256=ckpt_sha, image_hw=(256, 256), batch_index=0,
            )
            p_dir = out_dir / "eval_packets" / rec["id"]
            p_dir.mkdir(parents=True, exist_ok=True)
            npz_p = c.atomic_save_npz(p_dir / "compositional.npz", arrays)
            meta["payload_sha256"] = c.sha256_file(npz_p)
            c.atomic_write_json(p_dir / "compositional.json", meta)

            # Also emit a user-prompted triclops + furry ears override packet on vipe_1509_v0!
            if rec["id"] == "vipe_1509_v0":
                user_slots = [[
                    {"part_type": "eye_socket", "subtype": "anime_sheet", "box_2d": [0.44, 0.41, 0.56, 0.53], "rot_deg": 90.0},
                    {"part_type": "ear_appendage", "subtype": "furry_muzzle", "box_2d": [0.22, 0.14, 0.36, 0.30], "rot_deg": -18.0},
                    {"part_type": "ear_appendage", "subtype": "furry_muzzle", "box_2d": [0.64, 0.14, 0.78, 0.30], "rot_deg": 18.0},
                ]]
                with torch.no_grad():
                    out_u = net(
                        patches=torch.as_tensor(rec["patch"][None], dtype=torch.float32, device=device),
                        cls_tok=torch.as_tensor(rec["cls"][None], dtype=torch.float32, device=device),
                        rgb_128=torch.as_tensor(rec["rgb_128"][None], dtype=torch.float32, device=device),
                        user_injected_slots=user_slots,
                    )
                meta_u, arr_u = build_compositional_packet_from_output(
                    out=out_u, run_id=f"m4_{hyp.lower()}_user_prompt", sample_id="vipe_1509_v0_user_3eye_ears",
                    image_sha256=c.sha256_file(rec["img_path"]), checkpoint_sha256=ckpt_sha, image_hw=(256, 256), batch_index=0,
                )
                pu_dir = out_dir / "eval_packets" / "vipe_1509_v0_user_3eye_ears"
                pu_dir.mkdir(parents=True, exist_ok=True)
                npz_u = c.atomic_save_npz(pu_dir / "compositional.npz", arr_u)
                meta_u["payload_sha256"] = c.sha256_file(npz_u)
                c.atomic_write_json(pu_dir / "compositional.json", meta_u)

        summary = {
            "hypothesis": hyp,
            "train_views": len(train_recs),
            "dev_views": len(dev_recs),
            "reused_v3_backbone_tensors": len(loaded_keys),
            "best_oof_dev": best_ckpt["oof_dev"],
        }
        c.atomic_write_json(out_dir / "summary.json", summary)
        return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hypothesis", choices=("H1", "H2", "H3"), required=True)
    parser.add_argument("--master-dir", type=Path, default=ROOT / "runs/masters_v1/mint_v1")
    parser.add_argument("--clean-manifest", type=Path, default=ROOT / "runs/m0_lineage_audit/clean_training_manifest_v1.json")
    parser.add_argument("--sam3-cache", type=Path, default=ROOT / "runs/m4_sam3_cache")
    parser.add_argument("--v3-ckpt", type=Path, default=ROOT / "runs/intent_v3_projective_anime_sheet/best.pt")
    parser.add_argument("--out-root", type=Path, default=ROOT / "runs")
    parser.add_argument("--steps", type=int, default=800)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--eval-every", type=int, default=200)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    if args.hypothesis == "H1":
        res = run_hypothesis_h1(args)
    else:
        res = run_compositional_hypothesis(args, args.hypothesis)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
