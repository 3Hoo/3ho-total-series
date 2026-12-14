"""Recompute the same paired metrics after tissue correction, excluding native frames."""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from total_head.direct.audit_envelope import distance, inputs, scores, support
from total_head.direct.portable import HEAD, PORTRAIT, weights
from total_head.direct.transfer import BASE, read

OUT = BASE / "tissue"
SOURCE = BASE / "envelope/relief"


def run():
    ck = weights(HEAD, PORTRAIT)
    donor = ck["model"]["mean"].reshape(12, -1, 3)[0, :2924]
    previous = {r["key"]: r for r in read(SOURCE / "audit.json")}
    results = []
    for key, name, fold, _, labels, _ in inputs(ck):
        if not labels:
            continue
        skin, eyes, pixels, land, credit = labels
        with np.load(OUT / "validation" / (key + ".npz")) as z:
            meta = json.loads(z["meta"].item())
            if any(
                c["source_sha256"] == credit["source_sha256"]
                for c in meta["training_credits"]
            ):
                raise ValueError("Fold overlap")
            v = z["vertices"][0]
            metrics = scores(
                v,
                meta["parts"],
                z["faces"],
                skin,
                eyes,
                support(skin),
                pixels,
                land,
                name != "inspector",
            )
            metrics["donor"] = distance(v[:2924], donor)
            results.append(
                {
                    "key": key,
                    "fold": fold,
                    "before": previous[key]["after"],
                    "after": metrics,
                }
            )
    summary = {}
    for group, n in (("six", 15), ("without_sam", 7), ("without_inspector", 7)):
        subset = [r for r in results if r["fold"] == group]
        if len(subset) != n:
            raise ValueError(group)
        summary[group] = {}
        for k in ("before", "after"):
            d = {m: float(np.mean([r[k][m] for r in subset])) for m in subset[0][k]}
            if "p95" in d:
                d["closer_to_donor"] = sum(r[k]["donor"] < r[k]["p95"] for r in subset)
            summary[group][k] = d
    print(summary)
    (OUT / "identity.json").write_text(
        json.dumps({"summary": summary, "rows": results}, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    run()
