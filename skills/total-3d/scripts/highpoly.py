"""Stage 1: extract a sculpt field, rebuild one solid, or restore a registered surface."""

import argparse
import hashlib
import json
import math
from pathlib import Path
from time import perf_counter

import numpy as np
import trimesh
from numba import njit, prange
from scipy import ndimage
from scipy.sparse import csr_matrix, diags
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from skimage.measure import marching_cubes
from total_core.glb_io import load_glb


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def graph(n, faces):
    a, b, c = faces.T
    i, j = np.concatenate((a, b, c)), np.concatenate((b, c, a))
    return csr_matrix((np.ones(len(i), "f"), (i, j)), shape=(n, n))


def read_surface(path, surface, island=None):
    scene = load_glb(path, coordinates="blender")
    if surface is None and len(scene.surfaces) != 1:
        names = [(s.node_name, s.id.primitive) for s in scene.surfaces]
        raise ValueError(f"Select one surface by index (node, primitive): {names}")
    index = 0 if surface is None else surface
    if not 0 <= index < len(scene.surfaces):
        raise ValueError("Surface index out of range")
    s = scene.surfaces[index]
    v, f = s.positions * 1000, s.indices.astype("i")
    if not len(f) or not np.isfinite(v).all():
        raise ValueError("Expected a finite, nonempty triangle surface")
    info = {
        "sha256": scene.sha256,
        "surface": index,
        "node": s.node_name,
        "primitive": s.id.primitive,
        "triangles": len(f),
        "vertices": len(v),
        "span_mm": np.ptp(v, axis=0).tolist(),
    }
    if island is not None:
        count, labels = connected_components(graph(len(v), f), directed=False)
        sizes = np.bincount(labels[f[:, 0]], minlength=count)
        order = np.argsort(-sizes, kind="stable")
        if not 0 <= island < count or not sizes[order[island]]:
            raise ValueError("Island index out of range")
        keep = labels == order[island]
        v, f = v[keep], (keep.cumsum(dtype="i") - 1)[f[keep[f[:, 0]]]]
        info.update(island=island, excluded_triangles=int(sizes.sum() - len(f)))
    return v, f, info


def boundary_max(field):
    return max(field.take(i, axis=axis).max() for i in (0, -1) for axis in range(3))


def extract(field, origin, pitch):
    if field.ndim != 3 or min(field.shape) < 2 or not np.isfinite(field).all():
        raise ValueError("Expected finite XYZ field")
    if boundary_max(field) >= 0 or field.max() <= 0:
        raise ValueError("Need a positive interior and negative values on every volume boundary")
    v, f, _, _ = marching_cubes(field, level=0, gradient_direction="ascent", allow_degenerate=False)
    return origin + pitch * v.astype("d"), np.ascontiguousarray(f, dtype="i")


@njit
def crossings(v, f, events):
    for i, j, k in f:
        x, y, z = v[i]
        a, b, c = v[j] - v[i]
        r, s, t = v[k] - v[i]
        det = a * s - b * r
        if abs(det) < 1e-13:
            continue
        for u in range(math.ceil(x + min(0.0, a, r)), math.floor(x + max(0.0, a, r)) + 1):
            for w in range(math.ceil(y + min(0.0, b, s)), math.floor(y + max(0.0, b, s)) + 1):
                e = ((u - x) * s - (w - y) * r) / det
                g = (a * (w - y) - b * (u - x)) / det
                if e >= 0 and g >= 0 and e + g < 1:
                    q = math.ceil(z + e * c + g * t)
                    events[u, w, q] += 1 if det < 0 else -1


@njit(parallel=True)
def vote(events, score):
    for x in prange(events.shape[0]):
        for y in range(events.shape[1]):
            count = 0
            for z in range(events.shape[2]):
                count += events[x, y, z]
                score[x, y, z] += int(count > 0)
            count = 0
            for z in range(events.shape[2] - 1, -1, -1):
                score[x, y, z] += int(count < 0)
                count += events[x, y, z]


