"""Train Lightweight Edge-GNN (~2.5M params) on Balanced Skin UV Seam Graphs (<30s on RTX 5070 Ti)."""

from __future__ import annotations

import argparse
import json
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
    """Apply smooth anatomical stretch/squeeze + 128-grid quantization jitter."""
    v = verts.copy().astype(np.float32)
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
    dev: torch.device,
    thresh: float = 0.5,
) -> Dict:
    net.eval()
    tp_all, fp_all, fn_all = 0, 0, 0
    f1_per_mesh: List[float] = []
    per_sample: Dict[str, Dict] = {}
    losses: List[float] = []
    with torch.no_grad():
        for it in items:
            ef = it["ef_t"]
            asrc = it["asrc_t"]
            adst = it["adst_t"]
            tgt = it["tgt_t"]
            logits = net(ef, asrc, adst)
            pos_w = ((tgt == 0).sum().clamp_min(1.0) / (tgt == 1).sum().clamp_min(1.0)).clamp(max=8.0)
            loss = F.binary_cross_entropy_with_logits(logits, tgt, pos_weight=pos_w)
            losses.append(float(loss.item()))

            pred = torch.sigmoid(logits) >= thresh
            yt = tgt >= 0.5
            tp = int((pred & yt).sum().item())
            fp = int((pred & (~yt)).sum().item())
            fn = int(((~pred) & yt).sum().item())
            p_m = tp / max(tp + fp, 1)
            r_m = tp / max(tp + fn, 1)
            f1_m = (2.0 * p_m * r_m) / max(p_m + r_m, 1e-8)
            f1_per_mesh.append(f1_m)
            per_sample[it["id"]] = {"precision": round(p_m, 4), "recall": round(r_m, 4), "f1": round(f1_m, 4)}
            tp_all += tp
            fp_all += fp
            fn_all += fn

    prec = tp_all / max(tp_all + fp_all, 1)
    rec = tp_all / max(tp_all + fn_all, 1)
    micro_f1 = (2.0 * prec * rec) / max(prec + rec, 1e-8)
    macro_f1 = float(np.mean(f1_per_mesh)) if f1_per_mesh else 0.0
    return {
        "loss": round(float(np.mean(losses)) if losses else 0.0, 4),
        "micro_precision": round(prec, 4),
        "micro_recall": round(rec, 4),
        "micro_f1": round(micro_f1, 4),
        "macro_f1": round(macro_f1, 4),
        "per_sample": per_sample,
    }


