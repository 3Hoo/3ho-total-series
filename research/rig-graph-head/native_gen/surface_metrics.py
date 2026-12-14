import numpy as np
from scipy.spatial import cKDTree


def surface_samples(p, count=16384):
    f = p["faces"]
    v = p["vertices"]
    quads = f[:, 3] >= 0
    ts = np.concatenate([f[:, :3], f[quads][:, [0, 2, 3]]])
    role = np.r_[p["role"], p["role"][quads]]
    tri = v[ts]
    areas = np.linalg.norm(
        np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1
    )
    total = areas.sum(dtype=np.float64)
    if total <= 0:
        return None
    prob = areas.astype("d") / total
    rng = np.random.default_rng(3090)
    idx = rng.choice(len(ts), count, p=prob / prob.sum())
    r = rng.random((count, 2))
    a = np.sqrt(r[:, 0])
    b = a * (1 - r[:, 1])
    c = a * r[:, 1]
    pts = (
        tri[idx, 0] * (1 - a[:, None])
        + tri[idx, 1] * b[:, None]
        + tri[idx, 2] * c[:, None]
    )
    return pts, role[idx]


def compare_surface(p, t):
    a = surface_samples(p)
    b = surface_samples(t)
    if a is None or b is None:
        return dict(surface_distance=None, role_surface_macro_f1=0.0)
    x, rx = a
    y, ry = b
    dp, _ = cKDTree(y).query(x)
    dt, j = cKDTree(x).query(y)
    pred = rx[j]
    labels = np.union1d(pred, ry)
    f = []
    for k in labels:
        correct = np.sum((pred == k) & (ry == k))
        f.append(2 * correct / (np.sum(pred == k) + np.sum(ry == k)))
    return dict(
        surface_distance=float((dp.mean() + dt.mean()) / 2),
        role_surface_macro_f1=float(np.mean(f)),
    )
