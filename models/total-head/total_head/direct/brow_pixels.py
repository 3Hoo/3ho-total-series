"""Train local brow coverage using the paired capture cameras."""

from .brow import OUT
from .eye_pixels import run

if __name__ == "__main__":
    run(brows=True, output=OUT)
