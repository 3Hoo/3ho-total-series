"""Curve-constrained slide on a masked Stage-1 BVH. No template positions enter the solve."""

from collections import deque
from pathlib import Path

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve

from total_head.assembly import masters
from total_head.assembly.sockets_dynamic import pocket

ROOT = Path(__file__).resolve().parents[2]
MASTER = ROOT / "runs/masters_v1/mint_v1"
TOPOLOGY = "fbd67df176e4f0eaa9b7064af5d9a13abb329411fd630409fc884b3d8bafac98"
REFLECT = np.array([-1, 1, 1])
# Semantic paths on the registered quad graph (indices only).
ATTACH = [
    48,
    483,
    1317,
    722,
    182,
    720,
    1315,
    728,
    57,
    713,
    176,
    1571,
    1675,
    1569,
    175,
    712,
    49,
    459,
]
HELIX = [186, 731, 185, 735, 189, 741, 183, 742, 196, 749, 195, 746, 191]
JAW = [
    76,
    539,
    124,
    611,
    78,
    519,
    79,
    523,
    1656,
    1581,
    533,
    1582,
    83,
    530,
    81,
    526,
    82,
    528,
    48,
]
ORBIT = [
    708,
    166,
    711,
    165,
    704,
    172,
    707,
    168,
    710,
    167,
    703,
    173,
    706,
    170,
    709,
    169,
    702,
    174,
    705,
    171,
]
RIDGE = [26, 425, 27, 605, 120, 505, 70, 606, 121]
FOREHEAD = [
    26,
    424,
    25,
    1544,
    434,
    1543,
    33,
    1556,
    446,
    1555,
    39,
    465,
    47,
    477,
    55,
    561,
    59,
    489,
    61,
    1576,
    493,
    1575,
    178,
    715,
    63,
    496,
    65,
    556,
    97,
    559,
    107,
    564,
    100,
    577,
    103,
    573,
    2,
    1745,
    1735,
]


def unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1.0e-12)


def resample(q, count, closed=False):
    if closed:
        q = np.vstack([q, q[0]])
    length = np.r_[0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]
    t = np.linspace(0, length[-1], count, endpoint=not closed)
    return np.column_stack([np.interp(t, length, col) for col in q.T])


def mirror_map(f, ring):
    arcs = {
        (i, j): np.roll(face, -k)
        for face in f
        for k, (i, j) in enumerate(zip(face, np.roll(face, -1), strict=True))
    }
    mirror = np.full(f.max() + 1, -1, int)
    mirror[ring] = ring[-np.arange(len(ring))]
    stack = deque(zip(ring, np.roll(ring, 1), strict=True))
    stack.extend(zip(ring, np.roll(ring, -1), strict=True))
    seen = set()
    while stack:
        pair = stack.popleft()
        if pair in seen or pair not in arcs:
            continue
        seen.add(pair)
        a, b = pair
        src = arcs[pair]
        dst = arcs[mirror[b], mirror[a]][[1, 0, 3, 2]]
        if np.any((mirror[src] != -1) & (mirror[src] != dst)):
            raise ValueError("Asymmetric topology")
        mirror[src] = dst
        stack.extend(zip(np.roll(src, -1), src, strict=True))
    if (mirror < 0).any() or not np.array_equal(mirror[mirror], np.arange(len(mirror))):
        raise ValueError("Incomplete mirror traversal")
    return mirror


def topology():
    cat, a, l = masters.load_approved(MASTER)
    if cat["topology_sha256"] != TOPOLOGY:
        raise ValueError("Requires registered mint_v1 topology")
    skin = a["face_slot"] == 0
    return a["faces"][skin].astype(int), a["uv0"][skin], l


def laplace(f, n):
    edges = np.stack([f, np.roll(f, -1, axis=1)], -1).reshape(-1, 2)
    g = sparse.csr_matrix((np.ones(len(edges)), edges.T), shape=(n, n))
    g = g.maximum(g.T)
    return sparse.diags(g.sum(1).A1) - g


def harmonic(L, values, mask, bend=0.18):
    x = values.copy()
    lhs = L + bend * (L.T @ L)
    x[~mask] = spsolve(lhs[~mask][:, ~mask].tocsc(), -(lhs[~mask][:, mask] @ x[mask]))
    return x


