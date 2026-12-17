"""Independent Blender BVH checks on each saved mouth and eye assembly."""

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_anime_contacts import BASE, inspect, read
from direct_ocular_contacts import inspect as inspect_eyes

OUT = BASE / (
    "brow"
    if "--brow" in sys.argv
    else "sagittal"
    if "--sagittal" in sys.argv
    else "orbital"
    if "--orbital" in sys.argv
    else "canthus"
    if "--canthus" in sys.argv
    else "aperture"
    if "--aperture" in sys.argv
    else "profile_fit"
    if "--profile" in sys.argv
    else "contour"
    if "--contour" in sys.argv
    else "oral"
)


def verify(a, f, m, eyes=False):
    if eyes:
        return inspect_eyes(a, f, m, stress="--regular" not in sys.argv)
    report = inspect(a, f, m)
    if len(report["frames"]) != 101:
        raise ValueError("Missing controls")
    return report


def run():
    if "--cold" in sys.argv:
        replication = "--replication" in sys.argv
        p = (
            OUT
            / read(OUT / "isolated.json")["directory"]
            / "runs/direct/parts"
            / ("frame_0230" if replication else "view-front")
        )
        with np.load(p / "head.npz") as z:
            x = z["control_vertices"], z["faces_local"], read(p / "head.json")
            result = verify(*x)
            result["eyes"] = verify(*x, eyes=True)
        (
            OUT / ("replication_contacts.json" if replication else "cold.json")
        ).write_text(json.dumps(result), encoding="utf8")
        print(result["counts"], result["eyes"]["counts"])
        return
    before = "--baseline" in sys.argv
    eyes = "--eyes" in sys.argv
    root = BASE / "ocular" if before else OUT
    cases = {}
    summary = Counter()
    for key, status in read(OUT / "audit.json").items():
        if "error" in status:
            continue
        with np.load(root / "validation" / (key + ".npz")) as z:
            r = verify(
                z["vertices"], z["faces"], json.loads(z["meta"].item()), eyes=eyes
            )
            cases[key] = r
            summary.update(r["counts"])
            print(key, r["counts"], flush=True)
    name = (
        "eyes_regular"
        if eyes and "--regular" in sys.argv
        else "eyes"
        if eyes
        else "before"
        if before
        else "after"
    )
    print(dict(summary))
    (OUT / (name + ".json")).write_text(
        json.dumps({"summary": dict(summary), "cases": cases}), encoding="utf8"
    )


if __name__ == "__main__":
    run()
