"""Test the packaged runtime against a licensed calibration input without feature caches."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "runs/direct"
MODE = "framing" if "--framing" in sys.argv else "tissue"
OUT = BASE / MODE


def verify():
    archive = BASE / f"dental/TotalHead_{MODE}.zip"
    d = Path(tempfile.mkdtemp(dir=OUT, prefix="verify_"))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != archive.with_suffix(".zip.sha256").read_text().split()[0]:
        raise ValueError("Runtime checksum mismatch")
    with zipfile.ZipFile(archive) as z:
        if z.testzip() or not all(
            (d / k).resolve().is_relative_to(d) for k in z.namelist()
        ):
            raise ValueError("Damaged archive")
        z.extractall(d)
    img = ROOT.parent / "rig-graph-head/data/paired-native-v1/phil-v1/view-front.png"
    with np.load(BASE / "cross_eval/phil_front.npz", allow_pickle=False) as cache:
        if cache["sha"].item() != hashlib.sha256(img.read_bytes()).hexdigest():
            raise ValueError("Image hash mismatch")
    env = os.environ.copy()
    env.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_PROGRESS_BARS="1")
    env.setdefault("TOTALHEAD_DEPTH_ROOT", str(ROOT / "data/raw/direct_depth"))
    subprocess.run(
        [sys.executable, "tools/direct_image_to_parts.py", str(img), "--" + MODE],
        cwd=d,
        env=env,
        check=True,
    )
    folder = d / "runs/direct/parts/view-front"
    ref = OUT / "six/phil_front"
    with np.load(folder / "head.npz") as z, np.load(ref / "head.npz") as q:
        if not np.array_equal(z["faces_local"], q["faces_local"]):
            raise ValueError("Topology changed")
        error = float(abs(z["control_vertices"] - q["control_vertices"]).max())
    report = {
        "folder": d.name,
        "archive_sha": digest,
        "input_credit": json.loads((ref / "head.json").read_text(encoding="utf8"))[
            "input_credit"
        ],
        "same_topology": True,
        "max_coordinate_delta": error,
        "replay": json.loads((folder / "parts.json").read_text(encoding="utf8")),
    }
    (OUT / "isolated.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    blender = env.get(
        "BLENDER_EXE",
        str(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
        if os.name == "nt"
        else "blender",
    )
    subprocess.run(
        [
            blender,
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "-P",
            str(Path(__file__).resolve()),
            "--",
            "--cold",
            "--" + MODE,
        ],
        cwd=ROOT,
        check=True,
    )


def cold():
    sys.path.insert(0, str(ROOT / "tools"))
    from direct_tissue_audit import inspect, read
    from direct_tissue_extra import inspect as extra

    p = OUT / read(OUT / "isolated.json")["folder"] / "runs/direct/parts/view-front"
    with np.load(p / "head.npz") as z, np.load(OUT / "six/phil_front/head.npz") as q:
        np.savez(
            OUT / "validation" / "cold_phil.npz",
            vertices=z["control_vertices"],
            faces=z["faces_local"],
            lid=z["lid"],
            meta=(p / "head.json").read_text(encoding="utf8"),
        )
        d = np.abs(z["control_vertices"] - q["control_vertices"])
        i, j, k = map(int, np.unravel_index(d.argmax(), d.shape))
        delta = {
            "key": read(p / "head.json")["poses"][i],
            "vertex": j,
            "axis": k,
            "max": float(d.max()),
            "p99": float(np.quantile(d, 0.99)),
            "neutral_max": float(d[0].max()),
        }
    a = inspect(OUT / "validation/cold_phil.npz", True)
    b = extra("cold_phil", 190621, 32, OUT) + extra("cold_phil", 391534, 20, OUT)
    print(
        sum(t["count"] for t in a["frames"].values()),
        sum(t["skin"] for t in b),
        a["area"],
        delta,
    )
    (OUT / "cold.json").write_text(
        json.dumps({"regular": a, "extra": b, "delta": delta}), encoding="utf8"
    )


if __name__ == "__main__":
    if "--cold" in sys.argv:
        cold()
    else:
        verify()
