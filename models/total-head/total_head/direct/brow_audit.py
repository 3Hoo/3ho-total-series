"""Transfer paired eyebrow predictions onto the previously validated head controls."""

from .brow import OUT
from .orbital_audit import run

if __name__ == "__main__":
    run(OUT)
