"""Install Hi3D without replacing torch or its attention kernels."""
from pathlib import Path
import subprocess
import sys

import torch

sys.path.insert(0, str(Path(__file__).parent))  # python -I leaves the script folder out
from install_cuda_wheels import ensure


def install(node):
    import triton

    ensure("flash_attn", "spconv")
    import flash_attn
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
