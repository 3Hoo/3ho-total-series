import argparse
from pathlib import Path
import subprocess

from .bake import bake, repair_projection
from .decal import decal
from .gradient import gradient
from .guides import guides


def main():
    parser = argparse.ArgumentParser(prog="total-texture")
    commands = parser.add_subparsers(required=True)
    for name, run in (("guides", guides), ("bake", bake), ("repair", repair_projection),
                      ("gradient", gradient), ("decal", decal)):
        command = commands.add_parser(name, argument_default=argparse.SUPPRESS)
        command.set_defaults(run=run)
        command.add_argument("--out", type=Path, required=True)
        entry = command.add_mutually_exclusive_group(required=True)
        entry.add_argument("--request", type=Path)
        entry.add_argument("--mesh", dest="glb", type=Path)
        command.add_argument("--source-license")
        if name != "repair":
            command.add_argument("--size", type=int)
        command.add_argument("--slot", dest="slots", action="append")
        command.add_argument("--material-index", dest="slots", type=int, action="append")
        command.add_argument("--surface", dest="surface_ids", action="append")
        command.add_argument("--uv-set")
        if name in ("guides", "gradient", "decal"):
            command.add_argument("--scene-index", type=int)
        if name != "guides":
            command.add_argument("--padding-px", type=int)
            command.add_argument("--blend", type=Path)
            command.add_argument("--uv-layer")
        if name in ("gradient", "decal", "bake"):
            command.add_argument("--guides", dest="views", type=Path)
        if name in ("gradient", "decal"):
            command.add_argument("--textures", dest="texture_set", type=Path)
            command.add_argument("--base-color", type=Path)
            command.add_argument("--map-license")
        if name == "gradient":
            command.add_argument("--ramps", type=Path)
            command.add_argument("--ao", type=Path)
        elif name == "decal":
            command.add_argument("--decal", type=Path)
            command.add_argument("--normal", type=Path)
        elif name == "bake":
            command.add_argument("--images", type=Path)
            command.add_argument("--image-license")
            command.add_argument("--save-projection", action="store_true")
        elif name == "repair":
            command.add_argument("--projection", type=Path)
    args = vars(parser.parse_args())
    run, out = args.pop("run"), args.pop("out")
    request = args.pop("request", None)
    if request is not None and args:
        parser.error("use either --request or direct options")
    try:
        run(request if request is not None else args, out)
    except (ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
