"""Check compact inference against the stored PyTorch production calibration predictions."""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from total_head.direct.portable import (
    DINO,
    ENCODER,
    HEAD,
    PORTRAIT,
    decode,
    encode,
    topology,
    weights,
)
from total_head.direct.transfer import BASE, RUN, apply_transfer, read_model


def run(fresh):
    data = BASE / "cross_eval"
    rows = json.loads((RUN / "calibration.json").read_text(encoding="utf8"))["rows"]
    head = weights(HEAD, PORTRAIT)
    faces, lid = topology(head)
    transfer = read_model(RUN / "anatomy.npz", HEAD)
    mean = head["model"]["mean"].reshape(12, -1, 3)
    parts = head["topology"]["meta"]["parts"]
    if fresh:
        encoder = weights(DINO, ENCODER)
    diagnostics = []
    with np.load(data / "original.npz", allow_pickle=False) as z:
        truth = z["vertices"][::3].copy()
        assert np.array_equal(faces, z["faces"])
        np.testing.assert_allclose(lid, z["regions"], atol=1e-6)
    for i, row in enumerate(rows):
        name, view = row["case"], row["view"]
        if view != "front":
            continue
        image = (
            BASE.parents[2]
            / "rig-graph-head/data/paired-native-v1"
            / (name + "-v1")
            / "view-front.png"
        )
        with np.load(data / (name + "_" + view + ".npz"), allow_pickle=False) as z:
            patch = z["patches"]
        controls, action = decode(patch, head)
        np.testing.assert_allclose(controls, truth[i // 3], atol=2.0e-6, rtol=0.0)
        with np.load(RUN / name / "head.npz", allow_pickle=False) as z:
            expected = z["control_vertices"]
        actual, _ = apply_transfer(
            controls, mean, parts, faces, head["reference"], patch, transfer
        )
        error = float(np.abs(actual - expected).max())
        if error > 2.0e-5:
            raise ValueError((name, "cached prediction mismatch", error))
        record = {"name": name, "cached_error": error}
        if fresh:
            x = encode(image, encoder)
            controls, pose = decode(x, head)
            actual, _ = apply_transfer(
                controls, mean, parts, faces, head["reference"], x, transfer
            )
            error = float(np.abs(actual - expected).max())
            if error > 2.0e-5 or pose != action:
                raise ValueError((name, "Fresh prediction mismatch", error))
            left, right = x.astype(np.float32), patch.astype(np.float32)
            cosine = (left * right).sum(0) / (
                np.linalg.norm(left, axis=0) * np.linalg.norm(right, axis=0)
            ).clip(1e-9)
            record.update(
                live_error=error,
                action_match=pose == action,
                mean_patch_cosine=float(cosine.clip(-1.0, 1.0).mean()),
            )
            del left, right, x, cosine
        del actual, controls, patch, expected
        diagnostics.append(record)
        print(record, flush=True)
    if len(diagnostics) != 5:
        raise ValueError("Missing comparison inputs")
    path = RUN / ("portable_live.json" if fresh else "portable_cached.json")
    path.write_text(json.dumps(diagnostics, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fresh", action="store_true")
    run(parser.parse_args().fresh)
