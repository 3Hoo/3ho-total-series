"""Check all animation samples in Blender with their actual variable topology."""

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_anime_contacts import BASE, inspect, read

OUT = BASE / "cranial"


def run():
    rows = {}
    stats = Counter()
    for key, summary in read(OUT / "audit.json").items():
        if "error" in summary:
            continue
        with np.load(OUT / "validation" / (key + ".npz")) as z:
            m = json.loads(z["meta"].item())
            result = inspect(z["vertices"], z["faces"], m)
        if len(result["frames"]) != 101:
            raise ValueError("Missing pose")
        stats.update(result["counts"])
        rows[key] = result
        print(key, result["counts"], flush=True)
    print("Total", dict(stats))
    (OUT / "contacts.json").write_text(
        json.dumps({"summary": dict(stats), "cases": rows}), encoding="utf8"
    )


if __name__ == "__main__":
    run()
