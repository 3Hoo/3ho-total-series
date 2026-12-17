"""Single-image inference for TotalHead: image.png -> prediction.npz (archetype quad mesh + parts + blendshapes)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.contracts import ARCHETYPES  # noqa: E402
from total_head.geometry import encode_dinov2_images, load_dinov2  # noqa: E402
from total_head.lora import inject_lora  # noqa: E402
from total_head.model import TotalHeadNet  # noqa: E402


def run_inference(
    ckpt_path: Path,
    image_path: Path,
    out_npz: Path,
    yaw: float = 0.0,
    force_archetype: Optional[str] = None,
    lora_path: Optional[Path] = None,
    token_npz: Optional[Path] = None,
    view_idx: int = 0,
) -> Path:
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ck = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    cfg = ck.get("config", {"dino_dim": 1024, "d_model": 192, "num_heads": 6})
    net = TotalHeadNet(**cfg)
    net.load_state_dict(ck["model"])

    if lora_path is not None and lora_path.exists():
        lck = torch.load(lora_path, map_location="cpu", weights_only=True)
        inject_lora(net, rank=int(lck["rank"]), alpha=float(lck["alpha"]), target_names=tuple(lck["target_names"]))
        net.load_state_dict(lck["lora_state"], strict=False)
    net = net.to(dev).eval()

    if token_npz is not None and token_npz.exists():
        tk = np.load(token_npz, allow_pickle=False)
        patches_np = tk["patches"][view_idx : view_idx + 1]
        cls_np = tk["cls"][view_idx : view_idx + 1]
        yaw_val = float(tk["yaws"][view_idx])
    else:
        dino = load_dinov2(str(dev))
        patches_np, cls_np = encode_dinov2_images(dino, [image_path], batch_size=1)
        yaw_val = float(yaw)
        del dino
        if dev.type == "cuda":
            torch.cuda.empty_cache()

    patches = torch.as_tensor(patches_np, dtype=torch.float32, device=dev)
    cls_tok = torch.as_tensor(cls_np, dtype=torch.float32, device=dev)
    yaw_t = torch.tensor([yaw_val], dtype=torch.float32, device=dev)

    with torch.no_grad():
        img_tok, g_ctx = net.encode_image(patches, cls_tok, yaw_t)
        arch_logits, pred_lm = net.predict_branch1(img_tok, g_ctx)
        if force_archetype is not None:
            arch_name = force_archetype
        else:
            arch_id = int(arch_logits.argmax(dim=-1).item())
            arch_name = ARCHETYPES[arch_id]

        arch_file = ROOT / "data/archetypes" / ("anime_akane.npz" if arch_name == "anime_sheet" else "ict_globe.npz")
        ad = dict(np.load(arch_file, allow_pickle=False))
        deform = net.deform_archetype(
            img_tokens=img_tok,
            global_ctx=g_ctx,
            pred_landmarks=pred_lm,
            arch_verts=torch.as_tensor(ad["vertices"], dtype=torch.float32, device=dev),
            arch_normals=torch.as_tensor(ad["normals"], dtype=torch.float32, device=dev),
            arch_parts=torch.as_tensor(ad["vert_parts"], dtype=torch.long, device=dev),
            arch_edges=torch.as_tensor(ad["edges"], dtype=torch.long, device=dev),
            arch_landmarks=torch.as_tensor(ad["landmarks"], dtype=torch.float32, device=dev),
            arch_id=int(ad["archetype_id"]),
            arch_expr=torch.as_tensor(ad["expr_deltas"], dtype=torch.float32, device=dev),
        )

    out_npz.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_npz,
        archetype=np.asarray(arch_name),
        arch_probs=torch.softmax(arch_logits, dim=-1)[0].cpu().numpy().astype(np.float32),
        vertices=deform["pred_verts"][0].cpu().numpy().astype(np.float32),
        faces=ad["faces"].astype(np.int32),
        face_parts=ad["face_parts"].astype(np.uint8),
        vert_parts=ad["vert_parts"].astype(np.uint8),
        uv=ad["uv"].astype(np.float32),
        expr_deltas=deform["pred_expr"][0].cpu().numpy().astype(np.float32),
        pred_landmarks=pred_lm[0].cpu().numpy().astype(np.float32),
    )
    return out_npz


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ckpt", type=Path)
    ap.add_argument("image", type=Path)
    ap.add_argument("out_npz", type=Path)
    ap.add_argument("--yaw", type=float, default=0.0)
    ap.add_argument("--archetype", choices=ARCHETYPES, default=None)
    ap.add_argument("--lora", type=Path, default=None)
    ap.add_argument("--tokens", type=Path, default=None)
    ap.add_argument("--view", type=int, default=0)
    a = ap.parse_args()
    p = run_inference(a.ckpt, a.image, a.out_npz, a.yaw, a.archetype, a.lora, a.tokens, a.view)
    print("Saved prediction:", p)


if __name__ == "__main__":
    main()
