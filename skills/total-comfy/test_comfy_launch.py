"""comfy-kitchen guard tests; fake packages, no torch or ComfyUI."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).parent
PROBE = """
import comfy_launch, sys
comfy_launch.guard_comfy_kitchen()
import comfy_kitchen
comfy_kitchen.registry.disable("cuda")
comfy_kitchen.registry.disable("triton")
print(comfy_kitchen.cuda._EXT_AVAILABLE, sorted(comfy_kitchen.registry.disabled))
"""


class KitchenGuardTests(unittest.TestCase):
    def state(self, cuda, library, mode="auto"):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backend = root / "comfy_kitchen/backends/cuda"
            backend.mkdir(parents=True)
            (root / "torch").mkdir()
            (root / "torch/__init__.py").touch()
            (root / "torch/version.py").write_text(f"cuda: str = '{cuda}'\n")
            (root / "comfy_kitchen/__init__.py").write_text(
                "from .backends import cuda\n"
                "class Registry:\n"
                "    disabled = set()\n"
                "    def disable(self, name): self.disabled.add(name)\n"
                "registry = Registry()\n")
            (root / "comfy_kitchen/backends/__init__.py").touch()
            (backend / "__init__.py").write_text("_EXT_AVAILABLE = True\n")
            (backend / "_C.abi3.so").write_bytes(b"\0" + library.encode() + b"\0")
            env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(root), str(HERE)]), "COMFY_KITCHEN_GUARD": mode}
            return subprocess.check_output([sys.executable, "-c", PROBE], env=env, text=True).splitlines()[-1]

    def test_extension_is_used_only_when_its_cuda_matches_torch(self):
        off, on = "False ['cuda', 'triton']", "True ['triton']"
        self.assertEqual(self.state("12.8", "libcublasLt.so.13"), off)
        self.assertEqual(self.state("12.8", "libcublasLt.so.12"), on)
        self.assertEqual(self.state("12.8", "libcublasLt.so.12", mode="on"), off)
        self.assertEqual(self.state("13.0", "libcublasLt.so.13"), "True ['cuda', 'triton']")


if __name__ == "__main__":
    unittest.main()
