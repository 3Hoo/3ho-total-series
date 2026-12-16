"""Domain-neutral procedural strip, exterior shell consolidation, clipping, crease, and manifold audit primitives."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Literal

import numpy as np
from scipy import sparse
from scipy.interpolate import CubicSpline
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

REFLECT_X = np.array([-1.0, 1.0, 1.0], dtype=np.float64)
BLENDER_BIN = os.environ.get(
    "BLENDER_BIN", r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
)


@dataclass(frozen=True)
class ManifoldReport:
    face_count: int
    quad_fraction: float
    nonmanifold_edges: int
    boundary_edges: int
    winding_conflicts: int
    degenerate_faces: int
    components: int


def unit_vectors(x: np.ndarray) -> np.ndarray:
    arr = np.asarray(x, dtype=np.float64)
    return arr / np.maximum(np.linalg.norm(arr, axis=-1, keepdims=True), 1.0e-12)


def compute_vertex_normals(v: np.ndarray, tri: np.ndarray) -> np.ndarray:
    verts = np.asarray(v, dtype=np.float64)
    tris = np.asarray(tri, dtype=np.int32)
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    fn = np.cross(b - a, c - a)
    vn = np.zeros_like(verts)
    for k in range(3):
        np.add.at(vn, tris[:, k], fn)
    return unit_vectors(vn)


def resample_curve(pts: np.ndarray, count: int, *, closed: bool = False) -> np.ndarray:
    q = np.asarray(pts, dtype=np.float64)
    if closed:
        q = np.vstack([q, q[0]])
    seg = np.linalg.norm(np.diff(q, axis=0), axis=1)
    arc = np.r_[0.0, np.cumsum(np.maximum(seg, 1.0e-9))]
    t = np.linspace(0.0, arc[-1], count, endpoint=not closed)
    cs = CubicSpline(arc, q, axis=0, bc_type="periodic" if closed else "not-a-knot")
    return np.asarray(cs(t), dtype=np.float64)


class HighPolySurface:
    """BVH + normal-hemisphere-consistent surface projector over high-poly triangles."""

    def __init__(
        self,
        hp_vertices: np.ndarray,
        hp_triangles: np.ndarray,
        hp_normals: np.ndarray | None = None,
        exclude_vertex_mask: np.ndarray | None = None,
    ):
        import open3d as o3d

        self.v = np.asarray(hp_vertices, dtype=np.float64)
        tris = np.asarray(hp_triangles, dtype=np.int32)
        if exclude_vertex_mask is not None:
            mask = np.asarray(exclude_vertex_mask, dtype=bool)
            tris = tris[~mask[tris].any(axis=1)]
        self.tri = tris
        self.vn = (
            unit_vectors(hp_normals)
            if hp_normals is not None
            else compute_vertex_normals(self.v, self.tri)
        )

        a, b, c = self.v[self.tri[:, 0]], self.v[self.tri[:, 1]], self.v[self.tri[:, 2]]
        fn = unit_vectors(np.cross(b - a, c - a))
        v_mean_n = unit_vectors(self.vn[self.tri].mean(axis=1))
        fn[(fn * v_mean_n).sum(axis=1) < 0.0] *= -1.0
        self.fn = fn
        self.tri_centers = (a + b + c) / 3.0
        self.kdt = cKDTree(self.tri_centers)

        self.bvh = o3d.t.geometry.RaycastingScene()
        self.bvh.add_triangles(self.v.astype(np.float32), self.tri.astype(np.uint32))

    def project(
        self,
        pts: np.ndarray,
        hint_normals: np.ndarray | None = None,
        min_cos: float = -0.25,
    ) -> tuple[np.ndarray, np.ndarray]:
        p = np.asarray(pts, dtype=np.float64)
        hit = self.bvh.compute_closest_points(p.astype(np.float32))
        q = hit["points"].numpy().astype(np.float64)
        tid = hit["primitive_ids"].numpy().astype(np.int64)
        n = self.fn[np.clip(tid, 0, len(self.fn) - 1)].copy()
        if hint_normals is not None:
            hn = unit_vectors(hint_normals)
            bad = (n * hn).sum(axis=1) < min_cos
            if np.any(bad):
                k = min(24, len(self.tri_centers))
                _, knn = self.kdt.query(p[bad], k=k)
                knn = np.atleast_2d(knn)
                for idx_local, bad_i in enumerate(np.flatnonzero(bad)):
                    cand = knn[idx_local]
                    cos = (self.fn[cand] * hn[bad_i]).sum(axis=1)
                    ok = cand[cos >= min_cos]
                    if len(ok) > 0:
                        best = ok[np.argmin(np.linalg.norm(self.tri_centers[ok] - p[bad_i], axis=1))]
                        q[bad_i] = self.tri_centers[best]
                        n[bad_i] = self.fn[best]
        return q, n


def symmetrize_closed_loop_x(pts: np.ndarray, idx_top_mid: int, idx_bot_mid: int) -> np.ndarray:
    out = pts.copy()
    n = len(out)
    out[idx_top_mid, 0] = 0.0
    out[idx_bot_mid, 0] = 0.0
    for step in range(1, n // 2):
        i_pos = (idx_top_mid + step) % n
        i_neg = (idx_top_mid - step) % n
        if i_pos == idx_bot_mid or i_neg == idx_bot_mid:
            continue
        p_pos = out[i_pos]
        p_neg_ref = out[i_neg] * REFLECT_X
        avg = 0.5 * (p_pos + p_neg_ref)
        if p_pos[0] >= out[i_neg, 0]:
            avg[0] = abs(avg[0])
            out[i_pos] = avg
            out[i_neg] = avg * REFLECT_X
        else:
            avg[0] = -abs(avg[0])
            out[i_pos] = avg
            out[i_neg] = avg * REFLECT_X
    return out


def fit_loop_frame(
    loop_pts: np.ndarray,
    hint_outward_normal: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    c = loop_pts.mean(axis=0)
    area_vec = np.zeros(3, dtype=np.float64)
    for i in range(len(loop_pts)):
        a = loop_pts[i] - c
        b = loop_pts[(i + 1) % len(loop_pts)] - c
        area_vec += np.cross(a, b)
    n_plane = unit_vectors(area_vec) if np.linalg.norm(area_vec) > 1e-8 else unit_vectors(hint_outward_normal)
    if np.dot(n_plane, hint_outward_normal) < 0.0:
        n_plane = -n_plane
    ref = np.array([1.0, 0.0, 0.0]) if abs(n_plane[0]) < 0.85 else np.array([0.0, 0.0, 1.0])
    e_u = unit_vectors(ref - np.dot(ref, n_plane) * n_plane)
    e_v = unit_vectors(np.cross(n_plane, e_u))
    return c, e_u, e_v, n_plane


def orient_ccw_in_frame(
    loop_pts: np.ndarray,
    center: np.ndarray,
    e_u: np.ndarray,
    e_v: np.ndarray,
) -> bool:
    u = (loop_pts - center) @ e_u
    v = (loop_pts - center) @ e_v
    signed_area2 = float(np.sum(u * np.roll(v, -1) - np.roll(u, -1) * v))
    return signed_area2 >= 0.0


def signed_2d_polygon_dist(pts_2d: np.ndarray, poly_2d: np.ndarray) -> np.ndarray:
    a = poly_2d
    b = np.roll(poly_2d, -1, axis=0)
    e = b - a
    e_len2 = np.maximum((e * e).sum(axis=1), 1.0e-12)

    out = np.empty(len(pts_2d), dtype=np.float64)
    chunk = 16384
    for start in range(0, len(pts_2d), chunk):
        p = pts_2d[start : start + chunk]
        w = p[:, None, :] - a[None, :, :]
        t = np.clip((w * e[None, :, :]).sum(axis=2) / e_len2[None, :], 0.0, 1.0)
        diff = w - t[:, :, None] * e[None, :, :]
        min_d2 = np.min((diff * diff).sum(axis=2), axis=1)

        ay = a[None, :, 1]
        by = b[None, :, 1]
        py = p[:, None, 1]
        cond1 = ay <= py
        cond2 = by > py
        cross = e[None, :, 0] * w[:, :, 1] - e[None, :, 1] * w[:, :, 0]
        up = cond1 & cond2 & (cross > 0.0)
        down = (~cond1) & (~cond2) & (cross < 0.0)
        wn = up.sum(axis=1, dtype=np.int32) - down.sum(axis=1, dtype=np.int32)
        sign = np.where(wn != 0, -1.0, 1.0)
        out[start : start + chunk] = sign * np.sqrt(np.maximum(min_d2, 0.0))
    return out


def clip_mesh_by_scalar_field(
    v: np.ndarray,
    tri: np.ndarray,
    phi: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    p0, p1, p2 = phi[tri[:, 0]], phi[tri[:, 1]], phi[tri[:, 2]]
    in0, in1, in2 = p0 >= 0.0, p1 >= 0.0, p2 >= 0.0
    cnt = in0.astype(np.int32) + in1.astype(np.int32) + in2.astype(np.int32)

    kept_full = tri[cnt == 3]
    cut_mask = (cnt == 1) | (cnt == 2)
    if not np.any(cut_mask):
        return v, kept_full

    new_verts: list[np.ndarray] = []
    edge_cut_cache: dict[tuple[int, int], int] = {}
    base_n = len(v)

    def cut_vertex(ia: int, ib: int) -> int:
        key = (ia, ib) if ia < ib else (ib, ia)
        vid = edge_cut_cache.get(key)
        if vid is not None:
            return vid
        fa, fb = float(phi[ia]), float(phi[ib])
        denom = fa - fb
        t = np.clip(fa / denom, 0.0, 1.0) if abs(denom) > 1.0e-12 else 0.5
        pt = (1.0 - t) * v[ia] + t * v[ib]
        vid = base_n + len(new_verts)
        new_verts.append(pt)
        edge_cut_cache[key] = vid
        return vid

    extra_tris: list[list[int]] = []
    for t_abc in tri[cut_mask]:
        ids = [int(t_abc[0]), int(t_abc[1]), int(t_abc[2])]
        ins = [phi[ids[0]] >= 0.0, phi[ids[1]] >= 0.0, phi[ids[2]] >= 0.0]
        if sum(ins) == 1:
            k = ins.index(True)
            a, b, c = ids[k], ids[(k + 1) % 3], ids[(k + 2) % 3]
            extra_tris.append([a, cut_vertex(a, b), cut_vertex(a, c)])
        else:
            k = ins.index(False)
            c, a, b = ids[k], ids[(k + 1) % 3], ids[(k + 2) % 3]
            ca = cut_vertex(c, a)
            cb = cut_vertex(c, b)
            extra_tris.append([a, b, cb])
            extra_tris.append([a, cb, ca])

    v_out = np.vstack([v, np.asarray(new_verts, dtype=np.float64)]) if new_verts else v
    t_out = np.vstack([kept_full, np.asarray(extra_tris, dtype=np.int32)]) if extra_tris else kept_full
    return v_out, t_out


def compact_largest_component(v: np.ndarray, tri: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    edges = np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    adj = sparse.coo_matrix(
        (np.ones(len(edges), dtype=np.uint8), (edges[:, 0], edges[:, 1])),
        shape=(len(v), len(v)),
    )
    n_comp, labels = connected_components(adj + adj.T, directed=False)
    if n_comp > 1:
        tri_comp = labels[tri[:, 0]]
        best = int(np.argmax(np.bincount(tri_comp)))
        tri = tri[tri_comp == best]
    used = np.unique(tri)
    remap = np.full(len(v), -1, dtype=np.int32)
    remap[used] = np.arange(len(used), dtype=np.int32)
    return v[used], remap[tri]


def _extract_shell_blender_voxel(
    v: np.ndarray,
    tri: np.ndarray,
    *,
    voxel_size: float,
    max_faces: int,
    keep_largest: bool,
    blender_bin: str = BLENDER_BIN,
) -> tuple[np.ndarray, np.ndarray]:
    worker = """
