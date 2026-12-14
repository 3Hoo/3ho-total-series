"""Derive a controllable layered facial rig on the reviewed Komachi connectivity."""

import itertools
import json

import numpy as np
from scipy.sparse import coo_matrix, diags, eye
from scipy.sparse.linalg import spsolve

from .transfer import BASE, read, slots

OUT = BASE / "anime_rig"
POSES = [
    "Neutral",
    "Blink_L",
    "Blink_R",
    "JawOpen",
    "Smile_L",
    "Smile_R",
    "LookLeft",
    "LookRight",
    "LookUp",
    "LookDown",
    "BrowUp_L",
    "BrowUp_R",
]
REGIONS = [
    "Skin",
    "Lid.Upper.L",
    "Lid.Lower.L",
    "Lid.Upper.R",
    "Lid.Lower.R",
    "Lip.Upper",
    "Lip.Lower",
    "Mouth.Inner",
]


def edges(f):
    owner = {}
    for k, row in enumerate(f):
        ids = row[row >= 0]
        for a, b in zip(ids, np.roll(ids, -1), strict=True):
            if (a, b) in owner:
                raise ValueError("Invalid winding")
            owner[a, b] = k
    return owner


def partition(v, f, l):
    owner = edges(f)
    role = np.zeros(len(f), np.int64)

    def strip(a, b):
        rows = []
        pairs = []
        start = (a, b)
        while (a, b) in owner:
            i = owner[a, b]
            if i in rows:
                break
            q = np.roll(f[i], -np.flatnonzero(f[i] == a)[0])
            if q[1] != b or min(q) < 0:
                raise ValueError("Interrupted strip")
            rows.append(i)
            pairs.append((a, b))
            a, b = q[3], q[2]
        if (a, b) != start or len(rows) != 36:
            raise ValueError("Wrong lip ring")
        return np.array(rows), np.array(pairs)

    ring, pairs = strip(1174, 1176)
    outer, more = strip(1169, 1174)
    if not np.array_equal(pairs[:, 0], more[:, 1]):
        raise ValueError("Ring direction")
    codes = np.where(np.cos((np.arange(36) + 0.5) * np.pi / 18) > 0, 5, 6)
    role[ring] = codes
    role[outer] = codes
    # Removing the two complete 36-quad bands isolates the lining.
    adjacent = [[] for _ in f]
    for (a, b), i in owner.items():
        j = owner.get((b, a))
        if j is not None and role[i] == role[j] == 0:
            adjacent[i].append(j)
    frontier = [owner[1176, 1167]]
    while frontier:
        i = frontier.pop()
        if role[i] == 0:
            role[i] = 7
            frontier.extend(adjacent[i])
    if not 60 < (role == 7).sum() < 700:
        raise ValueError("Mouth interior")
    arcs = []
    for k, mask in enumerate(l.T):
        ids = np.flatnonzero(mask)
        ids = ids[np.argsort(abs(v[ids, 0]))]
        arcs.append(ids)
        for a, b in itertools.pairwise(ids):
            i = owner.get((a, b), owner.get((b, a)))
            if i is None or role[i]:
                raise ValueError("Ambiguous lid")
            role[i] = k + 1
    return role, arcs, pairs, more


def extend(v, f, locked, target, free, smooth=0.65):
    # Minimize weighted edge differences and squared normalized Laplacian.
    a, b = np.array(list(edges(f))).T
    w = np.linalg.norm(v[a] - v[b], axis=1).clip(0.003) ** (-1)
    mat = coo_matrix((w, (a, b)), shape=(len(v), len(v))).tocsr()
    mat = (mat + mat.T) * 0.5
    lap = eye(len(v)) - diags(1 / np.asarray(mat.sum(axis=1)).ravel()) @ mat
    h = (
        lap.T @ lap
        + smooth * (diags(np.asarray(mat.sum(axis=1)).ravel()) - mat) / 160
        + 0.0001 * eye(len(v))
    ).tocsc()
    out = np.zeros_like(v, dtype=np.float64)
    out[locked] = target
    avail = free.copy()
    avail[locked] = False
    out[avail] = spsolve(h[avail][:, avail], -(h @ out)[avail])
    return out


