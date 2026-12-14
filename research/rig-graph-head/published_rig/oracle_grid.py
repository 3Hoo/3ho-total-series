"""A diagnostic on approved source surfaces. Never an inference result or a deliverable mesh."""

import argparse
import json
from pathlib import Path
import sys
import numpy as np
import open3d as o3d
from skimage.measure import marching_cubes

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure import read, optical

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "native_gen"))
from surface_metrics import compare_surface


def oracle(d, res):
    v = d["vertices"]
    tri = d["tri"]
    roles = d["role"][d["face_idx"]]
    parts = np.array([0, 1, 1, 2, 3, 4, 5])[roles]
    axis = np.linspace(-1.1, 1.1, res, dtype="f")
    h = 2.2 / (res - 1)
    vs = []
    fs = []
    rs = []
    ds = []
    offset = 0
    for p in np.unique(parts):
        sel = parts == p
        f = tri[sel]
        vr = v[f]
        norm = np.cross(vr[:, 1] - vr[:, 0], vr[:, 2] - vr[:, 0])
        good = np.linalg.norm(norm, axis=1) > 1e-11
        f = f[good]
        norm = norm[good]
        lab = roles[sel][good]
        if np.sum(v[f[:, 0]] * norm) < 0:
            norm = -norm
        vn = np.zeros_like(v)
        for j in range(3):
            np.add.at(vn, f[:, j], norm)
        vn /= np.linalg.norm(vn, axis=1, keepdims=True).clip(1e-12)
        scene = o3d.t.geometry.RaycastingScene(nthreads=4)
        scene.add_triangles(o3d.core.Tensor(v), o3d.core.Tensor(f.astype("uint32")))
        bb = v[f].reshape(-1, 3)
        lo = np.maximum(0, np.searchsorted(axis, bb.min(0) - 0.08) - 1)
        hi = np.minimum(res, np.searchsorted(axis, bb.max(0) + 0.08) + 1)
        q = np.stack(
            np.meshgrid(*[axis[l:u] for l, u in zip(lo, hi)], indexing="ij"), -1
        ).reshape(-1, 3)
        x = o3d.core.Tensor(q)
        z = scene.compute_closest_points(x, nthreads=4)
        i = z["primitive_ids"].numpy()
        uv = z["primitive_uvs"].numpy()
        bc = np.c_[1 - uv.sum(1), uv]
        dif = q - z["points"].numpy()
        dist = np.linalg.norm(dif, axis=1)
        if p in [0, 1]:
            inside = scene.compute_occupancy(x, nthreads=4, nsamples=5).numpy() > 0.5
            field = np.where(inside, dist, -dist)
            n = np.einsum("nk,nkj->nj", bc, vn[f[i]])
            use = dist < 0.06
            field[use] = (-np.sign((n * dif).sum(1)) * dist)[use]
        else:
            field = 0.014 - dist
        if field.max() <= 0:
            continue
        pts, ff, _, _ = marching_cubes(
            np.pad(field.reshape(hi - lo), 1, constant_values=-0.15),
            0,
            spacing=(h, h, h),
            allow_degenerate=False,
        )
        pts = (pts + (lo - 1) * h - 1.1).astype("f")
        near = scene.compute_closest_points(o3d.core.Tensor(pts), nthreads=4)
        idx = near["primitive_ids"].numpy()
        uv = near["primitive_uvs"].numpy()
        w = np.c_[1 - uv.sum(1), uv]
        delta = np.einsum("nk,nkcj->ncj", w, d["delta"][f[idx]])
        fi = scene.compute_closest_points(o3d.core.Tensor(pts[ff].mean(1)), nthreads=4)[
            "primitive_ids"
        ].numpy()
        vs.append(pts)
        fs.append(ff + offset)
        ds.append(delta)
        rs.append(lab[fi])
        offset += len(pts)
    f = np.concatenate(fs)
    return dict(
        vertices=np.concatenate(vs),
        faces=np.c_[f, -np.ones(len(f), "i")],
        role=np.concatenate(rs),
        delta=np.concatenate(ds),
        tri=f,
        face_idx=np.arange(len(f)),
    )


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("corpus", type=Path)
    a.add_argument("out", type=Path)
    a.add_argument("--resolution", type=int, default=112)
    args = a.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    for name in ("amarillo-blender-chan", "rain-v4"):
        gt = read(args.corpus / name)
        d = oracle(gt, args.resolution)
        m = compare_surface(d, gt)
        coverage = []
        for deg in (0, 35, -35):
            for j in (0, 1):
                base = optical(d, d["delta"], d["role"], deg, 0, j)
                cl = optical(d, d["delta"], d["role"], deg, 1, j)
                coverage.append(
                    dict(
                        yaw=deg,
                        channel=j,
                        rest=base.tolist(),
                        closed=cl.tolist(),
                        closed_fraction=float(cl[j] / max(1, base[j])),
                    )
                )
        r = dict(
            case=name,
            scope="oracle: artist surface + native authored deltas, representation diagnostic, no image generalization claim",
            resolution=args.resolution,
            **m,
            coverage=coverage,
        )
        (args.out / (name + ".json")).write_text(json.dumps(r, indent=2))
        print(name, m, coverage[0], flush=True)
