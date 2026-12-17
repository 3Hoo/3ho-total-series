"""Offline relative depth observations. No custom Hub code, no downloads at runtime."""

import hashlib
import os
from pathlib import Path

import numpy as np
from PIL import Image

from .transfer import BASE, read

REVISION = "5426e4f0f36572d16453bbda7a8389317b1bef99"
WEIGHTS = "3152477ce0d8d6978d76b995120de97cb5b928701fd0f817769f59e249a16b70"
CONFIG = "c56698d3643dde1f83ea2212759e6b31a22b8f827246a36dd007ee8a22b3ff75"
OUT = BASE / "envelope/depth"


class Depth:
    def __init__(self, device="cpu"):
        import torch
        from transformers import DepthAnythingForDepthEstimation

        root = Path(
            os.environ.get(
                "TOTALHEAD_DEPTH_ROOT", BASE.parents[1] / "data/raw/direct_depth"
            )
        )
        for name, sha in (("config.json", CONFIG), ("model.safetensors", WEIGHTS)):
            with (root / name).open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != sha:
                    raise ValueError("Unexpected depth encoder")
        self.net = (
            DepthAnythingForDepthEstimation.from_pretrained(
                str(root.resolve()), local_files_only=True, use_safetensors=True
            )
            .eval()
            .requires_grad_(False)
            .to(device)
        )
        self.device = device
        self.mean = torch.tensor([0.485, 0.456, 0.406], device=device)[
            None, :, None, None
        ]
        self.scale = torch.tensor([0.229, 0.224, 0.225], device=device)[
            None, :, None, None
        ]

    def __call__(self, paths):
        import torch
        from torch.nn.functional import interpolate

        images = []
        for path in paths:
            with Image.open(path) as image:
                images.append(
                    np.array(
                        image.convert("RGB").resize(
                            (518, 518), Image.Resampling.BICUBIC
                        )
                    )
                )
        with torch.inference_mode():
            a = (
                torch.from_numpy(np.stack(images))
                .permute(0, 3, 1, 2)
                .float()
                .to(self.device)
                / 255
            )
            y = self.net(pixel_values=(a - self.mean) / self.scale).predicted_depth
            return (
                interpolate(y[:, None], size=(96, 96), mode="area")[:, 0].cpu().numpy()
            )


def checked(model, device):
    if (
        model["depth_encoder"].item() != WEIGHTS
        or model["depth_revision"].item() != REVISION
    ):
        raise ValueError("Wrong depth model revision")
    return Depth(device)


def paths():
    from .cross_eval import ORDER
    from .diverse import ANGLES
    from .portable import ENCODER

    with np.load(BASE / "transfer_shape/train.npz") as z:
        allowed = np.unique(z["settings"][z["groups"] == 0])
    if (
        sorted(allowed) != read(BASE / "ring_policy/local.json")["train"]
        or max(allowed) >= 72
    ):
        raise ValueError("Unexpected fold")
    for key, folder, indices in [
        ("vincent", "vincent", [3 * i + j for i in allowed for j in range(3)]),
        ("gabby_mid", "identity_clean", range(192)),
        ("inspector", "diverse/inspector", range(len(ANGLES))),
        ("sam", "diverse/sam", range(len(ANGLES))),
        ("native", "vincent", range(252, 288)),
    ]:
        for i in indices:
            stem = f"frame_{i:04d}"
            path = BASE / folder / (stem + ".png")
            with np.load(
                BASE / folder / "patches" / (stem + ".npz"), allow_pickle=False
            ) as z:
                if (
                    z["encoder"].item() != ENCODER
                    or z["sha"].item() != hashlib.sha256(path.read_bytes()).hexdigest()
                ):
                    raise ValueError("Image mismatch")
            yield key + f"_{i}", path
    for key, folder in (("einar_groom", "einar"), ("komachi", "komachi")):
        for i, x in enumerate(read(BASE / key / "source.json")["train"]):
            yield key + f"_{i}", BASE / folder / x
    for name, view in ORDER:
        path = (
            BASE.parents[2]
            / "rig-graph-head/data/paired-native-v1"
            / (name + "-v1")
            / ("view-" + view + ".png")
        )
        with np.load(
            BASE / "cross_eval" / (name + "_" + view + ".npz"), allow_pickle=False
        ) as z:
            if (
                z["split"].item() != "calibration"
                or z["sha"].item() != hashlib.sha256(path.read_bytes()).hexdigest()
            ):
                raise ValueError("Calibration image mismatch")
        yield name + "_" + view, path


def cache():
    import torch

    from .train import lease

    torch.set_num_threads(3)
    OUT.mkdir(exist_ok=True, parents=True)
    rows = list(paths())
    if len(rows) != 347 or len({k for k, _ in rows}) != len(rows):
        raise ValueError("Unexpected image inventory")
    with lease("cuda"):
        net = Depth("cuda")
        for i in range(0, len(rows), 4):
            batch = rows[i : i + 4]
            values = net([path for _, path in batch])
            for (name, path), val in zip(batch, values, strict=True):
                if not np.isfinite(val).all() or np.ptp(val) < 1e-6:
                    raise ValueError(name)
                np.savez(
                    OUT / (name + ".npz"),
                    depth=val,
                    encoder=WEIGHTS,
                    sha=hashlib.sha256(path.read_bytes()).hexdigest(),
                )
            if not i % 40:
                print(i, flush=True)
        print("Captured", len(rows), torch.cuda.max_memory_allocated(), flush=True)


if __name__ == "__main__":
    cache()
