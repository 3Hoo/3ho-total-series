import argparse
import json
from pathlib import Path
import sys
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure import read


def stats(d):
    f = d["faces"]
    tri = np.concatenate([f[:, :3], f[f[:, 3] >= 0][:, [0, 2, 3]]])
    label = np.r_[d["role"], d["role"][f[:, 3] >= 0]]
    v = d["vertices"]
    a = v[tri]
    cr = np.cross(a[:, 1] - a[:, 0], a[:, 2] - a[:, 0])
    area = np.linalg.norm(cr, axis=1)
    ok = area > 1e-9
    out = []
    for j in range(10):
        mov = d["delta"][:, j]
        b = (v + mov)[tri]
        nr = np.cross(b[:, 1] - b[:, 0], b[:, 2] - b[:, 0])
        ar = np.linalg.norm(nr, axis=1)
        active = (np.max(np.linalg.norm(mov[tri], axis=2), axis=1) > 0.001) & ok
        ix = np.unique(tri[label == 2])
        out.append(
            dict(
                channel=j,
                active_triangle_count=int(active.sum()),
                active_normals_over_90deg=int(
                    ((np.sum(cr * nr, axis=1) < 0) & active).sum()
                ),
                active_area_under_10pct=int(((ar < 0.1 * area) & active).sum()),
                area_weighted_over90_fraction=float(
                    area[(np.sum(cr * nr, axis=1) < 0) & active].sum()
                    / max(1e-20, area[active].sum())
                ),
                iris_mean_displacement=mov[ix].mean(0).tolist() if len(ix) else None,
            )
        )
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("corpus", type=Path)
    p.add_argument("run", type=Path)
    a = p.parse_args()
    out = {}
    for name in ("rain-v4", "amarillo-blender-chan"):
        d = read(a.corpus / name)
        s = dict(np.load(a.run / name / "prediction.npz"))
        out[name] = {
            "native_known_channels": d["mask"].any(0).tolist(),
            "native": stats(d),
            "generated": stats(s),
        }
    (a.run / "motion-audit.json").write_text(json.dumps(out, indent=2))
