"""Linux recipe for visualbruno/ComfyUI-Trellis2: its requirements, FlashAttention, then the CUDA packages
its nodes import. Each package comes from the node's own wheels when they work with this Python, torch and
CUDA, otherwise it is built here from the source nodes.txt checks out under _build/."""
import argparse
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).parent))  # python -I leaves the script folder out
from install_cuda_wheels import ensure

# module that loads the CUDA extension -> source folder under <node>/_build (see nodes.txt).
# A bare "import nvdiffrast" succeeds even when its extension cannot load.
# o_voxel imports the other three, so it must come last.
SOURCES = {
    "cumesh": "CuMesh",
    "nvdiffrast.torch": "nvdiffrast",
    "flex_gemm": "FlexGEMM",
    "o_voxel": "TRELLIS.2/o-voxel",
}


def run(*args, env=None):
    print("[Trellis2 Installer]", " ".join(map(str, args)), flush=True)
    subprocess.run([sys.executable, *args], check=True, env=env)


def import_error(module):
    """Last line of the import's traceback, or "" when it imports."""
    result = subprocess.run([sys.executable, "-I", "-c", f"import {module}"],
                            capture_output=True, text=True)
    if result.returncode == 0:
        return ""
    return (result.stderr.strip().splitlines() or [f"exit code {result.returncode}"])[-1]


def build_env(source):
    # CuMesh vendors Eigen at its repo root, but its setup.py looks in third_party/cubvh/third_party/eigen.
    if not (source / "Eigen").is_dir():
        return None
    return {**os.environ, "CPATH": os.pathsep.join(filter(None, [str(source), os.environ.get("CPATH")]))}


def wheel_dir(node):
    import torch
    major, minor, patch = re.match(r"(\d+)\.(\d+)\.(\d+)", torch.__version__).groups()
    return node / "wheels" / "Linux" / f"Torch{major}{minor}{patch}"


def install(node):
    if platform.system() != "Linux":
        raise RuntimeError("This recipe is for Linux; on Windows install the node's wheels as its README says")
    run("-m", "pip", "install", "-q", "-r", str(node / "requirements.txt"))
    ensure("flash_attn")
    tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    wheels = wheel_dir(node)
    for module, source in SOURCES.items():
        if not import_error(module):
            continue
        built = sorted(wheels.glob(f"{module.partition('.')[0]}-*-{tag}-{tag}-linux_x86_64.whl"))
        if built:
            run("-m", "pip", "install", "-q", "--no-deps", str(built[-1]))
        # The wheel folder names torch but not CUDA: Torch2110 holds cu130 wheels, which cannot load on cu128.
        if not built or import_error(module):
            # Builds for TORCH_CUDA_ARCH_LIST (install_nodes.sh sets it to this GPU).
            path = node / "_build" / source
            run("-m", "pip", "install", "--no-build-isolation", "--no-cache-dir", str(path), env=build_env(path))
    errors = {m: import_error(m) for m in SOURCES}
    missing = [f"{m} ({error})" for m, error in errors.items() if error]
    if missing:
        raise RuntimeError(f"Still not importable: {', '.join(missing)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("node", type=Path)
    install(parser.parse_args().node)
