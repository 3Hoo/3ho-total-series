"""Stage 2 input hygiene, outer-shell extraction, thin-rim solidify, and LOD decimation via headless Blender."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from total_retopo._blender import run_blender_script

_BLENDER_IO_PRELUDE = '''
import json
from pathlib import Path
import bmesh
import bpy
from mathutils import Vector

def _reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)

def _import_merged(src: Path, *, max_multires: int | None = 2) -> bpy.types.Object:
    _reset()
    ext = src.suffix.lower()
    if ext == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(src))
    elif ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(src))
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=str(src), forward_axis="Y", up_axis="Z")
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(src))
    else:
        raise ValueError(f"Unsupported mesh extension: {src}")

    if max_multires is not None:
        for obj in bpy.data.objects:
            if obj.type == "MESH":
                for mod in obj.modifiers:
                    if mod.type == "MULTIRES":
                        mod.render_levels = min(mod.render_levels, max_multires)
                        mod.levels = min(mod.levels, max_multires)

    depsgraph = bpy.context.evaluated_depsgraph_get()
    combined = bmesh.new()
    for obj in list(bpy.data.objects):
        if obj.type != "MESH" or obj.hide_viewport or obj.hide_render:
            continue
        ev = obj.evaluated_get(depsgraph)
        tmp = ev.to_mesh()
        if tmp is None or len(tmp.polygons) == 0:
            ev.to_mesh_clear()
            continue
        bm = bmesh.new()
        bm.from_mesh(tmp)
        bmesh.ops.transform(bm, matrix=obj.matrix_world, verts=bm.verts)
        m = bpy.data.meshes.new("_part")
        bm.to_mesh(m)
        bm.free()
        combined.from_mesh(m)
        bpy.data.meshes.remove(m)
        ev.to_mesh_clear()

    _reset()
    mesh = bpy.data.meshes.new("Merged")
    combined.to_mesh(mesh)
    combined.free()
    out = bpy.data.objects.new("Merged", mesh)
    bpy.context.scene.collection.objects.link(out)
    bpy.context.view_layer.objects.active = out
    out.select_set(True)
    return out

def _export_any(obj: bpy.types.Object, dst: Path, *, triangulate: bool = False) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    for o in bpy.data.objects:
        o.select_set(o == obj)
    bpy.context.view_layer.objects.active = obj
    ext = dst.suffix.lower()
    if ext == ".obj":
        bpy.ops.wm.obj_export(
            filepath=str(dst),
            export_selected_objects=True,
            export_triangulated_mesh=triangulate,
            export_materials=False,
            export_uv=False,
            export_normals=False,
            forward_axis="Y",
            up_axis="Z",
        )
    elif ext in (".glb", ".gltf"):
        bpy.ops.export_scene.gltf(
            filepath=str(dst),
            use_selection=True,
            export_format="GLB" if ext == ".glb" else "GLTF_SEPARATE",
            export_texcoords=True,
            export_normals=True,
        )
    else:
        raise ValueError(f"Unsupported output extension: {dst}")

def _bm_stats(bm: bmesh.types.BMesh) -> dict:
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    n_f = len(bm.faces)
    n_q = sum(1 for f in bm.faces if len(f.verts) == 4)
    bnd = sum(1 for e in bm.edges if e.is_boundary)
    nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
    coords = [v.co for v in bm.verts]
    if coords:
        bmin = [round(min(c.x for c in coords), 4), round(min(c.y for c in coords), 4), round(min(c.z for c in coords), 4)]
        bmax = [round(max(c.x for c in coords), 4), round(max(c.y for c in coords), 4), round(max(c.z for c in coords), 4)]
    else:
        bmin, bmax = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    return {
        "verts": len(bm.verts),
        "faces": n_f,
        "quads": n_q,
        "quad_pct": round(100.0 * n_q / n_f, 2) if n_f else 0.0,
        "boundary_edges": bnd,
        "non_manifold_edges": nm,
        "bmin": bmin,
        "bmax": bmax,
    }
'''


def run_hygiene(
    input_path: str | Path,
    output_path: str | Path,
    *,
    weld_dist: float = 1e-4,
    keep_main_components: bool = True,
    min_comp_ratio: float = 0.005,
    cap_tris: int = 100000,
    blender_bin: Path | None = None,
    timeout_s: int = 120,
) -> dict[str, Any]:
    """Normalize, weld, strip tiny disconnected debris, triangulate, and cap triangles."""
    src = Path(input_path)
    dst = Path(output_path)
    script = f"""{_BLENDER_IO_PRELUDE}
