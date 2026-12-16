"""Linux recipe for visualbruno/ComfyUI-Trellis2: its requirements, then the CUDA packages its
nodes import. Each package comes from the node's own wheels when they were built for this Python
and torch, otherwise it is built here from the source nodes.txt checks out under _build/."""
import argparse
from pathlib import Path
import platform
import re
import subprocess
import sys

# import name -> source folder under <node>/_build (see nodes.txt)
SOURCES = {
    "nvdiffrast": "nvdiffrast",
    "flex_gemm": "FlexGEMM",
    "o_voxel": "TRELLIS.2/o-voxel",
}


def run(*args):
    print("[Trellis2 Installer]", " ".join(map(str, args)), flush=True)
    subprocess.run([sys.executable, *args], check=True)


def imports(module):
    return subprocess.run([sys.executable, "-I", "-c", f"import {module}"],
                          capture_output=True).returncode == 0


def wheel_dir(node):
    import torch
    major, minor, patch = re.match(r"(\d+)\.(\d+)\.(\d+)", torch.__version__).groups()
    return node / "wheels" / "Linux" / f"Torch{major}{minor}{patch}"


def install(node):
    if platform.system() != "Linux":
        raise RuntimeError("This recipe is for Linux; on Windows install the node's wheels as its README says")
    run("-m", "pip", "install", "-q", "-r", str(node / "requirements.txt"))
    tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    wheels = wheel_dir(node)
    for module, source in SOURCES.items():
        if imports(module):
            continue
        built = sorted(wheels.glob(f"{module}-*-{tag}-{tag}-linux_x86_64.whl"))
        if built:
            run("-m", "pip", "install", "-q", "--no-deps", str(built[-1]))
        else:
            # Builds for TORCH_CUDA_ARCH_LIST (install_nodes.sh sets it to this GPU).
            run("-m", "pip", "install", "--no-build-isolation", "--no-cache-dir", str(node / "_build" / source))
    # cumesh comes from ComfyUI-Mesh-Quad-Reconstruct's install (listed earlier in nodes.txt).
    missing = [m for m in ["cumesh", "nvdiffrast.torch", *SOURCES] if not imports(m)]
    if missing:
        raise RuntimeError(f"Still not importable: {', '.join(missing)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("node", type=Path)
    install(parser.parse_args().node)
