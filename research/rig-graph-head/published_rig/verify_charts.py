import argparse
import json
from pathlib import Path
import sys
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure import optical
from motion_audit import stats


def topology(faces):
    v = np.unique(faces[faces >= 0])
    edges = []
    for n in (3, 4):
        f = faces[faces[:, 3] < 0, :3] if n == 3 else faces[faces[:, 3] >= 0]
        edges.append(np.stack([f, np.roll(f, -1, 1)], -1).reshape(-1, 2))
    e, ct = np.unique(
        np.sort(np.concatenate(edges), axis=1), axis=0, return_counts=True
    )
    b = e[ct == 1]
    u, inv = np.unique(b, return_inverse=True)
    count = 0
    if len(b):
        ij = inv.reshape(-1, 2)
        count = connected_components(
            coo_matrix((np.ones(len(ij)), ij.T), shape=(len(u), len(u))),
            directed=False,
            return_labels=False,
        )
    return dict(
        vertices=len(v),
        faces=len(faces),
        euler=len(v) - len(e) + len(faces),
        boundary_edges=len(b),
        boundary_components=int(count),
        nonmanifold_edges=int((ct > 2).sum()),
    )


def verify(d):
    f = d["faces"]
    q = f[:, 3] >= 0
    d["tri"] = np.concatenate([f[:, :3], f[q][:, [0, 2, 3]]])
    d["face_idx"] = np.r_[np.arange(len(f)), np.flatnonzero(q)]
    part = d["part"]
    result = {}
    for name in np.unique(part):
        ix = part == name
        faces = f[ix[f[:, 0]]]
        assert np.all((part[faces.clip(min=0)] == name) | (faces < 0))
        result[str(name)] = topology(faces)
        if name.startswith("eye."):
            j = 0 if name == "eye.1" else 1
            v = d["vertices"][ix]
            delta = d["delta"][ix, j]
            result[str(name)].update(
                blink_displacement_max=float(np.linalg.norm(delta, axis=1).max()),
                blink_z_span_ratio=float(np.ptp((v + delta)[:, 2]) / np.ptp(v[:, 2])),
            )
    vis = []
    for yaw in [0, -35, 35]:
        for j in [0, 1]:
            neutral = optical(d, d["delta"], d["role"], yaw, 0, j)
            samples = []
            for alpha in [0.25, 0.5, 0.75, 1]:
                seen = optical(d, d["delta"], d["role"], yaw, alpha, j)
                samples.append(
                    {
                        "blink": alpha,
                        "pixels": seen.tolist(),
                        "fraction": float(seen[j] / neutral[j]) if neutral[j] else None,
                        "other": float(seen[1 - j] / neutral[1 - j])
                        if neutral[1 - j]
                        else None,
                    }
                )
            vis.append(dict(yaw=yaw, side=j, neutral=neutral.tolist(), frames=samples))
    return dict(parts=result, visibility=vis, motion=stats(d))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("run", type=Path)
    a = p.parse_args()
    out = {}
    for name in [
        "rain-v4",
        "amarillo-blender-chan",
        "gabby-front",
        "gabby-profile",
        "private-witch",
    ]:
        f = a.run / name / "prediction.npz"
        if not f.is_file():
            continue
        d = dict(np.load(f))
        out[name] = verify(d)
        vis = out[name]["visibility"]
        print(name, [v["frames"][-1]["fraction"] for v in vis], flush=True)
        (f.parent / "rig-audit.json").write_text(
            json.dumps(out[name], indent=2, allow_nan=False)
        )
