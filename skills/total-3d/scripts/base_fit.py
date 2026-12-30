"""Blender background tool: registered surface fitting, diagnostics and geometric cover sweeps."""

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree


def mesh_object(name):
    obj = bpy.context.scene.objects.get(name)
    if obj is None or obj.type != "MESH":
        raise ValueError(f"Expected a mesh in the active scene: {name}")
    return obj


def world(obj, points):
    transform = np.asarray(obj.matrix_world)
    return points @ transform[:3, :3].T + transform[:3, 3]


def positions(mesh):
    points = np.empty((len(mesh.vertices), 3), "f")
    mesh.vertices.foreach_get("co", points.ravel())
    return points


def triangles(mesh):
    mesh.calc_loop_triangles()
    faces = np.empty((len(mesh.loop_triangles), 3), "i")
    mesh.loop_triangles.foreach_get("vertices", faces.ravel())
    if not len(faces):
        raise ValueError("Expected a nonempty surface")
    return faces


class Surface:
    def __init__(self, v, f):
        if not np.isfinite(v).all():
            raise ValueError("Non-finite world coordinates")
        self.v, self.f = v, f
        self.tree = BVHTree.FromPolygons(v, f, all_triangles=True)

    @classmethod
    def evaluated(cls, obj):
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        return cls(world(evaluated, positions(evaluated.data)), triangles(evaluated.data))

    def cut(self, axis, mm):
        i = "XYZ".index(axis)
        x = self.v[self.f]
        y = np.roll(x, 1, axis=1)
        level = mm / 1000
        crossing = (x[:, :, i] < level) != (y[:, :, i] < level)
        if not crossing.any():
            return None
        start = x[crossing]
        delta = y[crossing] - start
        points = start + delta * ((level - start[:, i]) / delta[:, i])[:, None]
        lo, hi = points.min(0), points.max(0)
        return {"center_mm": ((lo + hi) * 500).tolist(), "span_mm": ((hi - lo) * 1000).tolist()}


def distances(source, target):
    step = max(1, math.ceil(len(source.f) / 16000))
    faces = source.f[::step]
    points = np.vstack(
        [source.v[:: max(1, math.ceil(len(source.v) / 16000))], source.v[faces].mean(axis=1)]
    )
    mm = np.array([target.tree.find_nearest(p)[3] for p in points]) * 1000
    return {
        "samples": len(points),
        "mean_mm": float(mm.mean()),
        "p95_mm": float(np.percentile(mm, 95)),
        "max_mm": float(mm.max()),
        "worst_xyz_mm": (points[mm.argmax()] * 1000).tolist(),
    }


def compare(source, target, cuts):
    return {
        "to_target": distances(source, target),
        "from_target": distances(target, source),
        "sections": [
            {"axis": a, "mm": h, "source": source.cut(a, h), "target": target.cut(a, h)}
            for a, h in cuts
        ],
    }


def normals(surface, faces=None):
    a, b, c = surface.v[(surface.f if faces is None else faces).T]
    return np.cross(b - a, c - a)


def intersection_count(surface):
    f = surface.f
    return sum(i < j and set(f[i]).isdisjoint(f[j]) for i, j in surface.tree.overlap(surface.tree))


def weights(obj, group):
    if not group:
        return np.ones(len(obj.data.vertices))
    index = obj.vertex_groups[group].index
    values = np.array(
        [next((g.weight for g in v.groups if g.group == index), 0.0) for v in obj.data.vertices]
    )
    if not (values > 0).any():
        raise ValueError("Empty movable group")
    return values


def proposal(base, target, args, influence):
    if args.corresponding:
        if base.v.shape != target.v.shape:
            raise ValueError("Corresponding mode needs identical vertex order")
        move = target.v - base.v
    else:
        move = np.zeros_like(base.v)
        n = np.zeros_like(base.v)
        fn = normals(base)
        for ix in base.f.T:
            np.add.at(n, ix, fn)
        for i in np.flatnonzero(influence > 0):
            point, normal, _, _ = target.tree.find_nearest(base.v[i], args.limit_mm / 1000)
            if point is not None and np.dot(n[i], normal) > 0.5 * np.linalg.norm(n[i]):
                move[i] = np.asarray(point) - base.v[i]
    d = np.linalg.norm(move, axis=1)
    factor = np.minimum(1.0, (args.limit_mm / 1000) / np.maximum(d, 1e-15))
    return move * (factor * influence)[:, None]


