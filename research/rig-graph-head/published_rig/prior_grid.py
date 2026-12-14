import argparse
from pathlib import Path
import numpy as np
from scipy.ndimage import distance_transform_edt, gaussian_filter
import open3d as o3d

LIMIT = 1.16


def parity(scene, axis, res):
    coords = np.linspace(-LIMIT, LIMIT, res, dtype="f")
    h = float(coords[1] - coords[0])
    u, b = np.meshgrid(coords, coords, indexing="ij")
    ray = np.zeros((res * res, 6), "f")
    other = [a for a in range(3) if a != axis]
    ray[:, axis] = -2
    ray[:, axis + 3] = 1
    ray[:, other[0]] = u.ravel() + h * 0.0067
    ray[:, other[1]] = b.ravel() + h * 0.0031
    hits = scene.list_intersections(o3d.core.Tensor(ray), nthreads=5)
    ids = hits["ray_ids"].numpy().astype("i8")
    ix = np.ceil((hits["t_hit"].numpy() - 2 + LIMIT) / h).astype("i8").clip(0, res)
    changes = np.bincount(
        ids * (res + 1) + ix, minlength=res * res * (res + 1)
    ).reshape(res, res, res + 1)
    val = changes[:, :, :res].cumsum(2) % 2
    return val.transpose(tuple((other + [axis]).index(k) for k in range(3)))


def sdf(inside, h):
    if not inside.any():
        return np.full(inside.shape, -0.35, "f")
    val = (
        np.where(
            inside,
            distance_transform_edt(inside) - 0.5,
            0.5 - distance_transform_edt(~inside),
        )
        * h
    )
    return gaussian_filter(val.astype("f"), 0.55).clip(-0.35, 0.35)


def volume(src, dst, res=104):
    assert not dst.exists()
    d = dict(np.load(src, allow_pickle=False))
    keys = sorted(k for k in d if k.endswith("_vertices"))
    assert len(keys) == 4
    lo = np.min([d[k].min(0) for k in keys], 0)
    hi = np.max([d[k].max(0) for k in keys], 0)
    scale = (hi - lo).max() / 2
    c = (hi + lo) / 2
    occ = []
    sg = []
    h = 2 * LIMIT / (res - 1)
    for k in keys:
        v = (d[k] - c) / scale
        v = np.ascontiguousarray(np.stack([v[:, 0], -v[:, 2], v[:, 1]], axis=1), "f")
        f = d[k.replace("_vertices", "_faces")].astype("uint32")
        s = o3d.t.geometry.RaycastingScene(nthreads=5)
        s.add_triangles(o3d.core.Tensor(v), o3d.core.Tensor(f))
        inside = sum(parity(s, a, res) for a in range(3)) >= 2
        occ.append(inside)
        sg.append(sdf(inside, h))
    field = np.stack(sg)
    ordered = np.sort(field, axis=0)
    u = sdf(np.logical_or.reduce(occ), h)
    features = np.stack(
        [u, ordered[-1], ordered[-2], np.min(np.abs(field), axis=0)], axis=0
    )
    dst.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(dst, prior=features.astype("f2"), bounds=np.float32(LIMIT))
    print(src.parent.name, "grid", res, "volumes", [s.sum() for s in occ], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    volume(a.source, a.out)
