import json
import shutil
import tempfile
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps

from .data import ENCODER, digest, intake


class ImageEncoder:
    def __init__(self, device, offline=False):
        from transformers import AutoImageProcessor, AutoModel

        options = {"revision": ENCODER["revision"], "local_files_only": offline}
        self.processor = AutoImageProcessor.from_pretrained(ENCODER["repo"], use_fast=False, **options)
        self.model = AutoModel.from_pretrained(ENCODER["repo"], use_safetensors=True, **options).to(device).eval()
        self.model.requires_grad_(False)
        self.device = device

    @torch.inference_mode()
    def encode_pixels(self, pixels):
        encoded = self.model(pixel_values=pixels.to(self.device)).last_hidden_state[:, 1:]
        expected = (ENCODER["tokens"], ENCODER["width"])
        if encoded.shape[1:] != expected or not torch.isfinite(encoded).all().item():
            raise ValueError(f"Unexpected encoder tensor: {list(encoded.shape)}")
        return encoded.float().cpu()

    def __call__(self, paths):
        size = ENCODER["resolution"]
        images = []
        for path in paths:
            with Image.open(path) as raw:
                image = ImageOps.exif_transpose(raw).convert("RGBA")
                flat = Image.new("RGBA", image.size, "white")
                flat.alpha_composite(image)
                images.append(ImageOps.pad(flat.convert("RGB"), (size, size), color="white"))
        pixels = self.processor(images, do_resize=False, do_center_crop=False, return_tensors="pt").pixel_values
        return self.encode_pixels(pixels)


def prepare(manifest, output, device, batch_size, offline):
    if output.exists():
        raise ValueError(f"Refusing to overwrite {output}")
    template, cases = intake(manifest)
    encoder = ImageEncoder(device, offline)
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output.name}-", dir=output.parent))
    try:
        shutil.copyfile(template, staging / "template.npz")
        rows = []
        for case, values, mask, renders in cases:
            for start in range(0, len(renders), batch_size):
                features = encoder(renders[start:start + batch_size]).numpy()
                for offset, tokens in enumerate(features):
                    name = f"sample-{len(rows):06}.npz"
                    path = staging / name
                    np.savez(path, features=tokens.astype(np.float16), values=values, mask=mask)
                    rows.append({
                        "path": name, "sha256": digest(path), "case": case["id"], "family": case["family"],
                        "style": case["style"], "split": case["split"],
                        "image_sha256": case["renders"][start + offset]["sha256"],
                    })
        payload = {
            "schema": 1, "kind": "face-head-approved", "intake_sha256": digest(manifest), "encoder": ENCODER,
            "template": {"path": "template.npz", "sha256": digest(staging / "template.npz")}, "rows": rows,
        }
        (staging / "pack.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        staging.rename(output)
    except BaseException:
        shutil.rmtree(staging)
        raise
    return len(rows)
