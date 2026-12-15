"""Two-branch prop retopology (`hero_quad` via `total_core` + `port-quadloom`, `static_lod` via Blender Decimate)."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from scipy import sparse
from scipy.sparse.csgraph import connected_components

from total_core.geometry import (
    HighPolySurface,
    ManifoldReport,
    audit_manifold_topology,
    build_crease_bevel_strips,
    clean_quad_topology,
    extract_dihedral_crease_chains,
    extract_single_exterior_shell,
)
from total_core.port_quad import DEFAULT_CLI, solve_port_locked_quads

BLENDER_BIN = os.environ.get(
    "BLENDER_BIN", r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
)


@dataclass
class SourcePart:
    name: str
    vertices: np.ndarray
    triangles: np.ndarray
    pivot_xyz: np.ndarray
    parent_name: str | None
    bbox_min: np.ndarray
    bbox_max: np.ndarray
    materials: list[str]


@dataclass
class RetopoPart:
    name: str
    vertices: np.ndarray
    faces: np.ndarray
    pivot_xyz: np.ndarray
    parent_name: str | None
    manifold: ManifoldReport
    p95_over_d: float
    mean_err_mm: float
    p95_err_mm: float
    crease_strip_count: int = 0
    lod1_vertices: np.ndarray | None = None
    lod1_faces: np.ndarray | None = None
    lod1_p95_over_d: float | None = None


def _split_triangle_components(
    v: np.ndarray,
    tri: np.ndarray,
    *,
    min_area_fraction: float = 0.005,
) -> list[tuple[np.ndarray, np.ndarray]]:
    edges = np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    adj = sparse.coo_matrix(
        (np.ones(len(edges), dtype=np.uint8), (edges[:, 0], edges[:, 1])),
        shape=(len(v), len(v)),
    )
    n_comp, labels = connected_components(adj + adj.T, directed=False)
    tri_comp = labels[tri[:, 0]]
    areas = 0.5 * np.linalg.norm(
        np.cross(v[tri[:, 1]] - v[tri[:, 0]], v[tri[:, 2]] - v[tri[:, 0]]), axis=1
    )
    total_area = float(areas.sum())
    out: list[tuple[float, np.ndarray, np.ndarray]] = []
    for cid in range(n_comp):
        mask = tri_comp == cid
        if not np.any(mask):
            continue
        c_area = float(areas[mask].sum())
        if n_comp > 1 and total_area > 0.0 and (c_area / total_area) < min_area_fraction:
            continue
        sub_t = tri[mask]
        used = np.unique(sub_t)
        remap = np.full(len(v), -1, dtype=np.int32)
        remap[used] = np.arange(len(used), dtype=np.int32)
        out.append((c_area, v[used], remap[sub_t]))
    out.sort(key=lambda row: -row[0])
    return [(vc, tc) for _, vc, tc in out]


def _quadrangulate_faceted_polyhedron(v: np.ndarray, tri: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Midpoint-centroid 1-to-3 quad subdivision for tiny faceted parts (< 64 tris) with exact 0.0 mm surface preservation."""
    verts = [pt.copy() for pt in np.asarray(v, dtype=np.float64)]
    edge_mid: dict[tuple[int, int], int] = {}

    def get_mid(a: int, b: int) -> int:
        key = (a, b) if a < b else (b, a)
        vid = edge_mid.get(key)
        if vid is None:
            vid = len(verts)
            verts.append(0.5 * (verts[a] + verts[b]))
            edge_mid[key] = vid
        return vid

    quads: list[list[int]] = []
    for t in np.asarray(tri, dtype=np.int32).tolist():
        a, b, c = t
        ab = get_mid(a, b)
        bc = get_mid(b, c)
        ca = get_mid(c, a)
        fc = len(verts)
        verts.append((verts[a] + verts[b] + verts[c]) / 3.0)
        quads.append([a, ab, fc, ca])
        quads.append([b, bc, fc, ab])
        quads.append([c, ca, fc, bc])
    return np.asarray(verts, dtype=np.float64), np.asarray(quads, dtype=np.int32)


