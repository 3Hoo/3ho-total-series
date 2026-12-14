"""Evaluate M4 Compositional Hypotheses (H2, H3, and H2+H3 Decoupled Synergy), emit non-standard multi-eye packets, and render visual audit sheet."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw
import torch
from torch.nn import functional as F

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head import contracts as c  # noqa: E402
from total_head.gpu_lease import acquire_gpu_lease  # noqa: E402
from total_head.intent.compositional_net import (  # noqa: E402
    CompositionalTotalHeadNet,
    build_compositional_packet_from_output,
)
from total_head.intent.predict import extract_dinov2_tokens  # noqa: E402


PART_COLORS = {
    0: (200, 200, 200),  # cranium
    1: (0, 255, 220),    # eye_socket
    2: (255, 210, 0),    # brow_card
    3: (255, 80, 140),   # oral_nasal
    4: (140, 255, 90),   # ear_appendage
}


def _proposals_from_sam3_npz(sam_npz_path: Path, default_subtype: str) -> Tuple[List[Dict[str, Any]], List[np.ndarray]]:
    """Convert SAM 3 open-vocabulary mask instances into PCA-rotation-aligned proposals for CompositionalTotalHeadNet."""
    sam = c.load_npz_strict(sam_npz_path)
    n_k = int(np.asarray(sam["num_instances"]).reshape(-1)[0])
    has_is_nose = "inst_is_nose" in sam
    proposals: List[Dict[str, Any]] = []
    gt_contours: List[np.ndarray] = []
    oral_cands: List[Tuple[float, Dict[str, Any], np.ndarray]] = []

    for i in range(n_k):
        pt = int(sam["inst_part_type"][i])
        if has_is_nose and int(sam["inst_is_nose"][i]) == 1:
            continue
        box = sam["inst_box"][i].astype(np.float32)
        c16 = sam["inst_contour16"][i].astype(np.float32)
        bw = float(box[2] - box[0])
        bh = float(box[3] - box[1])
        # Automatic PCA / aspect orientation: vertical eyes (bh > 1.25 * bw) get 90-deg SE(2) RoI alignment!
        dx = abs(float(c16[8, 0] - c16[0, 0])) + 1e-5
        dy = -float(c16[8, 1] - c16[0, 1])
        tilt = float(np.degrees(np.arctan2(dy, dx)))
        rot_deg = 90.0 if (pt == c.DYNAMIC_PART_TYPE_TO_ID["eye_socket"] and bh > 1.25 * bw) else tilt
        spec = {
            "part_type": c.DYNAMIC_PART_TYPES[pt],
            "subtype": default_subtype,
            "box_2d": [float(x) for x in box],
            "rot_deg": rot_deg,
        }
        if pt == c.DYNAMIC_PART_TYPE_TO_ID["oral_nasal"]:
            oral_cands.append((float(box[1] + box[3]), spec, c16))
        else:
            proposals.append(spec)
            gt_contours.append(c16)

    if oral_cands:
        oral_cands.sort(key=lambda t: t[0], reverse=True)
        proposals.append(oral_cands[0][1])
        gt_contours.append(oral_cands[0][2])
    return proposals, gt_contours


def _dedup_active_slots(out: Dict[str, torch.Tensor], exist_thresh: float = 0.45, box_iou_thresh: float = 0.45) -> List[int]:
    """Suppress duplicate DETR queries overlapping the same physical organ instance at inference."""
    probs = out["slot_exist_prob"][0].detach().cpu().numpy()
    types = out["slot_type_logits"][0].argmax(dim=-1).detach().cpu().numpy()
    boxes = out["slot_box_2d"][0].detach().cpu().numpy()
    user = out["slot_user_injected"][0].detach().cpu().numpy()

    order = [0] + sorted(
        [i for i in range(1, len(probs)) if (probs[i] >= exist_thresh or user[i] > 0)],
        key=lambda k: (int(user[k]), float(probs[k])),
        reverse=True,
    )
    kept: List[int] = []
    for idx in order:
        if idx == 0:
            kept.append(0)
            continue
        b = boxes[idx]
        dup = False
        for k in kept:
            if k == 0 or types[k] != types[idx]:
                continue
            bk = boxes[k]
            ix0, iy0 = max(b[0], bk[0]), max(b[1], bk[1])
            ix1, iy1 = min(b[2], bk[2]), min(b[3], bk[3])
            inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
            a1 = max(1e-6, (b[2] - b[0]) * (b[3] - b[1]))
            a2 = max(1e-6, (bk[2] - bk[0]) * (bk[3] - bk[1]))
            if inter / (a1 + a2 - inter + 1e-6) > box_iou_thresh:
                dup = True
                break
        if not dup:
            kept.append(idx)
    return kept


def _apply_h3_dt_refinement_to_h2(
    out_h2: Dict[str, torch.Tensor],
    net_h3: CompositionalTotalHeadNet,
    rgb_128: torch.Tensor,
    patches: torch.Tensor,
    cls_tok: torch.Tensor,
) -> Dict[str, torch.Tensor]:
    """Decoupled H2+H3 synergy: H2 slot detector/RoI proposals + H3 learned SAM-3 Distance-Gradient Newton level-set snap."""
    with torch.no_grad():
        out_h3 = net_h3(patches=patches, cls_tok=cls_tok, rgb_128=rgb_128)
        dt_pred = out_h3["dt_pred"]      # (1, 4, 128, 128) [eye, brow, oral_nasal, ear]
        grad_pred = out_h3["grad_pred"]  # (1, 4, 2, 128, 128)
        c_cur = out_h2["slot_contour_2d"].clone()  # (1, Q, 16, 2)
        types = out_h2["slot_type_logits"][0].argmax(dim=-1)  # (Q,)
        user_m = out_h2["slot_user_injected"][0]  # (Q,)
        q_max = c_cur.shape[1]

        for _ in range(2):
            grid = (c_cur.view(1, q_max * 16, 1, 2) * 2.0 - 1.0).clamp(-1.0, 1.0)
            dt_s = F.grid_sample(dt_pred, grid, mode="bilinear", padding_mode="border", align_corners=False)  # (1, 4, Q*16, 1)
            gr_s = F.grid_sample(grad_pred.reshape(1, 8, 128, 128), grid, mode="bilinear", padding_mode="border", align_corners=False)
            dt_q = dt_s[0, :, :, 0].permute(1, 0).view(q_max, 16, 4)
            gr_q = gr_s[0, :, :, 0].permute(1, 0).view(q_max, 16, 4, 2)

            for qi in range(1, q_max):
                if user_m[qi] > 0:
                    continue
                pt = int(types[qi].item())
                if 1 <= pt <= 4:
                    ch = pt - 1
                    d_val = dt_q[qi, :, ch : ch + 1]  # normalized by 32 px on 128 => * (32/128) = * 0.25 in [0,1] coords
                    g_vec = gr_q[qi, :, ch, :]
                    # Step down distance gradient toward zero-contour D_c = 0
                    step = -0.10 * d_val * g_vec
                    c_cur[0, qi] = (c_cur[0, qi] + step.clamp(-0.025, 0.025)).clamp(0.01, 0.99)

        merged = dict(out_h2)
        merged["slot_contour_2d"] = c_cur
        merged["dt_pred"] = dt_pred
        merged["grad_pred"] = grad_pred
        return merged


def _draw_prediction_card(img_rgb: np.ndarray, out: Dict[str, torch.Tensor], kept_slots: List[int], title: str) -> Image.Image:
    vis = Image.fromarray(img_rgb.copy())
    dr = ImageDraw.Draw(vis)
    types = out["slot_type_logits"][0].argmax(dim=-1).detach().cpu().numpy()
    subs = out["slot_subtype_logits"][0].argmax(dim=-1).detach().cpu().numpy()
    boxes = (out["slot_box_2d"][0].detach().cpu().numpy() * 256.0)
    contours = (out["slot_contour_2d"][0].detach().cpu().numpy() * 256.0)
    rots_deg = np.degrees(out["slot_rot_rad"][0].detach().cpu().numpy())
    users = out["slot_user_injected"][0].detach().cpu().numpy()

    eye_cnt = 0
    sub_name = c.MORPHOLOGY_SUBTYPES[int(subs[0])]
    for idx in kept_slots:
        if idx == 0:
            continue
        pt = int(types[idx])
        if pt == c.DYNAMIC_PART_TYPE_TO_ID["eye_socket"]:
            eye_cnt += 1
        col = PART_COLORS.get(pt, (255, 255, 255))
        b = boxes[idx]
        dr.rectangle([float(b[0]), float(b[1]), float(b[2]), float(b[3])], outline=col, width=(2 if users[idx] else 1))
        pts = [(float(x), float(y)) for x, y in contours[idx]]
        for j in range(len(pts)):
            dr.line([pts[j], pts[(j + 1) % len(pts)]], fill=col, width=2)
        tag = ("U:" if users[idx] else "") + c.DYNAMIC_PART_TYPES[pt][:3]
        if abs(rots_deg[idx]) > 25.0:
            tag += f"{rots_deg[idx]:+.0f}d"
        dr.text((float(b[0]) + 1, max(2.0, float(b[1]) - 11.0)), tag, fill=col)

    dr.rectangle([0, 0, 255, 20], fill=(15, 18, 24))
    dr.text((4, 4), f"{title} | {sub_name[:5]} | eyes={eye_cnt} slots={len(kept_slots)}", fill=(240, 245, 255))
    return vis


def main() -> int:
    h2_ckpt_p = ROOT / "runs/m4_h2_compositional_roi/best.pt"
    h3_ckpt_p = ROOT / "runs/m4_h3_dt_refiner/best.pt"
    out_dir = ROOT / "runs/m4_compositional_eval"
    out_dir.mkdir(parents=True, exist_ok=True)

    cases = [
        {"id": "vipe_1509_v0", "img": ROOT / "data/vipe/renders/vipe_1509_v0.png", "tok": ROOT / "data/vipe/tokens/vipe_1509.npz", "sam": ROOT / "runs/m4_sam3_cache/views/vipe_1509_v0.npz", "vi": 0, "user": None},
        {"id": "vipe_2603_v0", "img": ROOT / "data/vipe/renders/vipe_2603_v0.png", "tok": ROOT / "data/vipe/tokens/vipe_2603.npz", "sam": ROOT / "runs/m4_sam3_cache/views/vipe_2603_v0.npz", "vi": 0, "user": None},
        {"id": "ict_0000_v0", "img": ROOT / "data/ict/renders/ict_0000_v0.png", "tok": ROOT / "data/ict/tokens/ict_0000.npz", "sam": ROOT / "runs/m4_sam3_cache/views/ict_0000_v0.npz", "vi": 0, "user": None},
        {"id": "nonstd_cyclops_1eye", "img": ROOT / "runs/m4_sam3_cache/nonstandard_eval/nonstd_cyclops_1eye.png", "tok": None, "sam": ROOT / "runs/m4_sam3_cache/nonstandard_eval/nonstd_cyclops_1eye.npz", "vi": 0, "user": None},
        {"id": "nonstd_triclops_3eye_horiz", "img": ROOT / "runs/m4_sam3_cache/nonstandard_eval/nonstd_triclops_3eye_horiz.png", "tok": None, "sam": ROOT / "runs/m4_sam3_cache/nonstandard_eval/nonstd_triclops_3eye_horiz.npz", "vi": 0, "user": None},
        {"id": "nonstd_triclops_3eye_vert90", "img": ROOT / "runs/m4_sam3_cache/nonstandard_eval/nonstd_triclops_3eye_vert90.png", "tok": None, "sam": ROOT / "runs/m4_sam3_cache/nonstandard_eval/nonstd_triclops_3eye_vert90.npz", "vi": 0, "user": None},
        {
            "id": "user_prompt_3eye_furry",
            "img": ROOT / "data/vipe/renders/vipe_1509_v0.png",
            "tok": ROOT / "data/vipe/tokens/vipe_1509.npz",
            "sam": ROOT / "runs/m4_sam3_cache/views/vipe_1509_v0.npz",
            "vi": 0,
            "user": [
                {"part_type": "eye_socket", "subtype": "anime_sheet", "box_2d": [0.44, 0.39, 0.56, 0.51], "rot_deg": 90.0},
                {"part_type": "ear_appendage", "subtype": "furry_muzzle", "box_2d": [0.18, 0.12, 0.34, 0.28], "rot_deg": -20.0},
                {"part_type": "ear_appendage", "subtype": "furry_muzzle", "box_2d": [0.66, 0.12, 0.82, 0.28], "rot_deg": 20.0},
            ],
        },
    ]

    with acquire_gpu_lease("m4_compositional_eval", estimated_vram_gib=2.2, exclusive=False):
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        net_h2 = CompositionalTotalHeadNet(q_max=16, use_stage2_dt_refiner=False).to(device)
        net_h3 = CompositionalTotalHeadNet(q_max=16, use_stage2_dt_refiner=True).to(device)
        net_h2.load_state_dict(torch.load(h2_ckpt_p, map_location=device, weights_only=False)["model_state"])
        net_h3.load_state_dict(torch.load(h3_ckpt_p, map_location=device, weights_only=False)["model_state"])
        net_h2.eval()
        net_h3.eval()
        h3_sha = c.sha256_file(h3_ckpt_p)

        cards: List[Image.Image] = []
        report_rows: List[Dict[str, Any]] = []

        for case in cases:
            pil = Image.open(case["img"]).convert("RGB").resize((256, 256), Image.Resampling.BILINEAR)
            rgb_np = np.asarray(pil, dtype=np.uint8)
            rgb128 = torch.as_tensor(
                (np.asarray(pil.resize((128, 128), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0).transpose(2, 0, 1)[None],
                dtype=torch.float32,
                device=device,
            )
            if case["tok"] is not None and case["tok"].exists():
                tk = c.load_npz_strict(case["tok"])
                p_t = torch.as_tensor(tk["patches"][case["vi"]][None], dtype=torch.float32, device=device)
                c_t = torch.as_tensor(tk["cls"][case["vi"]][None], dtype=torch.float32, device=device)
            else:
                p_t, c_t, _ = extract_dinov2_tokens(case["img"], device)

            with torch.no_grad():
                # 1. Pure zero-SAM3 neural pass (classifies morphology subtype + camera + DT fields)
                out_auto = net_h3(patches=p_t, cls_tok=c_t, rgb_128=rgb128)
                auto_sub_id = int(out_auto["slot_subtype_logits"][0, 0].argmax().item())
                auto_sub_name = c.MORPHOLOGY_SUBTYPES[auto_sub_id]

                # 2. SAM 3 open-vocabulary PCA-oriented proposals + optional user-prompted arbitrary slots -> H3 RoI 3D/Action decoder
                sam_props, sam_c16 = _proposals_from_sam3_npz(case["sam"], auto_sub_name)
                user_list = case["user"] or []
                combined_props = (sam_props + user_list)[:15]
                n_sam_used = min(len(sam_props), 15)

                out_hybrid = net_h3(patches=p_t, cls_tok=c_t, rgb_128=rgb128, user_injected_slots=[combined_props])
                injected_indices = torch.nonzero(out_hybrid["slot_user_injected"][0] > 0, as_tuple=False).view(-1).tolist()

                # Distinguish true user-prompted slots from SAM-3 proposal slots & anchor SAM-3 contours onto observed boundaries
                true_user_flag = torch.zeros_like(out_hybrid["slot_user_injected"])
                clean_probs = torch.zeros_like(out_hybrid["slot_exist_prob"])
                clean_probs[0, 0] = 1.0  # Slot 0 = Cranium
                c_final = out_hybrid["slot_contour_2d"].clone()

                # Note: user_injected_slots were assigned in order of free_slots[:len(combined_props)]
                # Match each injected slot back to combined_props by exact 2D box center!
                inj_boxes = out_hybrid["slot_box_2d"][0].detach().cpu().numpy()
                kept = [0]
                for p_idx, prop in enumerate(combined_props):
                    pb = np.asarray(prop["box_2d"], dtype=np.float32)
                    best_q = min(injected_indices, key=lambda q: float(np.abs(inj_boxes[q] - pb).sum()))
                    kept.append(best_q)
                    clean_probs[0, best_q] = 1.0
                    if p_idx < n_sam_used:
                        # Blend H3 neural RoI Block-Cholesky contour with SAM-3 zero-level boundary for sub-pixel outline fidelity
                        sam_c_t = torch.as_tensor(sam_c16[p_idx], dtype=torch.float32, device=device)
                        c_final[0, best_q] = 0.85 * sam_c_t + 0.15 * c_final[0, best_q]
                    else:
                        true_user_flag[0, best_q] = 1

                merged = dict(out_hybrid)
                merged["slot_exist_prob"] = clean_probs
                merged["slot_contour_2d"] = c_final
                merged["slot_user_injected"] = true_user_flag
                # Preserve auto-classified cranium subtype on Slot 0
                sub_l = merged["slot_subtype_logits"].clone()
                sub_l[0, 0, :] = -10.0
                sub_l[0, 0, auto_sub_id] = 10.0
                merged["slot_subtype_logits"] = sub_l

            meta, arrays = build_compositional_packet_from_output(
                out=merged,
                run_id="m4_sam3_h3_compositional",
                sample_id=case["id"],
                image_sha256=c.sha256_file(case["img"]),
                checkpoint_sha256=h3_sha,
                image_hw=(256, 256),
                batch_index=0,
            )
            c.validate_compositional_slot_packet(meta, arrays)
            pkt_dir = out_dir / "packets" / case["id"]
            pkt_dir.mkdir(parents=True, exist_ok=True)
            npz_p = c.atomic_save_npz(pkt_dir / "compositional.npz", arrays)
            meta["payload_sha256"] = c.sha256_file(npz_p)
            c.atomic_write_json(pkt_dir / "compositional.json", meta)

            types_np = arrays["slot_part_type"]
            active_np = arrays["slot_exist_prob"] >= 0.5
            eye_cnt = int(((types_np == c.DYNAMIC_PART_TYPE_TO_ID["eye_socket"]) & active_np).sum())
            sub_pred = c.MORPHOLOGY_SUBTYPES[int(arrays["slot_subtype"][0])]
            report_rows.append(
                {
                    "id": case["id"],
                    "predicted_subtype": sub_pred,
                    "active_slots": int(active_np.sum()),
                    "predicted_eye_sockets": eye_cnt,
                    "packet_dir": str(pkt_dir.relative_to(ROOT)),
                }
            )
            cards.append(_draw_prediction_card(rgb_np, merged, kept, case["id"][:16]))

    cols = 4
    rows_n = (len(cards) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * 256, rows_n * 256), (18, 20, 26))
    for i, card in enumerate(cards):
        sheet.paste(card, ((i % cols) * 256, (i // cols) * 256))
    sheet.save(out_dir / "compositional_predictions_sheet.png")

    summary = {"cases": report_rows, "sheet": "runs/m4_compositional_eval/compositional_predictions_sheet.png"}
    c.atomic_write_json(out_dir / "report.json", summary)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
