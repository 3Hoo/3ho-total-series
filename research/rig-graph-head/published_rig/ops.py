import argparse
import hashlib
import os
from pathlib import Path
import sys

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import eigsh
from scipy.linalg import eigh
from threadpoolctl import threadpool_limits
import torch

CACHE = Path(os.environ.get("LOCALAPPDATA", "")) / "3ho-model-cache"
SRC = Path(os.environ.get("DIFFNET_SRC", str(CACHE / "diffusion-net")))
DEPS = Path(os.environ.get("DIFFNET_DEPS", str(CACHE / "diffnet-py312")))
sys.path.insert(0, str(DEPS))
sys.path.insert(0, str(SRC / "src"))
import potpourri3d as pp


def native_operators(vertices, faces):
    orig = np.asarray(vertices, "d")
    fs = np.asarray(faces, "i")
    v, inv = np.unique(orig, axis=0, return_inverse=True)
    size = float(np.ptp(v, axis=0).max() / 2)
    assert size > 0 and np.isfinite(v).all()
    center = (v.min(0) + v.max(0)) / 2
    v = (v - center) / size
    assert (
        fs.ndim == 2
        and fs.shape[1] in (3, 4)
        and fs[:, :3].min() >= 0
        and fs.max() < len(orig)
    )
    tri0 = (
        np.concatenate([fs[:, :3], fs[fs[:, 3] >= 0][:, [0, 2, 3]]])
        if fs.shape[1] == 4
        else fs
    )
    tri = inv[tri0]
    cr = np.cross(v[tri[:, 1]] - v[tri[:, 0]], v[tri[:, 2]] - v[tri[:, 0]])
    good = np.linalg.norm(cr, axis=1) > 1e-12
    tri = tri[good]
    cr = cr[good]
    assert len(tri)
    edges = np.unique(
        np.sort(
            np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1
        ),
        axis=0,
    )
    _, comp = connected_components(
        sp.coo_matrix(
            (np.ones(len(edges)), (edges[:, 0], edges[:, 1])), shape=(len(v), len(v))
        ),
        directed=False,
    )
    norm = np.zeros_like(v)
    area = np.zeros(len(v))
    for j in range(3):
        np.add.at(norm, tri[:, j], cr)
        np.add.at(area, tri[:, j], np.linalg.norm(cr, axis=1) / 6)
    norm /= np.linalg.norm(norm, axis=1, keepdims=True).clip(1e-10)
    degree = np.bincount(edges.ravel(), minlength=len(v))
    feat = np.zeros((len(v), 20), "f")
    blocks = []
    with threadpool_limits(limits=1):
        for c in np.unique(comp):
            ids = np.flatnonzero(comp == c)
            p = v[ids]
            lo = p.min(0)
            hi = p.max(0)
            extent = hi - lo
            mid = (lo + hi) / 2
            local = (p - mid) / extent.clip(0.003)
            f = np.searchsorted(ids, tri[comp[tri[:, 0]] == c])
            N = len(ids)
            k = min(N, 48)
            feat[ids] = np.c_[
                p,
                norm[ids],
                local,
                np.tile(mid, (N, 1)),
                np.tile(extent, (N, 1)),
                np.log1p(degree[ids]) / 3,
                np.sqrt(area[ids]).clip(0, 1),
                np.full(N, np.log1p(area[ids].sum())),
                np.full(N, np.log1p(N) / 10),
                np.linalg.norm(p - mid, axis=1),
            ]
            if not len(f):
                mass = np.ones(N)
                eig = np.zeros(k)
                basis = np.eye(N, k)
            else:
                lap = pp.cotan_laplacian(p, f, denom_eps=1e-10).tocsc()
                mass = pp.vertex_areas(p, f)
                mass += max(1e-14, 1e-8 * mass.mean())
                M = sp.diags(mass)
                lap = (lap + 1e-8 * sp.eye(N)).tocsc()
                if N <= 72:
                    eig, basis = eigh(
                        lap.toarray(),
                        np.diag(mass),
                        subset_by_index=(0, k - 1),
                        check_finite=True,
                    )
                else:
                    eig, basis = eigsh(
                        lap,
                        k=k,
                        M=M,
                        sigma=-1e-8,
                        which="LM",
                        v0=np.random.default_rng(17).normal(size=N),
                    )
                    order = np.argsort(eig)
                    eig, basis = eig[order], basis[:, order]
            assert np.isfinite(basis).all() and np.isfinite(eig).all()
            blocks.append(
                dict(
                    ids=torch.tensor(ids),
                    mass=torch.tensor(mass, dtype=torch.float),
                    eig=torch.tensor(eig.clip(min=0), dtype=torch.float),
                    basis=torch.tensor(basis, dtype=torch.float),
                )
            )
    return dict(
        v=torch.tensor(v, dtype=torch.float),
        features=torch.from_numpy(feat),
        inv=torch.tensor(inv),
        edges=torch.tensor(edges),
        face=torch.tensor(fs.astype("int64")),
        blocks=blocks,
        size=size,
        center=torch.from_numpy(center),
        discarded_operator_triangles=int((~good).sum()),
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("corpus", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    for f in sorted(a.corpus.glob("*/target.npz")):
        with np.load(f) as d:
            o = native_operators(d["vertices"], d["faces"])
            o["native_sha256"] = hashlib.sha256(f.read_bytes()).hexdigest()
        torch.save(o, a.out / (f.parent.name + ".pt"))
        print(
            f.parent.name,
            len(o["v"]),
            len(o["blocks"]),
            o["discarded_operator_triangles"],
            flush=True,
        )


if __name__ == "__main__":
    main()