import bpy, bmesh, sys, numpy as np
from pathlib import Path
folder = Path(sys.argv[-1])
cfg = np.load(folder / "in.npz")
v = cfg["v"]
tri = cfg["tri"]
vox = float(cfg["voxel_size"])
max_f = int(cfg["max_faces"])
bpy.ops.wm.read_factory_settings(use_empty=True)
me = bpy.data.meshes.new("Shell")
me.from_pydata(v.tolist(), [], tri.tolist())
me.update()
ob = bpy.data.objects.new("Shell", me)
bpy.context.collection.objects.link(ob)
bpy.context.view_layer.objects.active = ob
ob.select_set(True)
rem = ob.modifiers.new("Vox", "REMESH")
rem.mode = "VOXEL"
rem.voxel_size = vox
rem.use_smooth_shade = True
bpy.ops.object.modifier_apply(modifier=rem.name)
bm = bmesh.new()
bm.from_mesh(ob.data)
bmesh.ops.triangulate(bm, faces=bm.faces[:])
bm.to_mesh(ob.data)
bm.free()
if len(ob.data.polygons) > max_f:
    dec = ob.modifiers.new("Dec", "DECIMATE")
    dec.decimate_type = "COLLAPSE"
    dec.ratio = max(0.05, float(max_f) / float(len(ob.data.polygons)))
    bpy.ops.object.modifier_apply(modifier=dec.name)
