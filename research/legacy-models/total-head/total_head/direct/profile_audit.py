"""Replay all image paths with the additional section fitting model."""

from .contour_audit import run
from .profile_fit import OUT, build

if __name__ == "__main__":
    run(OUT, build)
