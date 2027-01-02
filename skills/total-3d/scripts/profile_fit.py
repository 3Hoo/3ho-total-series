"""Fit one static GLB surface to a registered orthographic alpha silhouette."""

import argparse
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2
import highpoly as hp
import moderngl
import numpy as np
from scipy.ndimage import map_coordinates
from scipy.optimize import linear_sum_assignment
from scipy.spatial import cKDTree
from total_core.paths import resolve_blender_bin


def read_mask(path):
    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if (
        image is None
        or image.ndim != 3
        or image.shape[2] != 4
        or image.dtype != np.uint8
    ):
        raise ValueError("Expected an 8-bit RGBA reference")
    mask = image[:, :, 3] >= 128
    if not mask.any() or mask[[0, -1]].any() or mask[:, [0, -1]].any():
        raise ValueError("Use a nonempty cutout with transparent margins on every side")
    return mask


def silhouette(xy, faces, shape):
    h, w = shape
    if (xy < 0).any() or (xy >= [w, h]).any():
        raise ValueError(
            "Projected mesh clipped; align its pose and use a wider canvas"
        )
    ctx = moderngl.create_standalone_context(
        **({"backend": "egl"} if sys.platform == "linux" else {})
    )
    try:
        fb = ctx.simple_framebuffer((2 * w, 2 * h), components=1)
        fb.use()
        fb.clear()
        prog = ctx.program(
            vertex_shader="""#version 330
            in vec2 p;
            void main() { gl_Position = vec4(p, 0., 1.); }""",
            fragment_shader="""#version 330
            out float coverage;
            void main() { coverage = 1.; }""",
        )
        ndc = np.ascontiguousarray(xy * [2 / w, 2 / h] - 1, dtype="f")
        vao = ctx.vertex_array(
            prog,
            [(ctx.buffer(ndc), "2f", "p")],
            ctx.buffer(np.ascontiguousarray(faces, "i")),
        )
        vao.render()
        return np.frombuffer(fb.read(components=1), np.uint8).reshape(2 * h, 2 * w) > 0
    finally:
        ctx.release()


def contours(mask, holes):
    paths, hierarchy = cv2.findContours(
        mask.astype("u1"), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE
    )
    if not paths:
        raise ValueError("Empty projected silhouette")
    outer = max(range(len(paths)), key=lambda i: cv2.contourArea(paths[i]))
    inner = [p for p, h in zip(paths, hierarchy[0]) if h[3] == outer]
    if len(inner) < holes:
        raise ValueError(
            "Not enough matching openings; check alignment or reduce --holes"
        )
    selected = [paths[outer], *sorted(inner, key=cv2.contourArea, reverse=True)[:holes]]
    return [(p[:, 0].astype("f") + 0.5) / 2 for p in selected]


def correspondence(source, target, holes):
    a, b = contours(source, holes), contours(target, holes)
    if holes:
        ac, bc = (np.array([p.mean(0) for p in paths[1:]]) for paths in (a, b))
        _, order = linear_sum_assignment(np.linalg.norm(ac[:, None] - bc, axis=2))
        b = [b[0], *[b[i + 1] for i in order]]
    return [(p, q, cKDTree(q)) for p, q in zip(a, b)]


def sample(field, points):
    return np.column_stack(
        [
            map_coordinates(layer, points[:, ::-1].T, order=1, mode="nearest")
            for layer in field.transpose(2, 0, 1)
        ]
    )


