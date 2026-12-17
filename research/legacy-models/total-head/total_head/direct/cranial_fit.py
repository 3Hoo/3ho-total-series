"""Train the posterior scalp from paired Gabby captures, preserve the original Komachi neck."""

import hashlib
import json

import numpy as np
from scipy.spatial import cKDTree

from .portable import ENCODER
from .transfer import BASE, fit, pool, read

OUT = BASE / "cranial"


def boundaries(faces):
    work = set()
    for face in faces:
        v = face[face >= 0]
        for a, b in zip(v, np.roll(v, -1), strict=True):
            if (b, a) in work:
                work.remove((b, a))
            elif (a, b) in work:
                raise ValueError("Inconsistent orientation")
            else:
                work.add((a, b))
    links = dict(work)
    if len(links) != len(work):
        raise ValueError("Branched rim")
    result = []
    while links:
        k = min(links)
        ring = []
        while k in links:
            ring.append(k)
            k = links.pop(k)
        if k != ring[0]:
            raise ValueError("Broken boundary")
        result.append(np.array(ring, dtype=np.int64))
    return sorted(result, key=lambda a: -len(a))


def neck(src, m, v, loop):
    from .komachi import pair_faces, verify_split

    # Only extract the three contiguous native quad rows below the neck seam.
    mesh = src.j["meshes"][18]
    if mesh["name"] != "body.003_skin_0":
        raise ValueError("Unexpected body part")
    p = mesh["primitives"][0]
    x = src.accessor(p["attributes"]["POSITION"])[:, [0, 2, 1]]
    x[:, 1] *= -1
    x = (x - m["center"]) / m["scale"]
    t = src.accessor(p["indices"]).reshape(-1, 3)
    tex = src.accessor(p["attributes"]["TEXCOORD_0"])[t]
    x, inv = np.unique(x, axis=0, return_inverse=True)
    t = inv.ravel()[t]
    q, c = pair_faces(x, t, tex)
    verify_split(t, tex, q, c)
    d, ids = cKDTree(x).query(v[loop])
    if d.max() > 2e-6 or len(np.unique(ids)) != 32:
        raise ValueError("Wrong cervical cut")
    rings = [ids]
    # Match every next ring along the two transverse edges of each face.
    chosen = []
    for j in range(3):
        row = rings[-1]
        sel = np.flatnonzero(
            (np.isin(q, row).sum(1) >= 2) & ~np.isin(np.arange(len(q)), chosen)
        )
        if len(sel) != 32 or (q[sel] < 0).any():
            raise ValueError("Incomplete neck row")
        right = {}
        for face in q[sel]:
            for i, a in enumerate(face):
                if a in row:
                    for b in (face[i - 1], face[(i + 1) % 4]):
                        if b not in row and right.setdefault(a, b) != b:
                            raise ValueError("Pole at neck seam")
        rings.append(np.array([right[i] for i in row]))
        chosen.extend(sel.tolist())
    r = np.stack(rings)
    if len(np.unique(r)) != 128:
        raise ValueError("Overlapping rings")
    index = {int(a): i for i, a in enumerate(r.ravel())}
    faces = np.array([[index[int(i)] for i in face] for face in q[chosen]])
    uv = c[chosen].astype(np.float64)
    uv[:, :, 1] = 1 - uv[:, :, 1]
    uv -= uv.min((0, 1))
    uv *= 0.91 / uv.max()
    uv += [1.045, 0.03]
    return x[r], faces, uv


