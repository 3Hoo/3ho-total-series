"""Train FeatureLoopGNN (Track 2B) to predict artist facial animation guide loops on triangle proxy meshes."""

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

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head.uv.edge_gnn import UVSeamEdgeGNN  # noqa: E402


def _eval_split(net: UVSeamEdgeGNN, items: List[Dict], thresh: float = 0.5) -> Dict:
    net.eval()
    tp_all, fp_all, fn_all = 0, 0, 0
    f1s: List[float] = []
    pos_rates: List[float] = []
    losses: List[float] = []

    with torch.no_grad():
        for it in items:
            logits = net(it["ef_t"], it["asrc_t"], it["adst_t"])
            tgt = it["tgt_t"]
            pos_w = ((tgt == 0).sum().clamp_min(1.0) / (tgt == 1).sum().clamp_min(1.0)).clamp(max=6.0)
            losses.append(float(F.binary_cross_entropy_with_logits(logits, tgt, pos_weight=pos_w).item()))
            probs = torch.sigmoid(logits)
            pred = probs >= thresh
            yt = tgt >= 0.5
            tp = int((pred & yt).sum().item())
            fp = int((pred & (~yt)).sum().item())
            fn = int(((~pred) & yt).sum().item())
            p = tp / max(tp + fp, 1)
            r = tp / max(tp + fn, 1)
            f1 = (2.0 * p * r) / max(p + r, 1e-8)
            f1s.append(f1)
            pos_rates.append(float(pred.float().mean().item()))
            tp_all += tp
            fp_all += fp
            fn_all += fn

    prec = tp_all / max(tp_all + fp_all, 1)
    rec = tp_all / max(tp_all + fn_all, 1)
    micro_f1 = (2.0 * prec * rec) / max(prec + rec, 1e-8)
    return {
        "loss": round(float(np.mean(losses)) if losses else 0.0, 4),
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "micro_f1": round(micro_f1, 4),
        "macro_f1": round(float(np.mean(f1s)) if f1s else 0.0, 4),
        "pred_pos_rate": round(float(np.mean(pos_rates)) if pos_rates else 0.0, 4),
    }


