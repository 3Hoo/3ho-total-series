"""Train TotalHead-AR: Point-Cloud-Conditioned Native Quad Autoregressive Transformer."""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import torch
from torch.utils.data import DataLoader, Dataset

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from total_head.ar.model import TotalHeadARNet  # noqa: E402
from total_head.ar.pointer_tokenizer import tokenizer_from_meta  # noqa: E402
from total_head.ar.symmetry import mirror_half_to_full  # noqa: E402
from total_head.ar.tokenizer import QuadStripTokenizer  # noqa: E402

_PART_NAMES = ("skin", "eye_left", "eye_right", "brow_lash", "oral")


class ARHeadDataset(Dataset):
    """In-memory multi-topology quad-head dataset with synthetic Stage 1 noise/dropout augmentation."""

    def __init__(
        self,
        samples_meta: List[Dict],
        data_root: Path,
        max_seq_len: int = 4096,
        n_points: int = 4096,
        augment: bool = True,
        seed: int = 2026,
    ) -> None:
        self.max_seq_len = max_seq_len
        self.n_points = n_points
        self.augment = augment
        self.rng = np.random.default_rng(seed)
        self.items: List[Tuple[np.ndarray, np.ndarray, float]] = []

        for s in samples_meta:
            rel = Path(s["npz"].replace("\\", "/"))
            p = data_root / "samples" / f"{s['id']}.npz"
            if not p.exists():
                if rel.parts and rel.parts[0] == "data" and len(rel.parts) >= 3 and rel.parts[1] in ("ar_corpus", "ar_corpus_v2"):
                    p = data_root.joinpath(*rel.parts[2:])
                else:
                    p = ROOT / rel
            d = np.load(p, allow_pickle=False)
            toks = d["tokens"][:max_seq_len].astype(np.int32)
            pts_nrms = d["pts_nrms"].astype(np.float16)  # (8192, 6)
            tq = float(s.get("full_quads", int(d["full_quads"]) if "full_quads" in d else 0))
            self.items.append((pts_nrms, toks, tq))

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, idx: int) -> Tuple[torch.Tensor, torch.Tensor, float]:
        pts_all, toks_raw, tq = self.items[idx]
        toks = toks_raw.copy()
        total_p = len(pts_all)
        sel = self.rng.choice(total_p, size=self.n_points, replace=(total_p < self.n_points))
        pc = pts_all[sel].astype(np.float32)

        if self.augment and float(self.rng.random()) < 0.70:
            # Simulate imperfect Stage 1 (TRELLIS/Marching-Cubes) highpoly point clouds
            sigma_p = float(self.rng.uniform(0.001, 0.006))
            sigma_n = float(self.rng.uniform(0.01, 0.045))
            pc[:, :3] += self.rng.normal(0.0, sigma_p, size=(self.n_points, 3)).astype(np.float32)
            nrm = pc[:, 3:6] + self.rng.normal(0.0, sigma_n, size=(self.n_points, 3)).astype(np.float32)
            nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-8)
            pc[:, 3:6] = nrm

        if (
            self.augment
            and len(toks) > 2
            and int(toks[1]) in (QuadStripTokenizer.SYM_HALF, QuadStripTokenizer.SYM_FULL)
            and float(self.rng.random()) < 0.15
        ):
            # Target-quad conditioning dropout -> teaches <QUAD_AUTO> unconstrained generation
            toks[2] = QuadStripTokenizer.QUAD_AUTO
            tq = 0.0

        return torch.from_numpy(pc), torch.from_numpy(toks.astype(np.int64)), float(tq)


def collate_ar_batch(
    batch: List[Tuple[torch.Tensor, torch.Tensor, float]],
) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    pcs = torch.stack([b[0] for b in batch], dim=0)
    tqs = torch.tensor([b[2] for b in batch], dtype=torch.float32)
    max_len = max(int(b[1].shape[0]) for b in batch)
    seqs = torch.zeros((len(batch), max_len), dtype=torch.long)  # PAD = 0
    for i, (_, t, _) in enumerate(batch):
        seqs[i, : len(t)] = t
    return pcs, seqs, tqs


