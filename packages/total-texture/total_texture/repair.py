"""Extend observed colors across verified surface connections, never across UV proximity."""

from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import numpy as np
from scipy.ndimage import distance_transform_edt
from scipy.sparse import coo_matrix, diags
from scipy.sparse.csgraph import connected_components, laplacian
from scipy.sparse.linalg import spsolve

from total_core.paths import resolve_blender_bin
from .projection import Projection, _target


@dataclass(frozen=True)
class Repaired:
    linear_rgb: np.ndarray
    filled: np.ndarray
    padding: np.ndarray


class MissingEvidence(ValueError):
    def __init__(self, mask):
        self.mask = mask
        super().__init__(f"No surface observations for {np.count_nonzero(mask)} texels")


def producer_geometry(path, digest, part, layer, corners, *, vertices=None, dihedrals=False, ao_size=0, tangents=False):
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        if path is not None:
            raw = Path(path).read_bytes()
            if sha256(raw).hexdigest() != digest:
                raise ValueError("Original blend SHA-256 mismatch")
            if not part:
                raise ValueError("Expected an object name for original topology")
            (folder / "source.blend").write_bytes(raw)
        elif vertices is not None:
            np.save(folder / "vertices.npy", vertices)
        else:
            raise ValueError("Missing source topology")
        np.save(folder / "corners.npy", corners)
        result = subprocess.run(
            [resolve_blender_bin(), "-b", "--factory-startup", "--disable-autoexec",
             "--python-exit-code", "1", "--python", Path(__file__).with_name("_topology.py"),
             "--", directory, part or "", str(layer), str(int(dihedrals)), str(ao_size), str(int(tangents))],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180,
        )
        if result.returncode:
            raise ValueError("Topology verification failed: " + result.stdout[-1200:].decode(errors="replace"))
        with np.load(folder / "surface.npz", allow_pickle=False) as data:
            return dict(data)


def _graph(vertices, positions):
    # Connect fans through shared edges only. Two shells can touch at a vertex.
    edges = defaultdict(list)
    for face, row in enumerate(vertices):
        for i in range(3):
            j = (i + 1) % 3
            key = tuple(sorted((row[i], row[j])))
            edges[key].append((3 * face + i, 3 * face + j))
    links = []
    flat = vertices.ravel()
    for uses in edges.values():
        if len(uses) == 1:
            continue
        if len(uses) != 2:
            raise ValueError("Non-manifold producer edge")
        (a, b), (c, d) = uses
        if flat[a] != flat[d] or flat[b] != flat[c]:
            raise ValueError("Inconsistent triangle winding")
        links.extend(((a, d), (b, c)))
    rows, cols = np.asarray(links, dtype=np.int32).reshape(-1, 2).T
    welds = coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(flat.size, flat.size))
    count, nodes = connected_components(welds, directed=False)
    nodes = nodes.reshape(vertices.shape)
    lengths = np.linalg.norm(positions - np.roll(positions, -1, axis=1), axis=2)
    if np.any(lengths <= 0):
        raise ValueError("Degenerate producer edge")
    pairs = np.stack((nodes.ravel(), np.roll(nodes, -1, axis=1).ravel()), axis=1)
    undirected, first = np.unique(np.sort(pairs, axis=1), axis=0, return_index=True)
    graph = coo_matrix((1 / lengths.ravel()[first], undirected.T), shape=(count, count))
    return nodes, (graph + graph.T).tocsr()


def _interpolate(graph, nodes, bary, observed, rgb):
    count = graph.shape[0]
    ids = nodes[observed].ravel()
    weights = bary[observed].ravel()
    weights[weights <= 1e-12] = 0
    support = np.bincount(ids, weights, minlength=count)
    known = support > 0
    colors = np.zeros((count, 3))
    for channel in range(3):
        values = (weights.reshape(-1, 3) * rgb[observed, channel, None]).ravel()
        colors[:, channel] = np.bincount(ids, values, minlength=count)

    components, label = connected_components(graph, directed=False)
    anchored = np.bincount(label[known], minlength=components) > 0
    missing = ~anchored[label[nodes[:, 0]]]
    if missing.any():
        return None, missing
    if observed.all():
        return np.empty((0, 3)), missing
    # Soft constraints keep vanishing barycentric support from pinning a whole corner.
    active = anchored[label]
    matrix, degree = laplacian(graph, return_diag=True)
    lhs = (matrix.tocsr() + diags(degree * support))[active][:, active]
    rhs = colors[active] * degree[active, None]
    colors[active] = spsolve(lhs, rhs)
    result = np.einsum("ij,ijk->ik", bary[~observed], colors[nodes[~observed]])
    if not np.isfinite(result).all():
        raise ValueError("Invalid harmonic solution")
    return np.clip(result, 0, 1), missing


def repair(scene, projection: Projection, surface, *, blend=None, blend_sha256=None, layer=None, padding_px=3) -> Repaired:
    if type(padding_px) is not int or not 2 <= padding_px <= 4:
        raise ValueError("Expected 2 to 4 pixels of padding")
    owner, bary = _target(scene, surface, len(projection.triangle))
    if not np.array_equal(owner, projection.triangle):
        raise ValueError("Projection does not match target UV ownership")
    valid = owner >= 0
    weight, rgb = projection.weight, projection.linear_rgb
    if (weight.shape != valid.shape or rgb.shape != (*valid.shape, 3)
            or not np.isfinite(weight).all() or (weight < 0).any() or weight[~valid].any()
            or not np.isfinite(rgb).all() or rgb.min() < 0 or rgb.max() > 1):
        raise ValueError("Invalid projection values")
    sid = int(scene.surface_ids[owner[valid][0]])
    if surface["alpha_mode"] != "OPAQUE":
        raise ValueError("Surface repair requires an opaque target")
    indices = np.flatnonzero(scene.surface_ids == sid)
    corners = scene.corners[indices]
    if blend is None:
        vertices = scene.vertices[indices]
    else:
        if layer is None:
            layer = surface["uv_set"]
        vertices = producer_geometry(blend, blend_sha256, surface["part"], layer, corners)["vertices"]
    nodes, graph = _graph(vertices, corners[..., :3])
    local = np.searchsorted(indices, owner[valid])
    values, missing = _interpolate(graph, nodes[local], bary[valid], weight[valid] > 0, rgb[valid])
    if missing.any():
        mask = np.zeros_like(valid)
        mask[valid] = missing
        raise MissingEvidence(mask)
    filled = valid & (weight == 0)
    output = np.zeros_like(rgb)
    output[weight > 0] = rgb[weight > 0]
    output[filled] = values
    distance, nearest = distance_transform_edt(~valid, return_indices=True)
    padding = ~valid & (distance <= padding_px)
    output[padding] = output[nearest[0][padding], nearest[1][padding]]
    return Repaired(output, filled, padding)
