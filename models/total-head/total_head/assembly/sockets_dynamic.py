"""Compose the approved Mint cage with cyclic image-space ports and artist eye/ear/inner mouth meshes."""

import itertools
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from total_head import contracts as c
from total_head.assembly import masters

ROOT = Path(__file__).resolve().parents[2]
MASTER = ROOT / "runs/masters_v1/mint_v1"
ICT = ROOT / "data/ict/ict_basis.npz"


@dataclass
class Part:
    name: str
    v: np.ndarray
    f: np.ndarray
    materials: np.ndarray
    actions: dict


def active(meta, data):
    c.validate_compositional_slot_packet(meta, data)
    if not all(
        np.isfinite(data[k]).all()
        for k in ("slot_exist_prob", "slot_sim3_pose", "slot_contour_2d", "slot_box_2d")
    ):
        raise ValueError("Nonfinite slot")
    return np.flatnonzero((data["slot_exist_prob"] >= 0.5) | (data["slot_user_injected"] == 1))


def loops_of(faces):
    edges = [(i, j) for q in faces for i, j in zip(q, np.roll(q, -1), strict=True)]
    count = Counter(tuple(sorted(pair)) for pair in edges)
    exterior = [(i, j) for i, j in edges if count[tuple(sorted((i, j)))] == 1]
    succ = dict(exterior)
    if len(succ) != len(exterior) or max(count.values()) > 2:
        raise ValueError("Branched port")
    rings = []
    while succ:
        j = min(succ)
        row = []
        while j in succ:
            row.append(j)
            j = succ.pop(j)
        if j != row[0] or len(row) % 2:
            raise ValueError("Not an even closed port")
        rings.append(np.array(row, int))
    return sorted(rings, key=len, reverse=True)


def pocket(faces, lips):
    stop = {tuple(sorted(e)) for e in zip(lips, np.roll(lips, 1), strict=True)}
    incidence = defaultdict(list)
    for i, q in enumerate(faces):
        for u, w in zip(q, np.roll(q, 1), strict=True):
            incidence[tuple(sorted((u, w)))].append(i)
    neighbors = defaultdict(set)
    for key, pair in incidence.items():
        if key in stop or len(pair) != 2:
            continue
        i, j = pair
        neighbors[i].add(j)
        neighbors[j].add(i)
    group = set()
    stack = [incidence[min(stop)][0]]
    while stack:
        idx = stack.pop()
        if idx not in group:
            group.add(idx)
            stack.extend(neighbors[idx] - group)
    selected = np.isin(np.arange(len(faces)), list(group))
    if selected.mean() > 0.5:
        selected = ~selected
    if not selected.any():
        raise ValueError("No isolated oral pocket")
    return selected


def piece(name, xyz, faces, material, actions):
    used = np.unique(faces[faces >= 0])
    idx = np.full(len(xyz), -1, int)
    idx[used] = np.arange(len(used))
    local = np.where(faces < 0, -1, idx[faces])
    return Part(
        name,
        xyz[used],
        local,
        np.broadcast_to(material, len(local)).copy(),
        {k: d[used] for k, d in actions.items() if np.any(d[used])},
    ), idx


class Shell:
    def __init__(self, a):
        self.v = list(a["V0"].astype(float))
        self.faces = []
        self.targets = defaultdict(dict)
        self.drives = {}

    def add(self, v):
        idx = len(self.v)
        self.v.extend(v)
        return np.arange(idx, len(self.v))

    def move(self, key, ids, new):
        self.targets[key].update(zip(ids, new, strict=True))

    def bridge(self, r, s):
        if len(r) != len(s):
            raise ValueError("Port parity mismatch")
        self.faces.extend(np.stack([r, np.roll(r, -1), np.roll(s, -1), s], axis=1))

    def finish(self):
        v = np.array(self.v)
        actions = {}
        for k, changes in self.targets.items():
            delta = np.zeros_like(v)
            ids = list(changes)
            delta[ids] = np.array(list(changes.values())) - v[ids]
            actions[k] = delta
        for k, d in self.drives.items():
            delta = actions.setdefault(k, np.zeros_like(v))
            delta[: len(d)] += d
        return piece("Cranium", v, np.asarray(self.faces), "Skin", actions)


