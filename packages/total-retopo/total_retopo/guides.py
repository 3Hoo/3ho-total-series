"""Surface-projected guide curves, per-vertex density maps, and per-face groups for OpenClare."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from total_retopo._blender import run_blender_script


@dataclass(frozen=True)
class GuideCurveSpec:
    """Declarative specification for projecting an anatomical or crease curve onto a highpoly OBJ."""

    label: str
    kind: str  # "slice_loop" | "ray_ellipse" | "points"
    closed: bool = True
    free: bool = False
    sharp: bool = False
    # Slice loop fields
    center: tuple[float, float, float] = (0.0, 0.0, 0.0)
    normal: tuple[float, float, float] = (0.0, 0.0, 1.0)
    clip_radius: float = 0.25
    # Ray ellipse additional fields
    u_vec: tuple[float, float, float] = (1.0, 0.0, 0.0)
    v_vec: tuple[float, float, float] = (0.0, 0.0, 1.0)
    ru: float = 0.1
    rv: float = 0.1
    ray_offset: tuple[float, float, float] = (0.0, -0.5, 0.0)
    n_pts: int = 28
    # Direct raw points (kind == "points")
    points: tuple[tuple[float, float, float], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "kind": self.kind,
            "closed": self.closed,
            "free": self.free,
            "sharp": self.sharp,
            "center": list(self.center),
            "normal": list(self.normal),
            "clip_radius": self.clip_radius,
            "u_vec": list(self.u_vec),
            "v_vec": list(self.v_vec),
            "ru": self.ru,
            "rv": self.rv,
            "ray_offset": list(self.ray_offset),
            "n_pts": self.n_pts,
            "points": [list(p) for p in self.points],
        }


def parse_obj_vf(obj_path: str | Path) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Read verbatim OBJ `v` and `f` indices matching OpenClare's vertex/triangle ordering 1-to-1."""
    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int]] = []
    with Path(obj_path).open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("v "):
                parts = line.split()
                verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
            elif line.startswith("f "):
                parts = line.split()[1:]
                idx = [int(tok.split("/")[0]) - 1 for tok in parts]
                if len(idx) == 3:
                    faces.append((idx[0], idx[1], idx[2]))
                elif len(idx) > 3:
                    for k in range(1, len(idx) - 1):
                        faces.append((idx[0], idx[k], idx[k + 1]))
    return verts, faces


def write_curves_file(
    curves: Iterable[tuple[str, Sequence[Sequence[float]], bool, bool, bool]],
    out_path: str | Path,
) -> Path:
    """Write OpenClare `--curves` text file: `(label, pts, closed, free, sharp)`."""
    lines: list[str] = []
    for label, pts, closed, free, sharp in curves:
        if len(pts) < 2:
            continue
        lines.append(f"# {label} ({len(pts)} pts)")
        if closed:
            lines.append("closed")
        if free:
            lines.append("free")
        if sharp:
            lines.append("sharp")
        for p in pts:
            lines.append(f"{float(p[0]):.6f} {float(p[1]):.6f} {float(p[2]):.6f}")
        lines.append("")
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def write_density_file(
    obj_path: str | Path,
    out_path: str | Path,
    *,
    hotspots: Sequence[tuple[tuple[float, float, float], float, float]] = (),
    base_weight: float = 0.25,
    z_tapers: Sequence[tuple[float, float, float]] = (),
) -> Path:
    """Write 1-weight-per-OBJ-vertex `--density` file.

    `hotspots`: list of `(center_xyz, sigma_radius, target_weight)`.
    `z_tapers`: optional `(z_start, z_end, multiplier)` smoothly scaling weights toward `multiplier` past `z_end`.
    """
    verts, _ = parse_obj_vf(obj_path)
    lines: list[str] = []
    for vx, vy, vz in verts:
        w = base_weight
        for (cx, cy, cz), r, boost in hotspots:
            d2 = (vx - cx) ** 2 + (vy - cy) ** 2 + (vz - cz) ** 2
            if d2 < (3.0 * r) ** 2:
                val = base_weight + (boost - base_weight) * math.exp(-d2 / max(2.0 * r * r, 1e-12))
                if val > w:
                    w = val
        for z_start, z_end, mult in z_tapers:
            if abs(z_end - z_start) < 1e-9:
                continue
            t = (vz - z_start) / (z_end - z_start)
            t_clamped = max(0.0, min(1.0, t))
            scale = 1.0 + t_clamped * (mult - 1.0)
            w *= scale
        lines.append(f"{min(1.0, max(0.0, w)):.4f}\n")
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(lines), encoding="utf-8")
    return p


def write_groups_file(
    group_ids: Sequence[int],
    out_path: str | Path,
) -> Path:
    """Write 1-integer-per-triangle `--groups` file matching OBJ `f` order."""
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(f"{int(g)}\n" for g in group_ids), encoding="utf-8")
    return p


