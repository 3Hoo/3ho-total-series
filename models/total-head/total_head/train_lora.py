"""Train Western Style LoRA adapter on the 6 Blender Studio characters (ellie..spring) and evaluate on held-out rain-v4."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Dict, List

import numpy as np
import torch
from torch.nn import functional as F

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.lora import extract_lora_state, freeze_non_lora, inject_lora  # noqa: E402
from total_head.losses import (  # noqa: E402
    compute_edge_length_loss,
    compute_laplacian_smoothness,
    eyelid_closure_and_clearance_loss,
    part_chamfer_and_normal_loss,
    sample_pred_surface_points,
)
from total_head.model import TotalHeadNet  # noqa: E402
from total_head.train import load_archetype  # noqa: E402


def _resolve_eval_rel(data_root: Path, rel_path: str) -> Path:
    p = Path(rel_path.replace("\\", "/"))
    if p.parts and p.parts[0] == "data":
        return data_root.joinpath(*p.parts[1:])
    cand = data_root / p
    return cand if cand.exists() else ROOT / p


def load_eval_cases(split_filter: str, data_root: Path = ROOT / "data") -> List[Dict]:
    m = json.loads((data_root / "eval/manifest.json").read_text(encoding="utf-8"))
    out = []
    for s in m["samples"]:
        if s["split"] != split_filter:
            continue
        sp = dict(np.load(_resolve_eval_rel(data_root, s["npz"]), allow_pickle=False))
        tk = dict(np.load(_resolve_eval_rel(data_root, s["tokens"]), allow_pickle=False))
        out.append(
            {
                "id": s["id"],
                "archetype": s["archetype"],
                "surf_pts": sp["surf_pts"].astype(np.float32),
                "surf_nrms": sp["surf_nrms"].astype(np.float32),
                "surf_parts": sp["surf_parts"].astype(np.int64),
                "landmarks": sp["landmarks"].astype(np.float32),
                "patches": tk["patches"],
                "cls": tk["cls"],
                "yaws": tk["yaws"].astype(np.float32),
            }
        )
    return out


def filter_external_surface(
    pts: torch.Tensor,
    nrms: torch.Tensor,
    parts: torch.Tensor,
    min_pts: int = 512,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Exclude internal oral (4) and overlay other (5) GT points when sufficient external points remain."""
    ext_m = (parts[0] != 4) & (parts[0] != 5)
    if int(ext_m.sum().item()) >= min_pts:
        return pts[:, ext_m], nrms[:, ext_m], parts[:, ext_m]
    return pts, nrms, parts


