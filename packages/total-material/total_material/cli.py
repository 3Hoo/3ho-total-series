"""Stage 4 and assembly material commands."""

import argparse
from pathlib import Path
import sys

import cv2
import moderngl

from .assembly import calibrate
from .definition import define


def run(prog, commands):
    parser = argparse.ArgumentParser(prog=prog)
    parser.add_argument("command", choices=commands)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = commands[args.command](args.request, args.out)
    except (ValueError, OSError, KeyError, TypeError, OverflowError, cv2.error, moderngl.Error) as exc:
        print(f"{prog}: {exc}", file=sys.stderr)
        return 1
    print(f"{report['asset_id']}: {len(report['views'])} views")
    return 0


def main():
    return run("total-material", {"define": define, "calibrate": calibrate})


if __name__ == "__main__":
    sys.exit(main())
