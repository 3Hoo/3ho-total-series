"""Evaluate predicted topology edits with a standard-library-only execution path."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_inventory import ROOT, read_array

from total_head.direct.ring_policy import select

BASE = ROOT / "runs/direct"
OUT = BASE / "ring_policy"
CASES = ["ellie", "jay", "phil", "rex", "victoria"]


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def load(folder):
    meta = read(folder / "head.json")
    path = folder / "head.npz"
    v, shape = read_array(path, "control_vertices")
    f, _ = read_array(path, "faces_local")
    uv, _ = read_array(path, "uv")
    lid, _ = read_array(path, "lid")
    if shape != (12, 5596, 3):
        raise ValueError("Wrong rig")
    return meta, v, f, uv, lid


def review():
    rule = read(OUT / "best.json")
    for name in CASES:
        meta, v, f, uv, _lid = load(BASE / "transfer_shape" / name)
        edits, groups = select(rule, v, f, uv, meta["parts"])
        print(name, len(edits), [g["loops"] for g in groups], flush=True)


if __name__ == "__main__":
    review()