class Surface:
    def __init__(self, d):
        import open3d as o

        self.h = d["hp_vertices"]
        triangles = d["hp_triangles"]
        self.tri = triangles[~d["hp_is_eyeball_dome"][triangles].any(1)]
        self.bvh = o.t.geometry.RaycastingScene()
        self.bvh.add_triangles(self.h, self.tri.astype("uint32"))
        self.n = d["hp_normals"]

    def query(self, p):
        hit = self.bvh.compute_closest_points(
            np.ascontiguousarray(p, np.float32), nthreads=3
        )
        uv = hit["primitive_uvs"].numpy()
        normals = self.n[self.tri[hit["primitive_ids"].numpy()]]
        w = np.c_[1 - uv.sum(1), uv]
        return hit["points"].numpy().astype(float), unit(
            (w[:, :, None] * normals).sum(1)
        )


def ear_guides(d, surf, pin):
    from scipy.ndimage import gaussian_filter1d

    attach = d["ear_attach_loop_3d"][0]
    helix = d["ear_helix_3d"][0]
    pin(ATTACH, resample(np.roll(attach, -15, axis=0), len(ATTACH), True), 0.72)
    # The guide runs down the posterior fold; the visible crest is the
    # lateral support of the same high-poly cross sections.
    h = surf.h
    outer = h[
        (h[:, 0] > attach[:, 0].min()) & (h[:, 1] > 0) & (h[:, 1] < attach[:, 1].max())
    ]
    bottom = outer[outer[:, 2].argmin()]

    def lateral(z):
        samples = outer[abs(outer[:, 2] - z) < 0.005]
        return samples[samples[:, 0] >= np.percentile(samples[:, 0], 98)].mean(0)

    arc = resample(helix[:15], 8)
    crest = np.array([lateral(z) for z in arc[:, 2]])
    crest = gaussian_filter1d(crest, 0.58, axis=0, mode="nearest")
    crest = surf.query(crest)[0]
    crest[6] = surf.query([0.48 * crest[6] + 0.52 * helix[13]])[0][0]
    pin(HELIX[:7], crest[:7])
    pin(HELIX[7:], resample(helix[15:], 7)[1:], 0.88)
    lobe = resample(
        np.vstack(
            [
                bottom,
                *[lateral(z) for z in np.linspace(bottom[2], crest[0, 2], 12)],
                crest[0],
            ]
        ),
        4,
    )
    low = outer[(outer[:, 2] - bottom[2]) < 0.009]

    def support(direction):
        score = low @ direction
        return low[score >= np.percentile(score, 92)].mean(0)

    pin(
        [478, 180, 740],
        np.array([support([-0.83, -0.50, -1]), support([0.26, 1.1, -1]), lobe[1]]),
    )
    pin(
        [1330, 757],
        np.array([support([0.40, -0.43, -1]), support([0.88, 0.21, -1])]),
    )
    pin([1328], lobe[[2]], 0.94)
    # Sample the two sides of the scapha separately at its fold.
    pin([729], gaussian_filter1d(helix, 0.54, axis=0)[[15]], 1.0)
    pin(
        [1314, 718],
        surf.query([0.45 * helix[13] + 0.55 * attach[5], attach[6]])[0],
        0.9,
    )
    pin([1329, 758], helix[[16, 18]], 0.97)