def _tune_threshold(net: UVSeamEdgeGNN, val_items: List[Dict]) -> Tuple[float, Dict]:
    cands = [(float(round(th, 3)), _eval_split(net, val_items, thresh=float(th))) for th in np.linspace(0.35, 0.75, 17)]
    sane = [(th, m) for th, m in cands if 0.025 <= m["pred_pos_rate"] <= 0.25] or cands
    return max(sane, key=lambda x: x[1]["macro_f1"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", type=Path, default=ROOT / "data/feature_loop_corpus")
    ap.add_argument("--out", type=Path, default=ROOT / "runs/retopo_bench/track2b/feature_loop_gnn")
    ap.add_argument("--dim", type=int, default=128)
    ap.add_argument("--n-layers", type=int, default=6)
    ap.add_argument("--global-attn-every", type=int, default=3)
    ap.add_argument("--n-heads", type=int, default=4)
    ap.add_argument("--dropout", type=float, default=0.12)
    ap.add_argument("--drop-edge", type=float, default=0.10)
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--lr", type=float, default=9e-4)
    ap.add_argument("--weight-decay", type=float, default=0.05)
    ap.add_argument("--ema-decay", type=float, default=0.985)
    ap.add_argument("--seed", type=int, default=2026)
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    rng = np.random.default_rng(args.seed)
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    args.out.mkdir(parents=True, exist_ok=True)

    manifest = json.loads((args.data_root / "manifest.json").read_text(encoding="utf-8"))
    by_split: Dict[str, List[Dict]] = {"train": [], "val": []}
    for s in manifest["samples"]:
        d = dict(np.load(args.data_root / s["npz"], allow_pickle=False))
        by_split[s["split"]].append(
            {
                "id": s["id"],
                "family": s["family"],
                "ef_t": torch.from_numpy(d["edge_feats"]).to(dev),
                "asrc_t": torch.from_numpy(d["adj_src"].astype(np.int64)).to(dev),
                "adst_t": torch.from_numpy(d["adj_dst"].astype(np.int64)).to(dev),
                "tgt_t": torch.from_numpy(d["edge_label"].astype(np.float32)).to(dev),
            }
        )

    if len(by_split["val"]) < 3 and len(by_split["train"]) > 10:
        by_split["val"].extend(by_split["train"][-4:])
        by_split["train"] = by_split["train"][:-4]

    in_dim = int(by_split["train"][0]["ef_t"].shape[1])
    cfg = dict(
        in_dim=in_dim,
        dim=args.dim,
        n_layers=args.n_layers,
        dropout=args.dropout,
        global_attn_every=args.global_attn_every,
        n_heads=args.n_heads,
    )
    net = UVSeamEdgeGNN(**cfg).to(dev)
    ema_net = copy.deepcopy(net).eval()
    for p in ema_net.parameters():
        p.requires_grad_(False)
    n_params = sum(p.numel() for p in net.parameters())
    print(f"[FeatureLoopGNN] params={n_params:,} train={len(by_split['train'])} val={len(by_split['val'])}", flush=True)

    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=args.weight_decay)
    warmup = min(4, max(1, args.epochs // 8))
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt,
        lr_lambda=lambda e: float(e + 1) / float(warmup)
        if e < warmup
        else 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * (e - warmup) / max(args.epochs - warmup, 1))),
    )
    cont_cols = [c for c in range(in_dim) if c not in (10, 17)]

    best_f1 = -1.0
    best_th = 0.5
    t0 = time.perf_counter()
    for ep in range(1, args.epochs + 1):
        net.train()
        order = rng.permutation(len(by_split["train"]))
        ep_losses: List[float] = []
        for idx in order:
            it = by_split["train"][int(idx)]
            ef = it["ef_t"].clone()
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
                keep = torch.rand(len(asrc), device=dev) >= args.drop_edge
                if bool(keep.any()):
                    asrc, adst = asrc[keep], adst[keep]

            opt.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=(dev.type == "cuda")):
                logits = net(ef, asrc, adst)
            logits_f = logits.float()
            pos_w = ((tgt == 0).sum().clamp_min(1.0) / (tgt == 1).sum().clamp_min(1.0)).clamp(max=6.0)
            tgt_s = tgt * 0.97 + 0.015
            bce = F.binary_cross_entropy_with_logits(logits_f, tgt_s, pos_weight=pos_w)
            probs = torch.sigmoid(logits_f)
            inter = (probs * tgt).sum()
            dice = 1.0 - (2.0 * inter + 1.0) / (probs.sum() + tgt.sum() + 1.0)
            loss = 0.50 * bce + 0.50 * dice
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            with torch.no_grad():
                for pe, p in zip(ema_net.parameters(), net.parameters()):
                    pe.mul_(args.ema_decay).add_(p, alpha=1.0 - args.ema_decay)
            ep_losses.append(float(loss.item()))

        sched.step()
        if ep % 5 == 0 or ep == args.epochs:
            th, vm = _tune_threshold(ema_net, by_split["val"])
            print(
                f"ep {ep:02d}/{args.epochs} loss={np.mean(ep_losses):.4f} | "
                f"val_loss={vm['loss']:.4f} val_F1={vm['macro_f1']:.4f} "
                f"(P={vm['precision']:.3f}, R={vm['recall']:.3f}, pos={vm['pred_pos_rate']:.3f}) th={th:.2f}",
                flush=True,
            )
            if vm["macro_f1"] > best_f1:
                best_f1 = vm["macro_f1"]
                best_th = th
                torch.save(
                    {
                        "config": cfg,
                        "model": ema_net.state_dict(),
                        "thresh": float(best_th),
                        "epoch": ep,
                        "val_metrics": vm,
                    },
                    args.out / "best.pt",
                )

    print(f"Training done in {time.perf_counter() - t0:.1f}s | best_val_F1={best_f1:.4f} @ th={best_th:.2f}", flush=True)


if __name__ == "__main__":
    main()
