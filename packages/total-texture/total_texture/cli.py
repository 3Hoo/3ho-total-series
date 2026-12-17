import argparse
from pathlib import Path
import struct
import subprocess

from .bake import bake
from .decal import decal
from .gradient import gradient
from .guides import guides


def main():
    parser = argparse.ArgumentParser(prog="total-texture")
    commands = parser.add_subparsers(required=True)
    for run in (guides, bake, gradient, decal):
        command = commands.add_parser(run.__name__)
        command.add_argument("--request", type=Path, required=True)
        command.add_argument("--out", type=Path, required=True)
        command.set_defaults(run=run)
    args = parser.parse_args()
    try:
        args.run(args.request, args.out)
    except (ValueError, OSError, KeyError, TypeError, struct.error, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
