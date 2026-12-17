"""Head-specific seam layout and hero-density LSCM UV unwrap delegating to `total_core.uv_unwrap`."""

from collections import Counter, defaultdict
from pathlib import Path
import sys

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from total_core.uv_unwrap import (
    BLENDER,
    _blender_worker as _blender,
    convexify_uv_quads as _convexify,
    corner_crosses as _corners,
    extract_valid_charts as _charts,
    face_components as _components,
    find_uv_overlaps as _overlaps,
    pack_uv_charts as _pack,
    polygon_signed_area_2d,
    run_blender_lscm,
)


def _layout(g, v, f, inside):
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


def unwrap_procedural_skin_uv(g, *, blender_bin=BLENDER) -> tuple[np.ndarray, dict]:
    """Return UV0[F,4,2] in face order and audited linear texel densities."""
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
    candidates = run_blender_lscm(v, f, cuts, blender_bin=blender_bin, work_dir=runs)
    charts = list(_charts(candidates, neighbors, xyz))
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
    uv_area = polygon_signed_area_2d(chart.astype(float))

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
