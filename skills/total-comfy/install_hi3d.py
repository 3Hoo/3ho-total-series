"""Install Hi3D on the bundled CUDA stack without replacing torch or its attention kernels."""
from importlib.util import find_spec
from pathlib import Path
import subprocess
import sys

import torch


def install(node):
    import triton

    bundled_stack = (sys.version_info[:2] == (3, 12) and torch.__version__.startswith("2.8.")
                     and torch.version.cuda == "12.8" and sys.platform in ("win32", "linux"))
    if sys.platform == "linux" and bundled_stack and find_spec("flash_attn") is None:
        abi = "TRUE" if torch.compiled_with_cxx11_abi() else "FALSE"
        digest = {"TRUE": "f25da18657a87fc83dc1bfb8b7751b82246e9db355510226b674fd437c34b5fb",
                  "FALSE": "2605b2653e7b9d6615bbb154896ae4d3f0b95d3120af7a6374ee97092e61df02"}[abi]
        wheel = (f"https://github.com/Dao-AILab/flash-attention/releases/download/v2.8.3/"
                 f"flash_attn-2.8.3%2Bcu12torch2.8cxx11abi{abi}-cp312-cp312-linux_x86_64.whl#sha256={digest}")
        subprocess.run([sys.executable, "-I", "-m", "pip", "install", "--no-deps", wheel], check=True)
    import flash_attn

    if find_spec("spconv") is None:
        if not bundled_stack:
            raise RuntimeError("Install spconv for this Python/torch/CUDA build before syncing Hi3D")
        subprocess.run([sys.executable, "-I", "-m", "pip", "install", "--only-binary=:all:",
                        "spconv-cu126==2.3.8", "cumm-cu126==0.7.11"], check=True)
    subprocess.run([sys.executable, "-I", "-m", "pip", "install", "--no-deps", "-r", str(node / "requirements.txt")], check=True)
    import pyfqmr
    sys.path.insert(0, str(node / "Hi3D-1.0"))
    from sparc3d.ops.sparse_backend import Conv3d, sparse_tensor

    with torch.inference_mode():
        features = torch.ones((1, 4), device="cuda")
        coords = torch.tensor([[0, 1, 1, 1]], device="cuda", dtype=torch.int32)
        conv = Conv3d(4, 8, bias=False).cuda()
        conv.weight.fill_(0.25)
        out = conv(sparse_tensor(features, coords, (4, 4, 4))).features
        torch.testing.assert_close(out, features.new_ones((1, 8)))


if __name__ == "__main__":
    install(Path(sys.argv[1]))
