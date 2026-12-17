"""Independent compound expression probes, separate from the four development mixes."""

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_dental_audit import Layout, read, tree
from direct_dental_compare import classify
from direct_tissue_audit import OUT, SOURCE

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from total_head.direct.lid_mix import compound, evaluate, masks


def inspect(key, seed, count, root=OUT):
    with np.load(root / "validation" / (key + ".npz")) as z:
        v, f, lid = z["vertices"], z["faces"], z["lid"]
        m = json.loads(z["meta"].item())
    layout = Layout(m, f, lid)
    tri, owner = layout.geo["Skin"]
    corners = list(map(set, tri))
    mask = masks(m, f, lid)
    results = []
    for coeff in compound(seed, count):
        pose = evaluate(v, coeff, mask)
        b = tree(pose[: m["parts"][0][1]], tri)
        pairs = sorted(
            {
                (int(owner[a]), int(owner[c]))
                for a, c in b.overlap(b)
                if owner[a] < owner[c] and corners[a].isdisjoint(corners[c])
            }
        )
        counts = Counter(
            "/".join(sorted((layout.names[a], layout.names[c]))) for a, c in pairs
        )
        results.append(
            {
                "skin": len(pairs),
                "regions": dict(counts),
                "teeth": classify(layout.inspect(pose)),
                "pairs": pairs,
            }
        )
    return results


if __name__ == "__main__":
    seed, count = (190621, 32) if "--fresh" in sys.argv else (391534, 20)
    cases = {
        r["key"]: inspect(r["key"], seed, count) for r in read(SOURCE / "audit.json")
    }
    totals = Counter()
    teeth = Counter()
    n = 0
    for values in cases.values():
        for row in values:
            totals.update(row["regions"])
            teeth.update(row["teeth"])
            n += bool(row["skin"])
    summary = {
        "states": sum(map(len, cases.values())),
        "affected": n,
        "intersections": sum(totals.values()),
        "regions": dict(totals),
        "teeth": dict(teeth),
    }
    print(summary)
    (OUT / f"compound_{seed}.json").write_text(
        json.dumps({"summary": summary, "cases": cases}), encoding="utf8"
    )
