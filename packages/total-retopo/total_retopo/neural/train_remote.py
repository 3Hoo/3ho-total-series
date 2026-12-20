"""Remote Linux RTX 6000 Ada training CLI streaming CC0/MIT shards from HuggingFace Hub."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader, TensorDataset

from total_retopo.neural.features import build_point_features
from total_retopo.neural.hf_dataset import HFShardedRetopoDataset, upload_shard_to_hf
from total_retopo.neural.model import UnifiedRetopoNet


def binary_bce_dice(logits: torch.Tensor, targets: torch.Tensor) -> torch.Tensor:
    bce = F.binary_cross_entropy_with_logits(logits, targets)
    probs = torch.sigmoid(logits)
    inter = (probs * targets).sum(dim=1)
    denom = (probs + targets).sum(dim=1) + 1e-6
    return bce + (1.0 - (2.0 * inter / denom).mean())


def make_loader_from_shard(shard: dict[str, np.ndarray], batch_size: int, num_points: int, shuffle: bool) -> DataLoader:
    n_avail = shard["xyz"].shape[1]
    if num_points < n_avail:
        idx = np.linspace(0, n_avail - 1, num_points, dtype=np.int64)
        s = {k: v[:, idx] if v.ndim >= 2 else v for k, v in shard.items()}
    else:
        s = shard

    feats = build_point_features(s["xyz"], s["normals"], s["curv_proxy"], s["dihedral_sharp"], s["is_boundary"])
    hd = (s["gt_hard_edge"] > 0.4).astype(np.float32)
    lp = (s["gt_loop_cue"] > 0.5).astype(np.float32)
    return DataLoader(
        TensorDataset(
            torch.from_numpy(s["xyz"]),
            torch.from_numpy(s["normals"]),
            torch.from_numpy(feats),
            torch.from_numpy(s["gt_rosy"]),
            torch.from_numpy(s["gt_density"]),
            torch.from_numpy(hd),
            torch.from_numpy(lp),
        ),
        batch_size=batch_size,
        shuffle=shuffle,
    )


def evaluate_shards(model: UnifiedRetopoNet, val_ds: HFShardedRetopoDataset, num_points: int, device: torch.device) -> dict:
    model.eval()
    rosy_errs, dens_errs, hard_f1s, loop_f1s = [], [], [], []
    with torch.no_grad():
        for shard in val_ds.iter_shards():
            loader = make_loader_from_shard(shard, batch_size=8, num_points=num_points, shuffle=False)
            for bx, bn, bf, bro, bdn, bhd, blp in loader:
                p_ro, p_dn, p_hd_l, p_lp_l = model(bx.to(device), bn.to(device), bf.to(device))
                p_ro = p_ro.transpose(1, 2).cpu().numpy()
                p_dn = p_dn.cpu().numpy()
                p_hd = torch.sigmoid(p_hd_l).cpu().numpy() > 0.5
                p_lp = torch.sigmoid(p_lp_l).cpu().numpy() > 0.5

                dot = np.clip(np.sum(p_ro * bro.numpy(), axis=-1), -1.0, 1.0)
                rosy_errs.append(float(np.degrees(np.arccos(dot)).mean() / 4.0))
                dens_errs.append(float(np.abs(p_dn - bdn.numpy()).mean()))

                for pr, gt_arr, out_list in [(p_hd, bhd.numpy() > 0.5, hard_f1s), (p_lp, blp.numpy() > 0.5, loop_f1s)]:
                    tp = float(np.sum(pr & gt_arr))
                    den = float(np.sum(pr) + np.sum(gt_arr))
                    out_list.append(2.0 * tp / max(1.0, den))

    return {
        "val_4rosy_deg": round(float(np.mean(rosy_errs)) if rosy_errs else 0.0, 2),
        "val_density_mae": round(float(np.mean(dens_errs)) if dens_errs else 0.0, 4),
        "val_hard_edge_f1": round(float(np.mean(hard_f1s)) if hard_f1s else 0.0, 4),
        "val_loop_cue_f1": round(float(np.mean(loop_f1s)) if loop_f1s else 0.0, 4),
    }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Train UnifiedRetopoNet streaming sharded NPZ from HuggingFace Hub.")
    ap.add_argument("--hf-dataset", required=True, help="HF dataset repo (e.g. 3Ho/total-retopo-cc0-v1)")
    ap.add_argument("--hf-model-repo", default="", help="Optional HF model repo for periodic checkpoint sync")
    ap.add_argument("--preset", choices=["lite", "pro_6000ada"], default="pro_6000ada")
    ap.add_argument("--epochs", type=int, default=80)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--num-points", type=int, default=16384)
    ap.add_argument("--lr", type=float, default=1.5e-3)
    ap.add_argument("--bf16", action="store_true")
    ap.add_argument("--resume-from-hf", action="store_true")
    ap.add_argument("--upload-every", type=int, default=10)
    ap.add_argument("--max-hours", type=float, default=11.0, help="Graceful stop & HF push before remote cutoff")
    ap.add_argument("--out-dir", default="./runs_neural_retopo")
    args = ap.parse_args(argv)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    train_ds = HFShardedRetopoDataset(args.hf_dataset, split="train", local_cache_dir=out_dir / "hf_cache")
    val_ds = HFShardedRetopoDataset(args.hf_dataset, split="val", local_cache_dir=out_dir / "hf_cache")

    model = UnifiedRetopoNet(in_ch=12, preset=args.preset).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs, eta_min=5e-5)

    start_ep = 1
    ckpt_local = out_dir / "latest.pt"
    if args.resume_from_hf and args.hf_model_repo:
        try:
            from huggingface_hub import hf_hub_download

            dl = hf_hub_download(repo_id=args.hf_model_repo, filename="latest.pt", repo_type="model")
            st = torch.load(dl, map_location=device, weights_only=True)
            model.load_state_dict(st["model_state"])
            if "opt_state" in st:
                opt.load_state_dict(st["opt_state"])
            start_ep = int(st.get("epoch", 0)) + 1
            print(f"Resumed from HF checkpoint at epoch {start_ep}")
        except Exception as exc:
            print(f"Resume skipped ({exc}); starting fresh.")

    t_start = time.perf_counter()
    best_rosy = 1e9
    metrics_last = {}

    def save_and_push(ep_num: int, push_hf: bool, filename: str = "latest.pt") -> None:
        payload = {"epoch": ep_num, "preset": args.preset, "model_state": model.state_dict(), "opt_state": opt.state_dict()}
        save_path = out_dir / filename
        torch.save(payload, save_path)
        if push_hf and args.hf_model_repo:
            upload_shard_to_hf(save_path, repo_id=args.hf_model_repo, path_in_repo=filename, repo_type="model", private=True)

    for ep in range(start_ep, args.epochs + 1):
        elapsed_h = (time.perf_counter() - t_start) / 3600.0
        if elapsed_h >= args.max_hours:
            print(f"Reached max-hours ({args.max_hours}h) at epoch {ep}; saving graceful checkpoint.")
            save_and_push(ep - 1, push_hf=True)
            break

        model.train()
        tot_loss, steps = 0.0, 0
        for shard in train_ds.iter_shards():
            loader = make_loader_from_shard(shard, batch_size=args.batch_size, num_points=args.num_points, shuffle=True)
            for bx, bn, bf, bro, bdn, bhd, blp in loader:
                bx, bn, bf = bx.to(device), bn.to(device), bf.to(device)
                bro = bro.to(device).transpose(1, 2)
                bdn, bhd, blp = bdn.to(device), bhd.to(device), blp.to(device)
                opt.zero_grad(set_to_none=True)
                with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=(args.bf16 and device.type == "cuda")):
                    p_ro, p_dn, p_hd, p_lp = model(bx, bn, bf)
                    loss = (
                        1.6 * (1.0 - (p_ro * bro).sum(dim=1)).mean()
                        + 2.0 * F.smooth_l1_loss(p_dn, bdn)
                        + 0.9 * binary_bce_dice(p_hd, bhd)
                        + 0.9 * binary_bce_dice(p_lp, blp)
                    )
                loss.backward()
                opt.step()
                tot_loss += float(loss.item())
                steps += 1
        sched.step()

        if ep % max(1, args.upload_every) == 0 or ep == args.epochs:
            metrics_last = evaluate_shards(model, val_ds, num_points=args.num_points, device=device)
            metrics_last["epoch"] = ep
            metrics_last["train_loss"] = round(tot_loss / max(1, steps), 4)
            print(json.dumps(metrics_last))
            save_and_push(ep, push_hf=True, filename="latest.pt")
            if metrics_last["val_4rosy_deg"] < best_rosy:
                best_rosy = metrics_last["val_4rosy_deg"]
                save_and_push(ep, push_hf=True, filename="best.pt")

    (out_dir / "metrics.json").write_text(json.dumps(metrics_last, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
