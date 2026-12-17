"""Re-encode an unseen rig setting in the extracted ZIP and again from repository code."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from total_head.direct.portable import DINO, ENCODER, encode, weights
from total_head.direct.transfer import read

if "--brow" in sys.argv:
    from total_head.direct.brow import BASE, OUT, build

    MODE = "--brow"
elif "--sagittal" in sys.argv:
    from total_head.direct.sagittal import BASE, OUT, build

    MODE = "--sagittal"
elif "--orbital" in sys.argv:
    from total_head.direct.orbital import BASE, OUT, build

    MODE = "--orbital"
elif "--canthus" in sys.argv:
    from total_head.direct.canthus import BASE, OUT, build

    MODE = "--canthus"
elif "--aperture" in sys.argv:
    from total_head.direct.aperture import BASE, OUT, build

    MODE = "--aperture"
else:
    from total_head.direct.profile_fit import BASE, OUT, build

    MODE = "--profile"


def run():
    iso = read(OUT / "isolated.json")
    p = OUT / iso["directory"]
    src = BASE / "identity_clean/frame_0230.png"
    folder = p / "runs/direct/parts/frame_0230"
    if not folder.exists():
        subprocess.run(
            [sys.executable, "tools/direct_image_to_parts.py", str(src), MODE],
            cwd=p,
            check=True,
            env=dict(os.environ, HF_HUB_OFFLINE="1"),
        )
    for name, val in read(p / "manifest.json").items():
        if (
            hashlib.sha256((p / name).read_bytes()).hexdigest() != val
            or (ROOT / name).read_bytes() != (p / name).read_bytes()
        ):
            raise ValueError(name)

    def load(k):
        with np.load(BASE / k) as z:
            return dict(z)

    x = encode(src, weights(DINO, ENCODER))
    old = load("identity_clean/patches/frame_0230.npz")
    if (
        old["encoder"].item() != ENCODER
        or old["sha"].item() != hashlib.sha256(src.read_bytes()).hexdigest()
    ):
        raise ValueError("Wrong image")
    m, v, t, l = build(
        x,
        load("anime_rig/six/model.npz"),
        {**load("cranial/completion.npz"), **load("cranial/policy.npz")},
        load("contour/six/model.npz"),
        load("profile_fit/six/model.npz"),
        *(
            [{**load("aperture/six/model.npz"), **load("aperture/six/local.npz")}]
            if MODE in ("--aperture", "--canthus", "--orbital", "--sagittal", "--brow")
            else []
        ),
        *(
            [load("orbital/six/model.npz")]
            if MODE in ("--orbital", "--sagittal", "--brow")
            else []
        ),
        *([load("sagittal/six/model.npz")] if MODE in ("--sagittal", "--brow") else []),
        *(
            [
                {
                    **load("brow/six/model.npz"),
                    "brow": load("brow/six/local.npz")["detector"],
                    "eye": load("aperture/six/local.npz")["detector"],
                }
            ]
            if MODE == "--brow"
            else []
        ),
    )
    with np.load(folder / "head.npz") as a, np.load(OUT / "gabby_230/head.npz") as b:
        same = all(
            np.array_equal(a[k], b[k]) and np.array_equal(a[k], q)
            for k, q in [("faces_local", t), ("uv", m["_uv"]), ("lid", l)]
        )
        diff = np.abs(v - a["control_vertices"])
        cached = np.abs(b["control_vertices"] - a["control_vertices"])
    report = {
        "digest": iso["digest"],
        "image_sha": old["sha"].item(),
        "face_uv_lid_equal": same,
        "max_coordinate_difference": float(diff.max()),
        "cached_coordinate_max": float(cached.max()),
        "cached_coordinate_mean": float(cached.mean()),
        "feature_mean_abs": float(np.abs(x.astype(float) - old["patches"]).mean()),
        "strength": m[OUT.name]["gain"]
        if MODE in ("--orbital", "--sagittal", "--brow")
        else m["aperture" if MODE == "--canthus" else OUT.name]["strength"],
    }
    print(report)
    if not same or diff.max() > 1e-5:
        raise ValueError("Independent inference mismatch")
    (OUT / "replication.json").write_text(json.dumps(report, indent=2), encoding="utf8")


if __name__ == "__main__":
    run()
