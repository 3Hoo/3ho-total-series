"""Option C Stage 1 Bridge: Canonicalize & Sample Highpoly Stage 1 Outputs (TRELLIS.2 / VecShape / Hi3D) for TotalHead-AR v2."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Dict, Tuple

import numpy as np

from total_head.contracts import fit_canonical_box


def triangulate_padded_faces(faces: np.ndarray) -> np.ndarray:
    """Vectorized triangulation of (F, 4) -1-padded quad/tri face array into (T, 3) int32."""
    f = np.asarray(faces, dtype=np.int32)
    if len(f) == 0:
        return np.zeros((0, 3), dtype=np.int32)
    if f.ndim == 2 and f.shape[1] == 3:
        return f
    is_quad = f[:, 3] >= 0
    tris_base = f[:, :3]
    if bool(np.any(is_quad)):
        tris_extra = f[is_quad][:, [0, 2, 3]]
        return np.concatenate([tris_base, tris_extra], axis=0).astype(np.int32)
    return tris_base.astype(np.int32)


def _keep_largest_connected_component(verts: np.ndarray, tris: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Keep the largest connected triangle component and compact unused vertices."""
    if len(tris) == 0:
        return verts, tris
    n_v = len(verts)
    adj: list[list[int]] = [[] for _ in range(n_v)]
    for a, b, c in tris:
        ia, ib, ic = int(a), int(b), int(c)
        adj[ia].extend((ib, ic))
        adj[ib].extend((ia, ic))
        adj[ic].extend((ia, ib))

    visited = np.zeros(n_v, dtype=bool)
    best_comp: list[int] = []
    used_verts = np.unique(tris)
    for start in used_verts.tolist():
        if visited[start]:
            continue
        comp: list[int] = []
        q = deque([start])
        visited[start] = True
        while q:
            u = q.popleft()
            comp.append(u)
            for nb in adj[u]:
                if not visited[nb]:
                    visited[nb] = True
                    q.append(nb)
        if len(comp) > len(best_comp):
            best_comp = comp

    keep_mask = np.zeros(n_v, dtype=bool)
    keep_mask[best_comp] = True
    tri_keep = keep_mask[tris[:, 0]] & keep_mask[tris[:, 1]] & keep_mask[tris[:, 2]]
    sub_tris = tris[tri_keep]
    uniq = np.unique(sub_tris)
    remap = np.full(n_v, -1, dtype=np.int32)
    remap[uniq] = np.arange(len(uniq), dtype=np.int32)
    return verts[uniq].astype(np.float32), remap[sub_tris].astype(np.int32)


def load_stage1_mesh(
    mesh_path: Path,
    up_axis: str = "auto",
    yaw_deg: float = 0.0,
    crop_top_ratio: float = 0.0,
    center_x_symmetry: bool = True,
) -> Tuple[np.ndarray, np.ndarray]:
    """Load Stage 1 mesh (.glb/.gltf/.obj/.ply/.stl) and normalize into TotalHead canonical [+Z up, -Y front]."""
    import trimesh

    suf = mesh_path.suffix.lower()
    ua = up_axis.lower().strip()
    if ua == "auto":
        ua = "y" if suf in (".glb", ".gltf") else "z"
    if ua not in ("y", "z"):
        raise ValueError(f"Unsupported up_axis={up_axis!r}; expected auto|y|z")

    mesh = trimesh.load(str(mesh_path), force="mesh")
    v = np.asarray(mesh.vertices, dtype=np.float32).copy()
    tris = np.asarray(mesh.faces, dtype=np.int32).copy()
    if len(v) == 0 or len(tris) == 0:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 3), dtype=np.int32)

    if ua == "y":
        # glTF (+Y up, +Z front, +X left-of-viewer) -> Blender (+Z up, -Y front, +X viewer-right / char-left)
        v = np.stack([v[:, 0], -v[:, 2], v[:, 1]], axis=1).astype(np.float32)

    if abs(float(yaw_deg)) > 1e-6:
        rad = float(np.deg2rad(yaw_deg))
        c, s = float(np.cos(rad)), float(np.sin(rad))
        vx, vy = v[:, 0].copy(), v[:, 1].copy()
        v[:, 0] = c * vx - s * vy
        v[:, 1] = s * vx + c * vy

    if float(crop_top_ratio) > 0.0:
        z_lo, z_hi = float(v[:, 2].min()), float(v[:, 2].max())
        z_cut = z_hi - float(crop_top_ratio) * (z_hi - z_lo)
        keep_tri = v[tris, 2].min(axis=1) >= z_cut
        tris = tris[keep_tri]
        if len(tris) > 0:
            uniq = np.unique(tris)
            remap = np.full(len(v), -1, dtype=np.int32)
            remap[uniq] = np.arange(len(uniq), dtype=np.int32)
            v = v[uniq]
            tris = remap[tris]
            v, tris = _keep_largest_connected_component(v, tris)

    if center_x_symmetry and len(v) > 0:
        v[:, 0] -= float(np.median(v[:, 0]))

    box = fit_canonical_box(v, margin=1.05)
    return box.to_canonical(v).astype(np.float32), tris.astype(np.int32)


