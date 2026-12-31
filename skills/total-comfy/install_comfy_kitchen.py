"""Build comfy-kitchen's CUDA extension for a CUDA 12.8 torch (Linux), replacing the PyPI wheel, which is CUDA 13 only.
Run with the ComfyUI python after linux/init.sh. comfy_launch.py turns the extension on when it finds this build."""
from importlib.metadata import version
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import torch

REPO = "https://github.com/Comfy-Org/comfy-kitchen"
RUNTIME = Path("comfy_kitchen/backends/cuda/cublaslt_runtime.h")
CUDA13_LIB, CUDA12_LIB = "libcublasLt.so.13", "libcublasLt.so.12"  # comfy_launch.py looks for the second name


def is_cuda12_build():
    from importlib.util import find_spec

    extension = Path(find_spec("comfy_kitchen").origin).parent / "backends/cuda/_C.abi3.so"
    return extension.is_file() and CUDA12_LIB.encode() in extension.read_bytes()


def patch_runtime(source):
    path = source / RUNTIME
    text = path.read_text(encoding="utf-8")
    if text.count(CUDA13_LIB) != 1:
        raise RuntimeError(f"{RUNTIME} changed: review the cuBLASLt name before building for CUDA 12")
    path.write_text(text.replace(CUDA13_LIB, CUDA12_LIB), encoding="utf-8")


def install():
    if sys.platform != "linux" or torch.version.cuda != "12.8":
        raise RuntimeError(f"Only for Linux with a CUDA 12.8 torch, found {sys.platform} / CUDA {torch.version.cuda}")
    if is_cuda12_build():
        print("comfy-kitchen is already built for CUDA 12.8")
        return
    cuda_home = Path(os.environ["CUDA_HOME"])
    env = {
        **os.environ,
        # sm_80 code also runs on later RTX 30/40 and A100/H100 GPUs.
        "COMFY_CUDA_ARCHS": os.environ.get("COMFY_CUDA_ARCHS", "80"),
        "CMAKE_GENERATOR": "Ninja",
        "CPATH": os.pathsep.join(filter(None, [str(cuda_home / "targets/x86_64-linux/include"), os.environ.get("CPATH")])),
    }
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "comfy-kitchen"
        subprocess.run(["git", "-c", "advice.detachedHead=false", "clone", "-q", "--depth=1",
                        "--branch", f"v{version('comfy-kitchen')}", "--recurse-submodules", "--shallow-submodules",
                        REPO, str(source)], check=True)
        patch_runtime(source)
        print("Building comfy-kitchen for CUDA 12.8 (several minutes)...", flush=True)
        subprocess.run([sys.executable, "-I", "-m", "pip", "install", "--force-reinstall", "--no-deps",
                        "--no-cache-dir", str(source)], env=env, check=True)
    subprocess.run([sys.executable, "-I", "-c", SMOKE], check=True)


SMOKE = """
import torch, comfy_kitchen as ck
weight = torch.randint(-127, 128, (512, 512), dtype=torch.int8, device="cuda")
x = torch.randn(1, 64, 512, dtype=torch.bfloat16, device="cuda")
out = {}
for name in ("eager", "cuda"):
    with ck.use_backend(name):
        out[name] = ck.int8_linear(x, weight, torch.tensor(0.0002, device="cuda"), None, torch.bfloat16, True, 256).float()
error = ((out["cuda"] - out["eager"]).norm() / out["eager"].norm()).item()
assert error < 0.02, error
print("comfy-kitchen CUDA 12.8 INT8 kernels OK")
"""


if __name__ == "__main__":
    install()
