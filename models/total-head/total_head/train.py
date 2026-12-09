"""Base training script for TotalHeadNet on ICT-FaceKit Light (MIT) + VIPE Heroes (CC-BY)."""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import torch
from torch.nn import functional as F

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.contracts import ARCHETYPE_TO_ID  # noqa: E402
from total_head.losses import (  # noqa: E402
    compute_edge_length_loss,
    compute_laplacian_smoothness,
    eyelid_closure_and_clearance_loss,
    part_chamfer_and_normal_loss,
    sample_pred_surface_points,
)
from total_head.model import TotalHeadNet  # noqa: E402


def load_archetype(path: Path, dev: torch.device) -> Dict[str, torch.Tensor]:
    d = dict(np.load(path, allow_pickle=False))
    return {
        "id": int(d["archetype_id"]),
        "verts": torch.as_tensor(d["vertices"], dtype=torch.float32, device=dev),
        "normals": torch.as_tensor(d["normals"], dtype=torch.float32, device=dev),
        "tris": torch.as_tensor(d["tris"], dtype=torch.long, device=dev),
        "edges": torch.as_tensor(d["edges"], dtype=torch.long, device=dev),
        "face_parts": torch.as_tensor(d["face_parts"], dtype=torch.long, device=dev),
        "vert_parts": torch.as_tensor(d["vert_parts"], dtype=torch.long, device=dev),
        "landmarks": torch.as_tensor(d["landmarks"], dtype=torch.float32, device=dev),
        "expr_deltas": torch.as_tensor(d["expr_deltas"], dtype=torch.float32, device=dev),
    }


def _resolve_rel(data_root: Path, rel_path: str) -> Path:
    p = Path(rel_path.replace("\\", "/"))
    if p.parts and p.parts[0] == "data":
        return data_root.joinpath(*p.parts[1:])
    cand = data_root / p
    return cand if cand.exists() else ROOT / p


def load_ict_split(split: str, data_root: Path = ROOT / "data") -> Tuple[List[Dict], Dict[str, np.ndarray]]:
    m = json.loads((data_root / "ict/manifest.json").read_text(encoding="utf-8"))
    basis = dict(np.load(data_root / "ict/ict_basis.npz", allow_pickle=False))
    aug_dir = data_root / "ict/tokens_aug"
    items = []
    for s in m["samples"]:
        if s["split"] != split:
            continue
        sp = dict(np.load(_resolve_rel(data_root, s["npz"]), allow_pickle=False))
        tk = dict(np.load(data_root / "ict/tokens" / f"{s['id']}.npz", allow_pickle=False))
        entry: Dict = {
            "id": s["id"],
            "id_weights": sp["id_weights"].astype(np.float32),
            "box_center": sp["box_center"].astype(np.float32),
            "box_scale": np.float32(sp["box_scale"]),
            "landmarks": sp["landmarks"].astype(np.float32),
            "patches": tk["patches"],
            "cls": tk["cls"],
            "yaws": tk["yaws"].astype(np.float32),
        }
        aug_p = aug_dir / f"{s['id']}.npz"
        if split == "train" and aug_p.exists():
            atk = dict(np.load(aug_p, allow_pickle=False))
            entry["aug_patches"] = atk["patches"]
            entry["aug_cls"] = atk["cls"]
            entry["aug_yaws"] = atk["yaws"].astype(np.float32)
        items.append(entry)
    return items, basis


def load_vipe_split(split: str, data_root: Path = ROOT / "data") -> List[Dict]:
    m = json.loads((data_root / "vipe/manifest.json").read_text(encoding="utf-8"))
    aug_dir = data_root / "vipe/tokens_aug"
    items = []
    for s in m["samples"]:
        if s["split"] != split:
            continue
        sp = dict(np.load(_resolve_rel(data_root, s["npz"]), allow_pickle=False))
        tk = dict(np.load(data_root / "vipe/tokens" / f"{s['id']}.npz", allow_pickle=False))
        entry: Dict = {
            "id": s["id"],
            "surf_pts": sp["surf_pts"].astype(np.float32),
            "surf_nrms": sp["surf_nrms"].astype(np.float32),
            "surf_parts": sp["surf_parts"].astype(np.int64),
            "landmarks": sp["landmarks"].astype(np.float32),
            "patches": tk["patches"],
            "cls": tk["cls"],
            "yaws": tk["yaws"].astype(np.float32),
        }
        aug_p = aug_dir / f"{s['id']}.npz"
        if split == "train" and aug_p.exists():
            atk = dict(np.load(aug_p, allow_pickle=False))
            entry["aug_patches"] = atk["patches"]
            entry["aug_cls"] = atk["cls"]
            entry["aug_yaws"] = atk["yaws"].astype(np.float32)
        items.append(entry)
    return items


