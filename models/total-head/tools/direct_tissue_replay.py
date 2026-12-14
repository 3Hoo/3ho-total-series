"""Replay pre-policy parent coordinates, then apply contact correction and topology policy."""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from total_head.direct.adaptive import refine
from total_head.direct.mesh_io import export, validate_prediction
from total_head.direct.portable import HEAD, PORTRAIT, topology, weights
from total_head.direct.tissue import correct
from total_head.direct.transfer import BASE, read, read_model

OUT = BASE / "tissue"
SOURCE = BASE / "envelope/relief"


def init():
    global head, faces, lid, policy, model
    head = weights(HEAD, PORTRAIT)
    faces, lid = topology(head)
    policy = read(BASE / "ring_policy/local.json")
    model = {
        fold: read_model(OUT / fold / "anatomy.npz", HEAD)
        for fold in ("six", "without_inspector", "without_sam")
    }


def replay(row):
    name = row["key"]
    dst = OUT / "validation" / (name + ".npz")
    with np.load(SOURCE / "validation" / (name + ".npz"), allow_pickle=False) as z:
        parent = json.loads(z["meta"].item())
        count = parent["ring_policy"]["added"]
        v = z["vertices"]
        if v.shape != (12, 5596 + count, 3):
            raise ValueError("Wrong parent")
        orig = np.concatenate([v[:, :2924], v[:, 2924 + count :]], 1)
        top = z["faces"]
    folder = row["fold"]
    src = head["topology"]["meta"].copy()
    src.update({k: v for k, v in parent.items() if k not in ("parts", "ring_policy")})
    src.update(
        center=[0.0, 0.0, 0.0],
        scale=1.0,
        _uv=head["topology"]["uv"],
        globe_step=head["step"],
    )
    if src["training_credits"] != json.loads(model[folder]["credits"].item()):
        raise ValueError("Incompatible fold")
    # Reject stale parent data before measuring a correction.
    _, reconstructed, original_faces, _ = refine(src, orig, faces, lid, policy)
    if not np.array_equal(reconstructed, v) or not np.array_equal(original_faces, top):
        raise ValueError("Invalid parent lineage")
    save = name.endswith("_front") or name in ("inspector_0", "sam_0")
    if save:
        path = Path(folder) / (name if folder == "six" else "unseen")
        m = read(SOURCE / path / "head.json")
        for k in (
            "stats",
            "status",
            "pose",
            "ring_policy",
            "parts",
            "orientation_outliers_by_control",
        ):
            m.pop(k, None)
        src.update(m)
    solved, details = correct(
        orig, src["parts"], faces, head["reference"], model[folder]
    )
    src.update(details)
    src["changes"] += (
        " Region-aware skin contact projection and local control-frame correction."
    )
    meta, a, t, w = refine(src, solved, faces, lid, policy, 0)
    if not validate_prediction(meta, a[0], t, w, 0, a)[3]:
        raise ValueError("Budget")
    if save:
        export(OUT / path, meta, a[0], t, w, 0, a)
        np.savez_compressed(
            OUT / path / "parent.npz",
            control_vertices=solved,
            faces_local=faces,
            lid=lid,
            uv=head["topology"]["uv"],
        )
    fields = (
        "parts",
        "poses",
        "ring_policy",
        "separation",
        "training_credits",
        "input_credit",
        "input_source",
        "tissue",
        "min_normal_dot",
    )
    np.savez(
        dst,
        meta=json.dumps({k: meta[k] for k in fields if k in meta}),
        vertices=a,
        faces=t,
        lid=w,
    )
    return {
        "key": name,
        "movement": details["tissue"]["max_control_change"],
        "min_normal": details["min_normal_dot"],
        "changed_loops": meta["ring_policy"].get("digest") != row["loops"],
    }


def check(row):
    try:
        return replay(row)
    except (ValueError, OSError, ArithmeticError) as exc:
        return {"key": row["key"], "error": repr(exc)}


if __name__ == "__main__":
    data = read(SOURCE / "audit.json")
    if len({r["key"] for r in data}) != 65:
        raise ValueError("Unexpected inventory")
    (OUT / "validation").mkdir(exist_ok=True)
    data.sort(
        key=lambda r: (
            not (r["key"].endswith("_front") or r["key"] in ("inspector_0", "sam_0"))
        )
    )
    with ProcessPoolExecutor(max_workers=4, initializer=init) as workers:
        results = []
        for item in workers.map(check, data):
            print(item, flush=True)
            results.append(item)
    (OUT / "replay.json").write_text(json.dumps(results, indent=2), encoding="utf8")
    if any("error" in row for row in results):
        raise ValueError("Failed replays")
