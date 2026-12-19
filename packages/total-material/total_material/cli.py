"""Stage 4, preview and assembly commands."""

import argparse
from pathlib import Path
import sys

import cv2
import moderngl

from ._textures import SEMANTICS
from .assembly import calibrate
from .definition import define, export_recipe, preview


def run(prog, commands):
    parser = argparse.ArgumentParser(prog=prog)
    sub = parser.add_subparsers(required=True)
    for name, execute in commands.items():
        cmd = sub.add_parser(name, argument_default=argparse.SUPPRESS)
        cmd.set_defaults(execute=execute)
        cmd.add_argument("--out", required=True, type=Path)
        entry = cmd.add_mutually_exclusive_group(required=True)
        entry.add_argument("--request", type=Path)
        if execute is calibrate:
            entry.add_argument("--assembly", dest="request", type=Path)
            continue
        if execute in (preview, export_recipe):
            entry.add_argument("--material", type=Path)
        if execute is export_recipe:
            continue
        entry.add_argument("--mesh", dest="glb", type=Path)
        cmd.add_argument("--textures", dest="texture_set", type=Path)
        cmd.add_argument("--source-license")
        cmd.add_argument("--scene-index", type=int)
        cmd.add_argument("--spec", type=Path)
        cmd.add_argument("--map-license")
        cmd.add_argument("--workflow")
        cmd.add_argument("--uv-set")
        for semantic in SEMANTICS:
            cmd.add_argument("--" + semantic.replace("_", "-"))
        for angle in ("yaw", "pitch", "azimuth"):
            cmd.add_argument("--" + angle, type=float)
    args = vars(parser.parse_args())
    execute, out = args.pop("execute"), args.pop("out")
    request = args.pop("request", None)
    if request is not None and args:
        parser.error("use either a request or direct flags")
    maps = {k: args.pop(k) for k in SEMANTICS if k in args}
    defaults = {k: args.pop(k) for k in ("workflow", "uv_set") if k in args}
    if maps or defaults or "map_license" in args:
        if "spec" in args:
            parser.error("provide either --spec or direct map settings")
        args["spec"] = {"defaults": dict(defaults, textures=maps), "map_license": args.pop("map_license", None)}
    try:
        execute(request if request is not None else args, out)
    except (ValueError, OSError, KeyError, TypeError, OverflowError, cv2.error, moderngl.Error) as exc:
        print(f"{prog}: {exc}", file=sys.stderr)
        return 1
    print(out)
    return 0


def main():
    return run("total-material", {"define": define, "preview": preview, "calibrate": calibrate, "recipe": export_recipe})


if __name__ == "__main__":
    sys.exit(main())
