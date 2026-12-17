"""Recover visible eye masks from the original production meshes and the emitted controls."""

from functools import lru_cache

import numpy as np
from scipy.ndimage import label

from .transfer import BASE, read


def tri(q):
    if q.shape[1] == 3:
        return q
    return np.vstack([q[:, :3], q[q[:, 3] >= 0][:, [0, 2, 3]]])


def parts(v, f, layout):
    i = j = 0
    t = {}
    for k, n, c in layout:
        t[k] = tri(f[j : j + c]) + i
        i += n
        j += c
    return v, t


@lru_cache(maxsize=6)
def topology(name):
    p = BASE / name
    with np.load(p / ("topology.npz" if name == "vincent" else "pack.npz")) as z:
        return z["faces"]


def native(name, index):
    if name in ("inspector", "sam"):
        p = BASE / "diverse" / name
        meta = read(p / "native.json")
        layout = [
            [k, *q[2:]]
            for k, q in zip(
                ["Skin", "Eye.L", "Eye.R", "Brow.L", "Brow.R"],
                meta["parts"][:5],
                strict=True,
            )
        ]
        with np.load(p / "native.npz") as z:
            return parts(z["v"], z["f"], layout)
    p = BASE / name
    src = p / "pack.npz"
    if name == "gabby_mid":
        src = BASE / "identity_clean" / f"frame_{2 * index:04d}.npz"
    if name == "vincent":
        src = p / "controls" / f"rig_{index:03d}.npz"
    with np.load(src) as z:
        return parts(z["vertices"][0], topology(name), read(p / "source.json")["parts"])


def depth(pixels, tri, size):
    """Nearest projected sample on both sides of every selected triangle."""
    result = np.full((size, size), -np.inf)
    for start in range(0, len(tri), 256):
        q = pixels[tri[start : start + 256]]
        a, b, c = q.transpose(1, 0, 2)
        d, e = b - a, c - a
        det = d[:, 0] * e[:, 1] - d[:, 1] * e[:, 0]
        low = np.floor(q[:, :, :2].min(1)).astype(int).clip(0, size)
        high = np.ceil(q[:, :, :2].max(1)).astype(int).clip(0, size)
        w, h = (high - low).T
        count = np.where(abs(det) > 1.0e-10, w * h, 0)
        k = np.repeat(np.arange(len(q)), count)
        if not len(k):
            continue
        index = np.arange(len(k)) - (np.cumsum(count) - count)[k]
        i, j = low[k, 0] + index % w[k], low[k, 1] + index // w[k]
        dx = i + 0.5 - a[k, 0]
        dy = j + 0.5 - a[k, 1]
        u = (dx * e[k, 1] - dy * e[k, 0]) / det[k]
        v = (dy * d[k, 0] - dx * d[k, 1]) / det[k]
        keep = (u >= 0) & (v >= 0) & (u + v <= 1)
        z = a[k, 2] + u * d[k, 2] + v * e[k, 2]
        np.maximum.at(result, (j[keep], i[keep]), z[keep])
    return result


def mask(v, t, res=768, lashes=True, portable=False):
    if portable:
        raster = depth
    else:
        from .audit_envelope import raster
    px = (
        np.stack([1 + v[:, 0], 1 - v[:, 2], -v[:, 1]], axis=1).astype(float) * res * 0.5
    )

    def plane(names):
        q = [q for k, q in t.items() if k.split(".")[0] in names and len(q)]
        return raster(px, np.vstack(q), res)

    skin = plane({"Skin", "Lash"} if lashes else {"Skin"})
    surf = plane({"Eye", "Iris", "Highlight"})
    active = surf > skin
    regions, _n = label(active)
    counts = np.bincount(regions.ravel())
    keep = np.zeros_like(active)
    for side in (slice(0, res // 2), slice(res // 2, res)):
        ids = np.unique(regions[:, side])
        ids = ids[ids != 0]
        if not len(ids):
            raise ValueError("Missing eye")
        k = ids[counts[ids].argmax()]
        keep[:, side] = regions[:, side] == k
    return keep


def report(a):
    res = len(a)
    m = a[:, : res // 2][:, ::-1] | a[:, res // 2 :]
    z, x = np.where(m)
    cx = x.mean() + 0.5
    w = np.ptp(x) + 1
    h = np.ptp(z) + 1
    slope = -np.polyfit(x, z, 1)[0]
    return np.array(
        [w / (2 * cx), h / (2 * cx), h / w, slope, m.sum() / (w * h), cx / res]
    )
