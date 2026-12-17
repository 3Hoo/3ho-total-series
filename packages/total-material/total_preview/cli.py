"""Legacy total-preview render contract."""

import sys

from total_material.cli import run
from total_material.definition import define


def render(request_file, out):
    return define(request_file, out, legacy=True)


def main():
    return run("total-preview", {"render": render})


if __name__ == "__main__":
    sys.exit(main())
