"""Pinned prebuilt CUDA wheels that several node recipes share."""
from importlib.util import find_spec
import subprocess
import sys

FLASH_ATTN = "https://github.com/mjun0812/flash-attention-prebuild-wheels/releases/download/v0.9.4/flash_attn-2.8.3%2B"
SPCONV = "https://github.com/rathaROG/spconv-gpu/releases/download/v2.4.1/spconv_"
CUMM = "https://github.com/rathaROG/cumm-gpu/releases/download/v0.9.1/cumm_"
GLIBC_227 = "-cp313-cp313-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl#sha256="
GLIBC_224 = "-cp313-cp313-manylinux_2_24_x86_64.manylinux_2_28_x86_64.whl#sha256="

# (Python, torch, CUDA) -> import name -> pip requirements
WHEELS = {
    ("3.13", "2.11", "13.0"): {
        "flash_attn": [f"{FLASH_ATTN}cu130torch2.11{GLIBC_224}74c2930f8fe207b87c063b2b99a2b9c8ba61eb7491f59e463610c36bd69fbe41"],
        "spconv": [f"{SPCONV}cu130-2.4.1{GLIBC_227}94f59e1a1eea0cd745b54782615fe2b6b47435eb37cf6b143cd39e7da5f0eb9a",
                   f"{CUMM}cu130-0.9.1{GLIBC_224}a22ed73bcc5768b8a0bf4c43b9a97b1e486e677b6db5389e3dde304bbfa86eab"],
    },
    ("3.13", "2.11", "12.8"): {
        "flash_attn": [f"{FLASH_ATTN}cu128torch2.11{GLIBC_224}479252fc18a92e3a712b25b43373808a6bd7865ac45c68b511bc5868a49b39e9"],
        "spconv": [f"{SPCONV}cu128-2.4.1{GLIBC_227}eb6ed79f2c4ee4ca9eb6b09d37f664b1130d351559aa98763d56ef8eaf7c5fef",
                   f"{CUMM}cu128-0.9.1{GLIBC_224}16f43351bafdc6bc01ad59a70ec26779787c30b8d9fec443caa055cd03839ac6"],
    },
    ("3.12", "2.8", "12.8"): {
        "flash_attn": ["https://github.com/Dao-AILab/flash-attention/releases/download/v2.8.3/"
                       "flash_attn-2.8.3%2Bcu12torch2.8cxx11abiTRUE-cp312-cp312-linux_x86_64.whl"
                       "#sha256=f25da18657a87fc83dc1bfb8b7751b82246e9db355510226b674fd437c34b5fb"],
        "spconv": ["spconv-cu126==2.3.8", "cumm-cu126==0.7.11"],
    },
}


def ensure(*modules):
    """Install the listed modules that are missing. Never replaces an installed build."""
    import torch

    stack = ("%d.%d" % sys.version_info[:2], ".".join(torch.__version__.split(".")[:2]), torch.version.cuda)
    for module in modules:
        if find_spec(module) is not None:
            continue
        wheels = WHEELS.get(stack, {}).get(module)
        if wheels is None:
            raise RuntimeError(f"No pinned {module} wheel for Python/torch/CUDA {stack}; install a matching build first")
        subprocess.run([sys.executable, "-I", "-m", "pip", "install", "--only-binary=:all:", *wheels], check=True)