def blink(v, f, arcs, side, lashes, lower_mask, closure=0.11):
    upper, lower = arcs
    u = v[upper]
    d = v[lower]
    border = abs(u[[0, -1], 0])
    width = border[1] - border[0]
    x, y, z = v.T
    center = u.mean(0)
    influence = (
        ((x - center[0]) / 0.46) ** 2
        + ((y - center[1]) / 0.45) ** 2
        + ((z + 0.10) / 0.38) ** 2
    )
    keep = (influence < 1) & (side * x > 0.04)

    def path(p, amount):
        t = np.clip((abs(p[:, 0]) - border[0]) / width, 0, 1)
        t = 0.68 * t + 0.32 * np.linspace(0, 1, len(t))
        blend = np.sin(t * np.pi)
        straight = u[0] + t[:, None] * (u[-1] - u[0])
        straight[:, 2] -= closure * blend**2
        straight[:, 1] -= 0.066 * blend
        straight[:, 2] += amount * 0.0035 * np.sqrt(blend.clip(0, 1))
        return straight

    locked = np.r_[upper, lower[1:-1]]
    residual = np.vstack([path(u, 1) - u, (path(d, -1) - d)[1:-1]])
    delta = extend(v, f, locked, residual, keep)
    # Use a common smooth field on each authored lash cluster. The lower
    # accent follows the lower rim and the main fan follows the upper.
    t = (abs(lashes[:, 0]) - border[0]) / width
    blend = np.exp(-0.5 * ((t - 0.49) / 0.40) ** 2)
    shift = np.zeros_like(lashes)
    shift[:, 2] = (
        -0.154 * blend
        - 0.022 * np.exp(-0.5 * ((t - 0.37) / 0.18) ** 2)
        + 0.026 * np.exp(-0.5 * ((t - 0.90) / 0.17) ** 2)
    )
    shift[:, 1] = -0.020 * blend
    shift[lower_mask, 2] = 0.047 * blend[lower_mask]
    shift[lower_mask, 1] = -0.047 * blend[lower_mask]
    # Preserve every original diagonal when closing the eyelids. Holding the
    # rim fixed prevents a correction from opening a visible slit.
    from .mesh_io import normals
    from .tissue import project

    triangles = np.vstack([f[:, :3], f[f[:, 3] >= 0][:, [0, 2, 3]]])
    q = np.column_stack([triangles, triangles[:, 0]])
    q = q[keep[q].any(1)]
    normal = normals(v, q)
    size = np.linalg.norm(normal, axis=1)
    guard = (q, normal / size[:, None], np.full(len(q), 0.18), 0.09 * size)
    work = v + delta
    for _ in range(80):
        project(work, guard, 1)
        work[locked] = v[locked] + residual
    return work - v, shift