def depth_field(a, rim):
    from scipy.interpolate import RBFInterpolator

    v = a["V0"]
    p = v[rim]
    inner = v[np.unique(a["loop_vid"])]
    sample = np.vstack([p, inner[inner[:, 2] > -0.30]])
    mask = (v[:, 2] > 0.06) & (v[:, 2] < 0.58) & (v[:, 1] < -0.33) & (np.arange(len(v)) < 1733)
    sample = np.vstack([sample, v[mask]])
    model = RBFInterpolator(sample[:, [0, 2]].astype(float), sample[:, 1], smoothing=0.005)
    return lambda q: model(np.asarray(q, dtype=float))


def lift(q, surface, offset=0):
    return np.c_[q[:, 0], surface(q) + offset, q[:, 1]]


def relax_cycle(v, n=1):
    for _ in range(n):
        v = (np.roll(v, 1, 0) + 2 * v + np.roll(v, -1, 0)) * 0.25
    return v


def tile(shell, outer, holes, surface):
    import shapely as sh
    from scipy.spatial import Delaunay

    rings = [outer, *holes]
    coords = np.array(shell.v)[:, [0, 2]]
    mids = {}
    # Alternating interface vertices are shared edge points, not coincident duplicates.
    for r in rings:
        for i in range(0, len(r), 2):
            mids[tuple(sorted((r[i], r[(i + 2) % len(r)])))] = r[i + 1]
    poly = sh.Polygon(coords[outer[::2]], [coords[h[::2]] for h in holes])
    if not poly.is_valid:
        raise ValueError("Ports overlap or leave the frontal chart: " + sh.is_valid_reason(poly))
    ids = np.concatenate([r[::2] for r in rings])
    xy = coords[ids]
    # Refine the interior only; the port loops remain Dirichlet data.
    for _ in range(6):
        tris = Delaunay(xy).simplices
        mid = xy[tris].mean(1)
        ok = sh.contains_xy(poly, *mid.T) & (sh.distance(sh.points(mid), poly.boundary) > 0.048)
        accepted = []
        for point in mid[ok]:
            if np.min(np.linalg.norm(xy - point, axis=1)) > 0.064 and all(
                np.linalg.norm(q - point) > 0.064 for q in accepted
            ):
                accepted.append(point)
        if not accepted:
            break
        xy = np.vstack([xy, accepted])
    if len(xy) > len(ids):
        ids = np.r_[ids, shell.add(lift(xy[len(ids) :], surface))]
    t = Delaunay(xy).simplices
    good = sh.covers(poly, sh.polygons(xy[t]))
    elements = list(ids[t[good]])
    rest = poly.difference(sh.union_all(sh.polygons(xy[t[good]])))
    lookup = dict(zip(map(tuple, xy), ids, strict=True))
    for g in sh.get_parts(sh.constrained_delaunay_triangles(rest)):
        elements.append([lookup[tuple(q)] for q in sh.get_coordinates(g)[:3]])
    for i, j, k in elements:
        face = [i, j, k]
        q = np.array([shell.v[h][[0, 2]] for h in face])
        if np.linalg.det(q[1:] - q[0]) < 0:
            face.reverse()
        center = shell.add(lift(q.mean(0, keepdims=True), surface))[0]
        edges = []
        for u, w in zip(face, face[1:] + face[:1], strict=True):
            key = tuple(sorted((u, w)))
            if key not in mids:
                m = (shell.v[u] + shell.v[w]) / 2
                mids[key] = shell.add(lift(m[None, [0, 2]], surface))[0]
            edges.append(mids[key])
        shell.faces.extend([[face[h], edges[h], center, edges[h - 1]] for h in range(3)])