def project_surface_guides(
    obj_path: str | Path,
    curve_specs: Sequence[GuideCurveSpec],
    out_curves_path: str | Path,
    *,
    blender_bin: Path | None = None,
    timeout_s: int = 90,
) -> dict[str, Any]:
    """Project `GuideCurveSpec` items onto `obj_path` via Blender `bmesh` + `BVHTree` and save `--curves` file."""
    src = Path(obj_path)
    specs_json = [c.to_dict() for c in curve_specs]
    script = f"""
import json, math
from pathlib import Path
import bmesh, bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=r"{src}", forward_axis="Y", up_axis="Z")
obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
bvh = BVHTree.FromObject(obj, bpy.context.evaluated_depsgraph_get())

def resample_closed(pts, n_out):
    if len(pts) < 3:
        return pts
    closed = pts + [pts[0]]
    cum = [0.0]
    for i in range(len(pts)):
        cum.append(cum[-1] + (closed[i + 1] - closed[i]).length)
    total = cum[-1]
    if total < 1e-8:
        return pts
    out = []
    j = 0
    for k in range(n_out):
        tgt = (k / n_out) * total
        while j + 1 < len(cum) and cum[j + 1] < tgt:
            j += 1
        seg = max(cum[j + 1] - cum[j], 1e-12)
        out.append(closed[j].lerp(closed[j + 1], (tgt - cum[j]) / seg))
    return out

def slice_loop(center, normal, clip_radius, n_pts):
    c = Vector(center)
    n = Vector(normal).normalized()
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    res = bmesh.ops.bisect_plane(
        bm,
        geom=list(bm.verts) + list(bm.edges) + list(bm.faces),
        dist=1e-5,
        plane_co=c,
        plane_no=n,
        clear_outer=False,
        clear_inner=False,
    )
    cut_edges = [g for g in res["geom_cut"] if isinstance(g, bmesh.types.BMEdge)]
    if len(cut_edges) < 6:
        bm.free()
        return None
    adj = {{}}
    vmap = {{}}
    for e in cut_edges:
        v0, v1 = e.verts[0], e.verts[1]
        adj.setdefault(v0.index, []).append(v1)
        adj.setdefault(v1.index, []).append(v0)
        vmap[v0.index] = v0.co.copy()
        vmap[v1.index] = v1.co.copy()
    visited = set()
    best_loop = None
    best_dist = 1e9
    for sid in list(adj.keys()):
        if sid in visited:
            continue
        comp = []
        st = [sid]
        visited.add(sid)
        while st:
            cur = st.pop()
            comp.append(cur)
            for nb in adj[cur]:
                if nb.index not in visited:
                    visited.add(nb.index)
                    st.append(nb.index)
        if len(comp) < 6 or not all(len(adj[vid]) == 2 for vid in comp):
            continue
        ordered = []
        cur = comp[0]
        prev = None
        for _ in range(len(comp)):
            ordered.append(vmap[cur])
            nbs = adj[cur]
            nxt = nbs[0].index if nbs[0].index != prev else nbs[1].index
            prev, cur = cur, nxt
        centroid = sum(ordered, Vector((0, 0, 0))) / len(ordered)
        d = (centroid - c).length
        if d <= clip_radius and d < best_dist:
            best_dist = d
            best_loop = ordered
    bm.free()
    if best_loop is None:
        return None
    out = []
    for p in resample_closed(best_loop, n_pts):
        loc, _, _, _ = bvh.find_nearest(p)
        out.append(loc if loc is not None else p)
    return [[round(p.x, 6), round(p.y, 6), round(p.z, 6)] for p in out]

def ray_ellipse(center, u_vec, v_vec, ru, rv, ray_offset, n_pts):
    c = Vector(center)
    u = Vector(u_vec).normalized()
    v = Vector(v_vec).normalized()
    off = Vector(ray_offset)
    rdir = (-off).normalized()
    pts = []
    for k in range(n_pts):
        ang = 2.0 * math.pi * k / n_pts
        tgt = c + u * (ru * math.cos(ang)) + v * (rv * math.sin(ang))
        hit, loc, _, _ = obj.ray_cast(tgt + off, rdir)
        if not hit:
            loc, _, _, _ = bvh.find_nearest(tgt)
        if loc is None:
            return None
        pts.append([round(loc.x, 6), round(loc.y, 6), round(loc.z, 6)])
    return pts

results = []
missed = []
for sp in {specs_json!r}:
    kind = sp["kind"]
    pts = None
    if kind == "slice_loop":
        pts = slice_loop(sp["center"], sp["normal"], sp["clip_radius"], sp["n_pts"])
    elif kind == "ray_ellipse":
        pts = ray_ellipse(sp["center"], sp["u_vec"], sp["v_vec"], sp["ru"], sp["rv"], sp["ray_offset"], sp["n_pts"])
    elif kind == "points":
        pts = []
        for raw_p in sp["points"]:
            loc, _, _, _ = bvh.find_nearest(Vector(raw_p))
            p = loc if loc is not None else Vector(raw_p)
            pts.append([round(p.x, 6), round(p.y, 6), round(p.z, 6)])
    if pts and len(pts) >= 2:
        results.append((sp["label"], pts, bool(sp["closed"]), bool(sp["free"]), bool(sp["sharp"])))
    else:
        missed.append(sp["label"])

print("PROJ_GUIDES", json.dumps({{"curves": results, "missed": missed}}))
"""
    res = run_blender_script(script, blender_bin=blender_bin, timeout_s=timeout_s, marker="PROJ_GUIDES")
    data = res["data"]
    out_p = write_curves_file(data["curves"], out_curves_path)
    return {
        "out_curves": str(out_p),
        "projected_count": len(data["curves"]),
        "projected_labels": [c[0] for c in data["curves"]],
        "missed_labels": data["missed"],
        "time_s": res["time_s"],
    }


__all__ = [
    "GuideCurveSpec",
    "parse_obj_vf",
    "project_surface_guides",
    "write_curves_file",
    "write_density_file",
    "write_groups_file",
]
