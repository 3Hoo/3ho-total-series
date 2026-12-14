"""Matched independent BVH replay, including additive jaw and smile combinations."""

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_dental_audit import BASE, OUT, Layout, read, reference


def series(controls, poses):
    yield "Neutral", controls[0]
    for k, pose in enumerate(poses[1:], 1):
        for value in (0.25, 0.50, 0.75, 1.0):
            yield f"{pose}_{value}", controls[0] + value * (controls[k] - controls[0])
    for coeff in (
        (0.4, 0.25, 0.25),
        (0.75, 0.40, 0.40),
        (1.0, 0.60, 0.10),
        (0.2, 1.0, 1.0),
    ):
        yield (
            "mix_" + str(coeff),
            controls[0]
            + np.einsum("p,pvc->vc", np.array(coeff), controls[3:6] - controls[0]),
        )


def classify(c):
    def count(condition):
        return sum(v for k, v in c.items() if condition(k))

    return {
        "opposing_triangles": int(c["bite"]),
        "same_arch": count(lambda k: k.endswith("adjacent")),
        "unattached_teeth": count(lambda k: k.endswith("missing")),
        "lip": count(lambda k: "Lip/" in k),
        "tongue": count(lambda k: "/tongue/" in k),
        "root": count(lambda k: "/lining/" in k and int(k[-1]) <= 1),
        "outer": count(lambda k: "/lining/" in k and int(k[-1]) >= 2),
        "tip": count(lambda k: "/lining/" in k and int(k[-1]) >= 3),
        "skin": count(lambda k: "/skin/" in k),
    }


def replay(m, v, f, lid):
    layout = Layout(m, f, lid)
    return {k: classify(layout.inspect(x)) for k, x in series(v, m["poses"])}


def load(path):
    m = read(path / "head.json")
    with np.load(path / "head.npz", allow_pickle=False) as z:
        return replay(m, z["control_vertices"], z["faces_local"], z["lid"])


def totals(all_rows):
    total = Counter()
    for rows in all_rows:
        for x in rows:
            total.update(x)
    return dict(total)


def stress(folder=OUT):
    inventory = [f"{name}_{k}" for name in ("inspector", "sam") for k in range(7)]
    inventory.extend(r["name"] for r in read(OUT / "six/audit.json")["rows"])
    if len(set(inventory)) != 65:
        raise ValueError("Unexpected panel")
    result = {}
    for name in inventory:
        with np.load(folder / "validation" / (name + ".npz"), allow_pickle=False) as z:
            m = json.loads(z["meta"].item())
            rows = replay(m, z["vertices"], z["faces"], z["lid"])
        result[name] = {
            "single": totals(
                [[r for k, r in rows.items() if not k.startswith("mix_")]]
            ),
            "combined": totals([[r for k, r in rows.items() if k.startswith("mix_")]]),
            "action": m["separation"]["bite"]["policy_action"],
        }
    summary = {
        k: totals([[r[k] for r in result.values()]]) for k in ("single", "combined")
    }
    (folder / "stress.json").write_text(
        json.dumps({"summary": summary, "results": result}, indent=2), encoding="utf8"
    )
    print(summary, flush=True)


if __name__ == "__main__" and "--stress" in sys.argv:
    stress(BASE/"envelope/relief" if "--depth" in sys.argv else OUT)
elif __name__ == "__main__":
    sources = [Path(s).resolve() for s in sys.argv[sys.argv.index("--") + 1 :]]
    cases = {}
    for folder in sources:
        rel = folder.relative_to(OUT)
        before = BASE / "landmarks/oral" / rel
        a, b = load(before), load(folder)
        if list(a) != list(b) or len(b) != 49:
            raise ValueError("Unmatched replay")
        cases[rel.as_posix()] = {"before": a, "after": b}
    summary = {}
    for name, mixed in (("single", False), ("combined", True)):
        summary[name] = {
            stage: totals(
                [
                    [v for k, v in ex[stage].items() if k.startswith("mix_") == mixed]
                    for ex in cases.values()
                ]
            )
            for stage in ("before", "after")
        }
    print(summary, flush=True)
    report = {"native": replay(*reference()), "summary": summary, "cases": cases}
    (OUT / "comparison.json").write_text(json.dumps(report, indent=2), encoding="utf8")
