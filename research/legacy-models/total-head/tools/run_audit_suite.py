"""Evaluate TotalHead Base and Western LoRA models on held-out test splits and render Blender audit sheets."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np
import torch
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.export_blender import export_and_render  # noqa: E402
from total_head.infer import run_inference  # noqa: E402
from total_head.losses import part_chamfer_and_normal_loss, sample_pred_surface_points  # noqa: E402
from total_head.model import TotalHeadNet  # noqa: E402
from total_head.train import load_archetype, load_ict_split, load_vipe_split, load_warped_anime_split  # noqa: E402
from total_head.train_lora import eval_case_chamfer, load_eval_cases  # noqa: E402


def compute_ict_test_metrics(net: TotalHeadNet, arch_b: Dict[str, torch.Tensor], dev: torch.device) -> Dict[str, float]:
    ict_test, ict_basis_np = load_ict_split("test")
    ict_basis_t = {
        "neutral": torch.as_tensor(ict_basis_np["neutral"], dtype=torch.float32, device=dev),
        "id_basis": torch.as_tensor(ict_basis_np["id_basis"], dtype=torch.float32, device=dev),
    }
    v_errs, base_v_errs, lm_errs, base_lm_errs, r_acc = [], [], [], [], []
    net.eval()
    with torch.no_grad():
        for s in ict_test:
            p = torch.as_tensor(s["patches"][0:1], dtype=torch.float32, device=dev)
            c = torch.as_tensor(s["cls"][0:1], dtype=torch.float32, device=dev)
            y = torch.as_tensor(s["yaws"][0:1], dtype=torch.float32, device=dev)
            gt_lm = torch.as_tensor(s["landmarks"][None], dtype=torch.float32, device=dev)
            w = torch.as_tensor(s["id_weights"], dtype=torch.float32, device=dev)
            gt_v = ict_basis_t["neutral"] + torch.einsum("m,mvc->vc", w, ict_basis_t["id_basis"])
            gt_v = (gt_v - torch.as_tensor(s["box_center"], device=dev)[None]) / float(s["box_scale"])

            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                out = net(
                    p, c, y,
                    arch_b["verts"], arch_b["normals"], arch_b["vert_parts"],
                    arch_b["edges"], arch_b["landmarks"], arch_b["id"], arch_b["expr_deltas"],
                )
            r_acc.append(float(out["arch_logits"].argmax(-1).item() == 1))
            v_errs.append(float((out["pred_verts"][0] - gt_v).abs().mean().item()))
            base_v_errs.append(float((arch_b["verts"] - gt_v).abs().mean().item()))
            lm_errs.append(float((out["pred_landmarks"][0] - gt_lm[0]).abs().mean().item()))
            base_lm_errs.append(float((arch_b["landmarks"] - gt_lm[0]).abs().mean().item()))
    return {
        "n": len(ict_test),
        "router_acc": float(np.mean(r_acc)),
        "pred_vert_l1": float(np.mean(v_errs)),
        "baseline_vert_l1": float(np.mean(base_v_errs)),
        "pred_lm_l1": float(np.mean(lm_errs)),
        "baseline_lm_l1": float(np.mean(base_lm_errs)),
    }


def compute_warped_test_metrics(net: TotalHeadNet, arch_a: Dict[str, torch.Tensor], dev: torch.device) -> Dict[str, float]:
    warped_test = load_warped_anime_split("test")
    if not warped_test:
        return {}
    v_errs, base_v_errs, lm_errs, base_lm_errs, r_acc = [], [], [], [], []
    net.eval()
    with torch.no_grad():
        for s in warped_test:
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
            r_acc.append(float(out["arch_logits"].argmax(-1).item() == 0))
            v_errs.append(float((out["pred_verts"][0] - gt_v).abs().mean().item()))
            base_v_errs.append(float((arch_a["verts"] - gt_v).abs().mean().item()))
            lm_errs.append(float((out["pred_landmarks"][0] - gt_lm[0]).abs().mean().item()))
            base_lm_errs.append(float((arch_a["landmarks"] - gt_lm[0]).abs().mean().item()))
    return {
        "n": len(warped_test),
        "router_acc": float(np.mean(r_acc)),
        "pred_vert_l1": float(np.mean(v_errs)),
        "baseline_vert_l1": float(np.mean(base_v_errs)),
        "pred_lm_l1": float(np.mean(lm_errs)),
        "baseline_lm_l1": float(np.mean(base_lm_errs)),
    }


def compute_vipe_test_metrics(net: TotalHeadNet, arch_a: Dict[str, torch.Tensor], dev: torch.device) -> Dict[str, float]:
    vipe_test = load_vipe_split("test")
    tri_parts = arch_a["face_parts"].repeat_interleave(2) if len(arch_a["tris"]) == 2 * len(arch_a["face_parts"]) else arch_a["face_parts"]
    ch_errs, base_ch_errs, lm_errs, base_lm_errs, r_acc = [], [], [], [], []
    net.eval()
    with torch.no_grad():
        for s in vipe_test:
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
            r_acc.append(float(out["arch_logits"].argmax(-1).item() == 0))
            surf_p = sample_pred_surface_points(out["pred_verts"].float(), arch_a["tris"], tri_parts, n_pts=2048)
            surf_b = sample_pred_surface_points(arch_a["verts"][None], arch_a["tris"], tri_parts, n_pts=2048)
            ch_errs.append(float(part_chamfer_and_normal_loss(surf_p["pts"], surf_p["nrms"], surf_p["parts"], gt_pts, gt_nrms, gt_parts).item()))
            base_ch_errs.append(float(part_chamfer_and_normal_loss(surf_b["pts"], surf_b["nrms"], surf_b["parts"], gt_pts, gt_nrms, gt_parts).item()))
            lm_errs.append(float((out["pred_landmarks"][0] - gt_lm[0]).abs().mean().item()))
            base_lm_errs.append(float((arch_a["landmarks"] - gt_lm[0]).abs().mean().item()))
    return {
        "n": len(vipe_test),
        "router_acc": float(np.mean(r_acc)),
        "pred_chamfer": float(np.mean(ch_errs)),
        "baseline_chamfer": float(np.mean(base_ch_errs)),
        "pred_lm_l1": float(np.mean(lm_errs)),
        "baseline_lm_l1": float(np.mean(base_lm_errs)),
    }


def compute_warped_test_metrics(net: TotalHeadNet, arch_a: Dict[str, torch.Tensor], dev: torch.device) -> Dict[str, float]:
    warped_test = load_warped_anime_split("test")
    if not warped_test:
        return {}
    v_errs, base_v_errs, lm_errs, base_lm_errs, r_acc = [], [], [], [], []
    net.eval()
    with torch.no_grad():
        for s in warped_test:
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
            r_acc.append(float(out["arch_logits"].argmax(-1).item() == 0))
            v_errs.append(float((out["pred_verts"][0] - gt_v).abs().mean().item()))
            base_v_errs.append(float((arch_a["verts"] - gt_v).abs().mean().item()))
            lm_errs.append(float((out["pred_landmarks"][0] - gt_lm[0]).abs().mean().item()))
            base_lm_errs.append(float((arch_a["landmarks"] - gt_lm[0]).abs().mean().item()))
    return {
        "n": len(warped_test),
        "router_acc": float(np.mean(r_acc)),
        "pred_vert_l1": float(np.mean(v_errs)),
        "baseline_vert_l1": float(np.mean(base_v_errs)),
        "pred_lm_l1": float(np.mean(lm_errs)),
        "baseline_lm_l1": float(np.mean(base_lm_errs)),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", type=Path, default=ROOT / "runs/totalhead-base-v1/best.pt")
    ap.add_argument("--lora", type=Path, default=ROOT / "runs/totalhead-lora-western-v1/lora.pt")
    ap.add_argument("--out", type=Path, default=ROOT / "runs/audit-v1")
    args = ap.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    dev = torch.device("cuda")
    arch_a = load_archetype(ROOT / "data/archetypes/anime_akane.npz", dev)
    arch_b = load_archetype(ROOT / "data/archetypes/ict_globe.npz", dev)

    ck = torch.load(args.ckpt, map_location="cpu", weights_only=True)
    cfg = ck.get("config", {"dino_dim": 1024, "d_model": 192, "num_heads": 6})
    net = TotalHeadNet(**cfg).to(dev)
    net.load_state_dict(ck["model"])

    ict_metrics = compute_ict_test_metrics(net, arch_b, dev)
    vipe_metrics = compute_vipe_test_metrics(net, arch_a, dev)
    warped_metrics = compute_warped_test_metrics(net, arch_a, dev)

    # Neutral baseline vs Base on Amarillo (CC0 anime)
    held_out = load_eval_cases("held_out_test")
    amarillo = [c for c in held_out if c["id"] == "amarillo-blender-chan"][0]
    arch_a_tri_parts = arch_a["face_parts"].repeat_interleave(2)
    am_base_m = eval_case_chamfer(net, amarillo, arch_a, arch_a_tri_parts, dev)

    summary = {
        "ict_heldout_test": ict_metrics,
        "vipe_heldout_test": vipe_metrics,
        "warped_anime_heldout_test": warped_metrics,
        "amarillo_zero_shot": am_base_m,
    }
    lora_eval_path = args.lora.parent / "eval_comparison.json"
    if lora_eval_path.exists():
        summary["rain_base_vs_lora"] = json.loads(lora_eval_path.read_text(encoding="utf-8"))

    # Render visual Blender audit sheets for representative held-out cases
    visual_sheets: List[Path] = []

    # 1. Held-out VIPE test sample (first test item)
    vipe_m = json.loads((ROOT / "data/vipe/manifest.json").read_text(encoding="utf-8"))
    vipe_test_item = [s for s in vipe_m["samples"] if s["split"] == "test"][0]
    vipe_img = ROOT / vipe_test_item["renders"][0]
    vipe_tok = ROOT / "data/vipe/tokens" / f"{vipe_test_item['id']}.npz"
    vipe_npz = args.out / f"{vipe_test_item['id']}_pred.npz"
    run_inference(args.ckpt, vipe_img, vipe_npz, token_npz=vipe_tok, view_idx=0)
    visual_sheets.append(export_and_render(vipe_npz, args.out / vipe_test_item["id"], stem=vipe_test_item["id"], ref_image=vipe_img))

    # 2. Held-out ICT test sample (first test item)
    ict_m = json.loads((ROOT / "data/ict/manifest.json").read_text(encoding="utf-8"))
    ict_test_item = [s for s in ict_m["samples"] if s["split"] == "test"][0]
    ict_img = ROOT / ict_test_item["renders"][0]
    ict_tok = ROOT / "data/ict/tokens" / f"{ict_test_item['id']}.npz"
    ict_npz = args.out / f"{ict_test_item['id']}_pred.npz"
    run_inference(args.ckpt, ict_img, ict_npz, token_npz=ict_tok, view_idx=0)
    visual_sheets.append(export_and_render(ict_npz, args.out / ict_test_item["id"], stem=ict_test_item["id"], ref_image=ict_img))

    # 3. Held-out Amarillo (CC0 anime - force anime_sheet for visual anime evaluation, record auto-router probs)
    eval_m = json.loads((ROOT / "data/eval/manifest.json").read_text(encoding="utf-8"))
    am_item = [s for s in eval_m["samples"] if s["id"] == "amarillo-blender-chan"][0]
    repo_root = Path(__file__).resolve().parents[3]
    am_img = Path(am_item["views"][0])
    if not am_img.is_absolute():
        am_img = repo_root / am_img
    am_npz = args.out / "amarillo_pred.npz"
    run_inference(args.ckpt, am_img, am_npz, force_archetype="anime_sheet", token_npz=ROOT / am_item["tokens"], view_idx=0)
    summary["amarillo_auto_router_probs"] = np.load(am_npz)["arch_probs"].tolist()
    visual_sheets.append(export_and_render(am_npz, args.out / "amarillo", stem="amarillo", ref_image=am_img))

    # 4. Held-out Rain-v4: Base (stylized_globe) vs Western LoRA (auto-routed!)
    rain_item = [s for s in eval_m["samples"] if s["id"] == "rain-v4"][0]
    rain_img = Path(rain_item["views"][0])
    if not rain_img.is_absolute():
        rain_img = repo_root / rain_img
    rain_base_npz = args.out / "rain_base_pred.npz"
    run_inference(args.ckpt, rain_img, rain_base_npz, force_archetype="stylized_globe", token_npz=ROOT / rain_item["tokens"], view_idx=0)
    visual_sheets.append(export_and_render(rain_base_npz, args.out / "rain_base", stem="rain_base", ref_image=rain_img))

    if args.lora.exists():
        rain_lora_npz = args.out / "rain_lora_pred.npz"
        run_inference(args.ckpt, rain_img, rain_lora_npz, lora_path=args.lora, token_npz=ROOT / rain_item["tokens"], view_idx=0)
        summary["rain_lora_auto_router_probs"] = np.load(rain_lora_npz)["arch_probs"].tolist()
        summary["rain_lora_chosen_archetype"] = str(np.load(rain_lora_npz)["archetype"])
        visual_sheets.append(export_and_render(rain_lora_npz, args.out / "rain_lora", stem="rain_lora", ref_image=rain_img))

    # 5. Private local diagnostic probe (witch illustration, diagnostic only)
    witch_img = (Path(__file__).resolve().parents[3] / "research/rig-graph-head/runs/witch-topos-7301/condition.png")
    if witch_img.exists():
        witch_npz = args.out / "witch_diag_pred.npz"
        run_inference(args.ckpt, witch_img, witch_npz, force_archetype="anime_sheet")
        summary["witch_diag_auto_router_probs"] = np.load(witch_npz)["arch_probs"].tolist()
        visual_sheets.append(export_and_render(witch_npz, args.out / "witch_diag", stem="witch_diag", ref_image=witch_img))

    # Combine all visual audit rows into one master sheet
    rows = [Image.open(p).convert("RGB") for p in visual_sheets if p.exists()]
    if rows:
        max_w = max(r.width for r in rows)
        tot_h = sum(r.height for r in rows)
        master = Image.new("RGB", (max_w, tot_h), (18, 20, 24))
        y = 0
        for r in rows:
            master.paste(r, (0, y))
            y += r.height
        master.save(args.out / "master_audit_sheet.png")

    (args.out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
