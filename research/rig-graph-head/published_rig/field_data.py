"""Surface supervision for the conditional occupancy decoder, not mesh templates at inference."""

import argparse
import sys
from pathlib import Path
import numpy as np
import open3d as o3d

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure import read

PARTS = ("skin", "eye", "brow", "lash", "oral", "other")
ROLE_TO_PART = np.array([0, 1, 1, 2, 3, 4, 5])
BAND = 0.025


def sample_case(folder, out, seed):
    rng = np.random.default_rng(seed)
    d = read(folder)
    v = d["vertices"]
    tri = d["tri"]
    labels = d["role"][d["face_idx"]]
    t = v[tri]
    a = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    tris = []
    barys = []
    q = [rng.uniform(-1.16, 1.16, (45000, 3))]
    for role in np.unique(labels):
        ix = np.flatnonzero((labels == role) & (a > 1e-10))
        if not len(ix):
            continue
        take = rng.choice(
            ix,
            28672,
            replace=True,
            p=(a[ix] / a[ix].astype("d").sum()).astype("d")
            / np.sum(a[ix] / a[ix].astype("d").sum(), dtype="d"),
        )
        r = np.sqrt(rng.random(len(take)))
        u = r * rng.random(len(take))
        bc = np.stack([1 - r, u, r - u], 1)
        x = np.einsum("nk,nkd->nd", bc, t[take])
        tris.append(take)
        barys.append(bc)
        q.extend(
            [
                x
                + rng.normal(size=x.shape)
                * rng.choice([0.006, 0.018, 0.045, 0.13], (len(take), 1)),
                x + rng.normal(size=x.shape) * 0.032,
            ]
        )
    ids = np.concatenate(tris)
    bc = np.concatenate(barys)
    q = np.concatenate(q).astype("f")
    dq = o3d.core.Tensor(q)
    field = np.zeros((len(q), 6), "f")
    for p in range(6):
        sel = tri[(ROLE_TO_PART[labels] == p) & (a > 1e-10)]
        if not len(sel):
            field[:, p] = -0.15
            continue
        scene = o3d.t.geometry.RaycastingScene(nthreads=4)
        scene.add_triangles(
            o3d.core.Tensor(v.astype("f")), o3d.core.Tensor(sel.astype("uint32"))
        )
        dist = scene.compute_distance(dq, nthreads=4).numpy()
        if p in (0, 1):
            inside = scene.compute_occupancy(dq, nthreads=4, nsamples=5).numpy() > 0.5
            field[:, p] = np.where(inside, dist, -dist)
        else:
            field[:, p] = 0.014 - dist
    inds = tri[ids]
    surf = np.einsum("nk,nkj->nj", bc, v[inds])
    delta = np.einsum("nk,nkcj->ncj", bc, d["delta"][inds])
    mask = (d["mask"][inds] | (bc < 0.0001)[:, :, None]).all(1)
    out.mkdir(parents=True)
    np.savez_compressed(
        out / "queries.npz",
        xyz=q,
        field=np.clip(field, -0.15, 0.15).astype("f2"),
        surf=surf.astype("f"),
        role=labels[ids].astype("u1"),
        delta=delta.astype("f2"),
        mask=mask,
    )
    print(folder.name, len(q), len(surf), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("corpus", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    for i, path in enumerate(sorted(a.corpus.glob("*/target.npz"))):
        sample_case(path.parent, a.out / path.parent.name, 947 + i)