def shell_guides(d, surf, l, mirror):
    v = np.zeros((len(mirror), 3))
    weight = np.zeros(len(v))

    def pin(ids, x, w=1.0):
        ids = np.asarray(ids)
        x = np.asarray(x)
        v[ids] = x
        v[mirror[ids]] = x * REFLECT
        weight[ids] = weight[mirror[ids]] = w
        v[mirror == np.arange(len(v)), 0] = 0

    for side in ("upper", "lower"):
        lid = l[side + "_lid_l"]
        pin(lid, resample(d["eyelid_" + side + "_3d"][0], len(lid)))
        lip = l[side + "_lip"]
        q = resample(d["mouth_" + side + "_3d"], len(lip))
        pin(lip, (q + q[::-1] * REFLECT) * 0.5)
    pin(l["neck"], d["neck_socket_ring_3d"])
    pin(RIDGE, resample(d["nose_bridge_3d"], len(RIDGE)))
    pin([609, 112, 502], resample(d["nose_alar_3d"][8:], 4)[1:], 0.52)
    pin(JAW, resample(d["jawline_3d"][12:], len(JAW)), 0.6)
    ear_guides(d, surf, pin)
    q = d["orbital_outer_3d"][0]
    t = np.r_[np.linspace(16, 0, 10), np.linspace(0, -16, 12)[1:-1]] % 32
    pin(
        ORBIT,
        np.column_stack([np.interp(t, np.arange(32), a, period=32) for a in q.T]),
        0.83,
    )
    h = surf.h
    mid = h[np.abs(h[:, 0]) < 0.018]
    top = mid[mid[:, 2].argmax()]

    def contour(axis, t, sign):
        region = mid[np.abs(mid[:, axis] - t) < 0.014]
        return region[np.argmax(region[:, 3 - axis] * sign)]

    crown = np.array(
        [
            contour(2, z, -1)
            for z in [
                0.079,
                0.163,
                0.24,
                0.317,
                0.4,
                0.482,
                0.563,
                0.634,
                0.702,
                0.767,
                0.855,
                0.927,
            ]
        ]
        + [top]
        + [
            contour(2, z, 1)
            for z in [
                0.911,
                0.824,
                0.704,
                0.548,
                0.395,
                0.29,
                0.198,
                0.104,
                0.005,
                -0.088,
                -0.18,
                -0.258,
                -0.315,
                -0.364,
                -0.41,
                -0.462,
                -0.514,
                -0.57,
                -0.633,
                -0.695,
                -0.759,
                -0.814,
                -0.862,
                -0.891,
            ]
        ]
    )
    pin(FOREHEAD[1:-1], crown, 0.59)
    pin(
        [516, 75, 624, 131, 681, 160, 549],
        [
            contour(2, z, -1)
            for z in [-0.275, -0.306, -0.343, -0.371, -0.395, -0.411, -0.420]
        ],
        0.39,
    )
    pin(
        [684, 163, 625, 132, 550, 80, 525],
        [
            contour(2, z, -1)
            for z in [-0.461, -0.477, -0.501, -0.542, -0.604, -0.663, -0.70]
        ],
        0.52,
    )
    pin(
        [524, 87, 1577, 517, 1578, 88, 791, 215, 520, 89],
        [contour(1, y, -1) for y in np.linspace(-0.516, -0.234, 10)],
        0.75,
    )
    pin(
        [554, 105, 572, 4, 1749],
        [
            contour(2, z, -1) if z < -0.76 else [0, -0.19, z]
            for z in [-0.68, -0.735, -0.806, -0.863, -0.91]
        ],
        0.74,
    )
    lateral = [1569, 460, 1570, 45, 453, 46, 452, 43, 457]
    rail = []
    for z in [0.128, 0.169, 0.225, 0.313, 0.425, 0.536, 0.64, 0.727, 0.814]:
        q = h[(np.abs(h[:, 2] - z) < 0.014) & (abs(h[:, 1]) < 0.075)]
        rail.append(q[q[:, 0].argmax()])
    pin(lateral[1:], rail[1:], 0.6)
    for ids, z in [
        ([1749, 1760, 1748, 1758, 1747, 1759, 1746, 1757, 1745], -0.89),
        ([4, 392, 3, 391, 1, 393, 0, 390, 2], -0.84),
        ([572, 1237, 571, 1240, 575, 1239, 574, 1238, 573], -0.77),
    ]:
        q = d["neck_socket_ring_3d"][:9].copy()
        q[:, 2] = z
        pin(ids, surf.query(q)[0], 0.65)
    return v, weight


def ring_after(f, ring):
    ids = np.asarray(ring)
    nxt = []
    for i, j in zip(ids, np.roll(ids, -1), strict=True):
        rows = f[(f == i).any(1) & (f == j).any(1)]
        if len(rows) != 1:
            raise ValueError("Missing regular strip")
        face = np.roll(rows[0], -np.argmax(rows[0] == i))
        nxt.append(face[3] if face[1] == j else face[1])
    return np.array(nxt)


def cavity(v, f, l, inside):
    ring = np.r_[l["upper_lip"], l["lower_lip"][-2:0:-1]]
    edge = v[ring].copy()
    base = edge.mean(0)
    t = np.arange(24) * np.pi / 12
    faces = f[inside]
    rings = []
    for width, depth, height in [
        (1.01, 0.022, 0.031),
        (1.015, 0.052, 0.055),
        (1.0, 0.098, 0.078),
        (0.97, 0.151, 0.092),
        (0.925, 0.207, 0.101),
        (0.87, 0.256, 0.094),
    ]:
        nxt = ring_after(faces, ring)
        faces = faces[~np.isin(faces, ring).any(1)]
        profile = (
            np.c_[
                -np.cos(t) * np.ptp(edge[:, 0]) * 0.45 * width,
                np.full(24, depth) + 0.057 * np.cos(t) ** 2,
                np.sin(t) * height,
            ]
            + base
        )
        profile[:, 1] = np.maximum(profile[:, 1], edge[:, 1] + depth * 0.64)
        v[nxt] = profile
        rings.append(nxt)
        ring = nxt
    center = np.setdiff1d(faces, ring)
    mask = np.ones(len(v), bool)
    mask[center] = False
    v[center] = harmonic(laplace(faces, len(v)), v, mask, 0)[center]
    v[center, 1] += 0.032
    return rings


