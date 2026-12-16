"""Install ComfyUI-HairDeck runtime packages without replacing torch or its attention stack."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

REQUIRED_MODULES: tuple[tuple[str, str], ...] = (
    ("numpy", "numpy"),
    ("scipy", "scipy"),
    ("trimesh", "trimesh"),
    ("PIL", "pillow"),
    ("cv2", "opencv-python-headless"),
    ("safetensors", "safetensors"),
    ("huggingface_hub", "huggingface_hub"),
    ("psutil", "psutil"),
    ("setuptools", "setuptools"),
    ("timm", "timm"),
    ("portalocker", "portalocker"),
    ("iopath", "iopath"),
    ("wcwidth", "wcwidth"),
    ("ftfy", "ftfy"),
    ("regex", "regex"),
    ("pycocotools", "pycocotools"),
    ("einops", "einops"),
    ("triton", "triton-windows" if sys.platform == "win32" else "triton"),
    ("transformers", "transformers"),
    ("kornia_rs", "kornia_rs"),
    ("kornia", "kornia"),
    ("antlr4", "antlr4-python3-runtime==4.9.3"),
    ("omegaconf", "omegaconf"),
    ("termcolor", "termcolor"),
)


def _pip_install(packages: list[str]) -> None:
    if not packages:
        return
    if importlib.util.find_spec("pip") is not None:
        cmd = [sys.executable, "-I", "-m", "pip", "install", "-q", "--no-deps", *packages]
    else:
        uv = shutil.which("uv")
        if not uv:
            raise RuntimeError("Neither pip nor uv is available to install HairDeck dependencies")
        cmd = [uv, "pip", "install", "--python", sys.executable, "--no-deps", *packages]
    subprocess.run(cmd, check=True)


def install(node: Path) -> None:
    missing = [pkg for mod, pkg in REQUIRED_MODULES if importlib.util.find_spec(mod) is None]
    if missing:
        print(f"+ installing missing HairDeck packages: {', '.join(missing)}", flush=True)
        _pip_install(missing)

    smoke = (
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "import hairdeck.paths, trimesh, timm, iopath, ftfy, omegaconf, kornia, pycocotools; "
        "print('HairDeck deps OK')"
    )
    subprocess.run([sys.executable, "-I", "-c", smoke, str(node / "HairDeck")], check=True)


if __name__ == "__main__":
    install(Path(sys.argv[1]))