obj = _import_merged(Path(r"{src}"))
bm = bmesh.new()
bm.from_mesh(obj.data)
if {weld_dist!r} > 0:
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist={weld_dist!r})
bmesh.ops.triangulate(bm, faces=bm.faces[:])

if {keep_main_components!r}:
    bm.faces.ensure_lookup_table()
    visited = set()
    comps = []
    for f in bm.faces:
        if f.index in visited:
            continue
        comp = []
        st = [f]
        visited.add(f.index)
        while st:
            cur = st.pop()
            comp.append(cur)
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in visited:
                        visited.add(nf.index)
                        st.append(nf)
        comps.append(comp)
    if comps:
        max_len = max(len(c) for c in comps)
        drop = []
        for c in comps:
            if len(c) < max(32, int(max_len * {min_comp_ratio!r})):
                drop.extend(c)
        if drop:
            bmesh.ops.delete(bm, geom=drop, context="FACES")

loose = [v for v in bm.verts if not v.link_faces]
if loose:
    bmesh.ops.delete(bm, geom=loose, context="VERTS")
bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
bm.to_mesh(obj.data)
bm.free()

n_tris = len(obj.data.polygons)
if {cap_tris!r} > 0 and n_tris > {cap_tris!r}:
    mod = obj.modifiers.new("CapTris", "DECIMATE")
    mod.decimate_type = "COLLAPSE"
    mod.ratio = max(0.01, float({cap_tris!r}) / float(n_tris))
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=mod.name)

bm2 = bmesh.new()
bm2.from_mesh(obj.data)
bmesh.ops.triangulate(bm2, faces=bm2.faces[:])
bm2.to_mesh(obj.data)
stats = _bm_stats(bm2)
bm2.free()
_export_any(obj, Path(r"{dst}"), triangulate=True)
print("HYGIENE_OUT", json.dumps(stats))
"""
    res = run_blender_script(script, blender_bin=blender_bin, timeout_s=timeout_s, marker="HYGIENE_OUT")
    stats = dict(res["data"])
    stats["time_s"] = res["time_s"]
    stats["output"] = str(dst)
    return stats


def extract_outer_shell(
    input_path: str | Path,
    output_path: str | Path,
    *,
    radial_dot_min: float = 0.02,
    top_normal_z_min: float = 0.55,
    ear_prune_passes: int = 3,
    boundary_smooth_iters: int = 2,
    blender_bin: Path | None = None,
    timeout_s: int = 120,
) -> dict[str, Any]:
    """Strip inner lining from ultra-thin double-walled AI garments/shells, keeping a clean single exterior skin."""
    src = Path(input_path)
    dst = Path(output_path)
    script = f"""{_BLENDER_IO_PRELUDE}
obj = _import_merged(Path(r"{src}"))
bm = bmesh.new()
bm.from_mesh(obj.data)
bmesh.ops.triangulate(bm, faces=bm.faces[:])
bm.verts.ensure_lookup_table()
bm.faces.ensure_lookup_table()
bm.normal_update()