def fair(v, f, fixed, mirror, steps=3):
    from scipy.optimize import minimize

    # A signed corner-Jacobian barrier avoids negative or collapsed quads at
    # discontinuities of the closest point map (especially mouth and ear creases).
    q = v.copy() * 100
    mask = ~fixed
    L = laplace(f, len(v))
    avg = sparse.eye(len(v)) - sparse.diags(1 / np.maximum(L.diagonal(), 1)) @ L
    anch = q.copy()
    tether = np.full((len(q), 1), 0.014)
    tether[np.r_[ATTACH, mirror[ATTACH]]] *= 6
    crest = [48, 478, 180, 740, *HELIX[:7], 729, 175]
    posterior = pocket(f, np.array([*crest, *ATTACH[1:14][::-1]]))
    ear = pocket(f, np.array(ATTACH))
    ids = f[ear]
    back = np.isin(f, mirror[np.unique(f[posterior])]).all(1) | posterior
    auricle = np.isin(f, mirror[np.unique(ids)]).all(1) | ear
    for step in range(steps):
        face = q[f]
        fn = np.cross(face[:, 2] - face[:, 0], face[:, 3] - face[:, 1])
        vn = np.zeros_like(q)
        for col in f.T:
            np.add.at(vn, col, fn)
        vn = avg @ (avg @ vn)
        normals = unit(unit(vn[f].sum(1)) + 0.12 * unit(fn))
        expected = np.zeros_like(normals)
        expected[auricle, 1] = np.where(back[auricle], 1.0, -1.0)
        expected[auricle, 0] = np.sign(face[auricle, :, 0].mean(1)) * np.where(
            back[auricle], -0.22, 0.66
        )
        normals[auricle] = unit(expected[auricle] + 0.37 * normals[auricle])
        top = auricle & (face[:, :, 2].mean(1) > 3)
        normals[top] = unit(normals[top] + [0, 0, 0.90])
        target = np.clip(np.linalg.norm(fn, axis=1) * 0.085, 0.18, 1.7)
        scale = (1 / np.maximum(2, np.linalg.norm(fn, axis=1) ** 0.6))[:, None]

        def func(x, q=q, normals=normals, target=target, scale=scale):
            q[mask] = x.reshape(-1, 3)
            p = q[f]
            e = np.roll(p, -1, 1) - p
            b = np.roll(p, 1, 1) - p
            n = normals[:, None, :]
            det = np.sum(np.cross(e, b) * n, axis=2)
            err = np.minimum(det - target[:, None], 0)
            penalty = scale * err
            u = np.cross(b, n) * penalty[:, :, None]
            w = np.cross(n, e) * penalty[:, :, None]
            gr = np.roll(u, 1, 1) + np.roll(w, -1, 1) - u - w
            smooth = L @ q
            delta = q - anch
            g = tether * delta + 0.00065 * (L @ smooth)
            np.add.at(g, f, gr)
            return 0.5 * (
                (err * penalty).sum()
                + (tether * delta**2).sum()
                + 0.00065 * (smooth**2).sum()
            ), g[mask].ravel()

        res = minimize(
            func,
            q[mask].ravel(),
            jac=True,
            method="L-BFGS-B",
            options={"maxiter": 110, "ftol": 1e-10},
        )
        q[mask] = res.x.reshape(-1, 3)
        q = (q + q[mirror] * REFLECT) * 0.5
    # Smooth the anterior return along the fitted fold, then lock the complete
    # crest for the two-diagonal solve. The posterior silhouette stays pinned.
    from scipy.ndimage import gaussian_filter1d

    q = bend_limit(q * 0.01, f, fixed, mirror, auricle, back) * 100
    front = HELIX[7:]
    q[front] = gaussian_filter1d(q[HELIX], 0.58, axis=0, mode="nearest")[7:]
    q[mirror[front]] = q[front] * REFLECT
    locked = fixed.copy()
    locked[np.r_[HELIX, mirror[HELIX]]] = True
    return bend_limit(q * 0.01, f, locked, mirror, auricle, back)


