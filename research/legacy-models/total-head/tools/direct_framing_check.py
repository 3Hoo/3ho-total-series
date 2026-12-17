"""Final rig checks on the learned camera correction, including all 101 expressions."""

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path[:0] = [
    str(Path(__file__).resolve().parent),
    str(Path(__file__).resolve().parents[1]),
]
from direct_tissue_audit import BASE, inspect, read
from direct_tissue_extra import inspect as extra

from total_head.direct.orbits import ratio

ROOT = BASE / "framing"


def aspect(file, policy):
    with np.load(file) as z:
        m = json.loads(z["meta"].item())
        indices = np.array(policy["iris_indices"]) + m["ring_policy"]["added"]
        r = ratio(z["vertices"][0, indices])
        return {
            "ratio": r.tolist(),
            "deviation": float(np.mean(abs(np.log(r / policy["reference_ratio"])))),
        }


def run():
    policy = read(BASE / "ring_policy/local.json")
    rows = {}
    stats = Counter()
    before = []
    after = []
    for key, row in read(ROOT / "audit.json")["rows"].items():
        path = ROOT / "validation" / (key + ".npz")
        result = inspect(path, True)
        frames = result["frames"]
        more = extra(key, 391534, 20, ROOT) + extra(key, 190621, 32, ROOT)
        if len(frames) != 49 or len(more) != 52:
            raise ValueError("Incomplete audit")
        result["extra"] = more
        for r in list(frames.values()) + more:
            n = r.get("count", r.get("skin"))
            stats["skin_pairs"] += n
            stats["affected"] += int(n > 0)
            stats["states"] += 1
            stats.update(r["teeth"])
        stats["unresolved"] += result["area"]["unresolved"]
        if "before" in row:
            result["before_iris"] = aspect(
                BASE / "tissue/validation" / path.name, policy
            )
            result["after_iris"] = aspect(path, policy)
            before.append(result["before_iris"]["deviation"])
            after.append(result["after_iris"]["deviation"])
        rows[key] = result
        if stats["affected"]:
            print(key, stats["affected"], flush=True)
    if len(before) != 29 or len(rows) != 65:
        raise ValueError("Unexpected inventory")
    stats.update(
        {"iris_before": float(np.mean(before)), "iris_after": float(np.mean(after))}
    )
    print(dict(stats), flush=True)
    (ROOT / "contacts.json").write_text(
        json.dumps({"summary": dict(stats), "rows": rows}), encoding="utf8"
    )


if __name__ == "__main__":
    run()