def cap(shell, r):
    # Discrete harmonic grid spanning an even artist ring.
    from scipy.sparse import lil_matrix
    from scipy.sparse.linalg import spsolve

    h = len(r) // 4
    w = len(r) // 2 - h
    grid = np.arange((h + 1) * (w + 1)).reshape(h + 1, w + 1)
    boundary = np.r_[grid[0, :-1], grid[:-1, -1], grid[-1, :0:-1], grid[:0:-1, 0]]
    inside = grid[1:-1, 1:-1].ravel()
    lap = lil_matrix((grid.size, grid.size))
    lap.setdiag(1)
    for i in inside:
        lap[i, [i + 1, i - 1, i + w + 1, i - w - 1]] = -0.25
    rhs = np.zeros((grid.size, 3))
    rhs[boundary] = np.array(shell.v)[r]
    ids = np.empty(grid.size, int)
    ids[boundary] = r
    ids[inside] = shell.add(spsolve(lap.tocsc(), rhs)[inside])
    for row, q in itertools.pairwise(grid):
        shell.faces.extend(ids[np.stack([row[:-1], row[1:], q[1:], q[:-1]], axis=1)])


def eye_port(shell, points, angle, camera, surface, key, globe):
    from total_head.assembly import contour_lock as lock

    top, bot = lock.lock_aperture(points, angle, camera, surface)
    edge = np.vstack([top, bot[-2:0:-1]])
    center = (edge.min(0) + edge.max(0)) / 2
    frame = lock.rotation(-angle)
    local = (edge - center) @ frame
    size = np.ptp(local, axis=0)
    if size.min() < 0.025:
        raise ValueError("Undersized eye")
    outside = relax_cycle(local, 2) * (1 + np.minimum(0.085 / size, 0.50))
    outside[1::2] = (outside[::2] + np.roll(outside[::2], -1, 0)) / 2
    outer = outside @ frame.T + center
    # Upper and lower lids share canthi, but retain a finite line of contact.
    t = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, len(top)))
    shut = (
        top[:1] + (top[-1] - top[0]) * t[:, None] - np.outer(0.14 * size[1] * np.sin(t * np.pi), frame[:, 1])
    )
    shut = np.vstack([shut, shut[-2:0:-1]])
    shut += 0.002 * (edge - shut)
    rim = shell.add(lift(outer, surface))
    prev = rim
    start = len(shell.faces)
    bands = []
    for alpha in (0.45, 0.80, 1.0):
        q = outer + (edge - outer) * alpha
        closed = outer + (shut - outer) * alpha
        z = -0.012 * alpha
        ids = shell.add(lift(q, surface, z))
        shell.bridge(ids, prev)
        shell.move(key, ids, lift(closed, surface, z))
        prev = ids
        bands.append(ids)
    free = np.concatenate(bands[:-1])
    faces = np.asarray(shell.faces[start:])
    for target in [False, True]:
        pos = np.array(shell.v)
        if target:
            for idx, p in shell.targets[key].items():
                pos[idx] = p
        updated = lock.condition_patch(pos[:, [0, 2]], faces, free)
        pos[free] = lift(updated, surface, np.repeat([-0.0054, -0.0096], len(rim)))
        if target:
            shell.move(key, free, pos[free])
        else:
            for j in free:
                shell.v[j] = pos[j]
    inner = shell.add(lift(edge, surface, 0.022 if globe else 0.003))
    shell.bridge(inner, prev)
    shell.move(key, inner, lift(shut, surface, 0.022 if globe else 0.003))
    return rim, prev, edge, shut, center, size, frame


