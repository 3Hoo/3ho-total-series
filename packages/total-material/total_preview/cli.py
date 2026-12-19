"""Render a GLB or a saved material with the shared Stage 4 renderer."""

import sys

from total_material.cli import run
from total_material.definition import preview as render


def main():
    return run("total-preview", {"render": render})


if __name__ == "__main__":
    sys.exit(main())