def sample_canonical_point_cloud(
    verts: np.ndarray,
    tris: np.ndarray,
    n_pts: int = 8192,
    seed: int = 2026,
) -> np.ndarray:
    """Fast vectorized area-weighted surface sampling -> (n_pts, 6) [xyz, unit_normal] float32."""
    if len(verts) == 0 or len(tris) == 0:
        return np.zeros((n_pts, 6), dtype=np.float32)
    rng = np.random.default_rng(seed)
    tarr = triangulate_padded_faces(tris)
    v0 = verts[tarr[:, 0]]
    v1 = verts[tarr[:, 1]]
    v2 = verts[tarr[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    norms = np.linalg.norm(fn, axis=1, keepdims=True)
    areas = 0.5 * norms[:, 0]
    total = float(areas.sum())
    if total < 1e-12:
        return np.zeros((n_pts, 6), dtype=np.float32)

    # Filter out degenerate zero-area triangles before cumulative probability sampling
    valid = norms[:, 0] > 1e-10
    if not np.all(valid):
        tarr = tarr[valid]
        v0, v1, v2 = v0[valid], v1[valid], v2[valid]
        fn, norms, areas = fn[valid], norms[valid], areas[valid]
        total = float(areas.sum())
    probs = (areas / total).astype(np.float64)
    probs /= probs.sum()

    idx = rng.choice(len(tarr), size=n_pts, replace=True, p=probs)
    r1 = np.sqrt(rng.random((n_pts, 1), dtype=np.float32))
    r2 = rng.random((n_pts, 1), dtype=np.float32)
    pts = (1.0 - r1) * v0[idx] + (r1 * (1.0 - r2)) * v1[idx] + (r1 * r2) * v2[idx]
    unit_n = fn[idx] / np.maximum(norms[idx], 1e-8)
    return np.concatenate([pts, unit_n], axis=1).astype(np.float32)


def _decimate_preview_mesh(verts: np.ndarray, tris: np.ndarray, max_tris: int = 25000) -> Tuple[np.ndarray, np.ndarray]:
    """Create a lightweight <=25k-tri preview mesh in <1s even for 6M-face Stage 1 outputs."""
    if len(tris) <= max_tris:
        pad_f = np.full((len(tris), 4), -1, dtype=np.int32)
        pad_f[:, :3] = tris
        return verts.astype(np.float32), pad_f
    try:
        import open3d as o3d

        m = o3d.geometry.TriangleMesh()
        m.vertices = o3d.utility.Vector3dVector(verts.astype(np.float64))
        m.triangles = o3d.utility.Vector3iVector(tris.astype(np.int32))
        if len(tris) > 350000:
            # Fast spatial vertex clustering first (~0.4s on 6.6M faces), then crisp QEM if needed
            m = m.simplify_vertex_clustering(voxel_size=0.022, contraction=o3d.geometry.SimplificationContraction.Average)
        if len(m.triangles) > max_tris:
            m = m.simplify_quadric_decimation(target_number_of_triangles=int(max_tris))
        dv = np.asarray(m.vertices, dtype=np.float32)
        dt = np.asarray(m.triangles, dtype=np.int32)
        if len(dv) > 0 and len(dt) > 0:
            pad_f = np.full((len(dt), 4), -1, dtype=np.int32)
            pad_f[:, :3] = dt
            return dv, pad_f
    except Exception:
        pass
    step = max(1, len(tris) // max_tris)
    sub_t = tris[::step][:max_tris]
    uniq = np.unique(sub_t)
    remap = np.full(len(verts), -1, dtype=np.int32)
    remap[uniq] = np.arange(len(uniq), dtype=np.int32)
    rt = remap[sub_t]
    pad_f = np.full((len(rt), 4), -1, dtype=np.int32)
    pad_f[:, :3] = rt
    return verts[uniq].astype(np.float32), pad_f


def prepare_stage1_npz(
    mesh_path: Path,
    out_npz: Path,
    up_axis: str = "auto",
    yaw_deg: float = 0.0,
    crop_top_ratio: float = 0.0,
    center_x_symmetry: bool = True,
    n_pts: int = 8192,
    seed: int = 2026,
) -> Dict:
    """Canonicalize Stage 1 mesh, sample dense point cloud + preview mesh, and write AR-ready .npz."""
    verts, tris = load_stage1_mesh(
        mesh_path,
        up_axis=up_axis,
        yaw_deg=yaw_deg,
        crop_top_ratio=crop_top_ratio,
        center_x_symmetry=center_x_symmetry,
    )
    pts_nrms = sample_canonical_point_cloud(verts, tris, n_pts=n_pts, seed=seed)
    prev_v, prev_f = _decimate_preview_mesh(verts, tris, max_tris=25000)

    resolved_up = ("y" if mesh_path.suffix.lower() in (".glb", ".gltf") else "z") if up_axis == "auto" else up_axis
    out_npz.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_npz,
        hp_pts_nrms=pts_nrms.astype(np.float16),
        hp_verts=prev_v.astype(np.float32),
        hp_faces=prev_f.astype(np.int32),
        source_path=np.asarray(str(mesh_path)),
        raw_verts=np.asarray(len(verts), dtype=np.int32),
        raw_faces=np.asarray(len(tris), dtype=np.int32),
        up_axis=np.asarray(resolved_up),
        yaw_deg=np.asarray(float(yaw_deg), dtype=np.float32),
    )
    return {
        "out_npz": str(out_npz),
        "source_path": str(mesh_path),
        "raw_verts": int(len(verts)),
        "raw_faces": int(len(tris)),
        "preview_faces": int(len(prev_f)),
        "up_axis": resolved_up,
        "yaw_deg": float(yaw_deg),
        "pts_min": [round(float(x), 4) for x in pts_nrms[:, :3].min(0)],
        "pts_max": [round(float(x), 4) for x in pts_nrms[:, :3].max(0)],
    }
