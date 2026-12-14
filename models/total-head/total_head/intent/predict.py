"""Single-image inference publisher for TotalHeadIntentNet -> intent.json + intent.npz (total.head.intent/1)."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Any, Dict, Tuple
import uuid

import numpy as np
from PIL import Image
import torch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head import contracts as c  # noqa: E402
from total_head.geometry import encode_dinov2_images, load_dinov2  # noqa: E402
from total_head.gpu_lease import acquire_gpu_lease  # noqa: E402
from total_head.intent.model_v2 import TotalHeadIntentNet, build_intent_packet_from_output  # noqa: E402
from total_head.intent.train import load_master_context  # noqa: E402


def extract_dinov2_tokens(image_path: Path, device: torch.device) -> Tuple[torch.Tensor, torch.Tensor, Tuple[int, int]]:
    """Extract (patches[1, 256, 1024], cls[1, 1024], (H, W)) using the exact frozen DINOv2 ViT-L/14 reg4 encoder."""
    with Image.open(image_path) as im:
        orig_hw = (im.height, im.width)
    net = load_dinov2(str(device))
    patches_np, cls_np = encode_dinov2_images(net, [image_path], batch_size=1)
    del net
    patches = torch.as_tensor(patches_np, dtype=torch.float32, device=device)
    cls_tok = torch.as_tensor(cls_np, dtype=torch.float32, device=device)
    return patches, cls_tok, orig_hw


def predict_intent_bundle(
    image_path: Path,
    master_dir: Path,
    checkpoint_path: Path,
    out_dir: Path,
    run_id: str | None = None,
    sample_id: str | None = None,
    precomputed_tokens_npz: Path | None = None,
    token_view_index: int = 0,
) -> Tuple[Path, Path]:
    """Run zero-cheat single-image inference and atomically publish intent.json + intent.npz."""
    image_sha = c.sha256_file(image_path)
    ckpt_sha = c.sha256_file(checkpoint_path)
    active_run_id = run_id or f"run_{uuid.uuid4().hex[:10]}"
    active_sample_id = sample_id or image_path.stem

    with acquire_gpu_lease("intent_predict_v1"):
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        catalog, master_ctx, arch_lm = load_master_context(master_dir, device)
        arch_name = str(catalog["archetype"])
        arch_id = c.ARCHETYPE_TO_ID[arch_name]

        ckpt = torch.load(checkpoint_path, map_location=device, weights_only=False)
        if ckpt.get("topology_sha256") != catalog["topology_sha256"]:
            raise ValueError(
                f"Checkpoint topology_sha256 ({ckpt.get('topology_sha256')}) does not match "
                f"master ({catalog['topology_sha256']})."
            )

        net = TotalHeadIntentNet(dino_dim=1024, d_model=192, num_heads=6, num_patches=256).to(device)
        net.load_state_dict(ckpt["model_state"], strict=False)
        net.eval()

        with Image.open(image_path) as im_raw:
            if im_raw.mode == "RGBA":
                bg_rgba = Image.new("RGBA", im_raw.size, (220, 220, 224, 255))
                im_rgb = Image.alpha_composite(bg_rgba, im_raw).convert("RGB")
            else:
                im_rgb = im_raw.convert("RGB")
            orig_hw = (im_rgb.height, im_rgb.width)
            rgb128_np = (np.asarray(im_rgb.resize((128, 128), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0).transpose(2, 0, 1)
            rgb_128_t = torch.as_tensor(rgb128_np[None], dtype=torch.float32, device=device)

        if precomputed_tokens_npz is not None:
            tk = c.load_npz_strict(precomputed_tokens_npz)
            patches = torch.as_tensor(tk["patches"][token_view_index : token_view_index + 1], dtype=torch.float32, device=device)
            cls_tok = torch.as_tensor(tk["cls"][token_view_index : token_view_index + 1], dtype=torch.float32, device=device)
        else:
            patches, cls_tok, orig_hw = extract_dinov2_tokens(image_path, device)

        with torch.no_grad():
            out = net(
                patches=patches,
                cls_tok=cls_tok,
                master=master_ctx,
                arch_landmarks=arch_lm,
                arch_id=arch_id,
                image_hw=orig_hw,
                mask_hw=(128, 128),
                rgb_128=rgb_128_t,
            )

        meta, arrays = build_intent_packet_from_output(
            out=out,
            master=master_ctx,
            run_id=active_run_id,
            sample_id=active_sample_id,
            image_sha256=image_sha,
            checkpoint_sha256=ckpt_sha,
            image_hw=orig_hw,
            archetype=arch_name,
            batch_index=0,
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    npz_path = c.atomic_save_npz(out_dir / "intent.npz", arrays)
    meta["payload_sha256"] = c.sha256_file(npz_path)
    json_path = c.atomic_write_json(out_dir / "intent.json", meta)
    return json_path, npz_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish total.head.intent/1 packet from a single concept image.")
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--master-dir", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--tokens-npz", type=Path, default=None)
    parser.add_argument("--view-index", type=int, default=0)
    args = parser.parse_args()

    json_p, npz_p = predict_intent_bundle(
        image_path=args.image,
        master_dir=args.master_dir,
        checkpoint_path=args.checkpoint,
        out_dir=args.out_dir,
        precomputed_tokens_npz=args.tokens_npz,
        token_view_index=args.view_index,
    )
    print(f"Published {json_p} and {npz_p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