def load_warped_anime_split(split: str, data_root: Path = ROOT / "data") -> List[Dict]:
    manifest = data_root / "warped_anime/manifest.json"
    if not manifest.exists():
        return []
    m = json.loads(manifest.read_text(encoding="utf-8"))
    items = []
    for s in m["samples"]:
        if s["split"] != split:
            continue
        sp = dict(np.load(_resolve_rel(data_root, s["npz"]), allow_pickle=False))
        tk = dict(np.load(data_root / "warped_anime/tokens" / f"{s['id']}.npz", allow_pickle=False))
        items.append(
            {
                "id": s["id"],
                "vertices": sp["vertices"].astype(np.float32),
                "landmarks": sp["landmarks"].astype(np.float32),
                "patches": tk["patches"],
                "cls": tk["cls"],
                "yaws": tk["yaws"].astype(np.float32),
            }
        )
    return items


def _pick_sample_view(sample: Dict, rng: np.random.Generator) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    if "aug_patches" in sample and float(rng.random()) < 0.5:
        v_idx = int(rng.integers(len(sample["aug_yaws"])))
        return sample["aug_patches"][v_idx], sample["aug_cls"][v_idx], sample["aug_yaws"][v_idx]
    v_idx = int(rng.integers(len(sample["yaws"])))
    return sample["patches"][v_idx], sample["cls"][v_idx], sample["yaws"][v_idx]


def compute_val_score(val_m: Dict[str, float]) -> float:
    """Normalized relative validation score balancing ICT, VIPE, and optional Warped Anime."""
    ict_rel = val_m["ict_vert_l1"] / max(val_m["ict_base_l1"], 1e-6)
    vipe_rel = val_m["vipe_chamfer"] / max(val_m["vipe_base_chamfer"], 1e-6)
    lm_terms = [
        val_m["ict_lm_l1"] / max(val_m["ict_base_lm_l1"], 1e-6),
        val_m["vipe_lm_l1"] / max(val_m["vipe_base_lm_l1"], 1e-6),
    ]
    if "warped_vert_l1" in val_m and val_m.get("warped_base_l1", 0.0) > 0.0:
        warped_rel = val_m["warped_vert_l1"] / max(val_m["warped_base_l1"], 1e-6)
        lm_terms.append(val_m["warped_lm_l1"] / max(val_m["warped_base_lm_l1"], 1e-6))
        geom_rel = (ict_rel + vipe_rel + warped_rel) / 3.0
    else:
        geom_rel = 0.5 * (ict_rel + vipe_rel)
    router_pen = 1.0 - val_m["router_acc"]
    return float(0.75 * geom_rel + 0.25 * float(np.mean(lm_terms)) + 1.0 * router_pen)


