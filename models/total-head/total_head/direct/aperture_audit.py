"""Replay all paired portraits through the layered eye decoder."""

from .aperture import OUT, build
from .contour_audit import run

if __name__ == "__main__":
    run(OUT, build)