def _tune_best_threshold(net: UVSeamEdgeGNN, val_items: List[Dict], dev: torch.device) -> Tuple[float, float]:
    best_th, best_f1 = 0.65, -1.0
    for th in np.linspace(0.40, 0.95, 23):
        m = _eval_split(net, val_items, dev, thresh=float(th))
        if m["macro_f1"] > best_f1:
            best_f1 = m["macro_f1"]
            best_th = float(round(th, 3))
    return best_th, best_f1


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", type=Path, default=ROOT / "data/uv_seam_corpus")
    ap.add_argument("--out", type=Path, default=ROOT / "runs/uv-seam-gnn")
    ap.add_argument("--dim", type=int, default=192)
    ap.add_argument("--n-layers", type=int, default=6)
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--n-aug", type=int, default=4)
    ap.add_argument("--vipe-per-epoch", type=int, default=18)
    ap.add_argument("--seed", type=int, default=2026)
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    rng = np.random.default_rng(args.seed)
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    args.out.mkdir(parents=True, exist_ok=True)

    manifest = json.loads((args.data_root / "manifest.json").read_text(encoding="utf-8"))
    by_split: Dict[str, List[Dict]] = {"train": [], "val": [], "test": [], "held_out_eval": []}

    t_prep = time.perf_counter()
    for s in manifest["samples"]:
        d = dict(np.load(args.data_root / "samples" / f"{s['id']}.npz", allow_pickle=False))
        item: Dict = {
            "id": s["id"],
            "family": s["family"],
            "ef_t": torch.from_numpy(d["edge_feats"]).to(dev),
            "asrc_t": torch.from_numpy(d["adj_src"]).to(dev),
            "adst_t": torch.from_numpy(d["adj_dst"]).to(dev),
            "tgt_t": torch.from_numpy(d["edge_seam"].astype(np.float32)).to(dev),
        }
        if s["split"] == "train" and args.n_aug > 0:
            aug_efs = [item["ef_t"]]
            verts0, faces0 = d["vertices"], d["faces"]
            for _ in range(args.n_aug):
                v_aug = _augment_skin_verts(verts0, rng)
                g_aug = build_edge_graph(v_aug, faces0)
                aug_efs.append(torch.from_numpy(g_aug["edge_feats"]).to(dev))
            item["aug_efs"] = aug_efs
        by_split.setdefault(s["split"], []).append(item)

    if not by_split["val"] and by_split["train"]:
        by_split["val"] = by_split["train"][-3:]
        by_split["train"] = by_split["train"][:-3]

    non_vipe_train = [it for it in by_split["train"] if it["family"] != "vipe"]
    vipe_train = [it for it in by_split["train"] if it["family"] == "vipe"]
    print(
        f"Prepared UV seam graphs in {time.perf_counter() - t_prep:.1f}s | "
        f"train(non_vipe={len(non_vipe_train)}, vipe={len(vipe_train)}), "
        f"val={len(by_split['val'])}, test={len(by_split['test'])}, held_out={len(by_split['held_out_eval'])}"
    )

    net = UVSeamEdgeGNN(dim=args.dim, n_layers=args.n_layers, dropout=0.05).to(dev)
    n_params = sum(p.numel() for p in net.parameters())
    print(f"UVSeamEdgeGNN parameters: {n_params:,}")

    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=0.02)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs, eta_min=args.lr * 0.05)

    best_score = -1.0
    t0 = time.perf_counter()
    for ep in range(1, args.epochs + 1):
        net.train()
        # Balanced sampling per epoch so VIPE (45) does not drown smaller diverse families (24)
        if len(vipe_train) > args.vipe_per_epoch:
            v_sel_idx = rng.choice(len(vipe_train), size=args.vipe_per_epoch, replace=False)
            ep_items = non_vipe_train + [vipe_train[int(i)] for i in v_sel_idx]
        else:
            ep_items = by_split["train"]

        order = rng.permutation(len(ep_items))
        ep_losses = []
        for idx in order:
            it = ep_items[int(idx)]
            if "aug_efs" in it:
                ef = it["aug_efs"][int(rng.integers(0, len(it["aug_efs"])))]
            else:
                ef = it["ef_t"]
            asrc, adst, tgt = it["asrc_t"], it["adst_t"], it["tgt_t"]

            opt.zero_grad(set_to_none=True)
            logits = net(ef, asrc, adst)
            pos_w = ((tgt == 0).sum().clamp_min(1.0) / (tgt == 1).sum().clamp_min(1.0)).clamp(max=8.0)
            bce = F.binary_cross_entropy_with_logits(logits, tgt, pos_weight=pos_w)
            probs = torch.sigmoid(logits)
            inter = (probs * tgt).sum()
            dice = 1.0 - (2.0 * inter + 1.0) / (probs.sum() + tgt.sum() + 1.0)
            loss = 0.50 * bce + 0.50 * dice
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            ep_losses.append(float(loss.item()))

        sched.step()
        if ep == 1 or ep % 5 == 0 or ep == args.epochs:
            val_m = _eval_split(net, by_split["val"], dev, thresh=0.65)
            row = {
                "epoch": ep,
                "train_loss": round(float(np.mean(ep_losses)), 4),
                "elapsed_s": round(time.perf_counter() - t0, 2),
                "val_loss": val_m["loss"],
                "val_macro_f1": val_m["macro_f1"],
                "val_micro_f1": val_m["micro_f1"],
                "val_micro_precision": val_m["micro_precision"],
                "val_micro_recall": val_m["micro_recall"],
            }
            if val_m["macro_f1"] > best_score:
                best_score = val_m["macro_f1"]
                ckpt = {
                    "epoch": ep,
                    "model": net.state_dict(),
                    "config": net.config_dict(),
                    "best_val_macro_f1": best_score,
                    "thresh": 0.65,
                }
                torch.save(ckpt, args.out / "best.pt")
            with (args.out / "history.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            print(json.dumps(row), flush=True)

    ck = torch.load(args.out / "best.pt", map_location=dev, weights_only=True)
    net.load_state_dict(ck["model"])
    best_th, tuned_val_macro_f1 = _tune_best_threshold(net, by_split["val"], dev)
    ck["thresh"] = best_th
    torch.save(ck, args.out / "best.pt")

    summary = {
        "params": n_params,
        "best_epoch": int(ck["epoch"]),
        "best_thresh": best_th,
        "val": _eval_split(net, by_split["val"], dev, thresh=best_th),
        "test": _eval_split(net, by_split["test"], dev, thresh=best_th),
        "held_out_eval": _eval_split(net, by_split["held_out_eval"], dev, thresh=best_th),
    }
    (args.out / "eval_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("UV Seam Edge-GNN Evaluation:", json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