def warp(source, target, holes):
    pairs = correspondence(source, target, holes)
    h, w = np.array(source.shape) // 2
    grid = np.indices((h, w), dtype="f")[::-1].transpose(1, 2, 0)
    field = np.zeros((h, w, 2), "f")
    for sigma in np.geomspace(max(2, min(w, h) * 0.0225), 2, 6):
        for _ in range(3):
            sums = np.zeros((h, w, 3), "f")
            for p, q, tree in pairs:
                a = p + sample(field, p)
                nearest = a[cKDTree(a).query(q)[1]]
                xy = np.vstack([a, nearest])
                delta = np.vstack([q[tree.query(a)[1]] - a, q - nearest])
                x, y = np.rint(xy).astype("i").T
                np.add.at(
                    sums,
                    (y.clip(0, h - 1), x.clip(0, w - 1)),
                    np.column_stack([delta, np.ones(len(delta))]),
                )
            smooth = cv2.GaussianBlur(sums, (0, 0), sigma)
            update = smooth[:, :, :2] / (smooth[:, :, 2:] + np.float32(0.05 / sigma))
            step = cv2.remap(
                update,
                grid + field,
                None,
                cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REPLICATE,
            )
            for rate in (0.95, 0.54, 0.31, 0.175, 0.1, 0.057, 0.032):
                trial = field + step * rate
                dy, dx = np.gradient(trial, axis=(0, 1))
                jac = (1 + dx[:, :, 0]) * (1 + dy[:, :, 1]) - dx[:, :, 1] * dy[:, :, 0]
                if jac.min() > 0.39 and jac.max() < 2.55:
                    field = trial
                    break
    return field


def stats(mask, target):
    def edge(m):
        return m & ~cv2.erode(m.astype("u1"), np.ones((3, 3), "u1")).astype(bool)

    a, b = edge(mask), edge(target)
    distances = [
        cv2.distanceTransform((~p).astype("u1"), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)[q]
        for p, q in ((a, b), (b, a))
    ]
    return {
        "iou": float((mask & target).sum() / (mask | target).sum()),
        "p95_px": float(np.percentile(np.concatenate(distances), 95) / 2),
    }


def polish(v, f, weights, radius, original):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "surface.npz"
        np.savez(path, v=v, f=f, weights=weights, radius=radius, original=original)
        subprocess.run(
            [
                str(resolve_blender_bin()),
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "-P",
                str(Path(__file__).with_name("polish_crossings.py")),
                "--",
                str(path),
            ],
            check=True,
        )
        with np.load(path.with_name("result.npz")) as result:
            return result["v"], result["trace"].tolist()