def eye_insert(a, b, port, index, globe, surface, side):
    _, _, edge, shut, center, size, frame = port
    key = f"Eye_{index}"
    parts = []

    def locate(q, depth):
        return lift(q @ frame.T + center, surface, depth)

    if globe:
        src = b["neutral"].astype(float)
        faces = b["faces"][b["face_parts"] == 1]
        v = src - src[np.unique(faces[faces >= 0])].mean(0)
        scale = size[0] * 1.12 / 3.0
        q = v[:, [0, 2]] * scale
        xyz = np.empty_like(v)
        xyz[:, [0, 2]] = q @ frame.T + center
        distance = surface(center[None])[0] + 0.044 - v[21451:23021, 1].min() * scale
        xyz[:, 1] = distance + v[:, 1] * scale
        radius = np.linalg.norm(v[faces[:, 0]][:, [0, 2]], axis=1)
        mat = np.where(
            b["face_is_iris"][b["face_parts"] == 1],
            "Iris",
            np.where((v[faces[:, 0], 1] < 0) & (radius < 0.68), "Iris", "Sclera"),
        )
        mat[(radius < 0.29) & (v[faces[:, 0], 1] < 0)] = "Pupil"
        actions = {}
        for name, theta, axis in (
            ("LookLeft", 0.14, 2),
            ("LookRight", -0.14, 2),
            ("LookUp", -0.12, 0),
            ("LookDown", 0.12, 0),
        ):
            from scipy.spatial.transform import Rotation

            ctr = np.array([center[0], distance, center[1]])
            actions[name] = Rotation.from_rotvec(np.eye(3)[axis] * theta).apply(xyz - ctr) - (xyz - ctr)
        parts.append(piece(key + ".Globe", xyz, faces, mat, actions)[0])
    else:
        src = a["V0"].astype(float)
        xyz = src.copy()
        actions = {k: np.zeros_like(src) for k in c.EXPORT_CONTROL_CHANNELS[6:]}
        layer = np.full(len(src), "Sclera", dtype="<U16")
        for label, first, last in [("Sclera", 1765, 2247), ("Iris", 2247, 2344), ("Highlight", 2344, 2377)]:
            r = np.arange(first, last)
            if label == "Sclera":
                q = src[r][:, [0, 2]]
                q = (q - (q.max(0) + q.min(0)) / 2) / np.ptp(q, axis=0) * size * [1.34, 1.42]
                depth = 0.046 + (src[r, 1] - src[r, 1].min()) * 0.21
            else:
                q = (src[r][:, [0, 2]] - [0.302, -0.128]) / [0.216, 0.271] * size * [0.56, 0.87]
                depth = 0.030 if label == "Iris" else 0.020
                for k, (dx, dy) in zip(
                    actions, [(0.105, 0), (-0.105, 0), (0, 0.085), (0, -0.085)], strict=True
                ):
                    actions[k][r] = locate(q + [dx, dy] * size, depth) - locate(q, depth)
            xyz[r] = locate(q, depth)
            layer[r] = label
        faces = a["faces"][a["face_slot"] == 1]
        material = layer[faces[:, 0]]
        iris = material == "Iris"
        radius = np.linalg.norm(
            (src[faces[iris, :3]][:, :, [0, 2]].mean(1) - [0.302, -0.128]) / [0.108, 0.136], axis=1
        )
        material[iris] = np.where(radius < 0.43, "Pupil", np.where(radius > 0.85, "Rim", "Iris"))
        parts.append(piece(key + ".Eye", xyz, faces, material, actions)[0])

    src = a["V0"].astype(float)
    faces = a["faces"][a["face_slot"] == 3]
    faces = faces[(src[faces, 0].mean(1) > 0) & (src[faces, 2].mean(1) < 0.05)]
    r = np.unique(faces)
    u = (src[r, 0] - 0.139) / 0.415
    if side < 0:
        u = 1 - u
    original = src[lid_indices(a)]
    base = np.interp(src[r, 0], original[:, 0], original[:, 2])
    clearance = (src[r, 2] - base) * min(1.0, size[1] / 0.21)

    def drape(profile):
        q = (profile[:17] - center) @ frame
        coord = q[0, 0] + u * (q[-1, 0] - q[0, 0])
        height = np.interp(coord, q[:, 0], q[:, 1])
        result = src.copy()
        result[r] = locate(np.c_[coord, height + clearance * 0.61], -0.033 - 0.005 * u)
        return result

    def liner(profile):
        q = profile[:17]
        along = frame[:, 1]
        w = np.sin(np.linspace(0, np.pi, len(q))) ** 0.6
        width = (0.003 + 0.010 * w) * min(1.0, size[1] / 0.20)
        lines = np.vstack([lift(q + np.outer(width * k, along), surface, -0.018) for k in (-0.34, 0.5, 1.35)])
        return np.vstack([drape(profile), lines])

    neutral = liner(edge)
    index = np.arange(len(src), len(neutral)).reshape(3, -1)
    ribbon = np.vstack(
        [np.stack([a[:-1], a[1:], b[1:], b[:-1]], axis=1) for a, b in itertools.pairwise(index)]
    )
    parts.append(
        piece(
            key + ".Lash",
            neutral,
            np.vstack([faces, ribbon]),
            "Lash",
            {key + ".Blink": liner(shut) - neutral},
        )[0]
    )
    return parts