zs = [v.co.z for v in bm.verts]
zmin, zmax = min(zs), max(zs)
n_slices = 20
dz = max((zmax - zmin) / n_slices, 1e-4)
slice_centers = []
for s in range(n_slices):
    za = zmin + s * dz
    zb = za + dz + (1e-4 if s == n_slices - 1 else 0.0)
    pts = [v.co for v in bm.verts if za <= v.co.z < zb]
    if pts:
        xs = sorted(p.x for p in pts)
        ys = sorted(p.y for p in pts)
        slice_centers.append((xs[len(xs) // 2], ys[len(ys) // 2]))
    else:
        slice_centers.append((0.0, 0.0))

def _center_at(z):
    idx = max(0, min(n_slices - 1, int((z - zmin) / dz)))
    return slice_centers[idx]

drop_faces = []
for f in bm.faces:
    if f.normal.length < 1e-8:
        drop_faces.append(f)
        continue
    n = f.normal.normalized()
    fc = f.calc_center_median()
    cx, cy = _center_at(fc.z)
    rx, ry = fc.x - cx, fc.y - cy
    rlen = (rx * rx + ry * ry) ** 0.5
    rad_dot = (n.x * rx + n.y * ry) / rlen if rlen > 1e-5 else 0.0
    if not (rad_dot > {radial_dot_min!r} or n.z > {top_normal_z_min!r}):
        drop_faces.append(f)

if drop_faces:
    bmesh.ops.delete(bm, geom=drop_faces, context="FACES")

bm.faces.ensure_lookup_table()
visited = set()
comps = []
for f in bm.faces:
    if f.index in visited:
        continue
    comp = []
    st = [f]
    visited.add(f.index)
    while st:
        cur = st.pop()
        comp.append(cur)
        for e in cur.edges:
            for nf in e.link_faces:
                if nf.index not in visited:
                    visited.add(nf.index)
                    st.append(nf)
    comps.append(comp)
comps.sort(key=len, reverse=True)
if comps:
    main_set = set(comps[0])
    extra = [f for f in bm.faces if f not in main_set]
    if extra:
        bmesh.ops.delete(bm, geom=extra, context="FACES")

for _ in range({ear_prune_passes!r}):
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    ears = [f for f in bm.faces if sum(1 for e in f.edges if e.is_boundary) >= 2]
    if not ears:
        break
    bmesh.ops.delete(bm, geom=ears, context="FACES")

loose = [v for v in bm.verts if not v.link_faces]
if loose:
    bmesh.ops.delete(bm, geom=loose, context="VERTS")

bm.verts.ensure_lookup_table()
bm.edges.ensure_lookup_table()
z_max_before = max((v.co.z for v in bm.verts), default=0.0)
for _ in range({boundary_smooth_iters!r}):
    new_pos = {{}}
    for v in bm.verts:
        if not v.is_boundary:
            continue
        nbs = [e.other_vert(v) for e in v.link_edges if e.is_boundary]
        if len(nbs) == 2:
            avg = 0.5 * (nbs[0].co + nbs[1].co)
            np = v.co.lerp(avg, 0.35)
            if v.co.z > z_max_before - 0.03:
                np.z = max(np.z, v.co.z)
            new_pos[v] = np
    for v, np in new_pos.items():
        v.co = np

bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
bm.to_mesh(obj.data)
stats = _bm_stats(bm)
bm.free()
_export_any(obj, Path(r"{dst}"), triangulate=True)
print("OUTER_SHELL_OUT", json.dumps(stats))
"""
    res = run_blender_script(script, blender_bin=blender_bin, timeout_s=timeout_s, marker="OUTER_SHELL_OUT")
    stats = dict(res["data"])
    stats["time_s"] = res["time_s"]
    stats["output"] = str(dst)
    return stats


def apply_solidify(
    input_path: str | Path,
    output_path: str | Path,
    *,
    thickness: float = 0.006,
    offset: float = -1.0,
    use_even_offset: bool = False,
    use_rim: bool = True,
    blender_bin: Path | None = None,
    timeout_s: int = 90,
) -> dict[str, Any]:
    """Add controlled shell thickness; defaults `use_even_offset=False` to avoid acute slit spikes."""
    src = Path(input_path)
    dst = Path(output_path)
    script = f"""{_BLENDER_IO_PRELUDE}
obj = _import_merged(Path(r"{src}"))
mod = obj.modifiers.new("Solidify", "SOLIDIFY")
mod.thickness = {thickness!r}
mod.offset = {offset!r}
mod.use_rim = {bool(use_rim)!r}
mod.use_even_offset = {bool(use_even_offset)!r}
bpy.context.view_layer.objects.active = obj
bpy.ops.object.modifier_apply(modifier=mod.name)
bm = bmesh.new()
bm.from_mesh(obj.data)
bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
bm.to_mesh(obj.data)
stats = _bm_stats(bm)
bm.free()
_export_any(obj, Path(r"{dst}"), triangulate=False)
print("SOLIDIFY_OUT", json.dumps(stats))
"""
    res = run_blender_script(script, blender_bin=blender_bin, timeout_s=timeout_s, marker="SOLIDIFY_OUT")
    stats = dict(res["data"])
    stats["time_s"] = res["time_s"]
    stats["output"] = str(dst)
    return stats


def decimate_mesh(
    input_path: str | Path,
    output_path: str | Path,
    *,
    target_tris: int = 8000,
    blender_bin: Path | None = None,
    timeout_s: int = 90,
) -> dict[str, Any]:
    """Collapse Decimate mesh down to `target_tris` for `static_lod` assets."""
    src = Path(input_path)
    dst = Path(output_path)
    script = f"""{_BLENDER_IO_PRELUDE}
obj = _import_merged(Path(r"{src}"))
bm = bmesh.new()
bm.from_mesh(obj.data)
bmesh.ops.triangulate(bm, faces=bm.faces[:])
bm.to_mesh(obj.data)
bm.free()
n_tris = len(obj.data.polygons)
if n_tris > {target_tris!r} > 0:
    mod = obj.modifiers.new("LODDecimate", "DECIMATE")
    mod.decimate_type = "COLLAPSE"
    mod.ratio = min(1.0, max(0.002, float({target_tris!r}) / float(n_tris)))
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=mod.name)
bm2 = bmesh.new()
bm2.from_mesh(obj.data)
stats = _bm_stats(bm2)
bm2.free()
_export_any(obj, Path(r"{dst}"), triangulate=False)
print("DECIMATE_OUT", json.dumps(stats))
"""
    res = run_blender_script(script, blender_bin=blender_bin, timeout_s=timeout_s, marker="DECIMATE_OUT")
    stats = dict(res["data"])
    stats["time_s"] = res["time_s"]
    stats["output"] = str(dst)
    return stats


def convert_mesh(
    input_path: str | Path,
    output_path: str | Path,
    *,
    triangulate: bool = False,
    blender_bin: Path | None = None,
    timeout_s: int = 90,
) -> dict[str, Any]:
    """Convert between GLB/OBJ/FBX/BLEND via headless Blender while preserving quads when `triangulate=False`."""
    src = Path(input_path)
    dst = Path(output_path)
    script = f"""{_BLENDER_IO_PRELUDE}
obj = _import_merged(Path(r"{src}"))
bm = bmesh.new()
bm.from_mesh(obj.data)
if {bool(triangulate)!r}:
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
bm.to_mesh(obj.data)
stats = _bm_stats(bm)
bm.free()
_export_any(obj, Path(r"{dst}"), triangulate={bool(triangulate)!r})
print("CONVERT_OUT", json.dumps(stats))
"""
    res = run_blender_script(script, blender_bin=blender_bin, timeout_s=timeout_s, marker="CONVERT_OUT")
    stats = dict(res["data"])
    stats["time_s"] = res["time_s"]
    stats["output"] = str(dst)
    return stats


__all__ = [
    "apply_solidify",
    "convert_mesh",
    "decimate_mesh",
    "extract_outer_shell",
    "run_hygiene",
]