def eval_validation(
    net: TotalHeadNet,
    ict_val: List[Dict],
    ict_basis_t: Dict[str, torch.Tensor],
    vipe_val: List[Dict],
    arch_a: Dict[str, torch.Tensor],
    arch_b: Dict[str, torch.Tensor],
    dev: torch.device,
    warped_val: List[Dict] | None = None,
) -> Dict[str, float]:
    net.eval()
    ict_v_err, ict_lm_err, ict_base_v, ict_base_lm = [], [], [], []
    vipe_ch_err, vipe_lm_err, vipe_base_ch, vipe_base_lm = [], [], [], []
    warp_v_err, warp_lm_err, warp_base_v, warp_base_lm = [], [], [], []
    router_correct, router_total = 0, 0

    # Pre-sample surface points for Akane neutral baseline
    # Note: arch_a is pure quads (2535 quads -> 5070 tris)
    if len(arch_a["tris"]) == 2 * len(arch_a["face_parts"]):
        arch_a_tri_parts = arch_a["face_parts"].repeat_interleave(2)
    else:
        arch_a_tri_parts = arch_a["face_parts"]

    with torch.no_grad():
        for s in ict_val:
            p = torch.as_tensor(s["patches"][0:1], dtype=torch.float32, device=dev)
            c = torch.as_tensor(s["cls"][0:1], dtype=torch.float32, device=dev)
            y = torch.as_tensor(s["yaws"][0:1], dtype=torch.float32, device=dev)
            gt_lm = torch.as_tensor(s["landmarks"][None], dtype=torch.float32, device=dev)
            w = torch.as_tensor(s["id_weights"], dtype=torch.float32, device=dev)
            gt_v = (ict_basis_t["neutral"] + torch.einsum("m,mvc->vc", w, ict_basis_t["id_basis"]))
            gt_v = (gt_v - torch.as_tensor(s["box_center"], device=dev)[None]) / float(s["box_scale"])

            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                out = net(
                    p, c, y,
                    arch_b["verts"], arch_b["normals"], arch_b["vert_parts"],
                    arch_b["edges"], arch_b["landmarks"], arch_b["id"], arch_b["expr_deltas"],
                )
            router_correct += int(out["arch_logits"].argmax(-1).item() == 1)
            router_total += 1
            ict_v_err.append(float((out["pred_verts"][0] - gt_v).abs().mean().item()))
            ict_lm_err.append(float((out["pred_landmarks"][0] - gt_lm[0]).abs().mean().item()))
            ict_base_v.append(float((arch_b["verts"] - gt_v).abs().mean().item()))
            ict_base_lm.append(float((arch_b["landmarks"] - gt_lm[0]).abs().mean().item()))

        for s in vipe_val:
            p = torch.as_tensor(s["patches"][0:1], dtype=torch.float32, device=dev)
            c = torch.as_tensor(s["cls"][0:1], dtype=torch.float32, device=dev)
            y = torch.as_tensor(s["yaws"][0:1], dtype=torch.float32, device=dev)
            gt_lm = torch.as_tensor(s["landmarks"][None], dtype=torch.float32, device=dev)
            gt_pts = torch.as_tensor(s["surf_pts"][None, :2048], dtype=torch.float32, device=dev)
            gt_nrms = torch.as_tensor(s["surf_nrms"][None, :2048], dtype=torch.float32, device=dev)
            gt_parts = torch.as_tensor(s["surf_parts"][None, :2048], dtype=torch.long, device=dev)

            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                out = net(
                    p, c, y,
                    arch_a["verts"], arch_a["normals"], arch_a["vert_parts"],
                    arch_a["edges"], arch_a["landmarks"], arch_a["id"], arch_a["expr_deltas"],
                )
            router_correct += int(out["arch_logits"].argmax(-1).item() == 0)
            router_total += 1
            surf_p = sample_pred_surface_points(out["pred_verts"].float(), arch_a["tris"], arch_a_tri_parts, n_pts=2048)
            surf_b = sample_pred_surface_points(arch_a["verts"][None], arch_a["tris"], arch_a_tri_parts, n_pts=2048)
            ch_p = part_chamfer_and_normal_loss(surf_p["pts"], surf_p["nrms"], surf_p["parts"], gt_pts, gt_nrms, gt_parts)
            ch_b = part_chamfer_and_normal_loss(surf_b["pts"], surf_b["nrms"], surf_b["parts"], gt_pts, gt_nrms, gt_parts)
            vipe_ch_err.append(float(ch_p.item()))
            vipe_base_ch.append(float(ch_b.item()))
            vipe_lm_err.append(float((out["pred_landmarks"][0] - gt_lm[0]).abs().mean().item()))
            vipe_base_lm.append(float((arch_a["landmarks"] - gt_lm[0]).abs().mean().item()))

        if warped_val:
            for s in warped_val:
                p = torch.as_tensor(s["patches"][0:1], dtype=torch.float32, device=dev)
                c = torch.as_tensor(s["cls"][0:1], dtype=torch.float32, device=dev)
                y = torch.as_tensor(s["yaws"][0:1], dtype=torch.float32, device=dev)
                gt_lm = torch.as_tensor(s["landmarks"][None], dtype=torch.float32, device=dev)
                gt_v = torch.as_tensor(s["vertices"], dtype=torch.float32, device=dev)

                with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                    out = net(
                        p, c, y,
                        arch_a["verts"], arch_a["normals"], arch_a["vert_parts"],
                        arch_a["edges"], arch_a["landmarks"], arch_a["id"], arch_a["expr_deltas"],
                    )
                router_correct += int(out["arch_logits"].argmax(-1).item() == 0)
                router_total += 1
                warp_v_err.append(float((out["pred_verts"][0] - gt_v).abs().mean().item()))
                warp_lm_err.append(float((out["pred_landmarks"][0] - gt_lm[0]).abs().mean().item()))
                warp_base_v.append(float((arch_a["verts"] - gt_v).abs().mean().item()))
                warp_base_lm.append(float((arch_a["landmarks"] - gt_lm[0]).abs().mean().item()))

    res: Dict[str, float] = {
        "router_acc": router_correct / max(router_total, 1),
        "ict_vert_l1": float(np.mean(ict_v_err)) if ict_v_err else 0.0,
        "ict_base_l1": float(np.mean(ict_base_v)) if ict_base_v else 0.0,
        "ict_lm_l1": float(np.mean(ict_lm_err)) if ict_lm_err else 0.0,
        "ict_base_lm_l1": float(np.mean(ict_base_lm)) if ict_base_lm else 0.0,
        "vipe_chamfer": float(np.mean(vipe_ch_err)) if vipe_ch_err else 0.0,
        "vipe_base_chamfer": float(np.mean(vipe_base_ch)) if vipe_base_ch else 0.0,
        "vipe_lm_l1": float(np.mean(vipe_lm_err)) if vipe_lm_err else 0.0,
        "vipe_base_lm_l1": float(np.mean(vipe_base_lm)) if vipe_base_lm else 0.0,
    }
    if warp_v_err:
        res.update(
            {
                "warped_vert_l1": float(np.mean(warp_v_err)),
                "warped_base_l1": float(np.mean(warp_base_v)),
                "warped_lm_l1": float(np.mean(warp_lm_err)),
                "warped_base_lm_l1": float(np.mean(warp_base_lm)),
            }
        )
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", type=Path, default=ROOT / "data")
    ap.add_argument("--out", type=Path, default=ROOT / "runs/totalhead-base-v1")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--batch-ict", type=int, default=4)
    ap.add_argument("--batch-vipe", type=int, default=6)
    ap.add_argument("--batch-warped", type=int, default=6)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--resume", type=Path, default=None)
    ap.add_argument("--max-hours", type=float, default=0.0)
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    rng = np.random.default_rng(args.seed)
    dev = torch.device("cuda")
    torch.set_float32_matmul_precision("high")
    torch.cuda.set_per_process_memory_fraction(0.85)

    args.out.mkdir(parents=True, exist_ok=True)
    arch_a = load_archetype(args.data_root / "archetypes/anime_akane.npz", dev)
    arch_b = load_archetype(args.data_root / "archetypes/ict_globe.npz", dev)

    # Precompute triangle parts for arch_a + ear masks (VIPE bare heads lack ears)
    arch_a_tri_parts = arch_a["face_parts"].repeat_interleave(2) if len(arch_a["tris"]) == 2 * len(arch_a["face_parts"]) else arch_a["face_parts"]
    ear_mask_l = (arch_a["vert_parts"] == 0) & (arch_a["verts"][:, 0] > 0.65)
    ear_mask_r = (arch_a["vert_parts"] == 0) & (arch_a["verts"][:, 0] < -0.65)
    ear_any = ear_mask_l | ear_mask_r
    tri_has_ear = ear_any[arch_a["tris"]].any(dim=1)
    arch_a_no_ear_tris = arch_a["tris"][~tri_has_ear]
    arch_a_no_ear_tri_parts = arch_a_tri_parts[~tri_has_ear]

    ict_train, ict_basis_np = load_ict_split("train", data_root=args.data_root)
    ict_val, _ = load_ict_split("val", data_root=args.data_root)
    vipe_train = load_vipe_split("train", data_root=args.data_root)
    vipe_val = load_vipe_split("val", data_root=args.data_root)
    warped_train = load_warped_anime_split("train", data_root=args.data_root)
    warped_val = load_warped_anime_split("val", data_root=args.data_root)
    print(
        f"Loaded train: ICT={len(ict_train)}, VIPE={len(vipe_train)}, WARPED={len(warped_train)} | "
        f"val: ICT={len(ict_val)}, VIPE={len(vipe_val)}, WARPED={len(warped_val)}"
    )

    ict_basis_t = {
        "neutral": torch.as_tensor(ict_basis_np["neutral"], dtype=torch.float32, device=dev),
        "id_basis": torch.as_tensor(ict_basis_np["id_basis"], dtype=torch.float32, device=dev),
    }

    net = TotalHeadNet(dino_dim=1024, d_model=192, num_heads=6).to(dev)
    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=1e-2)
    batches_per_iter = 3 if warped_train else 2
    n_iters = max(
        math.ceil(len(ict_train) / args.batch_ict),
        math.ceil(len(vipe_train) / args.batch_vipe),
        math.ceil(len(warped_train) / args.batch_warped) if warped_train else 0,
    )
    steps_per_ep = n_iters * batches_per_iter
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs * steps_per_ep, eta_min=1e-5)

    start_ep = 1
    best_score = float("inf")
    if args.resume and args.resume.exists():
        ck = torch.load(args.resume, map_location="cpu", weights_only=True)
        net.load_state_dict(ck["model"])
        if "opt" in ck:
            opt.load_state_dict(ck["opt"])
        if "sched" in ck:
            sched.load_state_dict(ck["sched"])
        start_ep = int(ck.get("epoch", 0)) + 1
        best_score = float(ck.get("best_score", float("inf")))
        print(f"Resumed from {args.resume} at epoch {start_ep}")

    t0 = time.perf_counter()
    for ep in range(start_ep, args.epochs + 1):
        net.train()
        ict_order = rng.permutation(len(ict_train))
        vipe_order = rng.permutation(len(vipe_train))
        warp_order = rng.permutation(len(warped_train)) if warped_train else np.empty(0, dtype=np.int64)
        n_steps = max(
            math.ceil(len(ict_order) / args.batch_ict),
            math.ceil(len(vipe_order) / args.batch_vipe),
            math.ceil(len(warp_order) / args.batch_warped) if warped_train else 0,
        )
        ep_losses = []

        for st in range(n_steps):
            # 1) ICT batch
            i0 = (st * args.batch_ict) % len(ict_order)
            b_idx = [ict_order[(i0 + k) % len(ict_order)] for k in range(args.batch_ict)]
            p_l, c_l, y_l, lm_l, gv_l = [], [], [], [], []
            for idx in b_idx:
                s = ict_train[int(idx)]
                sp_p, sp_c, sp_y = _pick_sample_view(s, rng)
                p_l.append(sp_p)
                c_l.append(sp_c)
                y_l.append(sp_y)
                lm_l.append(s["landmarks"])
                w = torch.as_tensor(s["id_weights"], dtype=torch.float32, device=dev)
                gv = ict_basis_t["neutral"] + torch.einsum("m,mvc->vc", w, ict_basis_t["id_basis"])
                gv = (gv - torch.as_tensor(s["box_center"], device=dev)[None]) / float(s["box_scale"])
                gv_l.append(gv)

            patches = torch.as_tensor(np.stack(p_l), dtype=torch.float32, device=dev)
            cls_tok = torch.as_tensor(np.stack(c_l), dtype=torch.float32, device=dev)
            yaws = torch.as_tensor(np.asarray(y_l), dtype=torch.float32, device=dev)
            gt_lm = torch.as_tensor(np.stack(lm_l), dtype=torch.float32, device=dev)
            gt_v = torch.stack(gv_l, dim=0)
            arch_gt = torch.ones(len(b_idx), dtype=torch.long, device=dev)

            opt.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                out = net(
                    patches, cls_tok, yaws,
                    arch_b["verts"], arch_b["normals"], arch_b["vert_parts"],
                    arch_b["edges"], arch_b["landmarks"], arch_b["id"], arch_b["expr_deltas"],
                )
            ict_blink_lap = (
                compute_laplacian_smoothness(out["expr_residual"][:, 0].float(), arch_b["edges"])
                + compute_laplacian_smoothness(out["expr_residual"][:, 1].float(), arch_b["edges"])
            )
            loss_ict = (
                0.5 * F.cross_entropy(out["arch_logits"].float(), arch_gt)
                + 15.0 * F.smooth_l1_loss(out["pred_landmarks"].float(), gt_lm, beta=0.01)
                + 35.0 * F.smooth_l1_loss(out["pred_verts"].float(), gt_v, beta=0.01)
                + 2.0 * compute_edge_length_loss(out["pred_verts"].float(), arch_b["verts"], arch_b["edges"])
                + 10.0 * compute_laplacian_smoothness(out["pred_disp"].float(), arch_b["edges"])
                + 8.0 * ict_blink_lap
                + 5.0 * eyelid_closure_and_clearance_loss(out["pred_verts"].float(), out["pred_expr"].float(), arch_b["vert_parts"])
                + 4.0 * out["expr_residual"].float().pow(2).mean()
            )
            loss_ict.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 2.0)
            opt.step()
            sched.step()
            ep_losses.append(float(loss_ict.detach()))

            # 2) VIPE batch
            v0 = (st * args.batch_vipe) % len(vipe_order)
            vb_idx = [vipe_order[(v0 + k) % len(vipe_order)] for k in range(args.batch_vipe)]
            vp_l, vc_l, vy_l, vlm_l, gp_l, gn_l, gpart_l = [], [], [], [], [], [], []
            for idx in vb_idx:
                s = vipe_train[int(idx)]
                sp_p, sp_c, sp_y = _pick_sample_view(s, rng)
                vp_l.append(sp_p)
                vc_l.append(sp_c)
                vy_l.append(sp_y)
                vlm_l.append(s["landmarks"])
                pt_sel = rng.choice(len(s["surf_pts"]), size=2048, replace=False)
                gp_l.append(s["surf_pts"][pt_sel])
                gn_l.append(s["surf_nrms"][pt_sel])
                gpart_l.append(s["surf_parts"][pt_sel])

            vpatches = torch.as_tensor(np.stack(vp_l), dtype=torch.float32, device=dev)
            vcls = torch.as_tensor(np.stack(vc_l), dtype=torch.float32, device=dev)
            vyaws = torch.as_tensor(np.asarray(vy_l), dtype=torch.float32, device=dev)
            vgt_lm = torch.as_tensor(np.stack(vlm_l), dtype=torch.float32, device=dev)
            gt_pts = torch.as_tensor(np.stack(gp_l), dtype=torch.float32, device=dev)
            gt_nrms = torch.as_tensor(np.stack(gn_l), dtype=torch.float32, device=dev)
            gt_parts = torch.as_tensor(np.stack(gpart_l), dtype=torch.long, device=dev)
            varch_gt = torch.zeros(len(vb_idx), dtype=torch.long, device=dev)

            opt.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                vout = net(
                    vpatches, vcls, vyaws,
                    arch_a["verts"], arch_a["normals"], arch_a["vert_parts"],
                    arch_a["edges"], arch_a["landmarks"], arch_a["id"], arch_a["expr_deltas"],
                )
            surf_p = sample_pred_surface_points(vout["pred_verts"].float(), arch_a_no_ear_tris, arch_a_no_ear_tri_parts, n_pts=2048)
            ch_loss = part_chamfer_and_normal_loss(surf_p["pts"], surf_p["nrms"], surf_p["parts"], gt_pts, gt_nrms, gt_parts)
            ear_reg = vout["pred_disp"].new_tensor(0.0)
            for em in (ear_mask_l, ear_mask_r):
                if em.any():
                    ed = vout["pred_disp"][:, em].float()
                    ear_reg = ear_reg + (ed - ed.mean(dim=1, keepdim=True)).pow(2).mean()
            blink_lap = (
                compute_laplacian_smoothness(vout["expr_residual"][:, 0].float(), arch_a["edges"])
                + compute_laplacian_smoothness(vout["expr_residual"][:, 1].float(), arch_a["edges"])
            )
            loss_vipe = (
                0.5 * F.cross_entropy(vout["arch_logits"].float(), varch_gt)
                + 15.0 * F.smooth_l1_loss(vout["pred_landmarks"].float(), vgt_lm, beta=0.01)
                + 12.0 * ch_loss
                + 6.0 * compute_edge_length_loss(vout["pred_verts"].float(), arch_a["verts"], arch_a["edges"])
                + 28.0 * compute_laplacian_smoothness(vout["pred_disp"].float(), arch_a["edges"])
                + 15.0 * ear_reg
                + 5.0 * blink_lap
                + 5.0 * eyelid_closure_and_clearance_loss(vout["pred_verts"].float(), vout["pred_expr"].float(), arch_a["vert_parts"])
                + 4.0 * vout["expr_residual"].float().pow(2).mean()
            )
            loss_vipe.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 2.0)
            opt.step()
            sched.step()
            ep_losses.append(float(loss_vipe.detach()))

            # 3) Warped Anime batch (dense quad vertex + landmark supervision across styles)
            if warped_train:
                w0 = (st * args.batch_warped) % len(warp_order)
                wb_idx = [warp_order[(w0 + k) % len(warp_order)] for k in range(args.batch_warped)]
                wp_l, wc_l, wy_l, wlm_l, wv_l = [], [], [], [], []
                for idx in wb_idx:
                    s = warped_train[int(idx)]
                    v_idx = int(rng.integers(len(s["yaws"])))
                    wp_l.append(s["patches"][v_idx])
                    wc_l.append(s["cls"][v_idx])
                    wy_l.append(s["yaws"][v_idx])
                    wlm_l.append(s["landmarks"])
                    wv_l.append(s["vertices"])

                wpatches = torch.as_tensor(np.stack(wp_l), dtype=torch.float32, device=dev)
                wcls = torch.as_tensor(np.stack(wc_l), dtype=torch.float32, device=dev)
                wyaws = torch.as_tensor(np.asarray(wy_l), dtype=torch.float32, device=dev)
                wgt_lm = torch.as_tensor(np.stack(wlm_l), dtype=torch.float32, device=dev)
                wgt_v = torch.as_tensor(np.stack(wv_l), dtype=torch.float32, device=dev)
                warch_gt = torch.zeros(len(wb_idx), dtype=torch.long, device=dev)

                opt.zero_grad(set_to_none=True)
                with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                    wout = net(
                        wpatches, wcls, wyaws,
                        arch_a["verts"], arch_a["normals"], arch_a["vert_parts"],
                        arch_a["edges"], arch_a["landmarks"], arch_a["id"], arch_a["expr_deltas"],
                    )
                w_blink_lap = (
                    compute_laplacian_smoothness(wout["expr_residual"][:, 0].float(), arch_a["edges"])
                    + compute_laplacian_smoothness(wout["expr_residual"][:, 1].float(), arch_a["edges"])
                )
                loss_warp = (
                    0.5 * F.cross_entropy(wout["arch_logits"].float(), warch_gt)
                    + 15.0 * F.smooth_l1_loss(wout["pred_landmarks"].float(), wgt_lm, beta=0.01)
                    + 35.0 * F.smooth_l1_loss(wout["pred_verts"].float(), wgt_v, beta=0.01)
                    + 2.0 * compute_edge_length_loss(wout["pred_verts"].float(), arch_a["verts"], arch_a["edges"])
                    + 10.0 * compute_laplacian_smoothness(wout["pred_disp"].float(), arch_a["edges"])
                    + 5.0 * w_blink_lap
                    + 5.0 * eyelid_closure_and_clearance_loss(wout["pred_verts"].float(), wout["pred_expr"].float(), arch_a["vert_parts"])
                    + 2.0 * wout["expr_residual"].float().pow(2).mean()
                )
                loss_warp.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 2.0)
                opt.step()
                sched.step()
                ep_losses.append(float(loss_warp.detach()))

        elapsed_h = (time.perf_counter() - t0) / 3600.0
        time_budget_hit = args.max_hours > 0.0 and elapsed_h >= args.max_hours
        row = {"epoch": ep, "train_loss": float(np.mean(ep_losses)), "elapsed_s": time.perf_counter() - t0}
        if ep == 1 or ep % 5 == 0 or ep == args.epochs or time_budget_hit:
            val_m = eval_validation(net, ict_val, ict_basis_t, vipe_val, arch_a, arch_b, dev, warped_val=warped_val)
            row.update(val_m)
            score = compute_val_score(val_m)
            row["val_score"] = score
            ckpt = {
                "epoch": ep,
                "model": net.state_dict(),
                "opt": opt.state_dict(),
                "sched": sched.state_dict(),
                "best_score": min(best_score, score),
                "metrics": row,
                "config": {"dino_dim": 1024, "d_model": 192, "num_heads": 6},
            }
            torch.save(ckpt, args.out / "latest.pt")
            if score < best_score:
                best_score = score
                torch.save(ckpt, args.out / "best.pt")
        with (args.out / "history.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        print(json.dumps(row), flush=True)
        if time_budget_hit:
            msg = {"stopped_for_time_budget": True, "epoch": ep, "elapsed_hours": elapsed_h}
            with (args.out / "history.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(msg) + "\n")
            print(json.dumps(msg), flush=True)
            break


if __name__ == "__main__":
    main()