def chart(rim, rows=4):
    # The rim order determines both collar flow and the four valence-three poles.
    # This is a connectivity and parameter-domain chart only.
    if len(rim) != 56:
        raise ValueError("Unrecognized scalp contour")
    perimeter = 56
    faces = []
    for r in range(rows):
        for i in range(perimeter):
            a = r * perimeter + i
            b = r * perimeter + (i + 1) % perimeter
            faces.append([b, a, a + perimeter, b + perimeter])
    # Stitch the last row to a regular quad flow between the four poles.
    grid = np.empty((15, 15), dtype=np.int64)
    edge = np.arange(56) + 56 * rows
    grid[0, :] = edge[7:22]
    grid[:, -1] = edge[21:36]
    grid[-1, ::-1] = edge[35:50]
    grid[::-1, 0] = edge[np.arange(49, 64) % 56]
    n = 56 * (rows + 1)
    grid[1:-1, 1:-1] = np.arange(n, n + 169).reshape(13, 13)
    for i in range(14):
        for j in range(14):
            faces.append(
                [grid[i, j], grid[i + 1, j], grid[i + 1, j + 1], grid[i, j + 1]]
            )
    faces = np.array(faces)
    if not np.array_equal(boundaries(faces)[0], np.r_[0, 55:0:-1]):
        raise ValueError("Patch orientation")
    graph = np.zeros((faces.max() + 1,) * 2)
    graph[faces, np.roll(faces, 1, axis=1)] = 1
    graph = np.maximum(graph, graph.T)
    lap = np.diag(graph.sum(1)) - graph
    w = np.linalg.solve(lap[56:, 56:], -lap[56:, :56])
    B = np.vstack([np.eye(56), w])
    angles = np.arange(56) * 2 * np.pi / 56
    xy = B @ np.column_stack([np.cos(angles), np.sin(angles)])
    tex = xy.copy()
    tex[:, 1] *= -1
    tex = tex * 0.34 + [1.50, 0.635]
    return B, faces, tex[faces], xy


def locations(g, h, rim, B, xy):
    # Register the 56 contour rays and their interior field to the actual
    # production skin. Retain barycentric coordinates, not a fitted primitive.

    origin = np.array([0.0, 0.075, 0.04])
    dv = (rim - [0.0, 0.25, 0.20]) / [1.13, 1.45, 1.45]
    # Stay posterior to the authored ear insertions.
    dv[:, 1] += 0.285 * np.exp(
        -(((abs(dv[:, 0]) - 0.75) / 0.18) ** 2) - ((dv[:, 2] + 0.06) / 0.23) ** 2
    )
    dv /= np.linalg.norm(dv, axis=1, keepdims=True)
    rays = B @ dv + (1.0 - (xy**2).sum(1, keepdims=True)) * np.array([0.0, 0.7, 0.52])
    rays /= np.linalg.norm(rays, axis=1, keepdims=True)
    tri = np.vstack([h[:, :3], h[:, [0, 2, 3]]])
    a, b, c = g[tri].transpose(1, 0, 2)
    e1, e2 = b - a, c - a
    normal = np.cross(e1, e2)
    near = origin - a
    num = (normal * (-near)).sum(1)
    # Intersect the rays with the nearest original triangle in the outward direction.
    rows = []
    weights = []
    for direction in rays:
        den = normal @ direction
        t = num / np.where(abs(den) > 1e-10, den, np.inf)
        displacement = near + t[:, None] * direction
        u = (np.cross(displacement, e2) * normal).sum(1) / (normal * normal).sum(1)
        v = (np.cross(e1, displacement) * normal).sum(1) / (normal * normal).sum(1)
        legal = (u >= -1e-7) & (v >= -1e-7) & (u + v <= 1 + 1e-7) & (t > 0.01)
        j = np.argmin(np.where(legal, t, np.inf))
        if not legal[j] or den[j] <= 0:
            raise ValueError("Missing production correspondence")
        rows.append(tri[j])
        weights.append([1 - u[j] - v[j], u[j], v[j]])
    return np.array(rows), np.array(weights)


def measured(data, ids, bary):
    return np.einsum("ij,ijk->ik", bary, data[ids])