def remove_folded_flaps(v, f, weights, limit):
    # A collapsed fin can leave two opposite faces on an otherwise valid edge.
    # Dropping just one duplicate would open its two free sides.
    edges = f[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    a, b = edges.T
    keys = np.minimum(a, b).astype("i8") * len(v) + np.maximum(a, b)
    _, idx, counts = np.unique(keys, return_inverse=True, return_counts=True)
    valence = counts[idx].reshape(-1, 3)
    candidates = np.flatnonzero((np.sort(valence, axis=1) == [2, 2, 4]).all(axis=1))
    degree = np.bincount(f.ravel(), minlength=len(v))
    remove = np.zeros(len(f), bool)
    seen = {}
    for i in candidates:
        tri = f[i]
        key = tuple(sorted(tri))
        if key not in seen:
            seen[key] = i
            continue
        j = seen[key]
        if not any(np.array_equal(f[j], np.roll(tri[::-1], k)) for k in range(3)):
            continue
        tip = tri[(int(valence[i].argmax()) + 2) % 3]
        span = np.linalg.norm(v[tri] - v[np.roll(tri, 1)], axis=1).max()
        if degree[tip] == 2 and span <= limit and (weights[tri] == 1).all():
            remove[[i, j]] = True
    kept = f[~remove]
    ids, remap = np.unique(kept, return_inverse=True)
    return v[ids], remap.reshape(-1, 3).astype("i"), weights[ids], int(remove.sum())


def run(args):
    start = perf_counter()
    if args.out.exists():
        raise ValueError("Choose a new output directory")
    if (
        not np.isfinite(
            [args.height_mm, args.max_shift_mm, args.polish_mm, args.close_mm]
        ).all()
        or min(args.height_mm, args.max_shift_mm) <= 0
        or min(args.holes, args.polish_mm, args.close_mm) < 0
    ):
        raise ValueError(
            "Expected positive height and shift budget, non-negative hole count and repair limits"
        )
    mask = read_mask(args.image)
    v, f, meta = hp.read_surface(args.source, args.surface)
    if np.ptp(v[:, 2]) <= 0:
        raise ValueError("No projected height")
    scale = args.height_mm / np.ptp(v[:, 2])
    v = v * scale
    weights = np.ones(len(v))
    report = {
        "input": meta,
        "reference_sha256": hp.digest(args.image),
        "scale": scale,
        "settings": {k: v for k, v in vars(args).items() if not isinstance(v, Path)},
    }
    if args.weights:
        weights = np.load(args.weights, allow_pickle=False)
        if (
            weights.shape != (len(v),)
            or weights.dtype.kind not in "fiu"
            or not np.all((0 <= weights) & (weights <= 1))
        ):
            raise ValueError("Expected one finite weight in [0, 1] per vertex")
        report["weights_sha256"] = hp.digest(args.weights)
    y, x = np.where(mask)
    px = (np.ptp(y) + 1) / args.height_mm
    factor = np.array([px, -px])
    origin = (
        np.array([x.max() + x.min() + 1, y.max() + y.min() + 1]) * 0.5
        - (v[:, [0, 2]].min(0) + v[:, [0, 2]].max(0)) * 0.5 * factor
    )

    def project(points):
        return points[:, [0, 2]] * factor + origin

    xy = project(v)
    before = silhouette(xy, f, mask.shape)
    target = mask.repeat(2, 0).repeat(2, 1)
    report.update(
        before=stats(before, target),
        pixels_per_mm=px,
        origin_px=origin.tolist(),
        caps=0,
    )
    if args.close_mm:
        import trimesh

        v, f, weights, report["flap_faces_removed"] = remove_folded_flaps(
            v, f, weights, args.close_mm
        )
        xy = project(v)
        mesh = trimesh.Trimesh(v, f, process=False)
        trimesh.repair.fill_holes(mesh)
        caps = mesh.faces[len(f) :]
        if len(caps):
            lengths = np.linalg.norm(v[caps] - v[np.roll(caps, 1, axis=1)], axis=2)
            if (lengths > args.close_mm).any() or (weights[caps] != 1).any():
                raise ValueError(
                    "Proposed cap exceeds --close-mm or touches a protected vertex"
                )
            report["caps"] = len(caps)
            f = np.vstack([f, caps]).astype("i")
    field = warp(before, target, args.holes)
    offset = np.zeros_like(v)
    offset[:, [0, 2]] = sample(field, xy) / factor
    offset *= (
        np.minimum(
            1, args.max_shift_mm / np.maximum(np.linalg.norm(offset, axis=1), 1e-12)
        )[:, None]
        * weights[:, None]
    )
    moved, report["fold_seeds"] = hp.limit_folds(v, f, hp.neighborhood(v, f), offset)
    if args.polish_mm:
        moved, report["bvh_pairs"] = polish(moved, f, weights, args.polish_mm, v)
    saved = (moved * 0.001).astype("f").astype("d") * 1000
    if hp.flipped_vertices(v, saved, f).any() or not np.array_equal(
        saved[weights == 0], (v[weights == 0] * 0.001).astype("f").astype("d") * 1000
    ):
        raise ValueError(
            "Reversed faces or protected vertex changes after export rounding"
        )
    after = silhouette(project(saved), f, mask.shape)
    report.update(
        after=stats(after, target),
        max_movement_mm=float(np.linalg.norm(saved - v, axis=1).max()),
    )
    hp.write_candidate(args.out, moved, f, report, start)
    for name, m in [("before", before), ("after", after)]:
        overlay = np.zeros((*target.shape, 3), "u1")
        overlay[target & m] = 195
        overlay[target & ~m] = (65, 105, 250)
        overlay[m & ~target] = (210, 175, 55)
        (args.out / (name + ".png")).write_bytes(
            cv2.imencode(".png", overlay)[1].tobytes()
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("image", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--height-mm", type=float, required=True)
    p.add_argument("--max-shift-mm", type=float, required=True)
    p.add_argument("--holes", type=int, default=0)
    p.add_argument("--surface", type=int)
    p.add_argument("--weights", type=Path)
    p.add_argument("--close-mm", type=float, default=0)
    p.add_argument("--polish-mm", type=float, default=0)
    try:
        run(p.parse_args())
    except (ValueError, OSError) as exc:
        p.error(str(exc))