def checked_surface(obj):
    mesh = obj.data
    faces = triangles(mesh)
    if len(faces) > 250000:
        raise ValueError("Fit one cage patch at a time (<= 250000 evaluated triangles)")
    base = Surface(world(obj, positions(mesh)), faces)
    if np.any(np.linalg.norm(normals(base), axis=1) == 0) or intersection_count(base):
        raise ValueError("Fix collapsed or intersecting base triangles before fitting")
    return base


def fit(obj, target, args, report):
    if obj.modifiers or obj.data.shape_keys or obj.data.users != 1 or obj.library or obj.data.library:
        raise ValueError("Use a local single-user static cage without shape keys or modifiers")
    if obj.mode != "OBJECT":
        raise ValueError("Save the cage in Object mode")
    base = checked_surface(obj)
    report["cage"] = compare(base, target, args.cut)
    if args.subdivide:
        mod = obj.modifiers.new("Base fit", "SUBSURF")
        mod.levels = 1
        bpy.context.view_layer.update()
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        mesh = bpy.data.meshes.new_from_object(
            evaluated, preserve_all_data_layers=True, depsgraph=bpy.context.evaluated_depsgraph_get()
        )
        obj.modifiers.remove(mod)
        obj.data = mesh
        base = checked_surface(obj)
    mesh = obj.data
    local = positions(mesh)
    if args.corresponding:
        other = mesh_object(args.target).evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        if len(mesh.polygons) != len(other.polygons) or any(
            tuple(a.vertices) != tuple(b.vertices)
            for a, b in zip(mesh.polygons, other.polygons, strict=True)
        ):
            raise ValueError("Corresponding mode needs identical ordered polygons")
    influence = weights(obj, args.group)
    delta = proposal(base, target, args, influence)
    if not np.any(delta):
        raise ValueError("No displacement: check registration, normals, mask and search radius")
    inverse = np.linalg.inv(np.asarray(obj.matrix_world)[:3, :3])
    report["before"] = compare(base, target, args.cut) if args.subdivide else report["cage"]
    report["trials"] = []
    for level in range(9):
        strength = args.strength / (2**level)
        candidate = (local + (delta @ inverse.T) * strength).astype("f")
        mesh.vertices.foreach_set("co", candidate.ravel())
        mesh.update()
        current = Surface(world(obj, positions(mesh)), triangles(mesh))
        # A quad can switch diagonals after deformation. Check both triangulations against rest.
        invalid = collapsed = 0
        splits = [base.f] if np.array_equal(base.f, current.f) else [base.f, current.f]
        for split in splits:
            rest, moved = normals(base, split), normals(current, split)
            invalid += int((np.einsum("ij,ij->i", rest, moved) <= 0).sum())
            collapsed += int(
                (np.linalg.norm(moved, axis=1) < 0.05 * np.linalg.norm(rest, axis=1)).sum()
            )
        pairs = intersection_count(current) if not (invalid or collapsed) else None
        report["trials"].append(
            {
                "strength": strength,
                "flipped_or_flat": invalid,
                "collapsed": collapsed,
                "nonadjacent_pairs": pairs,
            }
        )
        if invalid or collapsed or pairs:
            continue
        changed = np.any(positions(mesh) != local, axis=1)
        if not changed.any() or np.any(changed & (influence == 0)):
            raise ValueError("No representable movement or protected vertex changed")
        report.update(
            after=compare(current, target, args.cut),
            applied=strength,
            moved=int(changed.sum()),
            protected=int((influence == 0).sum()),
            triangles=len(current.f),
        )
        return
    raise ValueError("No safe trial. Change the cage or correspondences, not just the strength")