def eval_case_chamfer(net: TotalHeadNet, case: Dict, arch: Dict[str, torch.Tensor], arch_tri_parts: torch.Tensor, dev: torch.device) -> Dict[str, float]:
    net.eval()
    p = torch.as_tensor(case["patches"][0:1], dtype=torch.float32, device=dev)
    c = torch.as_tensor(case["cls"][0:1], dtype=torch.float32, device=dev)
    y = torch.as_tensor(case["yaws"][0:1], dtype=torch.float32, device=dev)
    gt_pts = torch.as_tensor(case["surf_pts"][None], dtype=torch.float32, device=dev)
    gt_nrms = torch.as_tensor(case["surf_nrms"][None], dtype=torch.float32, device=dev)
    gt_parts = torch.as_tensor(case["surf_parts"][None], dtype=torch.long, device=dev)
    gt_pts, gt_nrms, gt_parts = filter_external_surface(gt_pts, gt_nrms, gt_parts, min_pts=512)
    if gt_pts.shape[1] > 2048:
        gt_pts, gt_nrms, gt_parts = gt_pts[:, :2048], gt_nrms[:, :2048], gt_parts[:, :2048]
    gt_lm = torch.as_tensor(case["landmarks"][None], dtype=torch.float32, device=dev)

    ext_face_m = (arch_tri_parts != 4) & (arch_tri_parts != 5)
    tris_use = arch["tris"][ext_face_m] if ext_face_m.any() else arch["tris"]
    tri_parts_use = arch_tri_parts[ext_face_m] if ext_face_m.any() else arch_tri_parts

    with torch.no_grad():
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            out = net(
                p, c, y,
                arch["verts"], arch["normals"], arch["vert_parts"],
                arch["edges"], arch["landmarks"], arch["id"], arch["expr_deltas"],
            )
        surf_p = sample_pred_surface_points(out["pred_verts"].float(), tris_use, tri_parts_use, n_pts=2048)
        ch = part_chamfer_and_normal_loss(surf_p["pts"], surf_p["nrms"], surf_p["parts"], gt_pts, gt_nrms, gt_parts)
        lm = F.smooth_l1_loss(out["pred_landmarks"].float(), gt_lm, beta=0.01)
    return {"chamfer_loss": float(ch.item()), "landmark_loss": float(lm.item())}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", type=Path, default=ROOT / "data")
    ap.add_argument("--base-ckpt", type=Path, default=ROOT / "runs/totalhead-base-v1/best.pt")
    ap.add_argument("--out", type=Path, default=ROOT / "runs/totalhead-lora-western-v1")
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--epochs", type=int, default=80)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--seed", type=int, default=2026)
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    rng = np.random.default_rng(args.seed)
    dev = torch.device("cuda")
    args.out.mkdir(parents=True, exist_ok=True)

    arch_b = load_archetype(args.data_root / "archetypes/ict_globe.npz", dev)
    # Build tri_parts for ict_globe (mixed quads+tris) and external-only mask
    ict_raw = dict(np.load(args.data_root / "archetypes/ict_globe.npz", allow_pickle=False))
    tri_parts_l = []
    for f, fp in zip(ict_raw["faces"], ict_raw["face_parts"]):
        tri_parts_l.append(int(fp))
        if f[3] >= 0:
            tri_parts_l.append(int(fp))
    arch_b_tri_parts = torch.as_tensor(tri_parts_l, dtype=torch.long, device=dev)
    ext_tri_m = (arch_b_tri_parts != 4) & (arch_b_tri_parts != 5)
    arch_b_ext_tris = arch_b["tris"][ext_tri_m]
    arch_b_ext_tri_parts = arch_b_tri_parts[ext_tri_m]

    ck = torch.load(args.base_ckpt, map_location="cpu", weights_only=True)
    cfg = ck.get("config", {"dino_dim": 1024, "d_model": 192, "num_heads": 6})
    net = TotalHeadNet(**cfg).to(dev)
    net.load_state_dict(ck["model"])

    lora_train = load_eval_cases("lora_train", data_root=args.data_root)
    held_out = load_eval_cases("held_out_test", data_root=args.data_root)
    rain = [c for c in held_out if c["id"] == "rain-v4"][0]

    # Measure zero-shot baseline on held-out rain-v4 before LoRA
    before_rain = eval_case_chamfer(net, rain, arch_b, arch_b_tri_parts, dev)
    print("Base zero-shot on held-out rain-v4:", before_rain)

    # Inject LoRA (including router_head so Western LoRA routes western stylized faces to stylized_globe)
    target_names = ("q_proj", "k_proj", "v_proj", "out_proj", "patch_proj", "cls_proj", "router_head", "neutral_head", "expr_head", "1", "2", "3")
    n_rep = inject_lora(
        net,
        rank=args.rank,
        alpha=float(args.rank),
        target_names=target_names,
    )
    net.to(dev)
    trainable, total = freeze_non_lora(net)
    print(f"Injected LoRA ({n_rep} layers): trainable={trainable:,} / total={total:,} ({100.0*trainable/total:.2f}%)")

    opt = torch.optim.AdamW([p for p in net.parameters() if p.requires_grad], lr=args.lr, weight_decay=1e-2)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs * len(lora_train), eta_min=1e-5)

    t0 = time.perf_counter()
    for ep in range(1, args.epochs + 1):
        net.train()
        ep_loss = []
        for idx in rng.permutation(len(lora_train)):
            s = lora_train[int(idx)]
            vi = int(rng.integers(len(s["yaws"])))
            p = torch.as_tensor(s["patches"][vi : vi + 1], dtype=torch.float32, device=dev)
            c = torch.as_tensor(s["cls"][vi : vi + 1], dtype=torch.float32, device=dev)
            y = torch.as_tensor(s["yaws"][vi : vi + 1], dtype=torch.float32, device=dev)
            gt_lm = torch.as_tensor(s["landmarks"][None], dtype=torch.float32, device=dev)
            ext_idx = np.flatnonzero((s["surf_parts"] != 4) & (s["surf_parts"] != 5))
            pool = ext_idx if len(ext_idx) >= 512 else np.arange(len(s["surf_pts"]))
            sel = rng.choice(pool, size=min(2048, len(pool)), replace=len(pool) < 2048)
            gt_pts = torch.as_tensor(s["surf_pts"][None, sel], dtype=torch.float32, device=dev)
            gt_nrms = torch.as_tensor(s["surf_nrms"][None, sel], dtype=torch.float32, device=dev)
            gt_parts = torch.as_tensor(s["surf_parts"][None, sel], dtype=torch.long, device=dev)

            opt.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                out = net(
                    p, c, y,
                    arch_b["verts"], arch_b["normals"], arch_b["vert_parts"],
                    arch_b["edges"], arch_b["landmarks"], arch_b["id"], arch_b["expr_deltas"],
                )
            surf_p = sample_pred_surface_points(out["pred_verts"].float(), arch_b_ext_tris, arch_b_ext_tri_parts, n_pts=2048)
            ch = part_chamfer_and_normal_loss(surf_p["pts"], surf_p["nrms"], surf_p["parts"], gt_pts, gt_nrms, gt_parts)
            blink_lap = (
                compute_laplacian_smoothness(out["expr_residual"][:, 0].float(), arch_b["edges"])
                + compute_laplacian_smoothness(out["expr_residual"][:, 1].float(), arch_b["edges"])
            )
            arch_gt = torch.ones(1, dtype=torch.long, device=dev)
            loss = (
                1.0 * F.cross_entropy(out["arch_logits"].float(), arch_gt)
                + 15.0 * F.smooth_l1_loss(out["pred_landmarks"].float(), gt_lm, beta=0.01)
                + 15.0 * ch
                + 6.0 * compute_edge_length_loss(out["pred_verts"].float(), arch_b["verts"], arch_b["edges"])
                + 24.0 * compute_laplacian_smoothness(out["pred_disp"].float(), arch_b["edges"])
                + 8.0 * blink_lap
                + 5.0 * eyelid_closure_and_clearance_loss(out["pred_verts"].float(), out["pred_expr"].float(), arch_b["vert_parts"])
                + 4.0 * out["expr_residual"].float().pow(2).mean()
            )
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 2.0)
            opt.step()
            sched.step()
            ep_loss.append(float(loss.detach()))

        if ep == 1 or ep % 20 == 0 or ep == args.epochs:
            after_rain = eval_case_chamfer(net, rain, arch_b, arch_b_tri_parts, dev)
            print(json.dumps({"epoch": ep, "train_loss": float(np.mean(ep_loss)), "rain_val": after_rain, "elapsed_s": time.perf_counter() - t0}), flush=True)

    after_rain = eval_case_chamfer(net, rain, arch_b, arch_b_tri_parts, dev)
    lora_state = extract_lora_state(net)
    torch.save(
        {
            "rank": args.rank,
            "alpha": float(args.rank),
            "target_names": target_names,
            "default_archetype": "stylized_globe",
            "lora_state": lora_state,
            "base_ckpt": str(args.base_ckpt),
            "before_rain": before_rain,
            "after_rain": after_rain,
        },
        args.out / "lora.pt",
    )
    (args.out / "eval_comparison.json").write_text(
        json.dumps({"before_rain": before_rain, "after_rain": after_rain, "trainable_params": trainable, "total_params": total}, indent=2),
        encoding="utf-8",
    )
    print("Saved Western LoRA:", args.out / "lora.pt")


if __name__ == "__main__":
    main()
