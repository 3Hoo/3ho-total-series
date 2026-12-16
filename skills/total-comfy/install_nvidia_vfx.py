"""Install NVIDIA wheels without the PyPI placeholder build backend."""
import argparse
from pathlib import Path
import subprocess
import sys


def install(node):
    subprocess.run([
        "uv", "pip", "install", "--python", sys.executable,
        "--only-binary", ":all:", "--index", "https://pypi.nvidia.com",
        "-r", str(node / "requirements.txt"),
    ], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("node", type=Path)
    install(parser.parse_args().node)
