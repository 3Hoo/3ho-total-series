"""Train Artist-Aligned UVSeamEdgeGNN v3 (Hybrid Edge-GNN + Global Self-Attention, Anti-Overfitting Regularization)."""

from __future__ import annotations

import argparse
import copy
import json
import math
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import torch
from torch.nn import functional as F

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from total_head.contracts import fit_canonical_box  # noqa: E402
from total_head.uv.edge_gnn import UVSeamEdgeGNN, build_edge_graph  # noqa: E402


def _augment_skin_verts(verts: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Apply mild pitch/roll, anisotropic jaw/cranium warp, stretch/squeeze, and quantization jitter."""
    v = verts.copy().astype(np.float32)
    pitch = float(rng.uniform(-6.0, 6.0) * (np.pi / 180.0))
    roll = float(rng.uniform(-6.0, 6.0) * (np.pi / 180.0))
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    rx = np.array([[1.0, 0.0, 0.0], [0.0, cp, -sp], [0.0, sp, cp]], dtype=np.float32)
    ry = np.array([[cr, 0.0, sr], [0.0, 1.0, 0.0], [-sr, 0.0, cr]], dtype=np.float32)
    v = v @ (ry @ rx).T

    z_rel = np.clip(v[:, 2], -1.0, 1.0)
    kx = float(rng.uniform(-0.08, 0.08))
    ky = float(rng.uniform(-0.08, 0.08))
    v[:, 0] *= 1.0 + kx * z_rel
    v[:, 1] *= 1.0 + ky * z_rel

    v[:, 0] *= float(1.0 + rng.uniform(-0.14, 0.14))
    v[:, 1] *= float(1.0 + rng.uniform(-0.12, 0.12))
    v[:, 2] *= float(1.0 + rng.uniform(-0.12, 0.14))
    v += rng.normal(0.0, float(rng.uniform(0.001, 0.006)), size=v.shape).astype(np.float32)
    if float(rng.random()) < 0.5:
        v = np.rint(v * 64.0) / 64.0
    box = fit_canonical_box(v, margin=1.05)
    return box.to_canonical(v).astype(np.float32)


def _eval_split(
    net: UVSeamEdgeGNN,
    items: List[Dict],
    thresh: float = 0.5,
) -> Dict:
    net.eval()
    tp_all, fp_all, fn_all = 0, 0, 0
    f1_per_mesh: List[float] = []
    deg1_rates: List[float] = []
    sym_rates: List[float] = []
    front_ratios: List[float] = []
    per_sample: Dict[str, Dict] = {}
    losses: List[float] = []

    with torch.no_grad():
        for it in items:
            ef = it["ef_t"]
            asrc, adst, tgt = it["asrc_t"], it["adst_t"], it["tgt_t"]
            edges = it["edges_t"]
            is_int_v = it["int_v_t"]
            sym_idx = it["sym_t"]
            valid_sym = it["valid_sym_t"]

            logits = net(ef, asrc, adst)
            pos_w = ((tgt == 0).sum().clamp_min(1.0) / (tgt == 1).sum().clamp_min(1.0)).clamp(max=8.0)
            losses.append(float(F.binary_cross_entropy_with_logits(logits, tgt, pos_weight=pos_w).item()))

            probs = torch.sigmoid(logits)
            pred = probs >= thresh
            yt = tgt >= 0.5
            tp = int((pred & yt).sum().item())
            fp = int((pred & (~yt)).sum().item())
            fn = int(((~pred) & yt).sum().item())
            p_m = tp / max(tp + fp, 1)
            r_m = tp / max(tp + fn, 1)
            f1_m = (2.0 * p_m * r_m) / max(p_m + r_m, 1e-8)
            f1_per_mesh.append(f1_m)

            # Topological deg-1 dangling endpoint rate among seam-active interior vertices
            deg_v = torch.zeros(it["num_verts"], device=ef.device, dtype=torch.int32)
            sel_e = edges[pred]
            if len(sel_e) > 0:
                ones = torch.ones(len(sel_e), device=ef.device, dtype=torch.int32)
                deg_v.index_add_(0, sel_e[:, 0], ones)
                deg_v.index_add_(0, sel_e[:, 1], ones)
            active_int = deg_v[is_int_v] > 0
            n_act = int(active_int.sum().item())
            deg1_r = float((deg_v[is_int_v][active_int] == 1).float().mean().item()) if n_act > 0 else 1.0
            deg1_rates.append(deg1_r)

            # Bilateral seam symmetry rate
            pred_sym = pred & valid_sym
            sym_r = float(pred[sym_idx[pred_sym]].float().mean().item()) if bool(pred_sym.any()) else 0.0
            sym_rates.append(sym_r)

            # Front-face seam pollution (mid_y < -0.35 & |mid_x| < 0.35 & mid_z > -0.35)
            pred_cnt = int(pred.sum().item())
            if pred_cnt > 0:
                mids = ef[pred, :3]
                front_m = (mids[:, 1] < -0.35) & (torch.abs(mids[:, 0]) < 0.35) & (mids[:, 2] > -0.35)
                front_r = float(front_m.float().mean().item())
            else:
                front_r = 1.0
            front_ratios.append(front_r)

            per_sample[it["id"]] = {
                "precision": round(p_m, 4),
                "recall": round(r_m, 4),
                "f1": round(f1_m, 4),
                "deg1_rate": round(deg1_r, 4),
                "sym_rate": round(sym_r, 4),
                "front_ratio": round(front_r, 4),
            }
            tp_all += tp
            fp_all += fp
            fn_all += fn

    prec = tp_all / max(tp_all + fp_all, 1)
    rec = tp_all / max(tp_all + fn_all, 1)
    micro_f1 = (2.0 * prec * rec) / max(prec + rec, 1e-8)
    macro_f1 = float(np.mean(f1_per_mesh)) if f1_per_mesh else 0.0
    macro_deg1 = float(np.mean(deg1_rates)) if deg1_rates else 1.0
    macro_sym = float(np.mean(sym_rates)) if sym_rates else 0.0
    macro_front = float(np.mean(front_ratios)) if front_ratios else 1.0

    # Composite Artist Val Score: F1 + Loop Continuity + Bilateral Symmetry + Front-Face Cleanliness
    artist_score = (
        0.45 * macro_f1
        + 0.20 * (1.0 - macro_deg1)
        + 0.20 * macro_sym
        + 0.15 * (1.0 - macro_front)
    )
    return {
        "loss": round(float(np.mean(losses)) if losses else 0.0, 4),
        "micro_precision": round(prec, 4),
        "micro_recall": round(rec, 4),
        "micro_f1": round(micro_f1, 4),
        "macro_f1": round(macro_f1, 4),
        "macro_deg1_rate": round(macro_deg1, 4),
        "macro_sym_rate": round(macro_sym, 4),
        "macro_front_ratio": round(macro_front, 4),
        "artist_score": round(artist_score, 4),
        "per_sample": per_sample,
    }


def _tune_best_threshold(net: UVSeamEdgeGNN, val_items: List[Dict]) -> Tuple[float, Dict]:
    cands = [(float(round(th, 3)), _eval_split(net, val_items, thresh=float(th))) for th in np.linspace(0.45, 0.85, 17)]
    max_f1 = max(m["macro_f1"] for _, m in cands)
    valid = [(th, m) for th, m in cands if m["macro_f1"] >= 0.92 * max_f1] or cands
    best_th, best_res = max(valid, key=lambda x: (x[1]["artist_score"], x[1]["macro_f1"]))
    return best_th, best_res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", type=Path, default=ROOT / "data/uv_seam_corpus")
    ap.add_argument("--out", type=Path, default=ROOT / "runs/uv-seam-gnn")
    ap.add_argument("--dim", type=int, default=160)
    ap.add_argument("--n-layers", type=int, default=6)
    ap.add_argument("--global-attn-every", type=int, default=3)
    ap.add_argument("--n-heads", type=int, default=4)
    ap.add_argument("--dropout", type=float, default=0.15)
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--lr", type=float, default=8e-4)
    ap.add_argument("--weight-decay", type=float, default=0.05)
    ap.add_argument("--n-aug", type=int, default=6)
    ap.add_argument("--vipe-per-epoch", type=int, default=30)
    ap.add_argument("--drop-edge", type=float, default=0.10)
    ap.add_argument("--ema-decay", type=float, default=0.985)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--eval-only", action="store_true")
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    rng = np.random.default_rng(args.seed)
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    args.out.mkdir(parents=True, exist_ok=True)
    if not args.eval_only:
        (args.out / "history.jsonl").write_text("", encoding="utf-8")

    manifest = json.loads((args.data_root / "manifest.json").read_text(encoding="utf-8"))
    by_split: Dict[str, List[Dict]] = {"train": [], "val": [], "test": [], "held_out_eval": []}

    t_prep = time.perf_counter()
    for s in manifest["samples"]:
        if args.eval_only and s["split"] == "train":
            continue
        d = dict(np.load(args.data_root / "samples" / f"{s['id']}.npz", allow_pickle=False))
        sym_np = d["sym_edge_idx"].astype(np.int64)
        valid_sym = sym_np >= 0
        sym_safe = np.where(valid_sym, sym_np, 0)
        efp_t = torch.from_numpy(d["edge_face_pairs"].astype(np.int32)).to(dev)
        gt_isl_t = torch.from_numpy(d["gt_face_island"].astype(np.int64)).to(dev)
        int_e = (efp_t[:, 0] >= 0) & (efp_t[:, 1] >= 0)
        f0 = efp_t[int_e, 0].long()
        f1 = efp_t[int_e, 1].long()
        y_same_t = torch.where(gt_isl_t[f0] == gt_isl_t[f1], 1.0, -0.5)

        item: Dict = {
            "id": s["id"],
            "family": s["family"],
            "num_verts": int(len(d["vertices"])),
            "num_faces": int(len(d["faces"])),
            "sym_rate": float(d["sym_rate"]),
            "ef_t": torch.from_numpy(d["edge_feats"]).to(dev),
            "edges_t": torch.from_numpy(d["edges"].astype(np.int64)).to(dev),
            "asrc_t": torch.from_numpy(d["adj_src"]).to(dev),
            "adst_t": torch.from_numpy(d["adj_dst"]).to(dev),
            "tgt_t": torch.from_numpy(d["edge_seam"].astype(np.float32)).to(dev),
            "efp_t": efp_t,
            "int_v_t": torch.from_numpy(d["is_interior_vert"].astype(bool)).to(dev),
            "sym_t": torch.from_numpy(sym_safe).to(dev),
            "valid_sym_t": torch.from_numpy(valid_sym).to(dev),
            "y_same_t": y_same_t,
        }
        if s["split"] == "train" and args.n_aug > 0:
            aug_efs = [item["ef_t"]]
            verts0, faces0 = d["vertices"], d["faces"]
            for _ in range(args.n_aug):
                v_aug = _augment_skin_verts(verts0, rng)
                g_aug = build_edge_graph(v_aug, faces0, compute_sym=False)
                aug_efs.append(torch.from_numpy(g_aug["edge_feats"]).to(dev))
            item["aug_efs"] = aug_efs
        by_split.setdefault(s["split"], []).append(item)

    if args.eval_only:
        ck = torch.load(args.out / "best.pt", map_location=dev, weights_only=True)
        net = UVSeamEdgeGNN(**ck["config"]).to(dev)
        n_params = sum(p.numel() for p in net.parameters())
        print(f"Loaded UVSeamEdgeGNN ({n_params:,} params) for threshold tuning & eval in {time.perf_counter() - t_prep:.1f}s")
    else:
        if not by_split["val"] and by_split["train"]:
            by_split["val"] = by_split["train"][-3:]
            by_split["train"] = by_split["train"][:-3]

        non_vipe_train = [it for it in by_split["train"] if it["family"] != "vipe"]
        vipe_train = [it for it in by_split["train"] if it["family"] == "vipe"]
        in_dim = int(by_split["train"][0]["ef_t"].shape[1])
        print(
            f"Prepared {in_dim}-dim UV seam graphs in {time.perf_counter() - t_prep:.1f}s | "
            f"train(non_vipe={len(non_vipe_train)}, vipe={len(vipe_train)}), "
            f"val={len(by_split['val'])}, test={len(by_split['test'])}, held_out={len(by_split['held_out_eval'])}"
        )

        net = UVSeamEdgeGNN(
            in_dim=in_dim,
            dim=args.dim,
            n_layers=args.n_layers,
            dropout=args.dropout,
            global_attn_every=args.global_attn_every,
            n_heads=args.n_heads,
        ).to(dev)
        ema_net = copy.deepcopy(net).eval()
        for p in ema_net.parameters():
            p.requires_grad_(False)
        n_params = sum(p.numel() for p in net.parameters())
        print(f"UVSeamEdgeGNN v3 parameters: {n_params:,}")

        opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=args.weight_decay)
        warmup_epochs = min(5, max(1, args.epochs // 10))

        def _lr_scale(ep_idx: int) -> float:
            if ep_idx < warmup_epochs:
                return float(ep_idx + 1) / float(warmup_epochs)
            prog = float(ep_idx - warmup_epochs) / float(max(args.epochs - warmup_epochs, 1))
            return 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * prog))

        sched = torch.optim.lr_scheduler.LambdaLR(opt, lr_lambda=_lr_scale)
        cont_cols = [c for c in range(in_dim) if c not in (10, 17)]

        best_score = -1.0
        t0 = time.perf_counter()
        for ep in range(1, args.epochs + 1):
            net.train()
            if len(vipe_train) > args.vipe_per_epoch:
                v_sel_idx = rng.choice(len(vipe_train), size=args.vipe_per_epoch, replace=False)
                ep_items = non_vipe_train + [vipe_train[int(i)] for i in v_sel_idx]
            else:
                ep_items = by_split["train"]

            order = rng.permutation(len(ep_items))
            ep_losses = []
            for idx in order:
                it = ep_items[int(idx)]
                ef_raw = it["aug_efs"][int(rng.integers(0, len(it["aug_efs"])))] if "aug_efs" in it else it["ef_t"]
                ef = ef_raw.clone()
                noise = torch.randn_like(ef) * 0.015
                ef[:, cont_cols] = ef[:, cont_cols] + noise[:, cont_cols]
                if float(rng.random()) < 0.5:
                    ef[:, 0] = -ef[:, 0]
                    if in_dim > 11:
                        ef[:, 11] = -ef[:, 11]
                    if in_dim > 21:
                        ef[:, 21] = -ef[:, 21]

                asrc, adst, tgt = it["asrc_t"], it["adst_t"], it["tgt_t"]
                if args.drop_edge > 0.0 and len(asrc) > 0:
                    keep_e = torch.rand(len(asrc), device=dev) >= args.drop_edge
                    if bool(keep_e.any()):
                        asrc, adst = asrc[keep_e], adst[keep_e]
                efp, nf = it["efp_t"], it["num_faces"]

                opt.zero_grad(set_to_none=True)
                with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=(dev.type == "cuda")):
                    logits, adj_cos, _ = net(ef, asrc, adst, edge_face_pairs=efp, num_faces=nf, return_chart_sim=True)

                logits_f = logits.float()
                adj_cos_f = adj_cos.float()

                # 1. Edge loss (0.03 label smoothing on BCE) + 2.5x front-face false-positive penalty
                pos_w = ((tgt == 0).sum().clamp_min(1.0) / (tgt == 1).sum().clamp_min(1.0)).clamp(max=8.0)
                tgt_s = tgt * 0.97 + 0.015
                bce_raw = F.binary_cross_entropy_with_logits(logits_f, tgt_s, pos_weight=pos_w, reduction="none")
                fp_front = (ef[:, 17] > 0.55) & (tgt < 0.5)
                w_front = torch.where(fp_front, 2.5, 1.0)
                probs = torch.sigmoid(logits_f)
                inter = (probs * tgt).sum()
                dice = 1.0 - (2.0 * inter + 1.0) / (probs.sum() + tgt.sum() + 1.0)
                l_edge = 0.45 * (bce_raw * w_front).mean() + 0.45 * dice

                # 2. Soft vertex seam degree-1 penalty on interior vertices (encourages closed loops)
                edges = it["edges_t"]
                deg_v = torch.zeros(it["num_verts"], device=dev, dtype=probs.dtype)
                deg_v.index_add_(0, edges[:, 0], probs)
                deg_v.index_add_(0, edges[:, 1], probs)
                deg_int = deg_v[it["int_v_t"]]
                l_deg1 = torch.exp(-((deg_int - 1.0) ** 2) / (2.0 * 0.35 * 0.35)).mean() if len(deg_int) > 0 else 0.0

                # 3. Bilateral seam symmetry consistency
                if it["sym_rate"] >= 0.88 and bool(it["valid_sym_t"].any()):
                    vsym = it["valid_sym_t"]
                    l_sym = ((probs[vsym] - probs[it["sym_t"][vsym]]) ** 2).mean()
                else:
                    l_sym = 0.0

                # 4. Semantic face chart embedding boundary consistency
                l_chart = F.mse_loss(adj_cos_f, it["y_same_t"]) if len(adj_cos_f) > 0 else 0.0

                loss = l_edge + 0.25 * l_deg1 + 0.20 * l_sym + 0.15 * l_chart
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
                opt.step()
                with torch.no_grad():
                    d_ema = args.ema_decay
                    for p_ema, p in zip(ema_net.parameters(), net.parameters()):
                        p_ema.mul_(d_ema).add_(p, alpha=1.0 - d_ema)
                ep_losses.append(float(loss.item()))

            sched.step()
            if ep == 1 or ep % 5 == 0 or ep == args.epochs:
                eval_net = ema_net if ep > 10 else net
                val_m = _eval_split(eval_net, by_split["val"], thresh=0.55)
                row = {
                    "epoch": ep,
                    "train_loss": round(float(np.mean(ep_losses)), 4),
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                    "val_loss": val_m["loss"],
                    "val_macro_f1": val_m["macro_f1"],
                    "val_deg1": val_m["macro_deg1_rate"],
                    "val_sym": val_m["macro_sym_rate"],
                    "val_front": val_m["macro_front_ratio"],
                    "val_artist_score": val_m["artist_score"],
                }
                if val_m["artist_score"] > best_score:
                    best_score = val_m["artist_score"]
                    ckpt = {
                        "ar_uv_version": 3,
                        "epoch": ep,
                        "model": eval_net.state_dict(),
                        "config": net.config_dict(),
                        "best_artist_score": best_score,
                        "thresh": 0.55,
                    }
                    torch.save(ckpt, args.out / "best.pt")
                with (args.out / "history.jsonl").open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row) + "\n")
                print(json.dumps(row), flush=True)

        ck = torch.load(args.out / "best.pt", map_location=dev, weights_only=True)
    net.load_state_dict(ck["model"])
    best_th, _ = _tune_best_threshold(net, by_split["val"])
    ck["thresh"] = best_th
    torch.save(ck, args.out / "best.pt")

    summary = {
        "params": n_params,
        "best_epoch": int(ck["epoch"]),
        "best_thresh": best_th,
        "val": _eval_split(net, by_split["val"], thresh=best_th),
        "test": _eval_split(net, by_split["test"], thresh=best_th),
        "held_out_eval": _eval_split(net, by_split["held_out_eval"], thresh=best_th),
    }
    (args.out / "eval_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("UV Seam Edge-GNN v3 Evaluation:", json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