def samples():
    root = BASE / "identity_clean"
    doc = read(root / "capture.json")
    source = read(BASE / "gabby_mid/source.json")
    if (
        doc["source"] != source["source_sha256"]
        or doc["parts"] != source["parts"]
        or doc["count"] != 256
    ):
        raise ValueError("Unreviewed capture")
    images = []
    controls = []
    labels = []
    for i in range(256):
        name = f"frame_{i:04d}"
        with np.load(root / "patches" / (name + ".npz"), allow_pickle=False) as z:
            if (
                z["encoder"].item() != ENCODER
                or z["sha"].item()
                != hashlib.sha256((root / (name + ".png")).read_bytes()).hexdigest()
            ):
                raise ValueError("Unmatched descriptor")
            images.append(pool(z["patches"]))
        with np.load(root / (name + ".npz"), allow_pickle=False) as z:
            controls.append(z["vertices"][0, :2818])
            labels.append(z["settings"])
    y = np.stack(labels)
    if len(np.unique(y, axis=0)) != 128 or not np.array_equal(y[::2], y[1::2]):
        raise ValueError("Split leakage")
    return np.stack(images), np.stack(controls)


def train():
    from .artist import ArtistSource
    from .data import validate_sources
    from .komachi import CODE

    src = ArtistSource(CODE)
    head = read(BASE / "komachi/source.json")
    validate_sources([head, read(BASE / "gabby_mid/source.json")])
    with np.load(BASE / "anime_rig/rig.npz", allow_pickle=False) as z:
        v = z["controls"][0, :2358]
        f = z["faces"][:2392]
    hair, ring, *_ = boundaries(f)
    if list(map(len, boundaries(f))) != [56, 32, 28, 28]:
        raise ValueError("Unexpected skin rims")
    cervical, nfaces, nuv = neck(src, head, v, ring)
    B, patch, tex, xy = chart(v[hair])
    with np.load(BASE / "gabby_mid/pack.npz", allow_pickle=False) as z:
        g = z["vertices"][0, :2818].astype(float)
        h = z["faces"][:2816]
    ids, bary = locations(g, h, v[hair], B, xy)
    x, data = samples()
    y = np.stack([measured(d, ids, bary) for d in data])
    # The two views of the same rig setting share a training partition.
    center = y[:192].mean(0)
    residual = (y - center).reshape(len(y), -1)
    _, s, V = np.linalg.svd(residual[:192:2], full_matrices=False)
    V = V[:12]
    code = residual @ V.T
    results = []
    for penalty in (0.001, 0.01, 0.1, 1.0, 10.0):
        matrix, bias = fit(x[:192], code[:192], np.ones(192), penalty)
        fitted = center + ((x @ matrix + bias) @ V).reshape(y.shape)
        dev = np.linalg.norm(fitted[192:224] - y[192:224], axis=-1).mean()
        results.append((dev, penalty, matrix, bias))
    dev, penalty, matrix, bias = min(results, key=lambda z: z[0])
    prediction = (x @ matrix + bias).clip(code[:192].min(0), code[:192].max(0))
    guess = center + (prediction @ V).reshape(y.shape)

    def score(points):
        return [
            float(np.mean(np.linalg.norm((points - y)[lo:hi, 56:], axis=2)) / 2)
            for lo, hi in [(0, 192), (192, 224), (224, 256)]
        ]

    log = {
        "images": [192, 32, 32],
        "settings": [96, 16, 16],
        "penalty": penalty,
        "dev": [float(a) for a, *_ in results],
        "mean": score(center),
        "predicted": score(guess),
        "permuted": score(np.vstack([guess[:224], np.roll(guess[224:], 2, axis=0)])),
        "explained": float((s[:12] ** 2).sum() / (s**2).sum()),
    }
    OUT.mkdir(exist_ok=True)
    np.savez_compressed(
        OUT / "completion.npz",
        hair=hair,
        ring=ring,
        cervical=cervical,
        nfaces=nfaces,
        nuv=nuv,
        weights=B[56:],
        patch=patch,
        tex=tex,
        chart=xy,
        center=center,
        basis=V,
        matrix=matrix,
        bias=bias,
        low=code[:192].min(0),
        high=code[:192].max(0),
        rim=v[hair],
    )
    np.savez(OUT / "correspondence.npz", ids=ids, bary=bary, donor=g, tri=h)
    (OUT / "training.json").write_text(json.dumps(log, indent=2), encoding="utf8")
    print(log)


if __name__ == "__main__":
    train()