def lid_indices(a):
    start, end = a["loop_offsets"][:2]
    return a["loop_vid"][start:end]


def brow(a, points, camera, surface, index, layers):
    from total_head.assembly import contour_lock as lock

    v = a["V0"].astype(float)
    m = a["faces"][a["face_slot"] == 3]
    m = m[(v[m, 0].mean(1) > 0) & (v[m, 2].mean(1) > 0.05)]
    ids = np.unique(m)
    q = v[ids][:, [0, 2]]
    target = lock.on_rays(points, -0.5, camera)
    for _ in range(8):
        target = lock.on_rays(points, surface(target), camera)
    q = (q - q.min(0)) / np.ptp(q, axis=0)
    if target[:, 0].mean() < 0:
        q[:, 0] = 1 - q[:, 0]
    q = target.min(0) + q * np.ptp(target, axis=0)
    lo, hi = q.min(0), q.max(0) + [0, 0.04]
    occupied = {k for begin, end, k in layers if np.all(end > lo) and np.all(hi > begin)}
    level = next(i for i in range(len(layers) + 1) if i not in occupied)
    layers.append((lo, hi, level))
    clearance = -0.032 - 0.012 * level
    v[ids] = lift(q, surface, clearance)
    delta = np.zeros_like(v)
    delta[ids] = lift(q + [0, 0.04], surface, clearance) - v[ids]
    return piece(f"Brow_{index}", v, m, "Lash", {f"Brow_{index}.BrowUp": delta, "BrowUp": delta})[0]


def oral(a, b, globe, shift):
    if not globe:
        scale = np.array([0.56, 0.35, 0.56])
        v = (a["V0"] - [0, -0.605, -0.534]) * scale + [0, -0.519, -0.534] + shift[92]
        faces = a["faces"][a["face_slot"] == 4]
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components

        edges = faces[:, [0, 1, 2, 3, 0]]
        graph = coo_matrix(
            (np.ones(faces.size), (edges[:, :-1].ravel(), edges[:, 1:].ravel())), shape=(len(v), len(v))
        )
        _, islands = connected_components(graph, directed=False)
        mat = np.where(islands[faces[:, 0]] == islands[3509], "Tongue", "Teeth")
        return piece("Oral_0.Pocket", v, faces, mat, {"JawOpen": a["delta0"][2] * scale})[0]
    src = b["neutral"].astype(float)
    scale = np.array([0.023, 0.013, 0.013])
    xyz = (src - [0, -10.8, -3.45]) * scale + [0, -0.510, -0.534] + shift[92] * 0.42
    faces = b["faces"][b["face_parts"] == 4]
    mat = np.where(faces[:, 0] >= 17039, "Teeth", "Tongue")
    return piece("Oral_0.Dentition", xyz, faces, mat, {"JawOpen": b["expr_deltas"][2] * scale})[0]


def crest(shell, faces, source, mask, name, angle):
    src = faces[source]
    (r,) = loops_of(src)
    (t,) = loops_of(faces[mask])
    if len(t) != len(r):
        raise ValueError("Incompatible crown ring")
    xyz = np.array(shell.v)
    root = xyz[r].mean(0)
    center = xyz[t].mean(0)
    turn = np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]])
    from scipy.spatial.transform import Rotation

    turn = turn @ Rotation.from_rotvec([0, angle, 0]).as_matrix().T
    top = ((xyz - root) @ turn) * [0.65, 0.80, 0.94] + center + [0, 0, 0.14]
    side = np.sign(center[0])
    if side < 0:
        top[:, 0] = 2 * center[0] - top[:, 0]
        src = src[:, ::-1]
        r = r[::-1]
    top[:, 0] += side * max(0.0, 0.015 - (side * top[src, 0]).min())
    offset = min(range(len(t)), key=lambda i: np.linalg.norm(top[r] - xyz[np.roll(t, i)]))
    t = np.roll(t, offset)
    ids = np.unique(src)
    mapping = np.zeros(len(xyz), int)
    mapping[ids] = shell.add(top[ids])
    shell.faces.extend(mapping[src])
    shell.bridge(t, mapping[r])
    delta = np.zeros_like(top[ids])
    delta[:, 0] = 0.24 * np.maximum(0, top[ids, 2] - center[2] - 0.15)
    shell.move(name + ".Flick", mapping[ids], top[ids] + delta)