def _prepare_ar_io(seqs: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
    inp = seqs[:, :-1]
    tgt = seqs[:, 1:].clone()
    if tgt.shape[1] >= 2:
        is_v2 = (seqs[:, 1] == QuadStripTokenizer.SYM_HALF) | (seqs[:, 1] == QuadStripTokenizer.SYM_FULL)
        if bool(is_v2.any()):
            tgt[is_v2, :2] = QuadStripTokenizer.PAD_TOKEN
    return inp, tgt


@torch.no_grad()
def eval_ar_val(
    net: TotalHeadARNet,
    val_loader: DataLoader,
    dev: torch.device,
) -> Dict[str, float]:
    net.eval()
    losses = []
    correct, total = 0, 0
    for pcs, seqs, tqs in val_loader:
        pcs = pcs.to(dev, non_blocking=True)
        seqs = seqs.to(dev, non_blocking=True)
        tqs = tqs.to(dev, non_blocking=True)
        inp, tgt = _prepare_ar_io(seqs)
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            out = net(
                pcs,
                inp,
                tgt,
                target_quads=tqs,
                pad_id=QuadStripTokenizer.PAD_TOKEN,
                label_smoothing=0.0,
            )
        losses.append(float(out["loss"].item()))
        preds = out["logits"].argmax(dim=-1)
        valid = tgt != QuadStripTokenizer.PAD_TOKEN
        correct += int((preds[valid] == tgt[valid]).sum().item())
        total += int(valid.sum().item())
    return {
        "val_loss": float(np.mean(losses)) if losses else 0.0,
        "val_tok_acc": float(correct / max(total, 1)),
    }


def _write_mesh_obj(path: Path, verts: np.ndarray, faces: np.ndarray, face_parts: np.ndarray) -> None:
    """Export canonical quad+tri mesh with part groups (`skin`, `eye_left`, ...) as a standard OBJ."""
    lines = ["# TotalHead-AR v2 training preview"]
    for v in verts:
        lines.append(f"v {float(v[0]):.6f} {float(v[1]):.6f} {float(v[2]):.6f}")
    for pid, gname in enumerate(_PART_NAMES):
        mask = face_parts == pid
        if not np.any(mask):
            continue
        lines.append(f"g {gname}")
        for f in faces[mask]:
            idx = [str(int(x) + 1) for x in f if int(x) >= 0]
            if len(idx) >= 3:
                lines.append("f " + " ".join(idx))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@torch.no_grad()
def save_training_preview(
    net: TotalHeadARNet,
    tok: QuadStripTokenizer,
    preview_input: Path,
    out_dir: Path,
    epoch: int,
    dev: torch.device,
    n_points: int = 4096,
) -> Dict[str, object]:
    """Run deterministic half + full inference on a held-out sample and save .obj/.npz previews."""
    d = dict(np.load(preview_input, allow_pickle=False))
    arr = (d["hp_pts_nrms"] if "hp_pts_nrms" in d else d["pts_nrms"]).astype(np.float32)
    rng = np.random.default_rng(2026)
    sel = rng.choice(len(arr), size=n_points, replace=(len(arr) < n_points))
    pc_t = torch.from_numpy(arr[sel][None]).to(dev)

    net.eval()
    prev_dir = out_dir / "previews"
    prev_dir.mkdir(parents=True, exist_ok=True)
    stats: Dict[str, object] = {}
    for sym_mode in ("half", "full"):
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            seq = net.generate(
                pc_t,
                tok,
                max_new_tokens=net.max_seq_len - 3,
                temperature=0.25,
                top_p=0.90,
                top_k=50,
                sym_mode=sym_mode,
                target_quads=1400,
            )
        eos_hit = len(seq) > 0 and seq[-1] == tok.EOS_TOKEN
        rv, rf, rp = tok.decode(seq)
        if tok.detect_sym_mode(seq) == "half":
            fv, ff, fp = mirror_half_to_full(rv, rf, rp, seam_tol=0.004)
        else:
            fv, ff, fp = rv, rf, rp
        stem = f"ep{epoch:03d}_{sym_mode}"
        _write_mesh_obj(prev_dir / f"{stem}.obj", fv, ff, fp)
        np.savez_compressed(
            prev_dir / f"{stem}.npz",
            vertices=fv.astype(np.float32),
            faces=ff.astype(np.int32),
            face_parts=fp.astype(np.uint8),
            tokens=np.asarray(seq, dtype=np.int32),
            sym_mode=np.asarray(sym_mode),
        )
        stats[f"preview_{sym_mode}_faces"] = int(len(ff))
        stats[f"preview_{sym_mode}_eos"] = bool(eos_hit)
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", type=Path, default=ROOT / "data/ar_corpus_v2")
    ap.add_argument("--out", type=Path, default=ROOT / "runs/totalhead-ar-v2")
    ap.add_argument("--d-model", type=int, default=384)
    ap.add_argument("--n-layers", type=int, default=8)
    ap.add_argument("--n-heads", type=int, default=6)
    ap.add_argument("--ffn-dim", type=int, default=1024)
    ap.add_argument("--max-seq-len", type=int, default=8192)
    ap.add_argument("--pc-latents", type=int, default=256)
    ap.add_argument("--pc-self-layers", type=int, default=4)
    ap.add_argument("--n-points", type=int, default=4096)
    ap.add_argument("--batch-size", type=int, default=4)
    ap.add_argument("--grad-accum", type=int, default=2)
    ap.add_argument("--epochs", type=int, default=25)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--dropout", type=float, default=0.05)
    ap.add_argument("--weight-decay", type=float, default=0.05)
    ap.add_argument("--grad-ckpt", action="store_true")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--resume", type=Path, default=None)
    ap.add_argument("--max-hours", type=float, default=0.0)
    ap.add_argument("--preview-every", type=int, default=20, help="Export OBJ/NPZ previews every N epochs (0 disables)")
    ap.add_argument("--preview-input", type=Path, default=None, help="Sample .npz for periodic preview export")
    args = ap.parse_args()

    preview_input: Optional[Path] = args.preview_input
    if preview_input is None:
        cand = args.data_root / "samples/heldout_amarillo.npz"
        if cand.exists():
            preview_input = cand

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    dev = torch.device("cuda")
    torch.set_float32_matmul_precision("high")
    torch.cuda.set_per_process_memory_fraction(0.88)

    args.out.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((args.data_root / "manifest.json").read_text(encoding="utf-8"))
    tok_meta = manifest["tokenizer"]
    vocab_size = int(tok_meta["vocab_size"])
    tok = tokenizer_from_meta(tok_meta)

    train_meta = [s for s in manifest["samples"] if s["split"] == "train"]
    val_meta = [s for s in manifest["samples"] if s["split"] == "val"]
    print(f"Loaded AR corpus from {args.data_root}: train={len(train_meta)}, val={len(val_meta)}, vocab={vocab_size}")

    train_ds = ARHeadDataset(train_meta, args.data_root, max_seq_len=args.max_seq_len, n_points=args.n_points, augment=True, seed=args.seed)
    val_ds = ARHeadDataset(val_meta, args.data_root, max_seq_len=args.max_seq_len, n_points=args.n_points, augment=False, seed=args.seed + 1)

    train_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True, drop_last=False, collate_fn=collate_ar_batch)
    val_loader = DataLoader(val_ds, batch_size=args.batch_size, shuffle=False, drop_last=False, collate_fn=collate_ar_batch)

    net = TotalHeadARNet(
        vocab_size=vocab_size,
        d_model=args.d_model,
        n_layers=args.n_layers,
        n_heads=args.n_heads,
        ffn_dim=args.ffn_dim,
        max_seq_len=args.max_seq_len,
        pc_latents=args.pc_latents,
        pc_self_layers=args.pc_self_layers,
        dropout=args.dropout,
        use_checkpoint=args.grad_ckpt,
    ).to(dev)
    n_params = sum(p.numel() for p in net.parameters())
    print(f"TotalHeadARNet parameters: {n_params:,} (grad_ckpt={args.grad_ckpt})")

    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=args.weight_decay, betas=(0.9, 0.95))
    total_opt_steps = max(1, math.ceil(len(train_loader) / args.grad_accum) * args.epochs)
    warmup_steps = min(200, max(10, int(0.05 * total_opt_steps)))

    def lr_lambda(step: int) -> float:
        if step < warmup_steps:
            return float(step + 1) / float(warmup_steps)
        prog = float(step - warmup_steps) / float(max(1, total_opt_steps - warmup_steps))
        return max(0.05, 0.5 * (1.0 + math.cos(math.pi * min(1.0, prog))))

    sched = torch.optim.lr_scheduler.LambdaLR(opt, lr_lambda)

    start_ep = 1
    best_val = float("inf")
    if args.resume and args.resume.exists():
        ck = torch.load(args.resume, map_location="cpu", weights_only=True)
        net.load_state_dict(ck["model"])
        if "opt" in ck:
            opt.load_state_dict(ck["opt"])
        if "sched" in ck:
            sched.load_state_dict(ck["sched"])
        start_ep = int(ck.get("epoch", 0)) + 1
        best_val = float(ck.get("best_val", float("inf")))
        print(f"Resumed AR training from {args.resume} at epoch {start_ep}")

    t0 = time.perf_counter()
    for ep in range(start_ep, args.epochs + 1):
        net.train()
        opt.zero_grad(set_to_none=True)
        ep_losses = []
        for step_i, (pcs, seqs, tqs) in enumerate(train_loader):
            pcs = pcs.to(dev, non_blocking=True)
            seqs = seqs.to(dev, non_blocking=True)
            tqs = tqs.to(dev, non_blocking=True)
            inp, tgt = _prepare_ar_io(seqs)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                out = net(
                    pcs,
                    inp,
                    tgt,
                    target_quads=tqs,
                    pad_id=QuadStripTokenizer.PAD_TOKEN,
                    label_smoothing=0.02,
                )
                loss = out["loss"] / float(args.grad_accum)
            loss.backward()
            ep_losses.append(float(out["loss"].detach()))

            if (step_i + 1) % args.grad_accum == 0 or (step_i + 1) == len(train_loader):
                torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
                opt.step()
                sched.step()
                opt.zero_grad(set_to_none=True)

        elapsed_h = (time.perf_counter() - t0) / 3600.0
        time_budget_hit = args.max_hours > 0.0 and elapsed_h >= args.max_hours
        row = {
            "epoch": ep,
            "train_loss": float(np.mean(ep_losses)),
            "lr": float(opt.param_groups[0]["lr"]),
            "elapsed_s": time.perf_counter() - t0,
        }
        if ep == 1 or ep % 5 == 0 or ep == args.epochs or time_budget_hit:
            val_m = eval_ar_val(net, val_loader, dev)
            row.update(val_m)
            ckpt = {
                "ar_version": 2,
                "epoch": ep,
                "model": net.state_dict(),
                "opt": opt.state_dict(),
                "sched": sched.state_dict(),
                "best_val": min(best_val, val_m["val_loss"]),
                "metrics": row,
                "config": net.config_dict(),
                "tokenizer": tok_meta,
            }
            torch.save(ckpt, args.out / "latest.pt")
            if val_m["val_loss"] < best_val:
                best_val = val_m["val_loss"]
                torch.save(ckpt, args.out / "best.pt")

        if args.preview_every > 0 and preview_input is not None and (ep % args.preview_every == 0 or ep == args.epochs or time_budget_hit):
            prev_m = save_training_preview(net, tok, preview_input, args.out, ep, dev, n_points=args.n_points)
            row.update(prev_m)
            torch.cuda.empty_cache()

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
