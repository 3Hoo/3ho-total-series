"""Recipe for the pinned SkinTokens node; no upstream installer side effects."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).parent))  # python -I leaves the script folder out
from install_cuda_wheels import ensure

# Shared NumPy also satisfies llama-cpp-python (<=2.3.2) and numba (<2.5).
NUMPY = "numpy==2.3.2"
BLENDER_DEPS = ["numpy==2.5.4", "bottle==0.13.4", "dill==0.4.1", "scipy==1.18.1",
                "trimesh==5.2.0", "tornado==6.6.1"]


def requirements_for_numpy2(text):
    lines = text.splitlines()
    matches = [i for i, line in enumerate(lines) if line.strip() == "numpy<2.0"]
    if len(matches) != 1:
        raise ValueError("SkinTokens requirements changed: review the NumPy override before installing")
    lines[matches[0]] = NUMPY
    return "\n".join(lines) + "\n"


def patch_blender_launches(source, bootstrap):
    prefix = '[blender_cmd, "--background", "--factory-startup", "--python-exit-code", "1", "--python", ' + repr(str(bootstrap)) + ', "--python", '
    replacements = [
        ('args = [blender_cmd, "--background", "--python", bpy_server_path]',
         'args = ' + prefix + 'bpy_server_path]'),
        ('cmd = [blender_cmd, "--background", "--factory-startup", "--python", temp_script, "--", input_file, output_file, format_type, convention]',
         'cmd = ' + prefix + 'temp_script, "--", input_file, output_file, format_type, convention]'),
        ('blender_cmd = shutil.which("blender") or "blender"',
         'blender_cmd = os.environ.get("SKINTOKENS_BLENDER_PATH") or shutil.which("blender") or "blender"'),
    ]
    for old, new in replacements:
        if new in source:
            continue
        if source.count(old) != 1:
            raise ValueError("SkinTokens Blender launch code changed: review the managed patch")
        source = source.replace(old, new, 1)
    return source


def install(node):
    blender = os.environ.get("SKINTOKENS_BLENDER_PATH") or shutil.which("blender")
    uv = shutil.which("uv")
    if not blender or not uv:
        raise RuntimeError("Blender and uv must be on PATH (or set SKINTOKENS_BLENDER_PATH)")
    pattern = "python.exe" if sys.platform == "win32" else "python3.[0-9][0-9]"
    candidates = list(Path(blender).resolve().parent.glob(f"*/python/bin/{pattern}"))
    if len(candidates) != 1:
        raise RuntimeError(f"Expected one bundled Blender Python, found: {candidates}")
    git_dir = Path(subprocess.check_output(
        ["git", "-C", str(node), "rev-parse", "--absolute-git-dir"], text=True).strip())
    runtime = git_dir / "install_nodes_skintokens"
    bootstrap = runtime / "blender_bootstrap.py"
    source_path = node / "nodes.py"
    original = source_path.read_text(encoding="utf-8")
    patched = patch_blender_launches(original, bootstrap)
    requirements = requirements_for_numpy2((node / "requirements.txt").read_text(encoding="utf-8"))
    # Fail on an upstream layout change before modifying either Python environment.
    runtime.mkdir(parents=True, exist_ok=True)
    req = runtime / "requirements-numpy2.txt"
    req.write_text(requirements, encoding="utf-8")
    subprocess.run([sys.executable, "-I", "-m", "pip", "install", "-r", str(req)],
                   cwd=node, check=True)
    if sys.platform == "linux":
        ensure("flash_attn")
    # A separate target uses Blender's ABI without touching its installation or user add-ons.
    deps = runtime / "blender-deps"
    subprocess.run([uv, "pip", "install", "--python", str(candidates[0]),
                    "--target", str(deps), *BLENDER_DEPS], check=True)
    bootstrap.write_text(
        "from pathlib import Path\nimport sys\n"
        "sys.path.insert(0, str(Path(__file__).parent / 'blender-deps'))\n", encoding="utf-8")
    subprocess.run([blender, "--background", "--factory-startup", "--python-exit-code", "1",
                    "--python", str(bootstrap), "--python-expr",
                    "import numpy,bottle,dill,scipy,trimesh,tornado; "
                    "assert numpy.__version__ == '2.5.4'; print('SkinTokens Blender dependencies OK')"],
                   check=True)
    subprocess.run([sys.executable, "-I", "-c",
                    "import numpy,torch,open3d; assert numpy.__version__ == '2.3.2'; "
                    "x=numpy.arange(6,dtype=numpy.float32); "
                    "numpy.testing.assert_array_equal(torch.from_numpy(x).numpy(),x)"], check=True)
    if patched != original:
        backup = runtime / "nodes.py.before-install"
        if not backup.exists():
            backup.write_text(original, encoding="utf-8")
        source_path.write_text(patched, encoding="utf-8")
    print(f"SkinTokens NumPy 2 recipe ready. Blender dependencies: {deps}")
    print("Use Headless (Blender). Source patch is local; review it before changing the node pin.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("node", type=Path)
    install(parser.parse_args().node.resolve())