def bind_observations(meta, data, observed, reference):
    """Associate the model's active instances with visible evidence; user rows remain immutable."""
    from scipy.optimize import linear_sum_assignment
    from scipy.spatial.distance import cdist

    if meta["image_sha256"] != observed["image_sha256"]:
        raise ValueError("Portrait hash mismatch")
    ids = active(meta, data)
    valid = active(observed, reference)
    packet = {k: v.copy() for k, v in data.items()}
    associations = {}
    for kind in (1, 2, 3):
        rows = ids[(data["slot_part_type"][ids] == kind) & (data["slot_user_injected"][ids] == 0)]
        refs = valid[
            (reference["slot_part_type"][valid] == kind) & (reference["slot_user_injected"][valid] == 0)
        ]

        def centers(d, ix):
            b = d["slot_box_2d"][ix]
            return (b[:, :2] + b[:, 2:]) * 0.5

        dist = cdist(centers(data, rows), centers(reference, refs))
        u, v = linear_sum_assignment(dist)
        for i, j in zip(u, v, strict=True):
            if dist[i, j] > 0.22:
                continue
            src, dst = int(refs[j]), int(rows[i])
            packet["slot_contour_2d"][dst] = reference["slot_contour_2d"][src]
            packet["slot_box_2d"][dst] = reference["slot_box_2d"][src]
            packet["slot_sim3_pose"][dst, 5] = reference["slot_sim3_pose"][src, 5]
            associations[str(dst)] = src
    return {
        **meta,
        "camera": observed["camera"],
        "model_camera": meta["camera"],
        "observed_slots": associations,
        "cache_sha256": observed.get("cache_sha256"),
    }, packet


