import argparse
from pathlib import Path
import sys
import numpy as np
import open3d as o3d

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure import read

ROLE_TO_PART = np.array([0, 1, 1, 2, 3, 4, 5])


def make(case, pack, out):
    d = read(case)
    v = d["vertices"]
    t = d["tri"]
    v[t]
    lab = d["role"][d["face_idx"]]
    part = ROLE_TO_PART[lab]
    p = dict(np.load(pack / "queries.npz"))
    surf = p["surf"]
    q = p["xyz"]
    field = p["field"].astype("f")
    sn = np.zeros_like(surf)
    for k in np.unique(part):
        fs = t[part == k]
        cr = np.cross(v[fs[:, 1]] - v[fs[:, 0]], v[fs[:, 2]] - v[fs[:, 0]])
        good = np.linalg.norm(cr, axis=1) > 1e-11
        fs = fs[good]
        cr = cr[good]
        vn = np.zeros_like(v)
        if np.sum(v[fs[:, 0]] * cr) < 0:
            cr = -cr
        for j in range(3):
            np.add.at(vn, fs[:, j], cr)
        vn /= np.linalg.norm(vn, axis=1, keepdims=True).clip(1e-10)
        scene = o3d.t.geometry.RaycastingScene(nthreads=4)
        scene.add_triangles(o3d.core.Tensor(v), o3d.core.Tensor(fs.astype("uint32")))

        def closest(x):
            z = scene.compute_closest_points(
                o3d.core.Tensor(np.ascontiguousarray(x, "f")), nthreads=4
            )
            idx = z["primitive_ids"].numpy()
            uv = z["primitive_uvs"].numpy()
            bc = np.c_[1 - uv.sum(1), uv]
            normal = np.einsum("nk,nkc->nc", bc, vn[fs[idx]])
            normal /= np.linalg.norm(normal, axis=1, keepdims=True).clip(1e-10)
            return z["points"].numpy(), normal

        idx = np.flatnonzero(ROLE_TO_PART[p["role"]] == k)
        _, sn[idx] = closest(surf[idx])
        if k not in (0, 1):
            continue
        pt, n = closest(q)
        diff = q - pt
        dist = np.linalg.norm(diff, axis=1)
        sign = -np.sign(np.sum(diff * n, axis=1))
        use = dist < 0.060
        field[use, k] = sign[use] * dist[use]
    out.mkdir(parents=True, exist_ok=False)
    np.savez_compressed(
        out / "normals.npz", field=field.astype("f2"), norm=sn.astype("f2")
    )
    print(case.name, len(q), len(sn), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("corpus", type=Path)
    ap.add_argument("pack", type=Path)
    ap.add_argument("out", type=Path)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    for f in a.corpus.glob("*/target.npz"):
        make(f.parent, a.pack / f.parent.name, a.out / f.parent.name)