def rebuild(v, f, pitch, close):
    # Offset the grid to avoid exact vertex hits on axis-aligned scans.
    margin = close + 4
    origin = v.min(0) - pitch * (margin + np.array([0.2093, 0.3741, 0.6669]))
    dims = (v.max(0) - origin) / pitch + margin
    if not np.isfinite(dims).all() or math.prod(map(math.ceil, dims)) > 512_000_000:
        raise ValueError(
            "Grid exceeds 512M voxels; check GLB metres, isolate the part or increase --voxel-mm"
        )
    grid = (v - origin) / pitch
    score = np.zeros(tuple(map(math.ceil, dims)), "u1")
    for axes in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
        target = score.transpose(axes)
        events = np.zeros(target.shape, "i")
        crossings(np.ascontiguousarray(grid[:, axes]), f, events)
        vote(events, target)
        del events, target
    if boundary_max(score) > 3:
        raise ValueError("Leaking volume; inspect open surfaces and winding")
    if close:
        ndimage.maximum_filter(score, 2 * close + 1, output=score, mode="constant")
        ndimage.minimum_filter(score, 2 * close + 1, output=score, mode="constant")
    field = ndimage.gaussian_filter(score, 1.3, output=np.float32, mode="constant", truncate=3.0)
    field -= 3.08
    return extract(field, origin, pitch)


def normalize(values):
    return values / np.maximum(np.linalg.norm(values, axis=1, keepdims=True), 1e-16)


def normals(v, f):
    total = np.zeros_like(v, dtype="d")
    for part in np.array_split(f, 16):
        a, b, c = v[part.T]
        cross = np.cross(b - a, c - a)
        for indices in part.T:
            np.add.at(total, indices, cross)
    return normalize(total)


def neighborhood(v, f):
    adj = graph(len(v), f)
    adj = adj.maximum(adj.T)
    return diags(1 / np.maximum(1, np.asarray(adj.sum(1)).ravel())) @ adj


def smooth(adj, values, steps, factor=0.55):
    for _ in range(steps):
        values = values + factor * (adj @ values - values)
    return values


def flipped_vertices(v, moved, f):
    bad = np.zeros(len(v), bool)
    for block in np.array_split(f, 16):
        a, b, c = v[block.T]
        x, y, z = moved[block.T]
        dot = np.einsum("ij,ij->i", np.cross(b - a, c - a), np.cross(y - x, z - x))
        bad[block[dot <= 0]] = True
    return bad


def limit_folds(v, f, adj, displacement):
    seeds = np.zeros(len(v), bool)
    # Check the actual float32 export precision, not just the working doubles.
    base = (v * 0.001).astype("f").astype("d")
    moved = v + displacement
    for _ in range(6):
        bad = flipped_vertices(base, (moved * 0.001).astype("f").astype("d"), f)
        if not bad.any():
            return moved, int(seeds.sum())
        seeds |= bad
        gain = (~seeds).astype("d")
        for _ in range(4):
            gain[adj @ gain < 0.99999] = 0
        gain = smooth(adj, gain, 14)
        gain[seeds] = 0
        moved = v + displacement * gain[:, None]
    raise ValueError("Collapsed or reversed faces persist; check base quality and registration")


def restore(v, f, adj, donor, pitch, strength, weights=None):
    p, q = donor
    n = normalize(smooth(adj, normals(v, f), 5))
    ref = normals(p, q)
    tree = cKDTree(p)
    delta = np.zeros(len(v))
    for block in np.array_split(np.arange(len(v)), math.ceil(len(v) / 50000)):
        d, idx = tree.query(v[block], k=min(6, len(p)))
        d /= pitch
        align = (n[block, None] * ref[idx]).sum(2)
        offsets = ((p[idx] - v[block, None]) * ref[idx]).sum(2)
        w = np.clip((align - 0.45) / 0.47, 0, 1) ** 2 / (0.003 / 0.12**2 + d**2)
        shift = (offsets * w).sum(1) / np.maximum(1e-12, w.sum(1))
        delta[block] = (
            np.clip(shift, -2.75 * pitch, 2.75 * pitch)
            * np.clip((6 - d[:, 0]) / 2.5, 0, 1)
            * np.clip((align.max(1) - 0.45) / 0.4, 0, 1)
        )
    delta = smooth(adj, delta, 2, 0.38) * strength
    if weights is not None:
        delta *= weights
    moved, seeds = limit_folds(v, f, adj, n * delta[:, None])
    return moved, {
        "fold_seed_vertices": seeds,
        "peak_shift_mm": float(np.linalg.norm(moved - v, axis=1).max()),
    }


