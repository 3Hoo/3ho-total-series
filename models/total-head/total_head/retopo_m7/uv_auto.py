"""Seam-constrained Blender unwrap and per-island density normalization for SkinProceduralM7."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

BLENDER = os.environ.get(
    "BLENDER_BIN", r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
)


def _blender(folder):
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    data = np.load(folder / "input.npz")
    mesh = bpy.data.meshes.new("Skin")
    mesh.from_pydata(data["v"].tolist(), [], data["f"].tolist())
    mesh.update()
    obj = bpy.data.objects.new("Skin", mesh)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    cuts = set(map(tuple, data["cuts"]))
    for e in mesh.edges:
        e.use_seam = tuple(sorted(e.vertices)) in cuts
    mesh.uv_layers.new(name="UV0")
    bpy.context.scene.tool_settings.use_uv_select_sync = True
    results = {}
    for method in ("CONFORMAL", "MINIMUM_STRETCH"):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        status = bpy.ops.uv.unwrap(
            method=method,
            fill_holes=True,
            iterations=25,
            no_flip=True,
            margin=0.003,
            correct_aspect=False,
        )
        bpy.ops.object.mode_set(mode="OBJECT")
        if "FINISHED" in status:
            results[method] = np.array(
                [p.uv[:] for p in mesh.uv_layers.active.data]
            ).reshape(-1, 4, 2)
    np.savez(folder / "unwrap.npz", **results)


def _layout(g, v, f, inside):
    from collections import defaultdict

    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra

    edges = defaultdict(list)
    for i, face in enumerate(f.tolist()):
        for a, b in zip(face, face[1:] + face[:1]):
            edges[min(a, b), max(a, b)].append(i)
    cuts = {tuple(sorted(e)) for e in g.get("seam_hint_edges", ())}
    loops = g.get("ear_loops", ())
    if isinstance(loops, dict):
        loops = loops.values()
    for loop in loops:
        cuts.update(tuple(sorted(e)) for e in zip(loop, np.roll(loop, -1)))
    cuts.intersection_update(edges)
    center = v[f].mean(1)
    x, y, z = center.T
    width = np.ptp(v[:, 0])
    height = np.ptp(v[:, 2])
    front = (y < 0) & ~inside
    if not front.any() or not (~front & ~inside).any():
        front = (y < np.median(y[~inside])) & ~inside
    region = front.astype(int)
    if not cuts:
        lateral = (np.abs(x) > 0.37 * width) & (np.abs(y) < 0.19 * width)
        ear = (
            lateral
            & (z > v[:, 2].min() + 0.31 * height)
            & (z < v[:, 2].min() + 0.59 * height)
        )
        region[ear] = 2
    region[inside] = 3
    for feature in [*g.get("eyes", ()), *g.get("mouths", ())]:
        rings = np.asarray(feature["rings"])
        band = np.isin(f, rings).all(1)
        region[band & ~inside] = 1
        rows = np.vstack((rings[:1], feature["cuff_rings"]))
        for a, b in zip(rows[:-1, 0], rows[1:, 0]):
            cuts.add(tuple(sorted((a, b))))
    a, b = np.array(list(edges)).T
    mid = (v[a] + v[b]) * 0.5
    cost = np.linalg.norm(v[a] - v[b], axis=1) * (
        1 + (12 * mid[:, 0] / width) ** 2 + 500 * (mid[:, 1] < 0)
    )
    neck = np.asarray(g["neck"])
    back = neck[np.argmax(v[neck, 1] - abs(v[neck, 0]))]
    graph = csr_matrix((cost, (a, b)), shape=(len(v), len(v)))
    dist, prev = dijkstra(graph, directed=False, indices=back, return_predecessors=True)
    score = v[:, 2] - 0.35 * abs(v[:, 0]) + np.minimum(v[:, 1], 0)
    crown = np.argmax(np.where(np.isfinite(dist), score, -np.inf))
    path = set()
    if prev[crown] >= 0:
        while crown != back:
            path.add(tuple(sorted((crown, prev[crown]))))
            crown = prev[crown]
    cuts.update(path)
    for edge, adj in edges.items():
        if len(adj) != 2 or region[adj[0]] != region[adj[1]]:
            cuts.add(edge)
    cuts.intersection_update(edges)
    neighbors = [set() for _ in f]
    for edge, adj in edges.items():
        if edge not in cuts:
            i, j = adj
            neighbors[i].add(j)
            neighbors[j].add(i)
    return cuts, neighbors, region, len(path)


def _components(neighbors, subset, conflicts=None):
    from collections import deque

    pending = set(subset)
    for start in sorted(pending):
        if start not in pending:
            continue
        group = set()
        queue = deque([start])
        while queue:
            i = queue.popleft()
            if i not in pending or (conflicts and conflicts[i] & group):
                continue
            pending.remove(i)
            group.add(i)
            queue.extend(neighbors[i] & pending)
        yield np.array(sorted(group))


def _corners(q):
    e = np.roll(q, -1, axis=1) - q
    n = np.roll(e, -1, axis=1)
    return e[:, :, 0] * n[:, :, 1] - e[:, :, 1] * n[:, :, 0]


def _overlaps(q):
    import shapely

    polygons = shapely.polygons(q)
    i, j = shapely.STRtree(polygons).query(polygons)
    take = i < j
    i, j = i[take], j[take]
    hit = shapely.relate_pattern(polygons[i], polygons[j], "T********")
    return np.column_stack((i[hit], j[hit]))


def _convexify(q):
    from scipy.optimize import minimize

    if _corners(q).min() > 0:
        return q
    uv, ids = np.unique(q.reshape(-1, 2), axis=0, return_inverse=True)
    ids = ids.reshape(-1, 4)
    unit = np.median(np.linalg.norm(q - np.roll(q, 1, axis=1), axis=2))
    if unit <= 0:
        return q
    base = uv / unit

    def loss(flat):
        p = flat.reshape(-1, 2)
        points = p[ids]
        err = np.minimum(_corners(points) - 0.005, 0)
        edge = np.roll(points, -1, axis=1) - points
        grad = (
            np.roll(edge, -1, axis=1) * err[:, :, None]
            - np.roll(edge, 1, axis=1) * np.roll(err, 1, axis=1)[:, :, None]
        )
        grad = grad[:, :, ::-1] * [1, -1]
        delta = p - base
        g = delta * 0.002
        np.add.at(g, ids, np.roll(grad, 1, axis=1) - grad)
        return 0.5 * ((err**2).sum() + 0.002 * (delta**2).sum()), g.ravel()

    fit = minimize(
        loss, base.ravel(), jac=True, method="L-BFGS-B", options={"maxiter": 60}
    )
    return fit.x.reshape(-1, 2)[ids] * unit


def _charts(candidates, neighbors, xyz):
    for ids in _components(neighbors, range(len(xyz))):
        trials = []
        for method, raw in candidates.items():
            q = raw[ids].copy()
            if not np.isfinite(q).all():
                continue
            if np.median(_corners(q)) < 0:
                q[:, :, 0] *= -1
            q = _convexify(q)
            good = (_corners(q) > 1e-15).all(1)
            valid = np.flatnonzero(good)
            hits = valid[_overlaps(q[good])] if good.any() else np.empty((0, 2), int)
            score = int((~good).sum()) + len(hits)
            trials.append((score, method, q, good, hits))
        if not trials:
            raise ValueError("Blender returned no finite UV solution")
        _, method, q, good, hits = min(trials, key=lambda row: row[0])
        if len(hits):
            conflicts = {i: set() for i in ids}
            for i, j in ids[hits]:
                conflicts[i].add(j)
                conflicts[j].add(i)
        else:
            conflicts = None
        for group in _components(neighbors, ids[good], conflicts):
            yield group, q[np.searchsorted(ids, group)], method
        for i in ids[~good]:
            # Unfold a residual concave quad in its intrinsic opposite-edge metric.
            lengths = np.linalg.norm(xyz[i] - np.roll(xyz[i], 1, axis=0), axis=1)
            h, w = lengths.reshape(2, 2).mean(0)
            yield (
                np.array([i]),
                np.array([[[0, 0], [w, 0], [w, h], [0, h]]]),
                "intrinsic",
            )


def _pack(charts, area, hero):
    rects = []
    chart = np.empty((len(area), 4, 2))
    for ids, q, _ in charts:
        q = q - q.min((0, 1))
        scale = np.sqrt(area[ids].sum() / (_corners(q).sum() * 0.25))
        q *= scale * (1.4 if hero[ids[0]] else 1)
        w, h = q.max((0, 1))
        if h > w:
            q = np.stack([q[:, :, 1], w - q[:, :, 0]], axis=-1)
            w, h = h, w
        chart[ids] = q
        rects.append((w, h, ids))
    rects.sort(key=lambda r: -r[1])
    gutter = 0.003

    def place(scale):
        x = y = row = 0.0
        offsets = np.empty((len(chart), 1, 2))
        for w, h, ids in rects:
            w, h = w * scale, h * scale
            if x + w > 0.959:
                x, y, row = 0, y + row + gutter, 0
            if w > 0.959 or y + h > 0.959:
                return None
            offsets[ids] = [x, y]
            row = max(row, h)
            x += w + gutter
        return offsets

    lo, hi = 0.0, 1 / max(r[0] for r in rects)
    for _ in range(30):
        mid = (lo + hi) * 0.5
        if place(mid) is not None:
            lo = mid
        else:
            hi = mid
    if not lo:
        raise ValueError("Cannot fit chart gutters")
    return (0.0205 + chart * lo + place(lo)).astype(np.float32), gutter


def unwrap_procedural_skin_uv(g, *, blender_bin=BLENDER) -> tuple[np.ndarray, dict]:
    """Return UV0[F,4,2] in face order and audited linear texel densities."""
    from collections import Counter

    v, f, inside = (
        np.asarray(g["v"], float),
        np.asarray(g["f"], int),
        np.asarray(g["inside"], bool),
    )
    xyz = v[f]
    tri = xyz[:, [0, 1, 2, 0, 2, 3]].reshape(-1, 2, 3, 3)
    area = (
        np.linalg.norm(
            np.cross(tri[:, :, 1] - tri[:, :, 0], tri[:, :, 2] - tri[:, :, 0]), axis=-1
        ).sum(1)
        * 0.5
    )
    if np.any(area <= 0) or not np.isfinite(area).all():
        raise ValueError("Degenerate Skin face")
    cuts, neighbors, region, path_length = _layout(g, v, f, inside)
    runs = Path(__file__).resolve().parents[2] / "runs"
    runs.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="skin_uv_", dir=runs) as td:
        folder = Path(td)
        np.savez(folder / "input.npz", v=v, f=f, cuts=np.array(sorted(cuts), int))
        run = subprocess.run(
            [
                str(blender_bin),
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "-t",
                "4",
                "--python-exit-code",
                "1",
                "-P",
                str(Path(__file__).resolve()),
                "--",
                td,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=180,
            check=False,
        )
        if run.returncode:
            raise RuntimeError(run.stdout.decode(errors="replace")[-3000:])
        with np.load(folder / "unwrap.npz") as result:
            charts = list(_charts(dict(result), neighbors, xyz))
    front = region == 1
    back = region == 0
    if not front.any() or not back.any():
        raise ValueError("Distinct front and back exterior regions required")
    chart, gutter = _pack(charts, area, front)
    signs = _corners(chart.astype(float))
    if signs.min() <= 0 or chart.min() < 0.02 or chart.max() > 0.98:
        raise ValueError("Invalid packed UV orientation or bounds")
    overlaps = len(_overlaps(chart))
    if overlaps:
        raise ValueError(f"{overlaps} overlapping UV face pairs")
    uv_area = signs.mean(1)

    def density(mask):
        return float(np.sqrt(uv_area[mask].sum() / area[mask].sum()))

    stats = {
        "td_front": density(front),
        "td_back": density(back),
        "hero_scale": 1.4,
        "new_uv_flips": int((signs[~inside] <= 0).any(1).sum()),
        "overlaps": overlaps,
        "seam_edges": len(cuts),
        "posterior_edges": path_length,
        "chart_count": len(charts),
        "methods": dict(Counter(method for _, _, method in charts)),
        "gutter": gutter,
        "occupied_area": float(uv_area.sum()),
    }
    if stats["td_front"] <= stats["td_back"]:
        raise ValueError("Insufficient hero chart density")
    return chart, stats


if __name__ == "__main__":
    _blender(Path(sys.argv[-1]))
