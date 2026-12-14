"""Compare matched cross-part BVH contacts and non-adjacent skin intersections."""

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_ring_contacts import geometry, hits


def contacts(folder):
    meta = json.loads((folder / "head.json").read_text(encoding="utf8"))
    with np.load(folder / "head.npz", allow_pickle=False) as f:
        faces = f["faces_local"]
        ctrl = f["control_vertices"]
    mapping = geometry(meta["parts"], faces, np.arange(len(faces)))
    counts = Counter()
    active = Counter()
    frames = 0
    for j in range(len(ctrl)):
        for strength in [0.0] if not j else [0.25, 0.50, 0.75, 1.0]:
            result = hits(mapping, ctrl[0] * (1.0 - strength) + ctrl[j] * strength)
            counts.update({k: len(v) for k, v in result.items()})
            active.update({k: int(bool(v)) for k, v in result.items()})
            frames += 1
    return {"frames": frames, "contacts": dict(+counts), "active_frames": dict(+active)}


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / "runs/direct"
    report = {}
    for s in sys.argv[sys.argv.index("--") + 1 :]:
        path = Path(s).resolve()
        directory = path.parents[1]
        fold, case = path.relative_to(directory).parts
        if directory in (root/"envelope",root/"envelope/relief"):
            baseline=root/"dental"/fold/case
        elif directory == root / "dental":
            baseline = root/"landmarks/oral"/fold/case
        elif directory == root / "landmarks":
            baseline = root / "diverse" / fold / "routed" / case
        elif directory in (root / "landmarks/lips", root / "landmarks/oral"):
            baseline = root / "landmarks" / fold / case
        else:
            raise ValueError("Unrecognized audit series")
        a, b = contacts(baseline), contacts(path)
        r = {
            "before": a,
            "after": b,
            "new_groups": sorted(set(b["contacts"]) - set(a["contacts"])),
        }
        report[fold + "/" + case] = r
        print(
            fold,
            case,
            a["contacts"].get("Skin/self", 0),
            b["contacts"].get("Skin/self", 0),
            r["new_groups"],
            flush=True,
        )
    (directory / "contacts.json").write_text(
        json.dumps(report, indent=2), encoding="utf8"
    )