def coverage(base, covers, args):
    samples = base.v[base.f].mean(axis=1)
    if args.group:
        obj = mesh_object(args.object).evaluated_get(bpy.context.evaluated_depsgraph_get())
        samples = samples[weights(obj, args.group)[base.f].mean(1) >= 0.5]
    if not len(samples):
        raise ValueError("No faces in the protected region")
    samples = samples[:: max(1, math.ceil(len(samples) / 20000))]
    span = np.linalg.norm(np.ptp(base.v, axis=0))
    rows = []
    for elevation in args.elevations:
        h = math.radians(elevation)
        for angle in range(0, 360, args.step):
            a = math.radians(angle)
            axis = np.array([math.sin(a) * math.cos(h), -math.cos(a) * math.cos(h), math.sin(h)])
            visible, exposed = 0, []
            for p in samples:
                origin = p + axis * (span * 1e-5)
                if base.tree.ray_cast(origin, axis)[0] is not None:
                    continue
                visible += 1
                if all(c.tree.ray_cast(origin, axis)[0] is None for c in covers):
                    exposed.append(p)
            rows.append(
                {
                    "azimuth": angle,
                    "elevation": elevation,
                    "visible_without_cover": visible,
                    "exposed": len(exposed),
                    "fraction": len(exposed) / visible if visible else None,
                    "example_mm": (exposed[0] * 1000).tolist() if exposed else None,
                }
            )
    return {"sampled_centers": len(samples), "views": rows}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(dest="mode", required=True)
    for mode in ("compare", "fit", "cover"):
        parser = modes.add_parser(mode)
        parser.add_argument("--object", required=True)
        parser.add_argument("--out", required=True, type=Path)
        if mode != "compare":
            parser.add_argument("--group", help="Movable weights for fit; region to check for cover")
        if mode == "cover":
            parser.add_argument("--cover", nargs="+", required=True)
            parser.add_argument("--step", type=int, default=30)
            parser.add_argument("--elevations", type=float, nargs="+", default=[0.0])
        else:
            parser.add_argument("--target", required=True)
            parser.add_argument("--cut", action="append", nargs=2, metavar=("AXIS", "MM"), default=[])
        if mode == "fit":
            parser.add_argument("--limit-mm", type=float, required=True)
            parser.add_argument("--strength", type=float, default=1.0)
            parser.add_argument("--corresponding", action="store_true")
            parser.add_argument("--subdivide", action="store_true")
    args = cli.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    if not bpy.app.background or not bpy.data.filepath or bpy.data.is_dirty:
        raise ValueError("Start in background mode with a saved .blend")
    if bpy.context.scene.unit_settings.scale_length != 1:
        raise ValueError("Use one metre per Blender unit")
    obj = mesh_object(args.object)
    out = args.out.resolve()
    if args.mode == "cover":
        if (
            args.object in args.cover
            or not 1 <= args.step <= 180
            or not all(-90 <= a <= 90 for a in args.elevations)
        ):
            raise ValueError("Check cover meshes, step and elevations")
    else:
        if args.target == args.object:
            raise ValueError("Select a separate registered target")
        args.cut = [(a.upper(), float(h)) for a, h in args.cut]
        if any(a not in ("X", "Y", "Z") or not math.isfinite(h) for a, h in args.cut):
            raise ValueError("Expected X, Y or Z and a finite plane coordinate")
        if args.mode == "fit" and not (0 < args.strength <= 1 and 0 < args.limit_mm < math.inf):
            raise ValueError("Check strength (0,1] and positive limit in mm")
    out.mkdir(parents=True, exist_ok=False)
    report = {k: v for k, v in vars(args).items() if k != "out"}
    with Path(bpy.data.filepath).open("rb") as stream:
        report["source_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
    report["frame"] = bpy.context.scene.frame_current
    try:
        if args.mode == "cover":
            report.update(
                coverage(
                    Surface.evaluated(obj),
                    [Surface.evaluated(mesh_object(k)) for k in args.cover],
                    args,
                )
            )
        else:
            target = Surface.evaluated(mesh_object(args.target))
            if args.mode == "fit":
                fit(obj, target, args, report)
                result = out / "fit.blend"
                if "FINISHED" not in bpy.ops.wm.save_as_mainfile(
                    filepath=str(result), copy=True, relative_remap=True
                ):
                    raise RuntimeError("Could not save candidate")
                with result.open("rb") as stream:
                    report["output_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
            else:
                report.update(compare(Surface.evaluated(obj), target, args.cut))
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        (out / "report.json").write_text(
            json.dumps(report, indent=2, allow_nan=False), encoding="utf-8"
        )


if __name__ == "__main__":
    main()