def compute_surface_error(
    hp_v: np.ndarray,
    hp_tri: np.ndarray,
    lp_v: np.ndarray,
    lp_faces: np.ndarray,
    *,
    n_samples: int = 8192,
    seed: int = 42,
) -> tuple[float, float, float]:
    """Returns `(p95_over_d, mean_mm, p95_mm)` in meters-scaled world coordinates (`1 unit = 1 m`)."""
    surf = HighPolySurface(hp_v, hp_tri)
    v = np.asarray(lp_v, dtype=np.float64)
    f = np.asarray(lp_faces, dtype=np.int32)
    tris = f if f.shape[1] == 3 else np.vstack([f[:, [0, 1, 2]], f[:, [0, 2, 3]]])
    a, b, c = v[tris[:, 0]], v[tris[:, 1]], v[tris[:, 2]]
    areas = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    area_sum = float(areas.sum())
    if area_sum <= 1.0e-12:
        raise ValueError("Zero-area low-poly mesh cannot be audited")
    rng = np.random.default_rng(seed)
    ix = rng.choice(len(tris), size=n_samples, p=areas / area_sum)
    bary = rng.dirichlet(np.ones(3), size=n_samples)
    pts = np.einsum("ij,ijk->ik", bary, v[tris[ix]])
    proj, _ = surf.project(pts)
    dists = np.linalg.norm(proj - pts, axis=1)
    bbox_diag = float(np.linalg.norm(hp_v.max(axis=0) - hp_v.min(axis=0)))
    mean_m = float(np.mean(dists))
    p95_m = float(np.percentile(dists, 95))
    return p95_m / max(bbox_diag, 1.0e-6), mean_m * 1000.0, p95_m * 1000.0