def bend_limit(v, f, fixed, mirror, ear, back):
    from scipy.optimize import minimize

    x, y, z = v[f].mean(1).T
    cheek = (abs(x) > 0.072) & (abs(x) < 0.36) & (y < -0.33) & (abs(z + 0.438) < 0.146)
    attachment = np.isin(f, np.r_[ATTACH, mirror[ATTACH]]).any(1)
    region = ear | cheek | attachment
    faces = f[region]
    corners = np.stack([np.roll(faces, -i, 1)[:, :3] for i in range(4)], 1).reshape(
        -1, 3
    )
    index = np.arange(len(corners)).reshape(-1, 4)
    forward = np.roll(index, -1, 1).ravel()
    backward = np.roll(index, 1, 1).ravel()
    edges = {(a, b): i for i, (a, b, c) in enumerate(corners)}
    opposite = np.array([edges.get((b, a), -1) for a, b, c in corners])
    boundary = opposite >= 0
    # Compare the normals on both ends of each edge and both possible
    # diagonals, independent of Blender's final tessellation.
    i = np.r_[index.ravel(), backward[boundary]]
    j = np.r_[forward, opposite[boundary]]
    limit = np.where(cheek[region][i // 4], 0.987, 0.36)
    axis = unit(np.c_[np.sign(x) * 0.62, -np.ones(len(f)), np.zeros(len(f))])
    axis[back] *= -1
    axis[(~ear) | (z > 0.0) | (z < -0.29)] = 0
    axis = axis[region].repeat(4, 0)
    q = v * 100
    rest = q.copy()
    tether = np.full((len(q), 1), 0.011)
    tether[np.r_[ATTACH, mirror[ATTACH]]] *= 6
    mask = np.zeros(len(q), bool)
    mask[faces] = True
    mask[fixed] = False

    base = q[corners]
    base_area = np.linalg.norm(
        np.cross(base[:, 1] - base[:, 0], base[:, 2] - base[:, 0]), axis=1
    )
    floor = 0.44 * base_area.clip(0.22, 3)

    def func(vec):
        q[mask] = vec.reshape(-1, 3)
        a, b, c = q[corners].transpose(1, 0, 2)
        u = b - a
        w = c - a
        cross = np.cross(u, w)
        scale = np.linalg.norm(cross, axis=1, keepdims=True).clip(1e-9)
        n = cross / scale
        dot = np.sum(n[i] * n[j], axis=1)
        error = np.minimum(dot - limit, 0)
        gradient = np.zeros_like(n)
        np.add.at(gradient, i, error[:, None] * n[j])
        np.add.at(gradient, j, error[:, None] * n[i])
        gradient = (gradient - n * np.sum(gradient * n, axis=1, keepdims=True)) / scale
        short = np.minimum(scale[:, 0] / floor - 1.0, 0)
        gradient += n * (short / floor)[:, None]
        side = np.minimum((cross * axis).sum(1) / floor - 0.40, 0)
        gradient += axis * (side / floor)[:, None]
        du = np.cross(w, gradient)
        dw = np.cross(gradient, u)
        delta = q - rest
        g = tether * delta
        np.add.at(g, corners[:, 0], -du - dw)
        np.add.at(g, corners[:, 1], du)
        np.add.at(g, corners[:, 2], dw)
        return 0.5 * (
            (error**2).sum()
            + (short**2).sum()
            + (side**2).sum()
            + (tether * delta**2).sum()
        ), g[mask].ravel()

    res = minimize(
        func,
        q[mask].ravel(),
        jac=True,
        method="L-BFGS-B",
        options={"maxiter": 400, "ftol": 1e-11},
    )
    q[mask] = res.x.reshape(-1, 3)
    return (q + q[mirror] * REFLECT) * 0.005


def mouth_guide(surf, v, f, l, inside, mirror):
    lip = np.r_[l["upper_lip"], l["lower_lip"][-2:0:-1]]
    ring = lip
    ff = f[~inside]
    x = v[l["upper_lip"][-1], 0]
    angle = np.arange(len(lip)) * np.pi / 12
    rr = []
    for i in range(5):
        r = ring_after(ff, ring)
        ff = ff[~np.isin(ff, ring).any(1)]
        ring = r
        q = v[lip].copy()
        blend = (i + 1) / 6.0
        q[:, 0] = (1 - blend) * q[:, 0] - blend * np.cos(angle) * (x * 1.18)
        q[:, 2] += np.sin(angle) * [0.010, 0.024, 0.043, 0.063, 0.084][i]
        hit, _ = surf.query(q)
        q[:, 1] = hit[:, 1]
        rr.append((r, q))
    for r, q in rr:
        v[r] = q
    bound = np.ones(len(v), bool)
    bound[
        (v[:, 1] < -0.25)
        & (v[:, 2] < -0.235)
        & (v[:, 2] > -0.64)
        & (abs(v[:, 0]) < 0.44)
    ] = False
    bound[np.r_[lip, np.unique(f[inside]), *[r for r, q in rr]]] = True
    L = laplace(f, len(v))
    v[:] = harmonic(L, v, bound, 0.32)
    free = ~bound
    for _ in range(8):
        near, n = surf.query(v[free])
        smooth = -(L @ v)[free] / L.diagonal()[free, None]
        v[free] = near + 0.35 * (smooth - n * (smooth * n).sum(1, keepdims=True))
    v[free] = surf.query(v[free])[0]
    # The five-valence commissure pole needs a fan outside the outer ring.
    fan = np.array([72, 521, 509, 1214])
    pole = v[rr[-1][0][12]]
    v[fan, 0] = pole[0] + x * np.array([0.12, 0.105, 0.255, 0.21])
    v[fan, 2] = pole[2] + x * np.array([0.018, -0.20, -0.10, -0.31])
    v[fan, 1] = surf.query(v[fan])[0][:, 1]
    v[mirror[fan]] = v[fan] * REFLECT
    v[:] = (v + v[mirror] * REFLECT) * 0.5
    return rr[0][0]


def set_cuffs(v, f, l, inside, mirror):
    up = l["upper_lid_l"]
    lo = l["lower_lid_l"]
    ring = np.r_[up, lo[-2:0:-1]]
    near = ring_after(f, ring)
    # First ring forms a recessed waterline. The next ring meets the orbital guide.
    for a, b in [(near, ring)]:
        center = v[b].mean(0)
        v[a] = v[b] + (v[b] - center) * [0.094, 0, 0.126] + [0, 0.006, 0]
        v[mirror[a]] = v[a] * REFLECT
    return np.r_[near, mirror[near]]


def solve(d, surf, iterations=32):
    f, uv, l = topology()
    mirror = mirror_map(f, l["neck"])
    lip = np.r_[l["upper_lip"], l["lower_lip"][-2:0:-1]]
    inside = pocket(f, lip)
    exterior = np.unique(f[~inside])
    L = laplace(f[~inside], len(mirror))
    prior, w = shell_guides(d, surf, l, mirror)
    fixed = w > 0
    fixed[np.unique(f[inside])] = True
    v = harmonic(L, prior, fixed)
    seed = v.copy()
    cavity(seed, f, l, inside)

    def symmetric(x):
        return (x + x[mirror] * REFLECT) * 0.5

    for step in range(iterations + 1):
        near, n = surf.query(v[exterior])
        v[exterior] = near
        v = symmetric(v)
        v = w[:, None] * prior + (1 - w[:, None]) * v
        if step == iterations:
            break
        force = -(L @ v)[exterior] / L.diagonal()[exterior, None]
        v[exterior] += 0.57 * (force - n * np.sum(n * force, axis=1, keepdims=True))
    cuff = np.r_[
        set_cuffs(v, f, l, inside, mirror), mouth_guide(surf, v, f, l, inside, mirror)
    ]
    locked = w == 1
    locked[np.unique(f[inside])] = True
    v = fair(v, f[~inside], locked, mirror)
    for side in ("l", "r"):
        rim = np.r_[l["upper_lid_" + side], l["lower_lid_" + side][-2:0:-1]]
        waterline = ring_after(f, rim)
        v[waterline, 1] = np.maximum(v[waterline, 1], v[rim, 1] + 0.0025)
    rings = cavity(v, f, l, inside)
    v = symmetric(v)
    v[l["neck"]] = d["neck_socket_ring_3d"]
    return dict(
        v=v,
        f=f,
        uv=uv,
        mirror=mirror,
        inside=inside,
        seed=seed,
        cuff=cuff,
        oral_rings=np.array(rings),
        **l,
    )
