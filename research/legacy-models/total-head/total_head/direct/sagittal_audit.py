"""Run the matched depth fit from the fixed orbital-stage inputs."""

from .orbital_audit import run
from .sagittal import OUT

if __name__ == "__main__":
    run(OUT)
