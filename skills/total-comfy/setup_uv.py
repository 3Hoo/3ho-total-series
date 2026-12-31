"""Create a separate, pinned ComfyUI runtime: CUDA 13, or CUDA 12.8 on Linux hosts whose driver predates R580.
No model or extension downloads."""

import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path


ORIGIN = "https://github.com/Comfy-Org/ComfyUI.git"
REVISION = "e9046258e6b3b08f4b22e7b1cd6c99dca31b6d69"
TORCH = {"win32": ("2.10.0", "0.25.0"), "linux": ("2.11.0", "0.26.0")}
CUDA_VERSIONS = {"cu130": "13.0", "cu128": "12.8"}
CUDA13_DRIVER = 580
MODEL_FOLDERS = ("clip_vision", "diffusion_models", "vae", "hi3d", "background_removal")


def runtime_python(root):
    return root / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def run(root, *args):
    subprocess.run(args, cwd=root, check=True)


def select_backend(root):
    """The CUDA build an existing runtime already has, otherwise the newest one the NVIDIA driver can run."""
    python = runtime_python(root)
    if python.is_file():
        cuda = subprocess.check_output([python, "-I", "-c", "import torch; print(torch.version.cuda)"], text=True)
        return "cu" + cuda.strip().replace(".", "")
    if sys.platform == "win32":
        return "cu130"
    drivers = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"], text=True).split()
    return "cu130" if int(drivers[0].split(".")[0]) >= CUDA13_DRIVER else "cu128"


def verify(root):
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if revision != REVISION:
        raise RuntimeError(f"Expected ComfyUI {REVISION}, found {revision}")
    python = runtime_python(root)
    run(root, "uv", "pip", "check", "--python", python)
    run(root, python, "-I", "-B", Path(__file__).resolve(), "--probe")


def probe():
    import torch
    import comfy_kitchen

    backends = ("cu130",) if sys.platform == "win32" else tuple(CUDA_VERSIONS)
    expected = {f"{TORCH[sys.platform][0]}+{backend}": CUDA_VERSIONS[backend] for backend in backends}
    if sys.version_info[:2] != (3, 13) or expected.get(torch.__version__) != torch.version.cuda:
        raise RuntimeError(f"Expected Python 3.13 and torch {' or '.join(expected)}, "
                           f"got {sys.version} / {torch.__version__}")
    if not torch.cuda.is_available():
        raise RuntimeError(f"torch {torch.__version__} cannot use the GPU. Check the NVIDIA driver version.")
    # comfy-kitchen's PyPI extension is built for CUDA 13; on cu128 install_comfy_kitchen.py replaces it.
    kitchen = torch.version.cuda == "13.0"
    if kitchen:
        backend = comfy_kitchen.list_backends()["cuda"]
        if not backend["available"] or backend["disabled"]:
            raise RuntimeError(f"comfy-kitchen CUDA backend unavailable: {backend}")
        missing = {"int8_linear", "mesh_bvh", "closest_point_on_mesh"}.difference(backend["capabilities"])
        if missing:
            raise RuntimeError(f"Missing comfy-kitchen CUDA capabilities: {sorted(missing)}")
    x = torch.arange(256, device="cuda")
    if x.sum().item() != 32640:
        raise RuntimeError("CUDA tensor check failed")
    print(json.dumps({"platform": sys.platform, "python": platform.python_version(), "torch": torch.__version__,
                      "gpu": torch.cuda.get_device_name(), "comfy_kitchen_cuda": kitchen}))


def create(root, models, backend):
    if models is not None and not models.is_dir():
        raise ValueError(f"Shared models directory does not exist: {models}")
    root.mkdir(parents=True, exist_ok=False)
    marker = root / ".total-comfy-uv"
    marker.write_text("installing", encoding="ascii")
    run(root, "git", "init", "-q")
    run(root, "git", "remote", "add", "origin", ORIGIN)
    run(root, "git", "fetch", "--depth=1", "origin", REVISION)
    run(root, "git", "checkout", "--detach", REVISION)
    run(root, "uv", "venv", "--seed", "--python", "3.13", ".venv")
    torch, vision = TORCH[sys.platform]
    run(root, "uv", "pip", "install", "--python", runtime_python(root), "--torch-backend", backend,
        f"torch=={torch}+{backend}", f"torchvision=={vision}+{backend}", f"torchaudio=={torch}+{backend}",
        "-r", "requirements.txt", "transformers==5.5.0", "scikit-image==0.26.0", "trimesh", "pyfqmr")
    if models is not None:
        base = json.dumps(models.resolve().as_posix(), ensure_ascii=False)
        with (root / "extra_model_paths.yaml").open("x", encoding="utf-8") as f:
            f.write(f"shared:\n  base_path: {base}\n")
            for key in MODEL_FOLDERS:
                f.write(f"  {key}: {key}\n")
    verify(root)
    marker.write_text("ready", encoding="ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New ComfyUI directory (must not exist)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--models-dir", type=Path, help="Register existing shared 3D model folders without moving files")
    mode.add_argument("--check", action="store_true", help="Only verify an existing install")
    mode.add_argument("--print-backend", action="store_true", help="Print the CUDA build this directory has or would get")
    args = parser.parse_args()
    if sys.platform not in TORCH or platform.machine().lower() not in {"amd64", "x86_64"}:
        parser.error("Only Windows and Linux x86-64 with NVIDIA GPUs are supported")
    root = args.directory.expanduser().absolute()
    if args.print_backend:
        print(select_backend(root))
    elif args.check:
        verify(root)
    else:
        if root.exists() or root.is_symlink():
            parser.error(f"Refusing to modify existing path: {root}")
        try:
            create(root, args.models_dir, select_backend(root))
        except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
            parser.error(f"{exc}. Setup did not finish. Inspect {root} and retry in a new directory.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        probe()
    else:
        main()
