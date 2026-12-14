"""Local, frozen patch descriptors for TotalHead Direct's continuous controls."""

import argparse
import hashlib
import os
import struct
import warnings
import zipfile
import zlib
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from torch.nn import functional as F

from ..geometry import DINO_ROOT, DINO_SHA256
from .data import ROOT
from .train import lease


def frozen_weights(path):
    """Map a verified torch ZIP read-only. No Windows copy-on-write commit for the entire encoder."""
    offsets = {}
    with zipfile.ZipFile(path) as archive, path.open("rb") as raw:
        for entry in archive.infolist():
            if "/data/" not in entry.filename:
                continue
            if entry.compress_type != zipfile.ZIP_STORED:
                raise ValueError("Expected uncompressed tensor storage")
            raw.seek(entry.header_offset)
            header = raw.read(30)
            if header[:4] != b"PK\x03\x04":
                raise ValueError("Invalid archive")
            pos = raw.tell() + sum(struct.unpack_from("<HH", header, 26))
            offsets.setdefault((entry.file_size, entry.CRC), []).append(pos)

    def location(storage, device):
        # Resolve shared or duplicate tensors by content, independent of ZIP ordering.
        array = torch.empty(0, dtype=torch.uint8).set_(storage).numpy()
        for pos in offsets.get((array.nbytes, zlib.crc32(array)), []):
            mapped = np.memmap(
                path, mode="r", offset=pos, dtype=np.uint8, shape=array.shape
            )
            if np.array_equal(array, mapped):
                # The frozen backbone never writes to these buffers.
                with warnings.catch_warnings():
                    warnings.filterwarnings(
                        "ignore", message="The given NumPy array is not writable.*"
                    )
                    return torch.from_numpy(mapped).untyped_storage()
        raise ValueError("Unmatched frozen tensor")

    return torch.load(path, weights_only=True, map_location=location)


def load_dinov2(device):
    # Autocast already runs these two operators in bfloat16. Store just that
    # precision on CUDA instead of both FP32 parameters and cast copies.
    weights = DINO_ROOT / "checkpoints/dinov2_vitl14_reg4_pretrain.pth"
    src = DINO_ROOT / "facebookresearch_dinov2_main"
    with weights.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != DINO_SHA256:
            raise ValueError("Unrecognized encoder")
    os.environ["XFORMERS_DISABLED"] = "1"
    with torch.device("meta"):
        net = torch.hub.load(
            str(src.resolve()), "dinov2_vitl14_reg", source="local", pretrained=False
        )
    net.load_state_dict(
        frozen_weights(weights)
        if os.name == "nt" and str(device) == "cpu"
        else torch.load(weights, map_location="cpu", mmap=True, weights_only=True),
        assign=True,
    )
    net.eval().requires_grad_(False)
    if str(device).startswith("cuda"):
        for layer in net.modules():
            if isinstance(layer, (torch.nn.Linear, torch.nn.Conv2d)):
                layer.to(device=device, dtype=torch.bfloat16)
    return net.to(device)


def pixels(path):
    with Image.open(path) as im:
        a = np.array(im.convert("RGB").resize((336, 336), Image.Resampling.LANCZOS))
    return torch.from_numpy(a).permute(2, 0, 1).float() / 255


@torch.no_grad()
def descriptors(backbone, images):
    mean = images.new_tensor([0.485, 0.456, 0.406])[None, :, None, None]
    std = images.new_tensor([0.229, 0.224, 0.225])[None, :, None, None]
    with torch.autocast(
        device_type=images.device.type, dtype=torch.bfloat16, enabled=images.is_cuda
    ):
        stages = backbone.get_intermediate_layers(
            (images - mean) / std, n=[11, 22], reshape=True
        )
    return torch.cat([F.normalize(s.float(), dim=1) for s in stages], 1)


def cache(folder, count, device, batch_size=8):
    if batch_size < 1:
        raise ValueError("Batch size must be positive")
    paths = [folder / f"frame_{i:04}.png" for i in range(count)]
    token_folder = folder / "patches"
    token_folder.mkdir(exist_ok=True)
    encoder = load_dinov2(device).requires_grad_(False)
    for i in range(0, count, batch_size):
        inputs = []
        for p in paths[i : i + batch_size]:
            if not p.with_suffix(".npz").is_file():
                raise FileNotFoundError(p)
            sha = hashlib.sha256(p.read_bytes()).hexdigest()
            dest = token_folder / p.with_suffix(".npz").name
            if dest.exists():
                with np.load(dest, allow_pickle=False) as z:
                    if z["encoder"].item() == DINO_SHA256 and z["sha"].item() == sha:
                        continue
            inputs.append((p, dest, sha))
        if inputs:
            images = torch.stack([pixels(p) for p, _, _ in inputs]).to(device)
            for (_, dest, sha), v in zip(
                inputs, descriptors(encoder, images).cpu().half().numpy(), strict=True
            ):
                np.savez(dest, patches=v, encoder=DINO_SHA256, sha=sha)
            print(i, len(inputs), v.shape, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--folder", type=Path, default=ROOT / "runs/direct/native_views"
    )
    parser.add_argument("--count", type=int, default=224)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--batch-size", type=int, default=8)
    args = parser.parse_args()
    with lease(args.device):
        cache(args.folder, args.count, args.device, args.batch_size)
