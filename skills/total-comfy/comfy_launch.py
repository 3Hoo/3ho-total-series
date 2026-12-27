#!/usr/bin/env python
"""Launch ComfyUI with the compatibility fixes this skill needs. Same entry point on Windows, Linux and Kubeflow/Jupyter containers.

    <venv python> comfy_launch.py [--comfy-dir DIR] [-- <ComfyUI main.py args>]

Fixes (all idempotent, none hard-require a particular ComfyUI version):

1. comfy-kitchen guard (runtime, no ComfyUI source edit). ComfyUI targets torch cu130+, but existing
   Easy-Install and Linux environments may still use cu128. ComfyUI only calls ck.registry.disable("cuda") for CUDA < 13, so comfy-kitchen's
   cu130-built extension must also be marked unavailable. Being runtime, it survives ComfyUI updates.
     COMFY_KITCHEN_GUARD=auto (default): on whenever torch CUDA < 13, on any OS.
     COMFY_KITCHEN_GUARD=on|off          force it.
   torch is never imported here: ComfyUI's main.py sets PYTORCH_CUDA_ALLOC_CONF before its first torch import.
2. Path-style file route (runtime, every OS): GET /view/{type}/{subfolder/.../filename}. The Kubeflow/Jupyter proxy
   breaks '/' inside query values, so /view?subfolder=a/b cannot reach nested output folders through it; run_workflow.py
   downloads nested outputs through this route instead. Same type and path containment rules as /view.
3. Source patches, Linux only (COMFY_SOURCE_PATCHES=auto|on|off):
   - app/user_manager.py: /userdata/{file:.+}  (Kubeflow/Jupyter proxy decodes %2F into /)
   - folder_paths.py: normalize Windows backslashes in model paths found in workflows
"""
import argparse
import importlib.abc
import importlib.util
import os
import re
import runpy
import sys
from pathlib import Path

BS = chr(92)
CUDA_VERSION_RE = re.compile(r"^cuda\b[^=\n]*=\s*['\"](\d+)\.(\d+)", re.M)


def _mode(name):
    value = os.environ.get(name, "auto").strip().lower()
    return value if value in ("on", "off") else "auto"


def patch_sources(comfy_dir):
    mode = _mode("COMFY_SOURCE_PATCHES")
    if mode == "off" or (mode == "auto" and sys.platform == "win32"):
        return

    um = comfy_dir / "app" / "user_manager.py"
    if um.is_file():
        text = um.read_text(encoding="utf-8")
        if '"/userdata/{file}"' in text:
            um.write_text(text.replace('"/userdata/{file}"', '"/userdata/{file:.+}"'), encoding="utf-8")
            print("[comfy_launch] Patched app/user_manager.py for Kubeflow/Jupyter proxy (/userdata/{file:.+})")

    broken = 'filename = os.path.relpath(os.path.join("/", filename.replace("' + BS + '", "/")), "/")'
    target = 'filename = os.path.relpath(os.path.join("/", filename), "/")'
    fixed = 'filename = os.path.relpath(os.path.join("/", filename.replace(chr(92), "/")), "/")'
    fp = comfy_dir / "folder_paths.py"
    if fp.is_file():
        text = fp.read_text(encoding="utf-8")
        if broken in text:
            fp.write_text(text.replace(broken, fixed), encoding="utf-8")
            print("[comfy_launch] Fixed escaped backslash in folder_paths.py")
        elif target in text and fixed not in text:
            fp.write_text(text.replace(target, fixed), encoding="utf-8")
            print("[comfy_launch] Patched folder_paths.py to normalize Windows backslash model paths")


def _torch_cuda_version():
    """torch's CUDA version as (major, minor), read from torch/version.py without importing torch."""
    spec = importlib.util.find_spec("torch")
    version_py = Path(spec.origin).with_name("version.py") if spec and spec.origin else None
    if not version_py or not version_py.is_file():
        return None
    match = CUDA_VERSION_RE.search(version_py.read_text(encoding="utf-8"))
    return (int(match.group(1)), int(match.group(2))) if match else None


class _PostImportHook(importlib.abc.MetaPathFinder):
    """Run `callback(module)` right after the module `target` is first imported."""

    def __init__(self, target, callback):
        self.target, self.callback = target, callback

    def find_spec(self, fullname, path=None, target=None):
        if fullname != self.target:
            return None
        sys.meta_path.remove(self)
        try:
            spec = importlib.util.find_spec(fullname)
        finally:
            sys.meta_path.insert(0, self)
        if spec is None or spec.loader is None:
            return None
        loader = spec.loader
        original_exec = loader.exec_module

        def exec_module(module):
            original_exec(module)
            self.callback(module)

        loader.exec_module = exec_module
        return spec


def _disable_kitchen_extension(module):
    module._EXT_AVAILABLE = False
    print("[comfy_launch] comfy-kitchen CUDA extension disabled (torch CUDA < 13)")


def guard_comfy_kitchen():
    mode = _mode("COMFY_KITCHEN_GUARD")
    if mode == "off":
        return
    try:
        cuda = _torch_cuda_version()
        if mode == "auto" and (cuda is None or cuda >= (13, 0)):
            return
        sys.meta_path.insert(0, _PostImportHook("comfy_kitchen.backends.cuda", _disable_kitchen_extension))
    except Exception as exc:  # torch layout unexpected: ComfyUI still starts
        print(f"[comfy_launch] comfy-kitchen guard skipped: {exc!r}")


def resolve_view_path(base, path):
    """The file `path` (subfolders/filename) inside directory `base`, or None if it escapes base or is missing."""
    base = os.path.abspath(base)
    file = os.path.abspath(os.path.join(base, path))
    if os.path.commonpath((file, base)) != base or not os.path.isfile(file):
        return None
    return file


async def _view_path(request):
    import folder_paths
    from aiohttp import web

    base = folder_paths.get_directory_by_type(request.match_info["type"])
    if base is None:
        return web.Response(status=400)
    file = resolve_view_path(base, request.match_info["path"])
    return web.FileResponse(file) if file else web.Response(status=404)


def _add_view_path_route(module):
    original = module.PromptServer.add_routes

    def add_routes(self):
        self.routes.get("/view/{type}/{path:.+}")(_view_path)
        original(self)  # also mirrors it under /api

    module.PromptServer.add_routes = add_routes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--comfy-dir", default=os.environ.get("COMFY_DIR", "."))
    args, comfy_args = parser.parse_known_args()
    if comfy_args[:1] == ["--"]:
        comfy_args = comfy_args[1:]

    comfy_dir = Path(args.comfy_dir).resolve()
    main_py = comfy_dir / "main.py"
    if not main_py.is_file():
        sys.exit(f"main.py not found in {comfy_dir}")

    os.chdir(comfy_dir)
    sys.path.insert(0, str(comfy_dir))
    patch_sources(comfy_dir)
    guard_comfy_kitchen()
    sys.meta_path.insert(0, _PostImportHook("server", _add_view_path_route))

    sys.argv = [str(main_py)] + comfy_args
    runpy.run_path(str(main_py), run_name="__main__")


if __name__ == "__main__":
    main()
