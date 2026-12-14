"""Diagnose which native head bone settings keep the ear root and face oriented."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True
from direct_identity_views import capture, setup

pose = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.21, 1.0)
with np.load(capture.mid / "pack.npz") as z:
    ref = z["vertices"][0]
    faces = z["faces"][:2816].copy()


def directions(v):
    a, b, c, d = v[faces].transpose(1, 0, 2)
    return np.cross(c - a, d - b)


for w, h in [(1, 1), (0.95, 1.18), (0.8, 1.3), (0.65, 1.40), (0.58, 1.55), (0.49, 1.6)]:
    for lower, upper in [(1.0, 1.0), (0.88, 0.95), (0.8, 0.9), (0.7, 0.85)]:
        setup([w, h, w, lower, upper, 1.0, 0.0, 0.0])
        v = capture.sample(pose)
        s = v[:2818]
        size = np.ptp(s, 0)
        print(
            "PROFILE",
            w,
            h,
            lower,
            np.round(size / size.max() * 2, 2),
            int(((directions(ref) * directions(v)).sum(-1) < 0).sum()),
            np.round(np.ptp(v[3831:4018], 0) / size.max(), 3),
            flush=True,
        )