bm = bmesh.new()
bm.from_mesh(ob.data)
bmesh.ops.triangulate(bm, faces=bm.faces[:])
bm.to_mesh(ob.data)
bm.free()
v_out = np.array([vert.co[:] for vert in ob.data.vertices], dtype=np.float64)
t_out = np.array([[p.vertices[0], p.vertices[1], p.vertices[2]] for p in ob.data.polygons], dtype=np.int32)
np.savez(folder / "out.npz", v=v_out, tri=t_out)
"""
    with tempfile.TemporaryDirectory(prefix="shell_vox_") as td:
        folder = Path(td)
        script = folder / "vox.py"
        script.write_text(worker, encoding="utf-8")
        np.savez(folder / "in.npz", v=v, tri=tri, voxel_size=np.float64(voxel_size), max_faces=np.int32(max_faces))
        run = subprocess.run(
            [str(blender_bin), "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1", "-P", str(script), "--", td],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=180,
            check=False,
        )
        if run.returncode != 0:
            raise RuntimeError(run.stdout.decode(errors="replace")[-2500:])
        with np.load(folder / "out.npz") as res:
            v_out = np.asarray(res["v"], dtype=np.float64)
            t_out = np.asarray(res["tri"], dtype=np.int32)
    return compact_largest_component(v_out, t_out) if keep_largest else (v_out, t_out)


def extract_single_exterior_shell(
    v: np.ndarray,
    tri: np.ndarray,
    vn: np.ndarray | None = None,
    *,
    voxel_size: float = 0.0065,
    max_faces: int = 120000,
    max_decimate_error: float = 0.0006,
    keep_largest: bool = True,
    fill_holes: bool = True,
    close_offset: float = 0.0,
    backend: str = "blender_voxel",
    allow_meshlib: bool = False,
    blender_bin: str = BLENDER_BIN,
) -> tuple[np.ndarray, np.ndarray]:
    """Consolidates open seams and hollow inner walls into a clean watertight exterior manifold."""
    _ = vn
    if backend == "blender_voxel":
        return _extract_shell_blender_voxel(
            np.asarray(v, dtype=np.float64),
            np.asarray(tri, dtype=np.int32),
            voxel_size=float(voxel_size),
            max_faces=int(max_faces),
            keep_largest=keep_largest,
            blender_bin=blender_bin,
        )
    if backend != "meshlib":
        raise ValueError(f"Unsupported exterior shell backend: {backend!r}")
    if allow_meshlib is not True:
        raise PermissionError(
            "MeshLib requires explicit commercial license confirmation (allow_meshlib=True); "
            "the clean-room default backend is process-isolated 'blender_voxel'."
        )

    import meshlib.mrmeshnumpy as mn
    import meshlib.mrmeshpy as mm

    m = mn.meshFromFacesVerts(np.asarray(tri, dtype=np.int32), np.asarray(v, dtype=np.float32))
    if fill_holes:
        metric = mm.getUniversalMetric(m)
        for e in list(m.topology.findHoleRepresentiveEdges()):
            fp = mm.FillHoleParams()
            fp.metric = metric
            mm.fillHole(m, e, fp)

    op = mm.OffsetParameters()
    op.voxelSize = float(voxel_size)
    op.signDetectionMode = mm.SignDetectionMode.WindingRule
    if close_offset > 0.0:
        mc = mm.offsetMesh(m, float(close_offset), op)
        mc = mm.offsetMesh(mc, -float(close_offset), op)
    else:
        mc = mm.offsetMesh(m, 0.0, op)

    cur_faces = mc.topology.numValidFaces()
    if cur_faces > int(max_faces):
        dec = mm.DecimateSettings()
        dec.maxDeletedFaces = int(cur_faces - int(max_faces))
        dec.maxError = float(max_decimate_error)
        dec.packMesh = True
        mm.decimateMesh(mc, dec)
    else:
        mc.packOptimally()

    v_clean = mn.getNumpyVerts(mc).astype(np.float64)
    f_clean = mn.getNumpyFaces(mc.topology).astype(np.int32)
    return compact_largest_component(v_clean, f_clean) if keep_largest else (v_clean, f_clean)


def regularize_clipped_borders(
    v: np.ndarray,
    tri: np.ndarray,
    target_loops_3d: list[np.ndarray],
) -> tuple[np.ndarray, np.ndarray]:
    v = v.copy()
    tri = tri.copy()
    v, tri = compact_largest_component(v, tri)

    uses: dict[tuple[int, int], int] = {}
    for t in tri:
        for k in range(3):
            a, b = int(t[k]), int(t[(k + 1) % 3])
            key = (a, b) if a < b else (b, a)
            uses[key] = uses.get(key, 0) + 1

    adj: dict[int, list[int]] = defaultdict(list)
    for (a, b), cnt in uses.items():
        if cnt == 1:
            adj[a].append(b)
            adj[b].append(a)

    splines_cs = []
    spline_centers = np.asarray([lp.mean(axis=0) for lp in target_loops_3d])
    for lp in target_loops_3d:
        q = np.vstack([lp, lp[0]])
        seg = np.linalg.norm(np.diff(q, axis=0), axis=1)
        arc = np.r_[0.0, np.cumsum(np.maximum(seg, 1.0e-9))]
        arc /= arc[-1]
        splines_cs.append(CubicSpline(arc, q, axis=0, bc_type="periodic"))

    disp = np.zeros_like(v)
    is_border_v = np.zeros(len(v), dtype=bool)
    visited: set[int] = set()
    for v0 in list(adj.keys()):
        if v0 in visited:
            continue
        cur = v0
        prev = -1
        cycle = [cur]
        visited.add(cur)
        while True:
            nxt = [w for w in adj[cur] if w != prev and w not in visited]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            visited.add(cur)
            cycle.append(cur)
        if len(cycle) < 6:
            continue
        cyc_arr = np.asarray(cycle, dtype=np.int32)
        raw_pts = v[cyc_arr]
        c_pos = raw_pts.mean(axis=0)
        best_li = int(np.argmin(np.linalg.norm(spline_centers - c_pos, axis=1)))
        cs = splines_cs[best_li]

        t_grid = np.linspace(0.0, 1.0, 512, endpoint=False)
        sp_grid = cs(t_grid)
        t0 = float(t_grid[int(np.argmin(np.linalg.norm(sp_grid - raw_pts[0], axis=1)))])
        t1_probe = float(t_grid[int(np.argmin(np.linalg.norm(sp_grid - raw_pts[min(3, len(raw_pts) - 1)], axis=1)))])
        dt_probe = (t1_probe - t0 + 0.5) % 1.0 - 0.5
        sign_dir = 1.0 if dt_probe >= 0.0 else -1.0

        cyc_closed = np.vstack([raw_pts, raw_pts[0]])
        d_seg = np.linalg.norm(np.diff(cyc_closed, axis=0), axis=1)
        u_param = np.r_[0.0, np.cumsum(np.maximum(d_seg, 1.0e-6))][:-1]
        u_param /= max(float(u_param[-1] + d_seg[-1]), 1.0e-6)
        t_eval = (t0 + sign_dir * u_param) % 1.0
        smooth_pts = np.asarray(cs(t_eval), dtype=np.float64)

        disp[cyc_arr] = smooth_pts - raw_pts
        is_border_v[cyc_arr] = True

    e_all = np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    v_adj = sparse.csr_matrix(
        (np.ones(len(e_all), dtype=np.float64), (e_all[:, 0], e_all[:, 1])),
        shape=(len(v), len(v)),
    )
    v_adj = ((v_adj + v_adj.T) > 0).astype(np.float64)
    deg_v = np.maximum(np.asarray(v_adj.sum(axis=1)).ravel(), 1.0)
    cur_disp = disp.copy()
    for _ in range(5):
        avg_nb = (v_adj @ cur_disp) / deg_v[:, None]
        cur_disp = np.where(is_border_v[:, None], disp, 0.65 * avg_nb)
    return v + cur_disp, tri


def trace_and_smooth_mesh_seam_chain(
    v: np.ndarray,
    tri: np.ndarray,
    curve_3d: np.ndarray,
) -> tuple[np.ndarray, list[list[int]]]:
    pts = np.asarray(curve_3d, dtype=np.float64)
    if len(pts) < 3:
        return v, []
    v_out = v.copy()
    lo = pts.min(axis=0) - 0.08
    hi = pts.max(axis=0) + 0.08
    in_box = ((v_out >= lo) & (v_out <= hi)).all(axis=1)
    tri_mask = in_box[tri[:, 0]] & in_box[tri[:, 1]] & in_box[tri[:, 2]]
    sub_tri = tri[tri_mask]
    if len(sub_tri) == 0:
        return v_out, []
    sub_vids = np.unique(sub_tri)
    g2l = np.full(len(v_out), -1, dtype=np.int32)
    g2l[sub_vids] = np.arange(len(sub_vids), dtype=np.int32)
    ltri = g2l[sub_tri]
    lv = v_out[sub_vids]

    uses: dict[tuple[int, int], int] = {}
    for t in ltri:
        for k in range(3):
            a, b = int(t[k]), int(t[(k + 1) % 3])
            key = (a, b) if a < b else (b, a)
            uses[key] = uses.get(key, 0) + 1
    border_lv: set[int] = set()
    for (a, b), cnt in uses.items():
        if cnt != 2:
            border_lv.add(a)
            border_lv.add(b)
    int_edges = np.asarray(
        [e for e, cnt in uses.items() if cnt == 2 and e[0] not in border_lv and e[1] not in border_lv],
        dtype=np.int32,
    )
    if len(int_edges) == 0:
        return v_out, []

    sp_dense = resample_curve(pts, 128, closed=False)
    sp_tree = cKDTree(sp_dense)
    mid = 0.5 * (lv[int_edges[:, 0]] + lv[int_edges[:, 1]])
    d_curve, _ = sp_tree.query(mid, k=1)
    elen = np.linalg.norm(lv[int_edges[:, 0]] - lv[int_edges[:, 1]], axis=1)
    weights = elen * (1.0 + 220.0 * (d_curve / 0.022) ** 2)
    graph = sparse.csr_matrix((weights, (int_edges[:, 0], int_edges[:, 1])), shape=(len(lv), len(lv)))
    graph = graph + graph.T

    lv_tree = cKDTree(lv)
    _, src_arr = lv_tree.query(sp_dense[0], k=1)
    _, dst_arr = lv_tree.query(sp_dense[-1], k=1)
    src, dst = int(src_arr), int(dst_arr)
    if src == dst:
        return v_out, []
    _, pred = dijkstra(graph, directed=False, indices=src, return_predecessors=True)
    if pred[dst] < 0:
        return v_out, []

    chain_local: list[int] = [dst]
    cur = dst
    while cur != src and cur >= 0:
        prv = int(pred[cur])
        if prv < 0 or prv in chain_local:
            break
        chain_local.append(prv)
        cur = prv
    chain_local.reverse()
    if len(chain_local) < 4:
        return v_out, []

    chain_arr = np.asarray(chain_local, dtype=np.int32)
    raw_chain = lv[chain_arr]
    seg_d = np.linalg.norm(np.diff(raw_chain, axis=0), axis=1)
    u_chain = np.r_[0.0, np.cumsum(np.maximum(seg_d, 1.0e-6))]
    u_chain /= max(float(u_chain[-1]), 1.0e-6)
    seg_sp = np.linalg.norm(np.diff(sp_dense, axis=0), axis=1)
    u_sp = np.r_[0.0, np.cumsum(np.maximum(seg_sp, 1.0e-6))]
    u_sp /= max(float(u_sp[-1]), 1.0e-6)
    cs_sp = CubicSpline(u_sp, sp_dense, axis=0, bc_type="not-a-knot")
    smooth_chain = np.asarray(cs_sp(u_chain), dtype=np.float64)

    disp = np.zeros_like(lv)
    is_chain = np.zeros(len(lv), dtype=bool)
    disp[chain_arr] = smooth_chain - raw_chain
    is_chain[chain_arr] = True
    adj_l = sparse.csr_matrix(
        (np.ones(len(int_edges), dtype=np.float64), (int_edges[:, 0], int_edges[:, 1])),
        shape=(len(lv), len(lv)),
    )
    adj_l = ((adj_l + adj_l.T) > 0).astype(np.float64)
    deg_l = np.maximum(np.asarray(adj_l.sum(axis=1)).ravel(), 1.0)
    cur_d = disp.copy()
    for _ in range(3):
        nb_d = (adj_l @ cur_d) / deg_l[:, None]
        cur_d = np.where(is_chain[:, None], disp, 0.55 * nb_d)
    v_out[sub_vids] = lv + cur_d

    chain_global = [int(sub_vids[i]) for i in chain_local]
    seam_pairs = [
        [min(chain_global[i], chain_global[i + 1]), max(chain_global[i], chain_global[i + 1])]
        for i in range(len(chain_global) - 1)
    ]
    return v_out, seam_pairs


def clean_quad_topology(
    v: np.ndarray,
    f: np.ndarray,
    inside: np.ndarray | None = None,
    *,
    protected_vids: set[int] | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Collapses interior valence-2 quad doublets (which cause triangulation diagonal clashes) and compacts vertices."""
    v_cur = np.asarray(v, dtype=np.float64).copy()
    f_cur = np.asarray(f, dtype=np.int32).copy()
    ins_cur = np.zeros(len(f_cur), dtype=bool) if inside is None else np.asarray(inside, dtype=bool).copy()
    locked = set(protected_vids) if protected_vids else set()

    while True:
        v_faces: list[list[int]] = [[] for _ in range(len(v_cur))]
        edge_uses: dict[tuple[int, int], int] = {}
        for fi, q in enumerate(f_cur):
            for k in range(4):
                a, b = int(q[k]), int(q[(k + 1) % 4])
                v_faces[a].append(fi)
                key = (a, b) if a < b else (b, a)
                edge_uses[key] = edge_uses.get(key, 0) + 1
        border_v = set(locked)
        for (a, b), cnt in edge_uses.items():
            if cnt != 2:
                border_v.add(a)
                border_v.add(b)

        merged_any = False
        kill_face = np.zeros(len(f_cur), dtype=bool)
        for vid, fis in enumerate(v_faces):
            if len(fis) != 2 or vid in border_v:
                continue
            f1, f2 = fis[0], fis[1]
            if kill_face[f1] or kill_face[f2] or ins_cur[f1] != ins_cur[f2]:
                continue
            q1 = np.roll(f_cur[f1], -int(np.where(f_cur[f1] == vid)[0][0]))
            q2 = np.roll(f_cur[f2], -int(np.where(f_cur[f2] == vid)[0][0]))
            if q1[1] == q2[3] and q1[3] == q2[1] and q1[2] != q2[2]:
                merged_q = np.array([q1[1], q1[2], q1[3], q2[2]], dtype=np.int32)
                if len(set(int(x) for x in merged_q)) == 4:
                    f_cur[f1] = merged_q
                    kill_face[f2] = True
                    merged_any = True
        if not merged_any:
            break
        f_cur = f_cur[~kill_face]
        ins_cur = ins_cur[~kill_face]

    used = np.unique(f_cur)
    old_to_new = np.full(len(v_cur), -1, dtype=np.int32)
    old_to_new[used] = np.arange(len(used), dtype=np.int32)
    return v_cur[used], old_to_new[f_cur], ins_cur, old_to_new