def build():
    from .artist import ArtistSource
    from .data import validate_sources
    from .komachi import CODE

    src = ArtistSource(CODE)
    p = BASE / "komachi"
    m = read(p / "source.json")
    validate_sources([m])
    if not src.j["asset"]["extras"]["source"] == m["source_url"]:
        raise ValueError("Unreviewed author")
    with np.load(p / "pack.npz", allow_pickle=False) as pack:
        v = pack["vertices"][0].astype(float)
        faces = pack["faces"]
        uv = pack["uv"]
        l = pack["lid"]
    n, nf = m["parts"][0][1:]
    f = faces[:nf]
    role, arcs, rings, outer = partition(v[:n], f, l)
    table = slots(v, m["parts"])
    # At rest the artist's lower arch overlaps the tongue. Move it as a unit
    # with the jaw after fitting the tongue inside the arch.
    table["Tongue"][:, 0] *= 0.90
    table["Tongue"][:, 1] += 0.028
    m["changes"] += (
        " Narrowed the tongue by 10 percent and moved it behind the lower dentition."
    )
    groups = {g: (a - m["center"]) / m["scale"] for g, a, *_ in src.components(21)}
    motions = np.zeros((len(POSES), *v.shape))
    keys = [slots(d, m["parts"]) for d in motions]
    for i, (suffix, side) in enumerate((("L", 1), ("R", -1))):
        dest = keys[1 + i]
        lash = "Lash." + suffix
        base = table[lash]
        from .komachi import NAMES

        lower_mask = np.concatenate(
            [
                np.full(len(groups[g]), groups[g][:, 2].mean() < -0.21)
                for g in NAMES[21][lash]
            ]
        )
        dest["Skin"][:], dest[lash][:] = blink(
            table["Skin"], f, arcs[i * 2 : i * 2 + 2], side, base, lower_mask
        )
        keys[10 + i]["Brow." + suffix][:, 2] = 0.062
        eye = table["Eye." + suffix]

        # Approximate the actual eye sheet curvature for the sliding colour layers.
        def basis(p):
            x, _y, z = p.T
            return np.stack([np.ones_like(x), x, z, x * x, z * z, x * z], axis=1)

        coef = np.linalg.lstsq(basis(eye), eye[:, 1], rcond=None)[0]
        for k, (dx, dz) in enumerate(
            ((0.042, 0), (-0.042, 0), (0, 0.034), (0, -0.034)), 6
        ):
            for stem in ("Iris.", "Highlight."):
                name = stem + suffix
                q = table[name]
                sh = keys[k][name]
                sh[:, 0] = dx
                sh[:, 2] = dz
                sh[:, 1] = (basis(q + sh) - basis(q)) @ coef
    skin = table["Skin"]
    x, y, z = skin.T
    ids = np.column_stack((outer[:, 0], rings)).reshape(-1)
    phi = np.repeat(np.arange(36) * np.pi / 18, 3)
    jaw = keys[3]

    def rotate(p):
        pivot = np.array([0.0, -0.04, -0.41])
        c, s = np.cos(0.195), np.sin(0.195)
        return (p - pivot) @ np.array([[1, 0, 0], [0, c, s], [0, -s, c]]) + pivot - p

    for name in ("Teeth.Lower", "Tongue"):
        jaw[name][:] = rotate(table[name])
    # Drive the jaw from the lower lip and chin. Hold the inside of the maxilla.
    chin = np.flatnonzero(z < -0.90)
    internal = np.unique(f[role == 7])
    internal = internal[internal >= 0]
    pins = np.setdiff1d(np.union1d(chin, internal), ids)
    factor = np.clip((-z[pins] - 0.61) / 0.13, 0, 1)
    coeff = 0.5 * (1 - np.cos(phi))
    disp = rotate(skin[ids]) * coeff[:, None]
    jaw["Skin"][:] = extend(
        skin,
        f,
        np.r_[ids, pins],
        np.vstack([disp, rotate(skin[pins]) * factor[:, None]]),
        (z < -0.38) & (y < 0.13),
    )
    for i, side in enumerate((1, -1)):
        w = np.maximum(0, side * np.sin(phi)) ** 2
        smile = np.array([side * 0.028, -0.007, 0.055])[None] * w[:, None]
        keys[4 + i]["Skin"][:] = extend(
            skin, f, ids, smile, (z < -0.36) & (y < -0.31) & (x * side > -0.05)
        )
    controls = (v + motions).astype(np.float32)
    m.update(
        poses=POSES,
        lid_groups=REGIONS[1:-1],
        skin_region=role.tolist(),
        archetype="anime_sheet",
        scope="Facial module with open hair and neck seams.",
        center=[0.0, 0.0, 0.0],
        scale=1.0,
    )
    m["changes"] += (
        " Derived layered control rig, eyelid and lip segmentation. Artist morph targets were not supplied."
    )
    regions = np.zeros((n, 6), np.float32)
    regions[:, :4] = l
    for k in (5, 6):
        vertices = np.unique(f[role == k])
        regions[vertices[vertices >= 0], k - 1] = 1
    OUT.mkdir(exist_ok=True)
    np.savez_compressed(
        OUT / "rig.npz",
        controls=controls,
        faces=faces,
        uv=uv,
        lid=regions,
        meta=json.dumps(m),
    )
    print(np.bincount(role), controls.shape)
    return m, controls, faces, uv, regions


if __name__ == "__main__":
    build()
