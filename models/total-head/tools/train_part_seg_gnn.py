"""Train Stage 1B PartSegGNN (5-class face segmentation: Skin, Eye_L, Eye_R, Brow_Lash, Oral)."""

from __future__ import annotations

import argparse
import copy
import json
import math
import sys
import time
from pathlib import Path
from typing import Dict, List

import numpy as np
import torch
from torch.nn import functional as F

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head.retopo.part_seg_gnn import NUM_HEAD_PARTS, PartSegGNN  # noqa: E402

MIRROR_COLS = (0, 6, 15, 17)
COMP_COLS = (20, 21, 22, 23)


def _eval_split(net: PartSegGNN, items: List[Dict]) -> Dict:
    net.eval()
    conf = np.zeros((NUM_HEAD_PARTS, NUM_HEAD_PARTS), dtype=np.int64)
    losses: List[float] = []
    neg_fp_rates: List[float] = []

    with torch.no_grad():
        for it in items:
            logits = net(it["ff_t"], it["asrc_t"], it["adst_t"])
            tgt = it["tgt_t"]
            losses.append(float(F.cross_entropy(logits.float(), tgt).item()))
            pred = torch.argmax(logits, dim=-1).cpu().numpy()
            gt = tgt.cpu().numpy()
            for p_i, g_i in zip(pred, gt):
                conf[int(g_i), int(p_i)] += 1
            if it["kind"] == "pure_skin":
                neg_fp_rates.append(float((pred != 0).mean()))

    f1s: List[float] = []
    per_class: Dict[str, float] = {}
    for c in range(NUM_HEAD_PARTS):
        tp = float(conf[c, c])
        fp = float(conf[:, c].sum() - tp)
        fn = float(conf[c, :].sum() - tp)
        f1 = (2.0 * tp) / max(2.0 * tp + fp + fn, 1e-8)
        f1s.append(f1)
        per_class[f"c{c}"] = round(f1, 4)

    return {
        "loss": round(float(np.mean(losses)) if losses else 0.0, 4),
        "macro_f1": round(float(np.mean(f1s)), 4),
        "acc": round(float(np.trace(conf) / max(conf.sum(), 1)), 4),
        "pure_skin_fp": round(float(np.mean(neg_fp_rates)) if neg_fp_rates else 0.0, 4),
        "per_class_f1": per_class,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", type=Path, default=ROOT / "data/part_seg_corpus")
    ap.add_argument("--out", type=Path, default=ROOT / "runs/retopo_v2/part_seg_gnn")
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
                "kind": s["kind"],
                "ff_t": torch.from_numpy(d["face_feats"]).to(dev),
                "asrc_t": torch.from_numpy(d["adj_src"].astype(np.int64)).to(dev),
                "adst_t": torch.from_numpy(d["adj_dst"].astype(np.int64)).to(dev),
                "tgt_t": torch.from_numpy(d["face_parts"].astype(np.int64)).to(dev),
            }
        )

    in_dim = int(by_split["train"][0]["ff_t"].shape[1])
    cfg = dict(
        in_dim=in_dim,
        dim=args.dim,
        n_layers=args.n_layers,
        n_classes=NUM_HEAD_PARTS,
        dropout=args.dropout,
        global_attn_every=args.global_attn_every,
        n_heads=args.n_heads,
    )
    net = PartSegGNN(**cfg).to(dev)
    ema_net = copy.deepcopy(net).eval()
    for p in ema_net.parameters():
        p.requires_grad_(False)
    n_params = sum(p.numel() for p in net.parameters())
    print(f"[PartSegGNN] params={n_params:,} train={len(by_split['train'])} val={len(by_split['val'])}", flush=True)

    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=args.weight_decay)
    warmup = min(4, max(1, args.epochs // 8))
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt,
        lr_lambda=lambda e: float(e + 1) / float(warmup)
        if e < warmup
        else 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * (e - warmup) / max(args.epochs - warmup, 1))),
    )
    cont_cols = [c for c in range(in_dim) if c not in (13, 20, 21, 22, 23)]

    best_f1 = -1.0
    t0 = time.perf_counter()
    for ep in range(1, args.epochs + 1):
        net.train()
        order = rng.permutation(len(by_split["train"]))
        ep_losses: List[float] = []
        for idx in order:
            it = by_split["train"][int(idx)]
            ff = it["ff_t"].clone()
            noise = torch.randn_like(ff) * 0.015
            ff[:, cont_cols] = ff[:, cont_cols] + noise[:, cont_cols]
            tgt = it["tgt_t"].clone()

            # 50% X-mirror augmentation (also swaps Eye_L=1 <-> Eye_R=2!)
            if float(rng.random()) < 0.5:
                for col in MIRROR_COLS:
                    ff[:, col] = -ff[:, col]
                m1 = tgt == 1
                m2 = tgt == 2
                tgt[m1] = 2
                tgt[m2] = 1

            # 50% dropout of component-size/bbox features so fused Stage 1 meshes generalize cleanly
            if float(rng.random()) < 0.5:
                ff[:, COMP_COLS] = 0.0

            asrc, adst = it["asrc_t"], it["adst_t"]
            if args.drop_edge > 0.0 and len(asrc) > 0:
                keep = torch.rand(len(asrc), device=dev) >= args.drop_edge
                if bool(keep.any()):
                    asrc, adst = asrc[keep], adst[keep]

            opt.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=(dev.type == "cuda")):
                logits = net(ff, asrc, adst)
            logits_f = logits.float()

            # Inverse-frequency class weights capped at 8.0
            counts = torch.bincount(tgt, minlength=NUM_HEAD_PARTS).float()
            present = counts > 0
            cw = torch.ones((NUM_HEAD_PARTS,), device=dev, dtype=torch.float32)
            if bool(present.any()):
                cw[present] = (counts[present].max() / counts[present]).sqrt().clamp(1.0, 6.0)

            ce = F.cross_entropy(logits_f, tgt, weight=cw, label_smoothing=0.02)
            probs = torch.softmax(logits_f, dim=-1)
            one_hot = F.one_hot(tgt, num_classes=NUM_HEAD_PARTS).float()
            dice_sum = 0.0
            n_pres = 0
            for c in range(NUM_HEAD_PARTS):
                if counts[c] > 0:
                    inter = (probs[:, c] * one_hot[:, c]).sum()
                    dice_sum = dice_sum + (1.0 - (2.0 * inter + 1.0) / (probs[:, c].sum() + one_hot[:, c].sum() + 1.0))
                    n_pres += 1
            loss = 0.55 * ce + 0.45 * (dice_sum / max(n_pres, 1))
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            with torch.no_grad():
                for pe, p in zip(ema_net.parameters(), net.parameters()):
                    pe.mul_(args.ema_decay).add_(p, alpha=1.0 - args.ema_decay)
            ep_losses.append(float(loss.item()))

        sched.step()
        if ep % 5 == 0 or ep == args.epochs:
            vm = _eval_split(ema_net, by_split["val"])
            print(
                f"ep {ep:02d}/{args.epochs} loss={np.mean(ep_losses):.4f} | "
                f"val_loss={vm['loss']:.4f} macro_f1={vm['macro_f1']:.4f} acc={vm['acc']:.4f} "
                f"skin_fp={vm['pure_skin_fp']:.4f} cls={vm['per_class_f1']}",
                flush=True,
            )
            if vm["macro_f1"] > best_f1:
                best_f1 = vm["macro_f1"]
                torch.save(
                    {
                        "config": cfg,
                        "model": ema_net.state_dict(),
                        "epoch": ep,
                        "val_metrics": vm,
                    },
                    args.out / "best.pt",
                )

    print(f"Training done in {time.perf_counter() - t0:.1f}s | best_val_macro_f1={best_f1:.4f}", flush=True)


if __name__ == "__main__":
    main()