def build_crease_bevel_strips(
    surf: HighPolySurface,
    crease_polyline_3d: np.ndarray,
    *,
    half_width: float = 0.015,
    closed: bool = False,
) -> dict:
    """Procedurally builds a 2-row all-quad bevel support strip along any 3D crease polyline."""
    ridge = np.asarray(crease_polyline_3d, dtype=np.float64)
    if len(ridge) < 2:
        raise ValueError("Crease polyline requires at least 2 points")
    ridge, n_ridge = surf.project(ridge)
    if closed:
        tang = unit_vectors(np.roll(ridge, -1, axis=0) - np.roll(ridge, 1, axis=0))
    else:
        tang = np.zeros_like(ridge)
        tang[1:-1] = ridge[2:] - ridge[:-2]
        tang[0] = ridge[1] - ridge[0]
        tang[-1] = ridge[-1] - ridge[-2]
        tang = unit_vectors(tang)
    side_dir = unit_vectors(np.cross(n_ridge, tang))
    left_pts, _ = surf.project(ridge + half_width * side_dir, hint_normals=n_ridge)
    right_pts, _ = surf.project(ridge - half_width * side_dir, hint_normals=n_ridge)

    m = len(ridge)
    all_v = np.vstack([left_pts, ridge, right_pts])
    seg_count = m if closed else m - 1
    quads = []
    for i in range(seg_count):
        j = (i + 1) % m
        quads.append([i, j, m + j, m + i])
        quads.append([m + i, m + j, 2 * m + j, 2 * m + i])
    return {
        "v": all_v,
        "f": np.asarray(quads, dtype=np.int32),
        "left_port_ids": np.arange(0, m, dtype=np.int32),
        "ridge_ids": np.arange(m, 2 * m, dtype=np.int32),
        "right_port_ids": np.arange(2 * m, 3 * m, dtype=np.int32),
        "left_ports_3d": left_pts,
        "right_ports_3d": right_pts,
        "closed": closed,
    }