def load_source_parts(source_path: Path, *, blender_bin: str = BLENDER_BIN) -> list[SourcePart]:
    """Extracts separated semantic mesh parts in world space via headless Blender 5.2."""
    src = Path(source_path).resolve()
    worker = """
import bpy, bmesh, json, sys, numpy as np
from pathlib import Path

src = Path(sys.argv[-2])
out_dir = Path(sys.argv[-1])
ext = src.suffix.lower()
if ext == ".blend":
    bpy.ops.wm.open_mainfile(filepath=str(src))
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(src))
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=str(src))
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(src))
    else:
        raise ValueError(f"Unsupported mesh extension: {ext}")

bpy.context.scene.frame_set(bpy.context.scene.frame_start)
unit_scale = float(bpy.context.scene.unit_settings.scale_length or 1.0)
deps = bpy.context.evaluated_depsgraph_get()
meta = []
arrays = {}
for idx, ob in enumerate(sorted(bpy.context.scene.objects, key=lambda o: o.name)):
    if ob.type != "MESH" or ob.hide_render:
        continue
    if ob.name.startswith(("UBX_", "UCP_", "USP_", "UCX_")):
        continue
    eo = ob.evaluated_get(deps)
    me = eo.to_mesh()
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.verts.index_update()
    bm.faces.index_update()
    bm.verts.ensure_lookup_table()
    mw = eo.matrix_world
    verts = np.array([(mw @ v.co)[:] for v in bm.verts], dtype=np.float64) * unit_scale
    tris = np.array([[v.index for v in f.verts] for f in bm.faces if len(f.verts) == 3], dtype=np.int32)
    bm.free()
    eo.to_mesh_clear()
    if len(verts) == 0 or len(tris) == 0:
        continue
    arrays[f"v_{idx}"] = verts
    arrays[f"t_{idx}"] = tris
    parent_name = ob.parent.name if (ob.parent and ob.parent.type == "MESH") else None
    meta.append({
        "idx": idx,
        "name": ob.name,
        "pivot_xyz": [float(c) * unit_scale for c in mw.translation],
        "parent_name": parent_name,
        "bbox_min": verts.min(axis=0).tolist(),
        "bbox_max": verts.max(axis=0).tolist(),
        "materials": [m.name for m in ob.data.materials if m is not None],
    })

np.savez(out_dir / "parts.npz", **arrays)
(out_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
"""
    with tempfile.TemporaryDirectory(prefix="prop_load_") as td:
        tdir = Path(td)
        script = tdir / "extract_parts.py"
        script.write_text(worker, encoding="utf-8")
        run = subprocess.run(
            [
                str(blender_bin),
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "-P",
                str(script),
                "--",
                str(src),
                str(tdir),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=180,
            check=False,
        )
        if run.returncode != 0:
            raise RuntimeError(run.stdout.decode(errors="replace")[-3000:])
        meta = json.loads((tdir / "meta.json").read_text(encoding="utf-8"))
        parts: list[SourcePart] = []
        with np.load(tdir / "parts.npz", allow_pickle=False) as d:
            for item in meta:
                i = item["idx"]
                parts.append(
                    SourcePart(
                        name=item["name"],
                        vertices=np.asarray(d[f"v_{i}"], dtype=np.float64),
                        triangles=np.asarray(d[f"t_{i}"], dtype=np.int32),
                        pivot_xyz=np.asarray(item["pivot_xyz"], dtype=np.float64),
                        parent_name=item["parent_name"],
                        bbox_min=np.asarray(item["bbox_min"], dtype=np.float64),
                        bbox_max=np.asarray(item["bbox_max"], dtype=np.float64),
                        materials=list(item["materials"]),
                    )
                )
        if not parts:
            raise ValueError(f"No valid mesh parts found in {src}")
        return parts


def retopo_part_hero_quad(
    part: SourcePart,
    *,
    target_quads: int,
    use_angle: bool = True,
    angle_deg: float = 35.0,
    shell_backend: str = "blender_voxel",
    allow_meshlib: bool = False,
    cli_path: Path = DEFAULT_CLI,
) -> RetopoPart:
    """Retopologizes one semantic prop part into a 100% all-quad manifold with part-adaptive thickness preservation."""
    if len(part.triangles) < 64:
        v_q, f_q = _quadrangulate_faceted_polyhedron(part.vertices, part.triangles)
        rep = audit_manifold_topology(v_q, f_q)
        if rep.quad_fraction != 1.0 or rep.nonmanifold_edges != 0 or rep.winding_conflicts != 0 or rep.degenerate_faces != 0:
            raise RuntimeError(f"Faceted quad topology gate failed on {part.name}: {rep}")
        p95_d, mean_mm, p95_mm = compute_surface_error(part.vertices, part.triangles, v_q, f_q)
        if p95_d > 0.015:
            raise RuntimeError(f"Faceted surface accuracy gate failed on {part.name}: p95_over_d={p95_d:.6f} > 0.015")
        return RetopoPart(
            name=part.name,
            vertices=v_q,
            faces=f_q,
            pivot_xyz=part.pivot_xyz.copy(),
            parent_name=part.parent_name,
            manifold=rep,
            p95_over_d=p95_d,
            mean_err_mm=mean_mm,
            p95_err_mm=p95_mm,
            crease_strip_count=0,
        )

    dims = np.maximum(part.bbox_max - part.bbox_min, 1.0e-4)
    min_dim = float(np.min(dims))
    diag = float(np.linalg.norm(dims))

    # Bound voxel size by wall/part thickness so thin clasps and handles never collapse.
    part_vox = float(np.clip(min(min_dim * 0.22, diag * 0.0065), 0.0014, 0.0055))
    raw_audit = audit_manifold_topology(part.vertices, part.triangles)
    need_shell = (
        raw_audit.boundary_edges > 0
        or raw_audit.nonmanifold_edges > 0
        or raw_audit.winding_conflicts > 0
        or raw_audit.components > 3
    )

    if need_shell:
        v_shell, t_shell = extract_single_exterior_shell(
            part.vertices,
            part.triangles,
            voxel_size=part_vox,
            max_faces=45000,
            max_decimate_error=part_vox * 0.12,
            keep_largest=False,
            fill_holes=False,
            close_offset=part_vox * 0.35,
            backend=shell_backend,
            allow_meshlib=allow_meshlib,
        )
    else:
        v_shell, t_shell = part.vertices.copy(), part.triangles.copy()

    crease_strip_count = 0
    if use_angle:
        chains = extract_dihedral_crease_chains(v_shell, t_shell, angle_deg=angle_deg, min_chain_edges=4)
        if chains:
            surf_tmp = HighPolySurface(v_shell, t_shell)
            for chain in chains[:4]:
                strip = build_crease_bevel_strips(surf_tmp, chain, half_width=max(part_vox * 0.75, 0.002), closed=False)
                if audit_manifold_topology(strip["v"], strip["f"]).nonmanifold_edges == 0:
                    crease_strip_count += 1

    comps = _split_triangle_components(v_shell, t_shell, min_area_fraction=0.001)
    comp_areas = [
        float(0.5 * np.linalg.norm(np.cross(vc[tc[:, 1]] - vc[tc[:, 0]], vc[tc[:, 2]] - vc[tc[:, 0]]), axis=1).sum())
        for vc, tc in comps
    ]
    total_area = max(sum(comp_areas), 1.0e-12)

    use_part_angle = use_angle and (min_dim >= 0.025)
    eff_angle = 42.0 if use_part_angle else angle_deg
    part_smoothing = 10 if min_dim < 0.025 else 20
    all_v: list[np.ndarray] = []
    all_f: list[np.ndarray] = []
    v_offset = 0
    for (vc, tc), c_area in zip(comps, comp_areas, strict=True):
        sub_target = max(64, int(round(target_quads * (c_area / total_area))))
        if min_dim < 0.025 and (c_area / total_area) > 0.25:
            sub_target = max(sub_target, 420)
        surf_c = HighPolySurface(vc, tc)
        pq = solve_port_locked_quads(
            vc,
            tc,
            target_quads=sub_target,
            mirror_x=False,
            use_angle=use_part_angle,
            angle_deg=eff_angle,
            adaptivity=0.60,
            smoothing=part_smoothing,
            attempts=4,
            cli_path=cli_path,
        )
        vq, fq, _, _ = clean_quad_topology(pq.vertices, pq.quads)
        sub_rep = audit_manifold_topology(vq, fq)
        if sub_rep.degenerate_faces > 0:
            nb_map: list[set[int]] = [set() for _ in range(len(vq))]
            for q in fq.tolist():
                for idx_k in range(4):
                    a, b = q[idx_k], q[(idx_k + 1) % 4]
                    nb_map[a].add(b)
                    nb_map[b].add(a)
            for _ in range(4):
                pts_q = vq[fq]
                areas_q = 0.5 * (
                    np.linalg.norm(np.cross(pts_q[:, 1] - pts_q[:, 0], pts_q[:, 2] - pts_q[:, 0]), axis=1)
                    + np.linalg.norm(np.cross(pts_q[:, 2] - pts_q[:, 0], pts_q[:, 3] - pts_q[:, 0]), axis=1)
                )
                bad_f = np.flatnonzero(areas_q <= 1.0e-10)
                if len(bad_f) == 0:
                    break
                bad_v = np.unique(fq[bad_f])
                moved = vq[bad_v].copy()
                for bi, vid in enumerate(bad_v.tolist()):
                    if nb_map[vid]:
                        moved[bi] = vq[list(nb_map[vid])].mean(axis=0)
                proj_v, _ = surf_c.project(moved)
                vq[bad_v] = 0.5 * vq[bad_v] + 0.5 * proj_v
            sub_rep = audit_manifold_topology(vq, fq)
        if (
            len(fq) > 4 * max(sub_target, 180)
            or sub_rep.degenerate_faces > 0
            or sub_rep.nonmanifold_edges > 0
            or sub_rep.winding_conflicts > 0
        ):
            pq = solve_port_locked_quads(
                vc,
                tc,
                target_quads=max(sub_target, 160),
                mirror_x=False,
                use_angle=False,
                adaptivity=0.50,
                smoothing=24,
                attempts=4,
                cli_path=cli_path,
            )
            vq, fq, _, _ = clean_quad_topology(pq.vertices, pq.quads)

        proj_all, _ = surf_c.project(vq)
        cand_v = 0.78 * proj_all + 0.22 * vq
        cand_rep = audit_manifold_topology(cand_v, fq)
        if cand_rep.nonmanifold_edges == 0 and cand_rep.degenerate_faces == 0 and cand_rep.winding_conflicts == 0:
            vq = cand_v

        import open3d as o3d

        nb_si: list[set[int]] | None = None
        tris_q = np.vstack([fq[:, [0, 1, 2]], fq[:, [0, 2, 3]]])
        for _ in range(8):
            o3m = o3d.geometry.TriangleMesh(
                o3d.utility.Vector3dVector(vq),
                o3d.utility.Vector3iVector(tris_q),
            )
            si_pairs = np.asarray(o3m.get_self_intersecting_triangles(), dtype=np.int32)
            if len(si_pairs) == 0:
                break
            if nb_si is None:
                nb_si = [set() for _ in range(len(vq))]
                for q in fq.tolist():
                    for idx_k in range(4):
                        a, b = q[idx_k], q[(idx_k + 1) % 4]
                        nb_si[a].add(b)
                        nb_si[b].add(a)
            bad_t = np.unique(si_pairs.ravel())
            bad_v = set(np.unique(tris_q[bad_t]).tolist())
            ring_v = set(bad_v)
            for vid in bad_v:
                ring_v.update(nb_si[vid])
            cand_si = vq.copy()
            for vid in ring_v:
                if nb_si[vid]:
                    cand_si[vid] = 0.5 * vq[vid] + 0.5 * vq[list(nb_si[vid])].mean(axis=0)
            rep_si = audit_manifold_topology(cand_si, fq)
            if rep_si.nonmanifold_edges == 0 and rep_si.degenerate_faces == 0 and rep_si.winding_conflicts == 0:
                vq = cand_si
            else:
                break

        all_v.append(vq)
        all_f.append(fq + v_offset)
        v_offset += len(vq)

    v_combined = np.vstack(all_v)
    f_combined = np.vstack(all_f)
    rep = audit_manifold_topology(v_combined, f_combined)
    if rep.quad_fraction != 1.0 or rep.nonmanifold_edges != 0 or rep.winding_conflicts != 0 or rep.degenerate_faces != 0:
        raise RuntimeError(f"Hero quad topology gate failed on {part.name}: {rep}")

    p95_d, mean_mm, p95_mm = compute_surface_error(part.vertices, part.triangles, v_combined, f_combined)
    f_comb_tris = np.vstack([f_combined[:, [0, 1, 2]], f_combined[:, [0, 2, 3]]])
    cov_p95_d, _, _ = compute_surface_error(v_combined, f_comb_tris, v_shell, t_shell)
    if p95_d > 0.015 or cov_p95_d > 0.020:
        raise RuntimeError(
            f"Hero surface fidelity gate failed on {part.name}: lp->hp={p95_d:.6f}, shell->lp={cov_p95_d:.6f}"
        )
    return RetopoPart(
        name=part.name,
        vertices=v_combined,
        faces=f_combined,
        pivot_xyz=part.pivot_xyz.copy(),
        parent_name=part.parent_name,
        manifold=rep,
        p95_over_d=p95_d,
        mean_err_mm=mean_mm,
        p95_err_mm=p95_mm,
        crease_strip_count=crease_strip_count,
    )


def retopo_part_static_lod(
    part: SourcePart,
    *,
    lod0_tris: int = 1800,
    lod1_tris: int = 600,
    planar_deg: float = 5.0,
    blender_bin: str = BLENDER_BIN,
) -> RetopoPart:
    """Builds LOD0 and LOD1 static prop meshes via headless Blender staged Planar + Collapse Decimate."""
    worker = """
import bpy, bmesh, math, sys, numpy as np
from pathlib import Path

folder = Path(sys.argv[-1])
cfg = np.load(folder / "in.npz")
v_in = cfg["v"]
t_in = cfg["tri"]
lod0_target = int(cfg["lod0_tris"])
lod1_target = int(cfg["lod1_tris"])
planar_rad = math.radians(float(cfg["planar_deg"]))

def make_lod(target_tris):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    me = bpy.data.meshes.new("StaticProp")
    me.from_pydata(v_in.tolist(), [], t_in.tolist())
    me.update()
    ob = bpy.data.objects.new("StaticProp", me)
    bpy.context.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)

    # Stage 1: gentle Planar decimate to remove coplanar scan tessellation noise
    p_mod = ob.modifiers.new("Planar", "DECIMATE")
    p_mod.decimate_type = "DISSOLVE"
    p_mod.angle_limit = planar_rad
    bpy.ops.object.modifier_apply(modifier=p_mod.name)

    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.to_mesh(ob.data)
    bm.free()

    cur_tris = len(ob.data.polygons)
    if cur_tris > target_tris:
        c_mod = ob.modifiers.new("Collapse", "DECIMATE")
        c_mod.decimate_type = "COLLAPSE"
        c_mod.ratio = max(0.02, float(target_tris) / float(cur_tris))
        c_mod.use_collapse_triangulate = True
        bpy.ops.object.modifier_apply(modifier=c_mod.name)

    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-6)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.verts.index_update()
    bm.faces.index_update()
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(ob.data)
    bm.free()

    v_out = np.array([vert.co[:] for vert in ob.data.vertices], dtype=np.float64)
    t_out = np.array([[p.vertices[0], p.vertices[1], p.vertices[2]] for p in ob.data.polygons], dtype=np.int32)
    return v_out, t_out

v0, t0 = make_lod(lod0_target)
v1, t1 = make_lod(lod1_target)
np.savez(folder / "out.npz", v0=v0, t0=t0, v1=v1, t1=t1)
"""
    with tempfile.TemporaryDirectory(prefix="prop_decimate_") as td:
        folder = Path(td)
        script = folder / "decimate_lod.py"
        script.write_text(worker, encoding="utf-8")
        np.savez(
            folder / "in.npz",
            v=part.vertices,
            tri=part.triangles,
            lod0_tris=np.int32(lod0_tris),
            lod1_tris=np.int32(lod1_tris),
            planar_deg=np.float64(planar_deg),
        )
        run = subprocess.run(
            [
                str(blender_bin),
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "-P",
                str(script),
                "--",
                td,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=180,
            check=False,
        )
        if run.returncode != 0:
            raise RuntimeError(run.stdout.decode(errors="replace")[-3000:])
        with np.load(folder / "out.npz", allow_pickle=False) as d:
            v0, t0 = np.asarray(d["v0"], dtype=np.float64), np.asarray(d["t0"], dtype=np.int32)
            v1, t1 = np.asarray(d["v1"], dtype=np.float64), np.asarray(d["t1"], dtype=np.int32)

    rep0 = audit_manifold_topology(v0, t0)
    if rep0.nonmanifold_edges != 0 or rep0.degenerate_faces != 0:
        raise RuntimeError(f"Static LOD0 manifold gate failed on {part.name}: {rep0}")
    rep1 = audit_manifold_topology(v1, t1)
    if rep1.nonmanifold_edges != 0 or rep1.degenerate_faces != 0:
        raise RuntimeError(f"Static LOD1 manifold gate failed on {part.name}: {rep1}")
    p95_d0, mean_mm0, p95_mm0 = compute_surface_error(part.vertices, part.triangles, v0, t0)
    cov_d0, _, _ = compute_surface_error(v0, t0, part.vertices, part.triangles)
    p95_d1, _, _ = compute_surface_error(part.vertices, part.triangles, v1, t1)
    cov_d1, _, _ = compute_surface_error(v1, t1, part.vertices, part.triangles)
    if p95_d0 > 0.012 or cov_d0 > 0.012 or p95_d1 > 0.012 or cov_d1 > 0.012:
        raise RuntimeError(
            f"Static LOD accuracy gate failed on {part.name}: "
            f"LOD0={p95_d0:.6f} (rev={cov_d0:.6f}), LOD1={p95_d1:.6f} (rev={cov_d1:.6f})"
        )
    return RetopoPart(
        name=part.name,
        vertices=v0,
        faces=t0,
        pivot_xyz=part.pivot_xyz.copy(),
        parent_name=part.parent_name,
        manifold=rep0,
        p95_over_d=p95_d0,
        mean_err_mm=mean_mm0,
        p95_err_mm=p95_mm0,
        lod1_vertices=v1,
        lod1_faces=t1,
        lod1_p95_over_d=p95_d1,
    )


def retopo_prop_parts(
    source_parts: list[SourcePart],
    *,
    profile: str,
    target_quads_total: int = 2400,
    lod0_tris: int = 1800,
    lod1_tris: int = 600,
    shell_backend: str = "blender_voxel",
    allow_meshlib: bool = False,
    cli_path: Path = DEFAULT_CLI,
    blender_bin: str = BLENDER_BIN,
) -> list[RetopoPart]:
    """Dispatches all semantic parts to either hero all-quad retopology or static staged Decimate LOD."""
    if profile == "static_prop":
        return [
            retopo_part_static_lod(p, lod0_tris=lod0_tris, lod1_tris=lod1_tris, blender_bin=blender_bin)
            for p in source_parts
        ]

    use_angle = profile in ("moving_prop", "item_weapon")
    angle_deg = 35.0 if use_angle else 42.0
    part_areas = [
        float(
            0.5
            * np.linalg.norm(
                np.cross(
                    p.vertices[p.triangles[:, 1]] - p.vertices[p.triangles[:, 0]],
                    p.vertices[p.triangles[:, 2]] - p.vertices[p.triangles[:, 0]],
                ),
                axis=1,
            ).sum()
        )
        for p in source_parts
    ]
    total_area = max(sum(part_areas), 1.0e-12)
    results: list[RetopoPart] = []
    for p, p_area in zip(source_parts, part_areas, strict=True):
        if len(p.triangles) < 64:
            p_budget = 64
        else:
            p_budget = max(220, int(round(target_quads_total * (p_area / total_area))))
        results.append(
            retopo_part_hero_quad(
                p,
                target_quads=p_budget,
                use_angle=use_angle,
                angle_deg=angle_deg,
                shell_backend=shell_backend,
                allow_meshlib=allow_meshlib,
                cli_path=cli_path,
            )
        )
    return results
