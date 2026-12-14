import argparse
import json
from pathlib import Path
import sys
import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure import read, optical

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "native_gen"))
from evaluate import audit
from surface_metrics import compare_surface


def sample_slot(raw, n=16384):
    rng = np.random.default_rng(3090)
    arrays = []
    areas = []
    for k in sorted(t for t in raw if t.endswith("_vertices")):
        v = raw[k]
        f = raw[k.replace("_vertices", "_faces")]
        t = v[f]
        a = np.linalg.norm(
            np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1
        ).astype("d")
        arrays.append((v, f, a))
        areas.append(a.sum())
    lo = np.min([v.min(0) for v, _, _ in arrays], 0)
    hi = np.max([v.max(0) for v, _, _ in arrays], 0)
    center = (lo + hi) / 2
    scale = np.max(hi - lo) / 2
    which = rng.choice(len(areas), n, p=areas / np.sum(areas))
    pts = []
    for i, (v, f, a) in enumerate(arrays):
        count = (which == i).sum()
        tri = v[f[rng.choice(len(f), count, p=a / a.sum())]]
        r = np.sqrt(rng.random(count))
        s = r * rng.random(count)
        p = (
            tri[:, 0] * (1 - r[:, None])
            + tri[:, 1] * (r - s)[:, None]
            + tri[:, 2] * s[:, None]
        )
        p = (p - center) / scale
        pts.append(np.stack([p[:, 0], -p[:, 2], p[:, 1]], -1))
    return np.concatenate(pts)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("corpus", type=Path)
    p.add_argument("case")
    p.add_argument("field", type=Path)
    p.add_argument("parts", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    gt = read(a.corpus / a.case)
    pred = dict(np.load(a.field))
    r = audit(pred)
    field = compare_surface(pred, gt)
    from surface_metrics import surface_samples

    y = surface_samples(gt)[0]
    x = sample_slot(dict(np.load(a.parts)))
    pc = float((cKDTree(x).query(y)[0].mean() + cKDTree(y).query(x)[0].mean()) / 2)
    f = pred["faces"]
    q = f[:, 3] >= 0
    pred["tri"] = np.concatenate([f[:, :3], f[q][:, [0, 2, 3]]])
    pred["face_idx"] = np.r_[np.arange(len(f)), np.flatnonzero(q)]
    blinks = []
    for deg in [0, -35, 35]:
        for j in [0, 1]:
            for src, d in [("native", gt), ("field", pred)]:
                op = optical(d, d["delta"], d["role"], deg, 0, j)
                cl = optical(d, d["delta"], d["role"], deg, 1, j)
                blinks.append(
                    dict(
                        source=src,
                        yaw=deg,
                        channel=j,
                        opened=op.tolist(),
                        closed=cl.tolist(),
                        fraction=float(cl[j] / op[j]) if op[j] else None,
                        other_fraction=float(cl[1 - j] / op[1 - j])
                        if op[1 - j]
                        else None,
                    )
                )
    report = dict(
        case=a.case,
        original_partcrafter_distance=pc,
        partfield=field,
        audit=r,
        blink=blinks,
        scope="16,384 surface samples per mesh; PC output coordinates reoriented (x,-z,y), independently bbox-normalized; semantics not assigned to arbitrary PC slots. Field already in canonical target units, no ICP. Geometric visibility only.",
    )
    a.out.write_text(json.dumps(report, indent=2))
    print(json.dumps(report)[:1700])


if __name__ == "__main__":
    main()