def build_step_up_socket_collar(
    surf: HighPolySurface,
    socket_ring_3d: np.ndarray,
    *,
    dz: float = 0.058,
    mirror_x: bool = True,
    direction: Literal["+Z", "-Z"] = "+Z",
) -> dict:
    """Builds an all-quad N -> 2N step-up collar (even N >= 4) from a locked open socket ring."""
    r0 = np.asarray(socket_ring_3d, dtype=np.float64).copy()
    n_base = len(r0)
    if r0.ndim != 2 or r0.shape[1] != 3 or n_base < 4 or (n_base % 2) != 0:
        raise ValueError(f"Socket ring must have even vertex count >= 4, got {r0.shape}")
    if direction not in ("+Z", "-Z"):
        raise ValueError(f"direction must be '+Z' or '-Z', got {direction!r}")
    if mirror_x:
        r0 = symmetrize_closed_loop_x(r0, 0, n_base // 2)

    sign_z = 1.0 if direction == "+Z" else -1.0
    step_z = sign_z * abs(float(dz))
    n_top = 2 * n_base
    r0_top = resample_curve(r0, n_top, closed=True)
    center_xy = r0[:, :2].mean(axis=0)
    rad_top = unit_vectors(np.c_[r0_top[:, 0] - center_xy[0], r0_top[:, 1] - center_xy[1], np.zeros(n_top)])
    t_top, _ = surf.project(r0_top + np.array([0.0, 0.0, step_z]), hint_normals=rad_top)
    if sign_z > 0.0:
        t_top[:, 2] = np.maximum(t_top[:, 2], r0_top[:, 2] + 0.68 * step_z)
    else:
        t_top[:, 2] = np.minimum(t_top[:, 2], r0_top[:, 2] + 0.68 * step_z)
    if mirror_x:
        t_top = symmetrize_closed_loop_x(t_top, 0, n_top // 2)

    n_units = n_base // 2
    c_verts = []
    quads = []
    for u in range(n_units):
        b0 = (2 * u) % n_base
        b1 = (2 * u + 1) % n_base
        b2 = (2 * u + 2) % n_base
        t0 = n_base + ((4 * u) % n_top)
        t1 = n_base + ((4 * u + 1) % n_top)
        t2 = n_base + ((4 * u + 2) % n_top)
        t3 = n_base + ((4 * u + 3) % n_top)
        t4 = n_base + ((4 * u + 4) % n_top)

        p_c0 = 0.35 * r0[b1] + 0.25 * r0[b0] + 0.20 * t_top[(4 * u) % n_top] + 0.20 * t_top[(4 * u + 2) % n_top]
        p_c1 = 0.35 * r0[b1] + 0.25 * r0[b2] + 0.20 * t_top[(4 * u + 4) % n_top] + 0.20 * t_top[(4 * u + 2) % n_top]
        rad_u = unit_vectors(np.array([r0[b1, 0] - center_xy[0], r0[b1, 1] - center_xy[1], 0.0]))[None].repeat(2, axis=0)
        c_proj, _ = surf.project(np.vstack([p_c0, p_c1]), hint_normals=rad_u)
        c0_id = n_base + n_top + 2 * u
        c1_id = n_base + n_top + 2 * u + 1
        c_verts.extend(c_proj)

        quads.append([b0, b1, c0_id, t0])
        quads.append([t0, c0_id, t2, t1])
        quads.append([b1, c1_id, t2, c0_id])
        quads.append([t2, c1_id, t4, t3])
        quads.append([b1, b2, t4, c1_id])

    c_arr = np.asarray(c_verts, dtype=np.float64)
    if mirror_x:
        for u in range(n_units // 2):
            um = (n_units - 1) - u
            avg0 = 0.5 * (c_arr[2 * u] + c_arr[2 * um + 1] * REFLECT_X)
            avg1 = 0.5 * (c_arr[2 * u + 1] + c_arr[2 * um] * REFLECT_X)
            c_arr[2 * u] = avg0
            c_arr[2 * um + 1] = avg0 * REFLECT_X
            c_arr[2 * u + 1] = avg1
            c_arr[2 * um] = avg1 * REFLECT_X
        if (n_units % 2) == 1:
            u_mid = n_units // 2
            avg_mid = 0.5 * (c_arr[2 * u_mid] + c_arr[2 * u_mid + 1] * REFLECT_X)
            c_arr[2 * u_mid] = avg_mid
            c_arr[2 * u_mid + 1] = avg_mid * REFLECT_X

    all_v = np.vstack([r0, t_top, c_arr])
    q_arr = np.asarray(quads, dtype=np.int32)
    if sign_z < 0.0:
        q_arr = q_arr[:, [0, 3, 2, 1]].copy()
    return {
        "v": all_v,
        "f": q_arr,
        "inside": np.zeros(len(q_arr), dtype=bool),
        "socket_ids": np.arange(n_base, dtype=np.int32),
        "outer_ports_3d": t_top.copy(),
        "outer_port_ids": np.arange(n_base, n_base + n_top, dtype=np.int32),
        "center_xy": center_xy,
    }


def build_joint_gusset_quad_band(
    surf: HighPolySurface,
    mid_ring_3d: np.ndarray,
    *,
    axis_prox_to_dist: np.ndarray,
    bend_inward_dir: np.ndarray,
    half_span: float,
    flexion_taper: float = 0.48,
    enable_diamond_gusset: bool = True,
) -> dict:
    """Builds a 3-ring N-port all-quad joint band with optional 12-quad extensor diamond gusset."""
    r_mid = np.asarray(mid_ring_3d, dtype=np.float64).copy()
    n = len(r_mid)
    if r_mid.ndim != 2 or r_mid.shape[1] != 3 or n < 8 or (n % 2) != 0:
        raise ValueError(f"Joint ring must have even vertex count >= 8, got {r_mid.shape}")

    axis = unit_vectors(np.asarray(axis_prox_to_dist, dtype=np.float64).reshape(3))
    bend = np.asarray(bend_inward_dir, dtype=np.float64).reshape(3)
    bend = bend - float(np.dot(bend, axis)) * axis
    if float(np.linalg.norm(bend)) < 1.0e-9:
        fallback = np.array([0.0, -1.0, 0.0], dtype=np.float64)
        if abs(float(np.dot(fallback, axis))) > 0.9:
            fallback = np.array([1.0, 0.0, 0.0], dtype=np.float64)
        bend = fallback - float(np.dot(fallback, axis)) * axis
    bend = unit_vectors(bend)

    center = r_mid.mean(axis=0)
    e_u = bend
    e_v = unit_vectors(np.cross(axis, e_u))
    if not orient_ccw_in_frame(r_mid, center, e_u, e_v):
        r_mid = r_mid[::-1].copy()

    radial = r_mid - center
    radial = radial - (radial @ axis)[:, None] * axis[None, :]
    radial_u = unit_vectors(radial)
    cos_flex = radial_u @ bend
    taper = float(np.clip(flexion_taper, 0.0, 0.72))
    local_span = float(half_span) * (1.0 - taper * cos_flex)

    r_mid_p, _ = surf.project(r_mid, hint_normals=radial_u)
    r_prox, _ = surf.project(r_mid_p - local_span[:, None] * axis[None, :], hint_normals=radial_u)
    r_dist, _ = surf.project(r_mid_p + local_span[:, None] * axis[None, :], hint_normals=radial_u)
    min_sep = 0.25 * local_span
    prox_sep = (r_mid_p - r_prox) @ axis
    dist_sep = (r_dist - r_mid_p) @ axis
    fix_p = prox_sep < min_sep
    if np.any(fix_p):
        r_prox[fix_p] = r_prox[fix_p] - (min_sep[fix_p] - prox_sep[fix_p])[:, None] * axis[None, :]
    fix_d = dist_sep < min_sep
    if np.any(fix_d):
        r_dist[fix_d] = r_dist[fix_d] + (min_sep[fix_d] - dist_sep[fix_d])[:, None] * axis[None, :]

    verts: list[np.ndarray] = [r_prox, r_mid_p, r_dist]
    quads: list[list[int]] = []

    k_ext = int(np.argmin(cos_flex)) if enable_diamond_gusset else -1
    skip_cols = {(k_ext - 1) % n, k_ext} if enable_diamond_gusset else set()

    for i in range(n):
        j = (i + 1) % n
        if i in skip_cols:
            continue
        quads.append([i, j, n + j, n + i])
        quads.append([n + i, n + j, 2 * n + j, 2 * n + i])

    gusset_vid_start = 3 * n
    if enable_diamond_gusset:
        k_prev = (k_ext - 1) % n
        k_next = (k_ext + 1) % n
        p0, p1, p2 = k_prev, k_ext, k_next
        m0, c_id, m2 = n + k_prev, n + k_ext, n + k_next
        d0, d1, d2 = 2 * n + k_prev, 2 * n + k_ext, 2 * n + k_next

        base_v = np.vstack(verts)
        ep_pos = 0.5 * (base_v[c_id] + base_v[p1])
        er_pos = 0.5 * (base_v[c_id] + base_v[m2])
        ed_pos = 0.5 * (base_v[c_id] + base_v[d1])
        el_pos = 0.5 * (base_v[c_id] + base_v[m0])
        q_pm0_pos = 0.25 * (base_v[p0] + base_v[p1] + base_v[c_id] + base_v[m0])
        q_pm2_pos = 0.25 * (base_v[p1] + base_v[p2] + base_v[m2] + base_v[c_id])
        q_dm2_pos = 0.25 * (base_v[c_id] + base_v[m2] + base_v[d2] + base_v[d1])
        q_dm0_pos = 0.25 * (base_v[m0] + base_v[c_id] + base_v[d1] + base_v[d0])

        extra_raw = np.vstack(
            [ep_pos, er_pos, ed_pos, el_pos, q_pm0_pos, q_pm2_pos, q_dm2_pos, q_dm0_pos]
        )
        hint = np.repeat(radial_u[k_ext : k_ext + 1], len(extra_raw), axis=0)
        extra_proj, _ = surf.project(extra_raw, hint_normals=hint)
        verts.append(extra_proj)

        ep, er, ed, el, q_pm0, q_pm2, q_dm2, q_dm0 = range(gusset_vid_start, gusset_vid_start + 8)
        quads.extend(
            [
                [p0, p1, ep, q_pm0],
                [p1, p2, q_pm2, ep],
                [p2, m2, er, q_pm2],
                [m2, d2, q_dm2, er],
                [d2, d1, ed, q_dm2],
                [d1, d0, q_dm0, ed],
                [d0, m0, el, q_dm0],
                [m0, p0, q_pm0, el],
                [q_pm0, ep, c_id, el],
                [ep, q_pm2, er, c_id],
                [c_id, er, q_dm2, ed],
                [el, c_id, ed, q_dm0],
            ]
        )

    v_all = np.vstack(verts)
    f_all = np.asarray(quads, dtype=np.int32)
    return {
        "v": v_all,
        "f": f_all,
        "prox_port_ids": np.arange(0, n, dtype=np.int32),
        "mid_port_ids": np.arange(n, 2 * n, dtype=np.int32),
        "dist_port_ids": np.arange(2 * n, 3 * n, dtype=np.int32),
        "prox_ports_3d": r_prox.copy(),
        "mid_ports_3d": r_mid_p.copy(),
        "dist_ports_3d": r_dist.copy(),
        "extensor_col": int(k_ext),
        "has_diamond_gusset": bool(enable_diamond_gusset),
    }


def build_all_quad_disk_cap(
    ring_3d: np.ndarray,
    apex_offset_3d: np.ndarray,
    *,
    surf: HighPolySurface | None = None,
) -> dict:
    """Caps any closed even-N >= 8 ring with 100% quads and outward CCW winding."""
    ring = np.asarray(ring_3d, dtype=np.float64).copy()
    n = len(ring)
    if ring.ndim != 2 or ring.shape[1] != 3 or n < 8 or (n % 2) != 0:
        raise ValueError(f"Disk cap requires even vertex count >= 8, got {ring.shape}")

    apex_off = np.asarray(apex_offset_3d, dtype=np.float64).reshape(3)
    out_dir = unit_vectors(apex_off)
    k = n // 2
    m = k - 3

    center = ring.mean(axis=0)
    if m == 1:
        spine = np.array([center + apex_off], dtype=np.float64)
    else:
        p_start = 0.65 * ring[0] + 0.35 * center
        p_end = 0.65 * ring[k] + 0.35 * center
        ts = np.linspace(0.22, 0.78, m)
        dome = np.sin(np.pi * ts)[:, None] * apex_off[None, :]
        spine = (1.0 - ts)[:, None] * p_start[None, :] + ts[:, None] * p_end[None, :] + dome

    if surf is not None:
        spine, _ = surf.project(spine, hint_normals=np.repeat(out_dir[None, :], m, axis=0))

    c_ids = [n + j for j in range(m)]
    quads: list[list[int]] = [
        [0, 1, 2, c_ids[0]],
        [n - 2, n - 1, 0, c_ids[0]],
    ]
    for j in range(m - 1):
        quads.append([2 + j, 3 + j, c_ids[j + 1], c_ids[j]])
    quads.append([k - 2, k - 1, k, c_ids[m - 1]])
    quads.append([k, k + 1, k + 2, c_ids[m - 1]])
    for j in range(m - 1):
        quads.append([k + 2 + j, k + 3 + j, c_ids[m - 2 - j], c_ids[m - 1 - j]])

    v_all = np.vstack([ring, spine])
    f_all = np.asarray(quads, dtype=np.int32)
    fn = np.cross(v_all[f_all[:, 1]] - v_all[f_all[:, 0]], v_all[f_all[:, 2]] - v_all[f_all[:, 0]])
    if float(np.mean(fn @ out_dir)) < 0.0:
        f_all = f_all[:, [0, 3, 2, 1]].copy()
    return {
        "v": v_all,
        "f": f_all,
        "port_ids": np.arange(n, dtype=np.int32),
        "ports_3d": ring.copy(),
    }


def extract_dihedral_creases(
    v: np.ndarray,
    faces: np.ndarray,
    *,
    angle_deg: float = 38.0,
) -> np.ndarray:
    """Returns undirected sharp edges `[E, 2]` whose adjacent face normals exceed `angle_deg`."""
    verts = np.asarray(v, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int32)
    k = f.shape[1]
    if k == 3:
        fn = unit_vectors(np.cross(verts[f[:, 1]] - verts[f[:, 0]], verts[f[:, 2]] - verts[f[:, 0]]))
    else:
        fn = unit_vectors(
            np.cross(verts[f[:, 1]] - verts[f[:, 0]], verts[f[:, 2]] - verts[f[:, 0]])
            + np.cross(verts[f[:, 2]] - verts[f[:, 0]], verts[f[:, 3]] - verts[f[:, 0]])
        )

    edge_faces: dict[tuple[int, int], list[int]] = defaultdict(list)
    for fi, poly in enumerate(f.tolist()):
        for idx in range(k):
            a, b = poly[idx], poly[(idx + 1) % k]
            key = (a, b) if a < b else (b, a)
            edge_faces[key].append(fi)

    cos_thresh = float(np.cos(np.radians(angle_deg)))
    sharp = [
        [a, b]
        for (a, b), adj in edge_faces.items()
        if len(adj) == 2 and float(np.dot(fn[adj[0]], fn[adj[1]])) < cos_thresh
    ]
    return np.asarray(sharp, dtype=np.int32) if sharp else np.zeros((0, 2), dtype=np.int32)


def extract_dihedral_crease_chains(
    v: np.ndarray,
    faces: np.ndarray,
    *,
    angle_deg: float = 38.0,
    min_chain_edges: int = 3,
) -> list[np.ndarray]:
    """Extracts ordered non-branching 3D polylines from sharp dihedral edges."""
    verts = np.asarray(v, dtype=np.float64)
    sharp = extract_dihedral_creases(verts, faces, angle_deg=angle_deg)
    if len(sharp) == 0:
        return []

    adj: dict[int, list[int]] = defaultdict(list)
    for a, b in sharp.tolist():
        adj[a].append(b)
        adj[b].append(a)

    visited_edges: set[tuple[int, int]] = set()
    chains: list[np.ndarray] = []

    def walk(start: int, nxt: int) -> list[int]:
        path = [start, nxt]
        visited_edges.add((min(start, nxt), max(start, nxt)))
        cur = nxt
        while len(adj[cur]) == 2:
            cands = [w for w in adj[cur] if (min(cur, w), max(cur, w)) not in visited_edges]
            if not cands:
                break
            w = cands[0]
            visited_edges.add((min(cur, w), max(cur, w)))
            path.append(w)
            cur = w
            if cur == start:
                break
        return path

    # Start from non-degree-2 junctions/endpoints first so open chains trace cleanly end-to-end.
    for node in sorted(adj.keys()):
        if len(adj[node]) == 2:
            continue
        for nb in adj[node]:
            ek = (min(node, nb), max(node, nb))
            if ek not in visited_edges:
                path = walk(node, nb)
                if len(path) - 1 >= min_chain_edges:
                    chains.append(verts[np.asarray(path, dtype=np.int32)])

    for node in sorted(adj.keys()):
        for nb in adj[node]:
            ek = (min(node, nb), max(node, nb))
            if ek not in visited_edges:
                path = walk(node, nb)
                if len(path) - 1 >= min_chain_edges:
                    chains.append(verts[np.asarray(path, dtype=np.int32)])

    chains.sort(key=lambda c: -len(c))
    return chains


def audit_manifold_topology(v: np.ndarray, f: np.ndarray) -> ManifoldReport:
    verts = np.asarray(v, dtype=np.float64)
    faces = np.asarray(f, dtype=np.int32)
    if faces.ndim != 2 or faces.shape[1] not in (3, 4) or len(faces) == 0:
        raise ValueError(f"Expected non-empty [F, 3|4] face array, got {faces.shape}")
    k = faces.shape[1]

    edge_uses: dict[tuple[int, int], int] = {}
    dir_edges: set[tuple[int, int]] = set()
    winding_conflicts = 0
    degenerate = 0

    for poly in faces.tolist():
        if len(set(poly)) != k:
            degenerate += 1
        pts = verts[poly]
        if k == 3:
            area = 0.5 * float(np.linalg.norm(np.cross(pts[1] - pts[0], pts[2] - pts[0])))
        else:
            area = 0.5 * float(
                np.linalg.norm(np.cross(pts[1] - pts[0], pts[2] - pts[0]))
                + np.linalg.norm(np.cross(pts[2] - pts[0], pts[3] - pts[0]))
            )
        if not np.isfinite(area) or area <= 1.0e-12:
            degenerate += 1
        for idx in range(k):
            a, b = poly[idx], poly[(idx + 1) % k]
            if (a, b) in dir_edges:
                winding_conflicts += 1
            dir_edges.add((a, b))
            key = (a, b) if a < b else (b, a)
            edge_uses[key] = edge_uses.get(key, 0) + 1

    nonmanifold = sum(1 for cnt in edge_uses.values() if cnt > 2)
    boundary = sum(1 for cnt in edge_uses.values() if cnt == 1)

    e_pairs = np.asarray(list(edge_uses.keys()), dtype=np.int32)
    adj = sparse.coo_matrix(
        (np.ones(len(e_pairs), dtype=np.uint8), (e_pairs[:, 0], e_pairs[:, 1])),
        shape=(len(verts), len(verts)),
    )
    used_mask = np.zeros(len(verts), dtype=bool)
    used_mask[faces.ravel()] = True
    n_comp, labels = connected_components(adj + adj.T, directed=False)
    active_components = len(np.unique(labels[used_mask])) if np.any(used_mask) else 0

    return ManifoldReport(
        face_count=int(len(faces)),
        quad_fraction=1.0 if k == 4 else 0.0,
        nonmanifold_edges=int(nonmanifold),
        boundary_edges=int(boundary),
        winding_conflicts=int(winding_conflicts),
        degenerate_faces=int(degenerate),
        components=int(active_components),
    )
