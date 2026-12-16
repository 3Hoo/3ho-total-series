"""Seam-constrained headless Blender 5.2 LSCM UV unwrapper and chart packer for K in {3, 4} meshes."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

_PKG_ROOT = str(Path(__file__).resolve().parents[1])
if _PKG_ROOT not in sys.path:
    sys.path.insert(0, _PKG_ROOT)

from total_core.paths import resolve_blender_bin

BLENDER = str(resolve_blender_bin())


def _blender_worker(folder: Path) -> None:
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    data = np.load(folder / "input.npz")
    f = data["f"]
    k = int(f.shape[1])
    mesh = bpy.data.meshes.new("Mesh")
    mesh.from_pydata(data["v"].tolist(), [], f.tolist())
    mesh.update()
    obj = bpy.data.objects.new("Mesh", mesh)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    cuts_arr = data["cuts"]
    cuts = {tuple(sorted((int(a), int(b)))) for a, b in cuts_arr.tolist()} if len(cuts_arr) else set()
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
            uv_layer = mesh.uv_layers.active.data
            arr = np.empty((len(mesh.polygons), k, 2), dtype=np.float64)
            for fi, poly in enumerate(mesh.polygons):
                ls = poly.loop_start
                for ci in range(k):
                    arr[fi, ci] = uv_layer[ls + ci].uv[:]
            results[method] = arr
    np.savez(folder / "unwrap.npz", **results)


def corner_crosses(q: np.ndarray) -> np.ndarray:
    e = np.roll(q, -1, axis=1) - q
    n = np.roll(e, -1, axis=1)
    return e[:, :, 0] * n[:, :, 1] - e[:, :, 1] * n[:, :, 0]


def polygon_signed_area_2d(q: np.ndarray) -> np.ndarray:
    nxt = np.roll(q, -1, axis=1)
    return 0.5 * (q[:, :, 0] * nxt[:, :, 1] - q[:, :, 1] * nxt[:, :, 0]).sum(axis=1)


def find_uv_overlaps(q: np.ndarray) -> np.ndarray:
    import shapely

    polygons = shapely.polygons(q)
    i, j = shapely.STRtree(polygons).query(polygons)
    take = i < j
    i, j = i[take], j[take]
    hit = shapely.relate_pattern(polygons[i], polygons[j], "T********")
    return np.column_stack((i[hit], j[hit]))


def convexify_uv_quads(q: np.ndarray) -> np.ndarray:
    from scipy.optimize import minimize

    if q.shape[1] != 4 or corner_crosses(q).min() > 0:
        return q
    uv, ids = np.unique(q.reshape(-1, 2), axis=0, return_inverse=True)
    ids = ids.reshape(-1, 4)
    unit = np.median(np.linalg.norm(q - np.roll(q, 1, axis=1), axis=2))
    if unit <= 0:
        return q
    base = uv / unit

    def loss(flat: np.ndarray) -> tuple[float, np.ndarray]:
        p = flat.reshape(-1, 2)
        points = p[ids]
        err = np.minimum(corner_crosses(points) - 0.005, 0)
        edge = np.roll(points, -1, axis=1) - points
        grad = (
            np.roll(edge, -1, axis=1) * err[:, :, None]
            - np.roll(edge, 1, axis=1) * np.roll(err, 1, axis=1)[:, :, None]
        )
        grad = grad[:, :, ::-1] * [1, -1]
        delta = p - base
        g = delta * 0.002
        np.add.at(g, ids, np.roll(grad, 1, axis=1) - grad)
        return float(0.5 * ((err**2).sum() + 0.002 * (delta**2).sum())), g.ravel()

    fit = minimize(loss, base.ravel(), jac=True, method="L-BFGS-B", options={"maxiter": 60})
    return fit.x.reshape(-1, 2)[ids] * unit


def face_components(neighbors: list[set[int]], subset, conflicts: dict[int, set[int]] | None = None):
    pending = set(subset)
    for start in sorted(pending):
        if start not in pending:
            continue
        group: set[int] = set()
        queue = deque([start])
        while queue:
            i = queue.popleft()
            if i not in pending or (conflicts and conflicts[i] & group):
                continue
            pending.remove(i)
            group.add(i)
            queue.extend(neighbors[i] & pending)
        yield np.array(sorted(group))


def _intrinsic_fallback_polygon(pts_3d: np.ndarray) -> np.ndarray:
    k = len(pts_3d)
    if k == 4:
        lengths = np.linalg.norm(pts_3d - np.roll(pts_3d, 1, axis=0), axis=1)
        h, w = lengths.reshape(2, 2).mean(0)
        return np.array([[[0.0, 0.0], [w, 0.0], [w, h], [0.0, h]]], dtype=np.float64)
    a = float(np.linalg.norm(pts_3d[1] - pts_3d[0]))
    b = float(np.linalg.norm(pts_3d[2] - pts_3d[0]))
    c = float(np.linalg.norm(pts_3d[2] - pts_3d[1]))
    a = max(a, 1.0e-7)
    cos_t = np.clip((a * a + b * b - c * c) / max(2.0 * a * b, 1.0e-12), -1.0, 1.0)
    sin_t = float(np.sqrt(max(1.0 - cos_t * cos_t, 1.0e-12)))
    return np.array([[[0.0, 0.0], [a, 0.0], [b * cos_t, max(b * sin_t, 1.0e-7)]]], dtype=np.float64)


def extract_valid_charts(
    candidates: dict[str, np.ndarray],
    neighbors: list[set[int]],
    xyz: np.ndarray,
):
    k = xyz.shape[1]
    for ids in face_components(neighbors, range(len(xyz))):
        trials = []
        for method, raw in candidates.items():
            q = raw[ids].copy()
            if not np.isfinite(q).all():
                continue
            if np.median(polygon_signed_area_2d(q)) < 0:
                q[:, :, 0] *= -1
            if k == 4:
                q = convexify_uv_quads(q)
            edge_l2 = np.sum((np.roll(q, -1, axis=1) - q) ** 2, axis=-1).mean(axis=1)
            min_cross = np.maximum(1.0e-15, 1.0e-3 * edge_l2)
            good = (corner_crosses(q) > min_cross[:, None]).all(1) & (polygon_signed_area_2d(q) > 1.0e-15)
            valid = np.flatnonzero(good)
            hits = valid[find_uv_overlaps(q[good])] if good.any() else np.empty((0, 2), int)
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
        for group in face_components(neighbors, ids[good], conflicts):
            yield group, q[np.searchsorted(ids, group)], method
        for i in ids[~good]:
            yield np.array([i]), _intrinsic_fallback_polygon(xyz[i]), "intrinsic"


def pack_uv_charts(
    charts: list[tuple[np.ndarray, np.ndarray, str]],
    area_3d: np.ndarray,
    hero_mask: np.ndarray | None = None,
    *,
    hero_scale: float = 1.4,
    gutter: float = 0.003,
    pad: float = 0.0205,
) -> tuple[np.ndarray, float]:
    if not charts:
        raise ValueError("No UV charts to pack")
    arities = {int(q.shape[1]) for _, q, _ in charts}
    if len(arities) != 1:
        raise ValueError(f"Homogeneous face arity required across UV charts, got {sorted(arities)}")
    k = next(iter(arities))
    rects = []
    chart = np.empty((len(area_3d), k, 2), dtype=np.float64)
    for ids, q, _ in charts:
        q = q - q.min((0, 1))
        uv_a = float(polygon_signed_area_2d(q).sum())
        scale = np.sqrt(max(float(area_3d[ids].sum()), 1.0e-12) / max(uv_a, 1.0e-12))
        is_hero = bool(hero_mask[ids[0]]) if hero_mask is not None else False
        q = q * (scale * (hero_scale if is_hero else 1.0))
        w, h = q.max((0, 1))
        if h > w:
            q = np.stack([q[:, :, 1], w - q[:, :, 0]], axis=-1)
            w, h = h, w
        chart[ids] = q
        rects.append((float(w), float(h), ids))
    rects.sort(key=lambda r: -r[1])
    span = 1.0 - 2.0 * pad

    def place(scale: float) -> np.ndarray | None:
        x = y = row = 0.0
        offsets = np.empty((len(chart), 1, 2), dtype=np.float64)
        for w, h, ids in rects:
            ws, hs = w * scale, h * scale
            if x + ws > span:
                x, y, row = 0.0, y + row + gutter, 0.0
            if ws > span or y + hs > span:
                return None
            offsets[ids] = [x, y]
            row = max(row, hs)
            x += ws + gutter
        return offsets

    lo, hi = 0.0, 1.0 / max(max(r[0] for r in rects), 1.0e-9)
    for _ in range(30):
        mid = (lo + hi) * 0.5
        if place(mid) is not None:
            lo = mid
        else:
            hi = mid
    if lo <= 0.0:
        raise ValueError("Cannot fit UV chart gutters inside [0, 1]")
    return (pad + chart * lo + place(lo)).astype(np.float32), gutter


def run_blender_lscm(
    v: np.ndarray,
    f: np.ndarray,
    cuts: set[tuple[int, int]],
    *,
    blender_bin: str = BLENDER,
    work_dir: Path | None = None,
) -> dict[str, np.ndarray]:
    if work_dir is not None:
        work_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="total_uv_", dir=work_dir) as td:
        folder = Path(td)
        cuts_arr = np.array(sorted(cuts), dtype=np.int32) if cuts else np.zeros((0, 2), dtype=np.int32)
        np.savez(folder / "input.npz", v=np.asarray(v, dtype=np.float64), f=np.asarray(f, dtype=np.int32), cuts=cuts_arr)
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
            return {key: np.asarray(result[key], dtype=np.float64) for key in result.files}


def _face_areas_3d(xyz: np.ndarray) -> np.ndarray:
    k = xyz.shape[1]
    if k == 3:
        return 0.5 * np.linalg.norm(np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0]), axis=-1)
    tri = xyz[:, [0, 1, 2, 0, 2, 3]].reshape(-1, 2, 3, 3)
    return 0.5 * np.linalg.norm(np.cross(tri[:, :, 1] - tri[:, :, 0], tri[:, :, 2] - tri[:, :, 0]), axis=-1).sum(1)


def auto_seam_edges(
    v: np.ndarray,
    f: np.ndarray,
    *,
    dihedral_deg: float = 42.0,
    seed_cuts: set[tuple[int, int]] | list[list[int]] | tuple = (),
) -> tuple[set[tuple[int, int]], list[set[int]]]:
    """Builds non-closed UV cut seams from boundaries, sharp dihedral creases, and planar bisection of closed charts."""
    verts = np.asarray(v, dtype=np.float64)
    faces = np.asarray(f, dtype=np.int32)
    k = faces.shape[1]

    edges: dict[tuple[int, int], list[int]] = defaultdict(list)
    for fi, poly in enumerate(faces.tolist()):
        for idx in range(k):
            a, b = poly[idx], poly[(idx + 1) % k]
            edges[(a, b) if a < b else (b, a)].append(fi)

    cuts = {tuple(sorted((int(a), int(b)))) for a, b in seed_cuts}
    cuts.intersection_update(edges)

    if k == 3:
        fn = np.cross(verts[faces[:, 1]] - verts[faces[:, 0]], verts[faces[:, 2]] - verts[faces[:, 0]])
    else:
        fn = np.cross(verts[faces[:, 1]] - verts[faces[:, 0]], verts[faces[:, 2]] - verts[faces[:, 0]]) + np.cross(
            verts[faces[:, 2]] - verts[faces[:, 0]], verts[faces[:, 3]] - verts[faces[:, 0]]
        )
    fn = fn / np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1.0e-12)
    cos_thresh = float(np.cos(np.radians(dihedral_deg)))

    for edge, adj in edges.items():
        if len(adj) != 2 or float(np.dot(fn[adj[0]], fn[adj[1]])) < cos_thresh:
            cuts.add(edge)

    def build_neighbors() -> list[set[int]]:
        nbs = [set() for _ in range(len(faces))]
        for edge, adj in edges.items():
            if edge not in cuts and len(adj) == 2:
                i, j = adj
                nbs[i].add(j)
                nbs[j].add(i)
        return nbs

    neighbors = build_neighbors()
    centers = verts[faces].mean(axis=1)

    # Any closed chart (0 cut/boundary edges) cannot flatten in LSCM; bisect it cleanly along its median plane.
    for comp in list(face_components(neighbors, range(len(faces)))):
        comp_set = set(int(i) for i in comp)
        has_boundary = False
        for fi in comp:
            poly = faces[fi].tolist()
            for idx in range(k):
                a, b = poly[idx], poly[(idx + 1) % k]
                ek = (a, b) if a < b else (b, a)
                if ek in cuts or len(edges[ek]) != 2:
                    has_boundary = True
                    break
            if has_boundary:
                break
        if has_boundary or len(comp) < 4:
            continue
        pts_c = centers[comp]
        centered = pts_c - pts_c.mean(axis=0)
        _, _, vt = np.linalg.svd(centered, full_matrices=False)
        axis = vt[1] if len(vt) > 1 else vt[0]
        proj = centered @ axis
        side = {int(fi): bool(proj[idx] >= np.median(proj)) for idx, fi in enumerate(comp)}
        for edge, adj in edges.items():
            if len(adj) == 2 and adj[0] in comp_set and adj[1] in comp_set and side[adj[0]] != side[adj[1]]:
                cuts.add(edge)

    return cuts, build_neighbors()


def unwrap_mesh_lscm_uv(
    v: np.ndarray,
    f: np.ndarray,
    *,
    seam_edges: set[tuple[int, int]] | list[list[int]] | tuple = (),
    auto_seams: bool = True,
    dihedral_deg: float = 42.0,
    hero_face_mask: np.ndarray | None = None,
    hero_scale: float = 1.0,
    gutter: float = 0.003,
    pad: float = 0.0205,
    blender_bin: str = BLENDER,
    work_dir: Path | None = None,
) -> tuple[np.ndarray, dict]:
    """Unwraps any homogeneous `[F, 3]` or `[F, 4]` mesh into non-overlapping corner UVs `[F, K, 2]`."""
    verts = np.asarray(v, dtype=np.float64)
    faces = np.asarray(f, dtype=np.int32)
    if faces.ndim != 2 or faces.shape[1] not in (3, 4) or len(faces) == 0:
        raise ValueError(f"Expected non-empty [F, 3|4] face array, got {faces.shape}")

    xyz = verts[faces]
    area_3d = _face_areas_3d(xyz)
    if np.any(area_3d <= 0) or not np.isfinite(area_3d).all():
        raise ValueError("Degenerate face encountered during LSCM UV unwrap")

    if auto_seams:
        cuts, neighbors = auto_seam_edges(verts, faces, dihedral_deg=dihedral_deg, seed_cuts=seam_edges)
    else:
        edges: dict[tuple[int, int], list[int]] = defaultdict(list)
        k = faces.shape[1]
        for fi, poly in enumerate(faces.tolist()):
            for idx in range(k):
                a, b = poly[idx], poly[(idx + 1) % k]
                edges[(a, b) if a < b else (b, a)].append(fi)
        cuts = {tuple(sorted((int(a), int(b)))) for a, b in seam_edges}
        cuts.intersection_update(edges)
        neighbors = [set() for _ in range(len(faces))]
        for edge, adj in edges.items():
            if edge not in cuts and len(adj) == 2:
                i, j = adj
                neighbors[i].add(j)
                neighbors[j].add(i)

    candidates = run_blender_lscm(verts, faces, cuts, blender_bin=blender_bin, work_dir=work_dir)
    charts = list(extract_valid_charts(candidates, neighbors, xyz))
    uv_packed, used_gutter = pack_uv_charts(
        charts, area_3d, hero_face_mask, hero_scale=hero_scale, gutter=gutter, pad=pad
    )
    signs = corner_crosses(uv_packed.astype(np.float64))
    if signs.min() <= 0 or uv_packed.min() < pad - 0.001 or uv_packed.max() > 1.0 - pad + 0.001:
        raise ValueError("Invalid packed UV orientation or bounds")
    overlaps = len(find_uv_overlaps(uv_packed))
    if overlaps:
        raise ValueError(f"{overlaps} overlapping UV face pairs")

    uv_area = polygon_signed_area_2d(uv_packed.astype(np.float64))
    stats = {
        "face_arity": int(faces.shape[1]),
        "uv_flips": int((signs <= 0).any(axis=1).sum()),
        "overlaps": int(overlaps),
        "seam_edges": int(len(cuts)),
        "chart_count": int(len(charts)),
        "methods": dict(Counter(method for _, _, method in charts)),
        "gutter": float(used_gutter),
        "occupied_area": float(uv_area.sum()),
        "mean_texel_density": float(np.sqrt(uv_area.sum() / area_3d.sum())),
    }
    return uv_packed, stats


if __name__ == "__main__":
    _blender_worker(Path(sys.argv[-1]))
