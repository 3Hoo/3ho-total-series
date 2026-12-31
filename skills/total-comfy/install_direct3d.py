"""Linux recipe for visualbruno/ComfyUI-Direct3D-V3: requirements, FlashAttention and its CUDA extensions.
The node ships wheels for torch 2.11 cu128; other builds are compiled here with the CUDA toolkit."""
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).parent))  # python -I leaves the script folder out
from install_cuda_wheels import ensure


def run(*args, check=True):
    return subprocess.run([sys.executable, *map(str, args)], check=check).returncode


def install(node):
    run("-m", "pip", "install", "-q", "-r", node / "requirements.txt")
    ensure("flash_attn")
    if run(node / "install.py", check=False):  # no bundled wheel for this Python/torch/CUDA
        run(node / "third_party" / "build_wheels.py")
        run(node / "install.py")
    run("-I", "-c", "import torch, fillhole_cpp, cudavoxelize, flash_attn; print('Direct3D-V3 extensions OK')")


if __name__ == "__main__":
    install(Path(sys.argv[1]))
