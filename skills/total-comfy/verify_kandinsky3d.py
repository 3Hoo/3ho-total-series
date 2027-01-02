"""Check the geometry weights and DINOv3 cache used by the offline node."""

import hashlib
from argparse import ArgumentParser
from pathlib import Path

from huggingface_hub import try_to_load_from_cache

GEO = {
    "coarse_transformer": "ef97198bea4fe8c4ffd0b57470310c88a29c569ebdc348d9006e83b52119005c",
    "coarse_vae": "b0f8506bccade72fafd9e7ac67f54a42f7d66b72ef25e227c4248303f93636a9",
    "transformer": "7c47a90c1ed626ce979557eb56c55c2ea0dd83a671c24cc49a70a8c34e71d183",
    "vae": "32bc8fa1e87131d7fb3f941714ff7850f03b31cbdd34adb6ab512f67522d13a4",
}

ENCODER = "facebook/dinov3-vith16plus-pretrain-lvd1689m"
REVISION = "c807c9eeea853df70aec4069e6f56b28ddc82acc"
SHA256 = "3e1d4d18b9bfa9f28fad8e9de6a783f1313532d3460efa4cd0b12521d81d1a4d"


def verify_digest(path, expected):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"SHA-256 mismatch: {path}")


def verify(base):
    for name, sha in GEO.items():
        verify_digest(base / name / "diffusion_pytorch_model.safetensors", sha)
    for name in ("config.json", "preprocessor_config.json", "model.safetensors"):
        cached = try_to_load_from_cache(ENCODER, name)
        if not isinstance(cached, str) or Path(cached).parent.name != REVISION:
            raise ValueError(
                f"Expected official {ENCODER} at {REVISION} in main cache: {name}"
            )
        if name == "model.safetensors":
            verify_digest(Path(cached), SHA256)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("geo", type=Path)
    try:
        verify(parser.parse_args().geo)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print("Kandinsky3D: verified 4 geometry weights and official DINOv3 encoder")
