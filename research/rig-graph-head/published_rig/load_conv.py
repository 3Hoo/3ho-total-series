import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from scipy.spatial import cKDTree
import types

REV = "838bea5b2f1314f2edbb68d05ebb0db49f1f3bd2"
SRC = Path(
    os.environ.get(
        "CONVONET_SRC",
        str(
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "3ho-model-cache/convolutional_occupancy_networks"
        ),
    )
)


def module(name, path):
    sp = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


if (
    subprocess.check_output(
        ["git", "-C", str(SRC), "rev-parse", "HEAD"], text=True
    ).strip()
    != REV
):
    raise ValueError("unexpected ConvONet revision")
sys.path.insert(0, str(SRC))
kd = types.ModuleType("src.utils.libkdtree")
kd.KDTree = cKDTree
sys.modules.setdefault("src.utils.libkdtree", kd)
UNet3D = module("upstream_unet3d", SRC / "src/encoder/unet3d.py").UNet3D
LocalDecoder = module(
    "upstream_local_decoder", SRC / "src/conv_onet/models/decoder.py"
).LocalDecoder
