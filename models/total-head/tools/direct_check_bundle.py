"""Reproduce the two exported kits in new empty directories, with no working-tree imports."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs/direct/local_eval"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify(kind, blender):
    path = OUT / ("totalhead_" + kind + ".zip")
    checksum = digest(path)
    if path.with_suffix(".zip.sha256").read_text().split()[0] != checksum:
        raise ValueError("Archive checksum mismatch")
    with tempfile.TemporaryDirectory(
        dir=ROOT / "runs/direct", prefix="unpack_"
    ) as folder:
        directory = Path(folder).resolve()
        with zipfile.ZipFile(path) as z:
            files = json.loads(z.read("SHA256.json"))
            for name in z.namelist():
                if not (directory / name).resolve().is_relative_to(directory):
                    raise ValueError(name)
            z.extractall(directory)
        for name, value in files.items():
            if digest(directory / name) != value:
                raise ValueError(name)
        print(kind, directory, len(files), flush=True)
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)

        def run(*argv):
            subprocess.run(argv, check=True, cwd=directory, env=env)

        report = {
            "sha256": checksum,
            "file_count": len(files),
            "new_directory": directory.name,
        }
        if kind == "ring_training":
            weights = directory / "runs/direct/ring_policy/local.json"
            before = digest(weights)
            if (directory / "runs/direct/ring_policy/best.json").exists():
                raise ValueError("Unexpected cached policy")
            run(sys.executable, "tools/direct_ring_train.py")
            run(sys.executable, "tools/direct.py", "orbits")
            if before != digest(weights):
                raise ValueError("Unexpected retrained policy")
            report["retrained_sha256"] = before
        else:
            dest = directory / "runs/direct/replayed/frame_0255"
            run(
                sys.executable,
                "tools/direct.py",
                "portable",
                ROOT / "runs/direct/vincent/frame_0255.png",
                "--rings",
                "runs/direct/ring_policy/local.json",
                "--out",
                "runs/direct/replayed",
            )
            run(
                sys.executable,
                "tools/direct_check_stream.py",
                ROOT / "runs/direct/local_numpy/frame_0255",
                dest,
            )
            report["comparison"] = json.loads(
                (dest / "coordinate_comparison.json").read_text()
            )
            if report["comparison"]["control_vertices"]["max_error"] > 2.0e-5:
                raise ValueError("Unexpected control drift")
            run(
                blender,
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "-P",
                "tools/direct_blend.py",
                "--",
                dest,
            )
            keys = json.loads((dest / "driver_replay.json").read_text())
            if len(keys) != 45:
                raise ValueError("Missing driver")
            report["driver_max"] = max(keys.values())
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--blender", default="blender")
    args = parser.parse_args()
    report = {
        kind: verify(kind, args.blender) for kind in ["ring_training", "adaptive"]
    }
    (OUT / "archive_check.json").write_text(
        json.dumps(report, indent=2), encoding="utf8"
    )
    print(report)