def assemble(meta, data):
    from total_head.assembly import contour_lock as lock

    slots = active(meta, data)
    cat, a, loops = masters.load_approved(MASTER)
    groups = defaultdict(list)
    for i in slots:
        groups[c.DYNAMIC_PART_TYPES[data["slot_part_type"][i]]].append(int(i))
    if len(groups["cranium"]) > 1 or len(groups["oral_nasal"]) > 1:
        raise ValueError("Overlapping base or oral ports")
    if np.any((data["slot_subtype"][slots] > 1) & (data["slot_part_type"][slots] != 4)):
        raise ValueError("Unapproved morphology")
    globe = any(data["slot_subtype"][i] == 1 for i in slots)
    if globe and c.sha256_file(ICT) != "7d893f85835f7fdcf3f26aed0ecd7601a18be769c533e40a897fa0b8b27e22d5":
        raise ValueError("ICT revision changed")
    b = c.load_npz_strict(ICT) if globe else None
    camera = meta["camera"]

    def pixels(i):
        return data["slot_contour_2d"][i] * [camera["width_px"], camera["height_px"]]

    faces = a["faces"][a["face_slot"] == 0]
    v = a["V0"].astype(float)
    shell = Shell(a)
    parts = []
    x, y, z = v[faces].mean(1).T
    front = (abs(x) < 0.56) & (y < -0.28) & (z > -0.38) & (z < 0.59)
    rim = loops_of(faces[front])[0]
    surface = depth_field(a, rim)
    excluded = front.copy()
    lips = np.r_[loops["upper_lip"], loops["lower_lip"][-2:0:-1]]
    if groups["oral_nasal"]:
        i = groups["oral_nasal"][0]
        pts = pixels(i)
        shift, opened = (
            lock.lock_mouth(v, loops, pts, camera, a["delta0"][2])
            if np.ptp(pts[:, 0]) > 0
            else (np.zeros_like(v), 0.0)
        )
        shell.v = list(v + shift)
        parts.append(oral(a, b, data["slot_subtype"][i] == 1, shift))
        oral_faces = faces[pocket(faces, lips)]
        for j, k in enumerate(("JawOpen", "Smile_L", "Smile_R"), 2):
            d = a["delta0"][j].copy()
            d[v[:, 2] > -0.39] = 0
            shell.drives[k] = d * (1.0 - opened if k == "JawOpen" else 0.72)
    else:
        bag = pocket(faces, lips)
        excluded |= bag
        # Remove the lip folds as well as the cavity before closing the port.
        for _ in range(3):
            bag = np.isin(faces, np.unique(faces[bag])).any(1)
        (r,) = loops_of(faces[bag])
        excluded |= bag
        cap(shell, r)
        lips = np.array([], int)
    side_ports = {s: (s * x > 0.5) & (y > -0.03) & (y < 0.29) & (z < 0.02) & (z > -0.39) for s in (-1, 1)}
    attached = set()
    for j, i in enumerate(groups["ear_appendage"]):
        bx = data["slot_box_2d"][i]
        s = 1 if bx[0] + bx[2] >= 1 else -1
        if bx[1] + bx[3] < 0.50:
            mask = (z > 0.85) & (s * x > 0)
            if np.any(mask & excluded):
                raise ValueError("Occupied crown")
            crest(shell, faces, side_ports[1], mask, f"Ear_{j}", data["slot_sim3_pose"][i, 5])
            excluded |= mask
        else:
            if s in attached:
                raise ValueError("Occupied side port")
            attached.add(s)
            ids = np.unique(faces[side_ports[s]])
            h = np.maximum(0, s * v[ids, 0] - 0.60)
            shell.move(f"Ear_{j}.Flick", ids, v[ids] + h[:, None] * [0, 0.27, 0.18])
    for s, mask in side_ports.items():
        if s not in attached:
            excluded |= mask
            (r,) = loops_of(faces[mask])
            cap(shell, r)
    shell.faces.extend(faces[~excluded])
    border = v[rim][:, [0, 2]]
    inner = relax_cycle(border, 3) * [0.975, 0.968]
    inner[1::2] = (inner[::2] + np.roll(inner[::2], -1, 0)) / 2
    inner_id = shell.add(lift(inner, surface))
    start = len(shell.faces)
    shell.bridge(rim, inner_id)
    stop = len(shell.faces)
    ports = []
    eyes = []
    for j, i in enumerate(groups["eye_socket"]):
        angle = float(data["slot_sim3_pose"][i, 5])
        is_globe = bool(data["slot_subtype"][i])
        port = eye_port(shell, pixels(i), angle, camera, surface, f"Eye_{j}.Blink", is_globe)
        ports.append(port[0])
        eyes.append(port[1])
        parts.extend(eye_insert(a, b, port, j, is_globe, surface, np.sign(port[4][0])))
    begin = len(shell.faces)
    tile(shell, inner_id, ports, surface)
    patch = np.asarray(shell.faces[start:stop] + shell.faces[begin:])
    updated = lock.condition_patch(np.array(shell.v)[:, [0, 2]], patch, inner_id)
    for idx, p in zip(inner_id, lift(updated, surface), strict=True):
        shell.v[idx] = p
    layers = []
    for j, i in enumerate(groups["brow_card"]):
        parts.append(brow(a, pixels(i), camera, surface, j, layers))
    skin, idx = shell.finish()
    if len(lips):
        in_bag = np.isin(skin.f, idx[np.unique(oral_faces)]).all(1)
        skin.materials = skin.materials.astype("<U16")
        skin.materials[in_bag] = "Cavity"
    if len(eyes) == 2:
        left = int(np.argmax([skin.v[idx[ids], 0].mean() for ids in eyes]))
        for j in range(len(eyes)):
            side = "L" if j == left else "R"
            for p in [skin, *parts]:
                key = f"Eye_{j}.Blink"
                if key in p.actions:
                    p.actions["Blink_" + side] = p.actions[key]
    return [skin, *parts], {
        "slots": dict(groups),
        "eye_loops": [idx[e].tolist() for e in eyes],
        "lip_loop": idx[lips].tolist(),
        "neck": idx[loops["neck"]].tolist(),
        "source": cat["master_sha256"],
    }