def describe(v, f):
    edges = f[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    a, b = edges.T
    key = np.minimum(a, b).astype("int64") * len(v) + np.maximum(a, b)
    order = key.argsort()
    starts = np.r_[0, np.flatnonzero(np.diff(key[order])) + 1]
    counts = np.diff(np.r_[starts, len(order)])
    pairs = starts[counts == 2]
    sign = (a < b)[order]
    winding = int(np.count_nonzero(sign[pairs] == sign[pairs + 1]))
    del edges, a, b, key, order, sign, pairs
    components = connected_components(graph(len(v), f), directed=False, return_labels=False)
    zero = 0
    for group in np.array_split(f, 16):
        a, b, c = v[group.T]
        zero += int(np.all(np.cross(b - a, c - a) == 0, axis=1).sum())
    return {
        "vertices": len(v),
        "triangles": len(f),
        "components": components,
        "boundary": int((counts == 1).sum()),
        "over_two": int((counts > 2).sum()),
        "winding": winding,
        "zero_area": zero,
        "euler": len(v) - len(starts) + len(f),
        "span_mm": np.ptp(v, axis=0).tolist(),
        "self_intersections": None,
    }


def run(args):
    start = perf_counter()
    pitch = args.voxel_mm
    if not math.isfinite(pitch) or pitch <= 0:
        raise ValueError("--voxel-mm must be positive and finite")
    report = {k: v for k, v in vars(args).items() if not isinstance(v, Path)}
    if args.out.exists():
        raise ValueError(f"Choose a new output directory: {args.out}")
    if args.mode == "field":
        origin = np.asarray(args.origin_mm)
        if not np.isfinite(origin).all():
            raise ValueError("Non-finite origin")
        field = np.load(args.source, allow_pickle=False, mmap_mode="c")
        if not isinstance(field, np.ndarray) or field.dtype.kind not in "fiu":
            raise ValueError("Expected numeric .npy field")
        report["input"] = {"sha256": digest(args.source), "shape": field.shape}
        v, f = extract(field, origin, pitch)
    else:
        v, f, report["input"] = read_surface(args.source, args.surface, args.island)
        if not 0 <= args.strength <= 1:
            raise ValueError("--strength must be in [0, 1]")
        weights = None
        if args.mode == "repair":
            donor = v, f
            report["before_repair"] = describe(v, f)
            v, f = rebuild(v, f, pitch, args.close)
            adj = neighborhood(v, f)
            v = smooth(adj, v, 4, 0.63)
            v += 0.52 * (v - smooth(adj, v, 6))
        else:
            p, q, report["donor"] = read_surface(args.donor, args.donor_surface)
            donor = p, q
            adj = neighborhood(v, f)
            if args.weights:
                weights = np.load(args.weights, allow_pickle=False)
                if (
                    not isinstance(weights, np.ndarray)
                    or weights.dtype.kind not in "fiub"
                    or weights.shape != (len(v),)
                    or not np.all((weights >= 0) & (weights <= 1))
                ):
                    raise ValueError("Expected one finite weight in [0, 1] per base vertex")
                report["weights_sha256"] = digest(args.weights)
        if args.strength:
            v, report["transfer"] = restore(v, f, adj, donor, pitch, args.strength, weights)
    write_candidate(args.out, v, f, report, start)


def write_candidate(out, v, f, report, start):
    output = out / "candidate.glb"
    xyz = (v[:, [0, 2, 1]] * [0.001, 0.001, -0.001]).astype("f")
    if not np.isfinite(xyz).all():
        raise ValueError("Invalid output positions")
    mesh = trimesh.Trimesh(xyz, f, process=False)
    out.mkdir(parents=True, exist_ok=False)
    with output.open("xb") as stream:
        stream.write(trimesh.exchange.gltf.export_glb(mesh, include_normals=False))
    saved, indices, info = read_surface(output, None)
    if not np.array_equal(indices, f) or not np.array_equal(
        saved, xyz[:, [0, 2, 1]] * [1000.0, -1000.0, 1000.0]
    ):
        raise ValueError("Geometry changed on GLB round trip")
    report["output"] = dict(sha256=info["sha256"], **describe(saved, indices))
    report["seconds"] = perf_counter() - start
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report["output"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(required=True, dest="mode")
    for name in ("field", "repair", "transfer"):
        cmd = modes.add_parser(name)
        cmd.add_argument("source", type=Path)
        cmd.add_argument("--out", type=Path, required=True, help="New directory")
        cmd.add_argument("--voxel-mm", type=float, required=True)
        if name == "field":
            cmd.add_argument("--origin-mm", type=float, nargs=3, required=True)
        else:
            cmd.add_argument("--surface", type=int, help="Zero-based total-core surface index")
            cmd.add_argument(
                "--island",
                type=int,
                help="Keep only this indexed component, ranked by decreasing face count from 0",
            )
            cmd.add_argument("--strength", type=float, default=0.85)
        if name == "repair":
            cmd.add_argument(
                "--close", type=int, choices=range(5), default=2, help="Closing radius in voxels"
            )
        if name == "transfer":
            cmd.add_argument("--donor", type=Path, required=True)
            cmd.add_argument("--donor-surface", type=int)
            cmd.add_argument("--weights", type=Path, help="Optional vertex weights (.npy)")
    try:
        run(parser.parse_args())
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
