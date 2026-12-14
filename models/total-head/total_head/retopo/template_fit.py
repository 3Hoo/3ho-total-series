"""Phase 1 Stiffness-Weighted Multi-Part Non-Rigid Registration (OMNIFaceRig / Anime-Ready pattern).

Fits a multi-part CC0/CC-BY quad archetype (Skin, Eye_L, Eye_R, Brow_Lash, Oral) + expression deltas
onto a fused Stage 1 Hi3D/TRELLIS outer head shell without collapsing eye sockets or oral cavities.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve
from scipy.spatial import cKDTree

from total_head.contracts import EXPR_CHANNELS
from total_head.geometry import compute_vertex_normals, padded_quads_to_tris


def _extract_submesh(verts: np.ndarray, faces: np.ndarray, face_parts: np.ndarray, part_id: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Extract compact vertex/face arrays for a single part_id plus mapping back to global vertex indices."""
    mask = face_parts == part_id
    if not np.any(mask):
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 4), dtype=np.int32), np.zeros((0,), dtype=np.int32)
    sub_f = faces[mask]
    used_v = np.unique(sub_f[sub_f >= 0]).astype(np.int32)
    remap = np.full(len(verts), -1, dtype=np.int32)
    remap[used_v] = np.arange(len(used_v), dtype=np.int32)
    out_f = np.where(sub_f >= 0, remap[np.maximum(sub_f, 0)], -1).astype(np.int32)
    return verts[used_v].astype(np.float32), out_f, used_v


def build_uniform_laplacian(num_verts: int, faces: np.ndarray) -> sparse.csc_matrix:
    """Build row-normalized graph Laplacian L (L V = V - mean(neighbors)) for padded tri/quad faces."""
    if num_verts <= 0:
        return sparse.csc_matrix((0, 0), dtype=np.float64)
    rows = []
    cols = []
    for f in faces:
        vs = [int(x) for x in f if int(x) >= 0]
        k = len(vs)
        for i in range(k):
            a, b = vs[i], vs[(i + 1) % k]
            if a != b:
                rows.append(a)
                cols.append(b)
                rows.append(b)
                cols.append(a)
    if not rows:
        return sparse.eye(num_verts, format="csc", dtype=np.float64)
    adj = sparse.coo_matrix((np.ones(len(rows), dtype=np.float64), (rows, cols)), shape=(num_verts, num_verts)).tocsr()
    adj.sum_duplicates()
    adj.data[:] = 1.0
    deg = np.asarray(adj.sum(axis=1)).ravel()
    inv_deg = np.where(deg > 0, 1.0 / np.maximum(deg, 1.0), 0.0)
    lap = sparse.eye(num_verts, format="csr", dtype=np.float64) - sparse.diags(inv_deg) @ adj
    return lap.tocsc()


def _boundary_vertex_mask(num_verts: int, faces: np.ndarray) -> np.ndarray:
    """Return boolean mask of vertices lying on open mesh boundary edges."""
    edge_counts: Dict[Tuple[int, int], int] = {}
    for f in faces:
        vs = [int(x) for x in f if int(x) >= 0]
        k = len(vs)
        for i in range(k):
            a, b = vs[i], vs[(i + 1) % k]
            e = (a, b) if a < b else (b, a)
            edge_counts[e] = edge_counts.get(e, 0) + 1
    bnd = np.zeros(num_verts, dtype=bool)
    for (a, b), cnt in edge_counts.items():
        if cnt == 1:
            bnd[a] = True
            bnd[b] = True
    return bnd


def _compute_mesh_topology_stats(verts: np.ndarray, faces: np.ndarray) -> Tuple[float, int, int]:
    """Compute (quad_ratio, non_manifold_edges, boundary_edges) for padded tri/quad faces."""
    if len(faces) == 0:
        return 0.0, 0, 0
    quads = int((faces[:, 3] >= 0).sum()) if faces.shape[1] >= 4 else 0
    edge_counts: Dict[Tuple[int, int], int] = {}
    for f in faces:
        vs = [int(x) for x in f if int(x) >= 0]
        k = len(vs)
        for i in range(k):
            a, b = vs[i], vs[(i + 1) % k]
            e = (a, b) if a < b else (b, a)
            edge_counts[e] = edge_counts.get(e, 0) + 1
    nm = sum(1 for c in edge_counts.values() if c > 2)
    bnd = sum(1 for c in edge_counts.values() if c == 1)
    return float(quads / len(faces)), int(nm), int(bnd)


def strip_floating_skin_debris(base_data: Dict[str, np.ndarray], min_comp_verts: int = 30) -> Dict[str, np.ndarray]:
    """Remove tiny disconnected Skin debris components (e.g., blush strips) while keeping all secondary parts."""
    verts = np.asarray(base_data["vertices"], dtype=np.float32)
    faces = np.asarray(base_data["faces"], dtype=np.int32)
    face_parts = np.asarray(base_data["face_parts"], dtype=np.uint8)

    adj: Dict[int, set] = {}
    skin_fis = np.where(face_parts == 0)[0]
    for fi in skin_fis:
        vs = [int(x) for x in faces[fi] if int(x) >= 0]
        for i in range(len(vs)):
            a, b = vs[i], vs[(i + 1) % len(vs)]
            adj.setdefault(a, set()).add(b)
            adj.setdefault(b, set()).add(a)

    seen = set()
    keep_skin_verts = set()
    for fi in skin_fis:
        for s in faces[fi]:
            s = int(s)
            if s < 0 or s in seen:
                continue
            st = [s]
            seen.add(s)
            comp = []
            while st:
                cur = st.pop()
                comp.append(cur)
                for nb in adj.get(cur, ()):
                    if nb not in seen:
                        seen.add(nb)
                        st.append(nb)
            if len(comp) >= min_comp_verts:
                keep_skin_verts.update(comp)

    keep_face = np.ones(len(faces), dtype=bool)
    for fi in skin_fis:
        vs = [int(x) for x in faces[fi] if int(x) >= 0]
        if not vs or not all(vi in keep_skin_verts for vi in vs):
            keep_face[fi] = False

    faces_k = faces[keep_face]
    fp_k = face_parts[keep_face]
    used_v = np.unique(faces_k[faces_k >= 0]).astype(np.int32)
    remap = np.full(len(verts), -1, dtype=np.int32)
    remap[used_v] = np.arange(len(used_v), dtype=np.int32)
    faces_out = np.where(faces_k >= 0, remap[np.maximum(faces_k, 0)], -1).astype(np.int32)

    out = dict(base_data)
    out["vertices"] = verts[used_v].astype(np.float32)
    out["faces"] = faces_out
    out["face_parts"] = fp_k.astype(np.uint8)
    if "uv" in base_data and base_data["uv"] is not None:
        out["uv"] = np.asarray(base_data["uv"], dtype=np.float32)[used_v]
    if "expr_deltas" in base_data and base_data["expr_deltas"] is not None:
        out["expr_deltas"] = np.asarray(base_data["expr_deltas"], dtype=np.float32)[:, used_v, :]
    return out


def tps_warp_3d(
    src_pts: np.ndarray,
    dst_pts: np.ndarray,
    query_pts: np.ndarray,
    reg: float = 2e-3,
) -> np.ndarray:
    """3D Thin-Plate Spline warp using biharmonic kernel phi(r)=r + linear affine tail."""
    src = np.asarray(src_pts, dtype=np.float64)
    dst = np.asarray(dst_pts, dtype=np.float64)
    q = np.asarray(query_pts, dtype=np.float64)
    n = len(src)
    if n < 4 or len(q) == 0:
        return query_pts.astype(np.float32)

    diff = src[:, None, :] - src[None, :, :]
    # In 3D, phi(r) = -||x - y|| is conditionally positive definite on P^T w = 0, so +reg*n*I stays SPD
    k_mat = -np.sqrt((diff ** 2).sum(axis=2) + 1e-12) + reg * n * np.eye(n, dtype=np.float64)
    p_mat = np.column_stack([np.ones(n, dtype=np.float64), src])

    a_mat = np.zeros((n + 4, n + 4), dtype=np.float64)
    a_mat[:n, :n] = k_mat
    a_mat[:n, n:] = p_mat
    a_mat[n:, :n] = p_mat.T

    rhs = np.zeros((n + 4, 3), dtype=np.float64)
    rhs[:n] = dst

    try:
        coeff = np.linalg.solve(a_mat, rhs)
    except np.linalg.LinAlgError:
        coeff, _, _, _ = np.linalg.lstsq(a_mat, rhs, rcond=None)

    w_rbf = coeff[:n]
    a_aff = coeff[n:]

    q_diff = q[:, None, :] - src[None, :, :]
    kq = -np.sqrt((q_diff ** 2).sum(axis=2) + 1e-12)
    pq = np.column_stack([np.ones(len(q), dtype=np.float64), q])
    return (kq @ w_rbf + pq @ a_aff).astype(np.float32)


def extend_bottom_neck_loops(
    base_data: Dict[str, np.ndarray],
    n_rings: int = 5,
    ring_step: float = 0.085,
    target_verts: Optional[np.ndarray] = None,
) -> Dict[str, np.ndarray]:
    """Procedurally extrude the lowest closed Skin boundary loop downward by n_rings pure-quad rings.

    When target_verts is provided, smoothly tracks the target cylinder's neck center and width down to
    target_verts[:, 2].min() so the neck sits naturally along the sculpted collar rather than tucking in.
    """
    verts = np.asarray(base_data["vertices"], dtype=np.float32).copy()
    faces = np.asarray(base_data["faces"], dtype=np.int32).copy()
    face_parts = np.asarray(base_data["face_parts"], dtype=np.uint8).copy()
    uv = np.asarray(base_data["uv"], dtype=np.float32).copy() if "uv" in base_data else None
    deltas = np.asarray(base_data["expr_deltas"], dtype=np.float32).copy() if "expr_deltas" in base_data else None

    if n_rings <= 0:
        return dict(base_data)

    directed: Dict[Tuple[int, int], int] = {}
    undir: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
    for fi in np.where(face_parts == 0)[0]:
        vs = [int(x) for x in faces[fi] if int(x) >= 0]
        k = len(vs)
        for i in range(k):
            a, b = vs[i], vs[(i + 1) % k]
            key = (a, b) if a < b else (b, a)
            undir.setdefault(key, []).append((a, b))
            directed[(a, b)] = directed.get((a, b), 0) + 1

    bnd_dirs = [uv_list[0] for uv_list in undir.values() if len(uv_list) == 1]
    if not bnd_dirs:
        return dict(base_data)

    adj: Dict[int, List[int]] = {}
    for a, b in bnd_dirs:
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    seen = set()
    comps = []
    for s in adj:
        if s in seen:
            continue
        comp = []
        st = [s]
        seen.add(s)
        while st:
            cur = st.pop()
            comp.append(cur)
            for nb in adj[cur]:
                if nb not in seen:
                    seen.add(nb)
                    st.append(nb)
        if len(comp) >= 12:
            comps.append((float(verts[comp, 2].mean()), set(comp)))

    if not comps:
        return dict(base_data)
    _, neck_set = min(comps, key=lambda x: x[0])
    neck_edges = [(a, b) for a, b in bnd_dirs if a in neck_set and b in neck_set]
    if not neck_edges:
        return dict(base_data)

    cur_ring = {vid: vid for vid in neck_set}
    new_verts_list = [verts]
    new_faces_list = [faces]
    new_fp_list = [face_parts]
    new_uv_list = [uv] if uv is not None else None
    new_d_list = [deltas] if deltas is not None else None

    v_offset = len(verts)
    sorted_neck = sorted(neck_set)
    neck_pts = verts[sorted_neck]
    neck_center_xy = neck_pts[:, :2].mean(axis=0)
    z_floor = float(neck_pts[:, 2].mean())
    src_rx = max(float(0.5 * (neck_pts[:, 0].max() - neck_pts[:, 0].min())), 1e-4)
    src_ry = max(float(0.5 * (neck_pts[:, 1].max() - neck_pts[:, 1].min())), 1e-4)

    # Estimate target neck bottom & horizontal scale ratio if target mesh is given
    tgt_z_min = None
    tgt_xy_center = neck_center_xy.copy()
    tgt_xy_scale = np.array([1.0, 1.0], dtype=np.float32)
    if target_verts is not None and len(target_verts) > 50:
        tv = np.asarray(target_verts, dtype=np.float32)
        tz0 = float(tv[:, 2].min())
        tz1 = tz0 + 0.25 * (float(tv[:, 2].max()) - tz0)
        neck_band = tv[(tv[:, 2] >= tz0) & (tv[:, 2] <= tz1)]
        if len(neck_band) >= 16:
            tgt_z_min = tz0
            # Target ring center in same pre-aligned frame will be matched cleanly during fit; track relative width taper
            t_rx = max(float(0.5 * (neck_band[:, 0].max() - neck_band[:, 0].min())), 1e-4)
            t_ry = max(float(0.5 * (neck_band[:, 1].max() - neck_band[:, 1].min())), 1e-4)
            aspect_t = np.clip(t_ry / t_rx, 0.75, 1.35)
            # Adjust base neck ring depth slightly toward target cylinder aspect
            tgt_xy_scale = np.array([1.0, float(aspect_t * (src_rx / src_ry))], dtype=np.float32)

    prev_map = cur_ring
    for r_i in range(1, n_rings + 1):
        t = r_i / max(n_rings, 1)
        next_pts = np.empty((len(sorted_neck), 3), dtype=np.float32)
        flare = 1.0 + 0.06 * (t ** 1.6)
        rel_xy = (neck_pts[:, :2] - neck_center_xy[None, :]) * flare
        rel_xy *= (1.0 - t) + t * tgt_xy_scale[None, :]
        next_pts[:, :2] = neck_center_xy[None, :] + rel_xy
        blend_z = min(t * 0.70, 1.0)
        base_z = (1.0 - blend_z) * neck_pts[:, 2] + blend_z * z_floor
        next_pts[:, 2] = base_z - np.float32(r_i * ring_step)

        next_map = {ov: v_offset + i for i, ov in enumerate(sorted_neck)}
        v_offset += len(sorted_neck)
        new_verts_list.append(next_pts)

        if new_uv_list is not None and uv is not None:
            uv_ring = uv[sorted_neck].copy()
            uv_ring[:, 1] = np.clip(uv_ring[:, 1] - 0.025 * r_i, 0.0, 1.0)
            new_uv_list.append(uv_ring)
        if new_d_list is not None and deltas is not None:
            d_ring = deltas[:, sorted_neck, :] * np.float32(max(0.0, 1.0 - 0.35 * r_i))
            new_d_list.append(d_ring.astype(np.float32))

        ring_faces = []
        for a, b in neck_edges:
            pa, pb = prev_map[a], prev_map[b]
            na, nb = next_map[a], next_map[b]
            ring_faces.append([pb, pa, na, nb])
        new_faces_list.append(np.asarray(ring_faces, dtype=np.int32))
        new_fp_list.append(np.zeros(len(ring_faces), dtype=np.uint8))
        prev_map = next_map

    out = dict(base_data)
    out["vertices"] = np.concatenate(new_verts_list, axis=0).astype(np.float32)
    out["faces"] = np.concatenate(new_faces_list, axis=0).astype(np.int32)
    out["face_parts"] = np.concatenate(new_fp_list, axis=0).astype(np.uint8)
    if new_uv_list is not None:
        out["uv"] = np.concatenate(new_uv_list, axis=0).astype(np.float32)
    if new_d_list is not None:
        out["expr_deltas"] = np.concatenate(new_d_list, axis=1).astype(np.float32)
    return out


def classify_skin_stiffness_zones(
    skin_verts: np.ndarray,
    skin_faces: np.ndarray,
    eye_l_verts: np.ndarray,
    eye_r_verts: np.ndarray,
    oral_verts: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Classify Skin vertices into outer_skin (0), orbital_and_lip_rim (1), and protected_cavity (2).

    Returns (w_data, w_lap, zone_ids) where protected_cavity strictly has w_data == 0.0 so inner
    eye sockets and inner mouth bags transport harmonically without collapsing onto fused targets.
    """
    n = len(skin_verts)
    w_data = np.full(n, 1.0, dtype=np.float64)
    w_lap = np.full(n, 0.30, dtype=np.float64)
    zone_ids = np.zeros(n, dtype=np.int32)
    if n == 0:
        return w_data, w_lap, zone_ids

    tris = padded_quads_to_tris(skin_faces)
    skin_nrm = compute_vertex_normals(skin_verts, tris) if len(tris) else np.tile([0.0, -1.0, 0.0], (n, 1))
    bnd_mask = _boundary_vertex_mask(n, skin_faces)
    z_top = float(skin_verts[:, 2].max())
    z_bot = float(skin_verts[:, 2].min())
    head_h = max(z_top - z_bot, 1e-4)

    # 1) Protect inner orbital eye socket skin behind/inside Eye_L & Eye_R
    for ev in (eye_l_verts, eye_r_verts):
        if len(ev) == 0:
            continue
        e_ctr = ev.mean(axis=0)
        e_y_front = float(np.quantile(ev[:, 1], 0.15))
        e_rad = max(float(np.linalg.norm(ev - e_ctr[None, :], axis=1).max()), 0.06)
        dists = np.linalg.norm(skin_verts - e_ctr[None, :], axis=1)
        near_eye = dists < e_rad * 1.45
        # Cavity: inside/behind front orbital rim OR recessed facing inward toward socket axis
        in_cavity = near_eye & (skin_verts[:, 1] > e_y_front + 0.015) & (dists < e_rad * 1.32)
        rim = near_eye & bnd_mask & ~in_cavity
        rim2 = near_eye & (np.abs(skin_verts[:, 1] - e_y_front) <= 0.035) & (dists >= e_rad * 0.85) & ~in_cavity
        zone_ids[rim | rim2] = 1
        zone_ids[in_cavity] = 2

    # 2) Protect inner mouth bag / oral cavity skin around/behind Oral
    if len(oral_verts) > 0:
        o_ctr = oral_verts.mean(axis=0)
        o_y_front = float(np.quantile(oral_verts[:, 1], 0.10))
        o_x_half = max(float(0.5 * (oral_verts[:, 0].max() - oral_verts[:, 0].min())), 0.05)
        o_z_half = max(float(0.5 * (oral_verts[:, 2].max() - oral_verts[:, 2].min())), 0.03)
        dx = np.abs(skin_verts[:, 0] - o_ctr[0]) / (o_x_half * 1.65)
        dz = np.abs(skin_verts[:, 2] - o_ctr[2]) / (o_z_half * 2.00)
        in_oral_box = (dx < 1.0) & (dz < 1.0) & (skin_verts[:, 1] > o_y_front - 0.04) & (skin_verts[:, 1] < o_ctr[1] + 0.35)
        # Inner cavity vertices sit deeper than front lip edge or face toward mouth center (opposite -Y)
        lip_y_ref = o_y_front - 0.015
        # Exclude lower neck/jaw outer silhouette vertices by bounding Z around mouth
        mouth_z_band = (skin_verts[:, 2] > o_ctr[2] - 0.14 * head_h) & (skin_verts[:, 2] < o_ctr[2] + 0.14 * head_h)
        in_mouth_cav = in_oral_box & mouth_z_band & ((skin_verts[:, 1] > lip_y_ref + 0.015) | (skin_nrm[:, 1] > 0.15))
        oral_rim = in_oral_box & mouth_z_band & ~in_mouth_cav & (bnd_mask | (np.abs(skin_verts[:, 1] - lip_y_ref) <= 0.03))
        zone_ids[oral_rim & (zone_ids == 0)] = 1
        zone_ids[in_mouth_cav] = 2

    # Assign stiffness weights cleanly per zone
    rim_m = zone_ids == 1
    cav_m = zone_ids == 2
    w_data[rim_m] = 0.50
    w_lap[rim_m] = 0.70
    w_data[cav_m] = 0.0
    w_lap[cav_m] = 2.0
    return w_data, w_lap, zone_ids


def _sample_surface_pts_and_normals(verts: np.ndarray, faces: np.ndarray, n_samples: int = 24000, seed: int = 42) -> Tuple[np.ndarray, np.ndarray]:
    """Uniformly sample target triangle mesh points and unit face normals for correspondence."""
    tris = padded_quads_to_tris(faces)
    v0 = verts[tris[:, 0]]
    v1 = verts[tris[:, 1]]
    v2 = verts[tris[:, 2]]
    cross = np.cross(v1 - v0, v2 - v0)
    areas = 0.5 * np.linalg.norm(cross, axis=1)
    tot = float(areas.sum())
    fnrm = cross / np.maximum(np.linalg.norm(cross, axis=1, keepdims=True), 1e-8)
    probs = areas / max(tot, 1e-12)
    rng = np.random.default_rng(seed)
    fids = rng.choice(len(tris), size=n_samples, replace=True, p=probs)
    r1 = np.sqrt(rng.random(n_samples, dtype=np.float32))
    r2 = rng.random(n_samples, dtype=np.float32)
    a = (1.0 - r1)[:, None]
    b = (r1 * (1.0 - r2))[:, None]
    c = (r1 * r2)[:, None]
    pts = (a * v0[fids] + b * v1[fids] + c * v2[fids]).astype(np.float32)
    nrms = fnrm[fids].astype(np.float32)
    return pts, nrms


def _fit_rigid_similarity(src: np.ndarray, dst: np.ndarray) -> Tuple[float, np.ndarray, np.ndarray]:
    """Fit similarity transform s * R @ x + t from src (N, 3) to dst (N, 3)."""
    if len(src) < 3 or len(dst) < 3:
        return 1.0, np.eye(3, dtype=np.float32), np.zeros(3, dtype=np.float32)
    cs = src.mean(axis=0)
    cd = dst.mean(axis=0)
    xs = src - cs[None, :]
    xd = dst - cd[None, :]
    var_s = float((xs ** 2).sum())
    if var_s < 1e-10:
        return 1.0, np.eye(3, dtype=np.float32), (cd - cs).astype(np.float32)
    cov = (xd.T @ xs) / len(src)
    u, _, vt = np.linalg.svd(cov)
    d = np.sign(np.linalg.det(u @ vt))
    corr = np.diag([1.0, 1.0, 1.0 if d >= 0 else -1.0])
    r = (u @ corr @ vt).astype(np.float32)
    s = float(np.clip((xd * (xs @ r.T)).sum() / var_s, 0.5, 2.0))
    t = (cd - s * (r @ cs)).astype(np.float32)
    return s, r, t


def _transfer_knn_displacement(query_pts: np.ndarray, src_before: np.ndarray, src_after: np.ndarray, k: int = 8) -> np.ndarray:
    """Inverse-distance weighted displacement transfer from Skin surface onto secondary floating geometry."""
    if len(query_pts) == 0 or len(src_before) == 0:
        return query_pts
    kk = min(k, len(src_before))
    tree = cKDTree(src_before)
    dists, idxs = tree.query(query_pts, k=kk)
    if kk == 1:
        dists = dists[:, None]
        idxs = idxs[:, None]
    w = 1.0 / np.maximum(dists, 1e-4) ** 2
    w /= np.maximum(w.sum(axis=1, keepdims=True), 1e-8)
    disp = src_after - src_before
    q_disp = (disp[idxs] * w[:, :, None]).sum(axis=1)
    return (query_pts + q_disp).astype(np.float32)


def _initial_anisotropic_align(
    skin_v: np.ndarray,
    all_v: np.ndarray,
    eye_l_v: np.ndarray,
    eye_r_v: np.ndarray,
    target_v: np.ndarray,
    target_landmarks: Optional[Dict] = None,
    src_landmarks_58: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray, Optional[np.ndarray]]:
    """Initialize base vertices (and optional 58 landmarks) onto target outer head."""
    if len(eye_l_v) and len(eye_r_v):
        src_eye_z = float(0.5 * (eye_l_v[:, 2].mean() + eye_r_v[:, 2].mean()))
    else:
        src_eye_z = float(skin_v[:, 2].min() + 0.52 * (skin_v[:, 2].max() - skin_v[:, 2].min()))
    src_cran = skin_v[skin_v[:, 2] >= src_eye_z - 0.05]
    src_x_w = max(float(src_cran[:, 0].max() - src_cran[:, 0].min()), 1e-4)
    src_y_d = max(float(src_cran[:, 1].max() - src_cran[:, 1].min()), 1e-4)
    src_top = float(skin_v[:, 2].max())
    src_bot = float(skin_v[:, 2].min())
    src_cx = float(0.5 * (src_cran[:, 0].min() + src_cran[:, 0].max()))
    src_cy = float(0.5 * (src_cran[:, 1].min() + src_cran[:, 1].max()))

    if target_landmarks and "eye_l" in target_landmarks and "head_top" in target_landmarks:
        tgt_eye_z = float(0.5 * (target_landmarks["eye_l"][2] + target_landmarks.get("eye_r", target_landmarks["eye_l"])[2]))
    else:
        tgt_eye_z = float(target_v[:, 2].min() + 0.60 * (target_v[:, 2].max() - target_v[:, 2].min()))
    tgt_cran = target_v[target_v[:, 2] >= tgt_eye_z - 0.05]
    tgt_x_w = max(float(tgt_cran[:, 0].max() - tgt_cran[:, 0].min()), 1e-4)
    tgt_y_d = max(float(tgt_cran[:, 1].max() - tgt_cran[:, 1].min()), 1e-4)
    tgt_top = float(target_v[:, 2].max())
    tgt_bot = float(target_v[:, 2].min())

    src_above_eye = max(src_top - src_eye_z, 1e-4)
    tgt_above_eye = max(tgt_top - tgt_eye_z, 1e-4)
    sz_upper = tgt_above_eye / src_above_eye
    sz_full = (tgt_top - tgt_bot) / max(src_top - src_bot, 1e-4)
    if src_landmarks_58 is None:
        sz = float(np.clip(0.65 * sz_upper + 0.35 * min(sz_full, sz_upper * 1.25), 0.5, 2.0))
        dz_frac = 0.65
    else:
        sz = float(np.clip(0.50 * sz_upper + 0.50 * min(sz_full, sz_upper * 1.35), 0.5, 2.0))
        dz_frac = 0.45

    sx = float(np.clip(tgt_x_w / src_x_w, 0.5, 2.0))
    sy = float(np.clip(tgt_y_d / src_y_d, 0.5, 2.0))
    scale = np.array([sx, sy, sz], dtype=np.float32)

    tgt_cx = float(0.5 * (tgt_cran[:, 0].min() + tgt_cran[:, 0].max()))
    tgt_cy = float(0.5 * (tgt_cran[:, 1].min() + tgt_cran[:, 1].max()))

    def _xform(pts: np.ndarray, dz_top_shift: float) -> np.ndarray:
        out = pts.copy()
        out[:, 0] = (out[:, 0] - src_cx) * sx + tgt_cx
        out[:, 1] = (out[:, 1] - src_cy) * sy + tgt_cy
        out[:, 2] = (out[:, 2] - src_eye_z) * sz + tgt_eye_z + dz_top_shift
        return out.astype(np.float32)

    tmp_al = _xform(all_v, 0.0)
    dz_top = (tgt_top - float(tmp_al[:, 2].max())) * dz_frac
    aligned = _xform(all_v, dz_top)
    src_lm_al = _xform(src_landmarks_58.astype(np.float32), dz_top) if src_landmarks_58 is not None else None
    return aligned, scale, src_lm_al


def _extract_12_semantic_face_kps(lm58: np.ndarray) -> np.ndarray:
    """Extract 12 phase-invariant eye/mouth keypoints from canonical (58, 3) landmarks.

    Order:
      0: eye_l_inner, 1: eye_l_outer, 2: eye_l_top, 3: eye_l_bot
      4: eye_r_inner, 5: eye_r_outer, 6: eye_r_top, 7: eye_r_bot
      8: mouth_l, 9: mouth_r, 10: mouth_up_mid, 11: mouth_lo_mid
    """
    up_l, lo_l = lm58[0:9], lm58[9:18]
    up_r, lo_r = lm58[18:27], lm58[27:36]
    m = lm58[46:58]

    l_inner = up_l[int(np.argmin(up_l[:, 0]))]
    l_outer = up_l[int(np.argmax(up_l[:, 0]))]
    l_top = up_l[int(np.argmax(up_l[:, 2]))]
    l_bot = lo_l[int(np.argmin(lo_l[:, 2]))]

    r_inner = up_r[int(np.argmax(up_r[:, 0]))]
    r_outer = up_r[int(np.argmin(up_r[:, 0]))]
    r_top = up_r[int(np.argmax(up_r[:, 2]))]
    r_bot = lo_r[int(np.argmin(lo_r[:, 2]))]

    m_l = m[int(np.argmax(m[:, 0]))]
    m_r = m[int(np.argmin(m[:, 0]))]
    m_cx = float(0.5 * (m_l[0] + m_r[0]))
    m_cy = float(m[:, 1].mean())
    m_up = np.array([m_cx, m_cy, float(m[:, 2].max())], dtype=np.float32)
    m_lo = np.array([m_cx, m_cy, float(m[:, 2].min())], dtype=np.float32)

    return np.stack([l_inner, l_outer, l_top, l_bot, r_inner, r_outer, r_top, r_bot, m_l, m_r, m_up, m_lo], axis=0).astype(
        np.float32
    )


def fit_multipart_archetype_to_target(
    base_data: Dict[str, np.ndarray],
    target_verts: np.ndarray,
    target_faces: np.ndarray,
    target_landmarks: Optional[Dict] = None,
    n_iters: int = 6,
    sym_weight: float = 0.25,
    src_landmarks_58: Optional[np.ndarray] = None,
    tgt_landmarks_58: Optional[np.ndarray] = None,
    drop_base_brow_lash: bool = False,
) -> Dict:
    """Fit multi-part CC0/CC-BY quad archetype onto a fused target shell with optional TPS & hard contour lock."""
    verts0 = np.asarray(base_data["vertices"], dtype=np.float32)
    faces = np.asarray(base_data["faces"], dtype=np.int32)
    face_parts = np.asarray(base_data["face_parts"], dtype=np.uint8)
    expr_deltas0 = np.asarray(base_data["expr_deltas"], dtype=np.float32) if "expr_deltas" in base_data else np.zeros((10, len(verts0), 3), dtype=np.float32)
    tv = np.asarray(target_verts, dtype=np.float32)

    skin_v0, skin_f, skin_gidx = _extract_submesh(verts0, faces, face_parts, 0)
    eyel_v0, eyel_f, eyel_gidx = _extract_submesh(verts0, faces, face_parts, 1)
    eyer_v0, eyer_f, eyer_gidx = _extract_submesh(verts0, faces, face_parts, 2)
    brow_v0, brow_f, brow_gidx = _extract_submesh(verts0, faces, face_parts, 3)
    oral_v0, oral_f, oral_gidx = _extract_submesh(verts0, faces, face_parts, 4)

    verts_init, scale_xyz, src_lm_al = _initial_anisotropic_align(
        skin_v0, verts0, eyel_v0, eyer_v0, tv, target_landmarks, src_landmarks_58=src_landmarks_58
    )

    # Optional smooth 20-keypoint 3D TPS warp + pre-warp 6-corner landmark correspondence
    lm_skin_vi = None
    lm_skin_tgt = None
    if src_lm_al is not None and tgt_landmarks_58 is not None:
        tlm = np.asarray(tgt_landmarks_58, dtype=np.float32)
        src_kps = _extract_12_semantic_face_kps(src_lm_al)
        dst_kps = _extract_12_semantic_face_kps(tlm)
        # Preserve healthy orbital Y-recession depth on lower eyelid anchors so eyes do not fold
        dst_kps[3, 1] = dst_kps[2, 1] + 0.50 * (src_kps[3, 1] - src_kps[2, 1])
        dst_kps[7, 1] = dst_kps[6, 1] + 0.50 * (src_kps[7, 1] - src_kps[6, 1])

        s_skin0 = verts_init[skin_gidx]
        eyel_pre = verts_init[eyel_gidx] if len(eyel_gidx) else eyel_v0
        eyer_pre = verts_init[eyer_gidx] if len(eyer_gidx) else eyer_v0
        oral_pre = verts_init[oral_gidx] if len(oral_gidx) else oral_v0
        _, _, zone_pre = classify_skin_stiffness_zones(s_skin0, skin_f, eyel_pre, eyer_pre, oral_pre)

        # Map the 6 outer corner anchors (eye L/R inner+outer, mouth L/R corners) on PRE-TPS Skin
        corner_idx = [0, 1, 4, 5, 8, 9]
        rim_pre = np.where(zone_pre != 2)[0]
        if len(rim_pre) > 10:
            _, nn_pre = cKDTree(s_skin0[rim_pre]).query(src_kps[corner_idx])
            lm_skin_vi = rim_pre[nn_pre]
            lm_skin_tgt = dst_kps[corner_idx]

        # Add 8 silhouette/neck anchors so top cranium, chin, cheeks, and neck bottom track Hi3D silhouette
        extra_s, extra_d = [], []
        extra_s.append(s_skin0[int(np.argmax(s_skin0[:, 2]))]); extra_d.append(tv[int(np.argmax(tv[:, 2]))])  # head_top
        bot_s_z = float(s_skin0[:, 2].min())
        bot_t_z = float(tv[:, 2].min())
        s_neck = s_skin0[s_skin0[:, 2] <= bot_s_z + 0.08]
        t_neck = tv[tv[:, 2] <= bot_t_z + 0.08]
        if len(s_neck) >= 4 and len(t_neck) >= 4:
            extra_s.append(s_neck[int(np.argmax(s_neck[:, 0]))]); extra_d.append(t_neck[int(np.argmax(t_neck[:, 0]))])
            extra_s.append(s_neck[int(np.argmin(s_neck[:, 0]))]); extra_d.append(t_neck[int(np.argmin(t_neck[:, 0]))])
            extra_s.append(s_neck[int(np.argmin(s_neck[:, 1]))]); extra_d.append(t_neck[int(np.argmin(t_neck[:, 1]))])
            extra_s.append(s_neck[int(np.argmax(s_neck[:, 1]))]); extra_d.append(t_neck[int(np.argmax(t_neck[:, 1]))])
        t_eye_z = float(tlm[:36, 2].mean())
        s_eye_z = float(src_lm_al[:36, 2].mean())
        s_ear = s_skin0[np.abs(s_skin0[:, 2] - s_eye_z) < 0.25]
        t_ear = tv[np.abs(tv[:, 2] - t_eye_z) < 0.25]
        if len(s_ear) and len(t_ear):
            extra_s.append(s_ear[int(np.argmax(s_ear[:, 0]))]); extra_d.append(t_ear[int(np.argmax(t_ear[:, 0]))])
            extra_s.append(s_ear[int(np.argmin(s_ear[:, 0]))]); extra_d.append(t_ear[int(np.argmin(t_ear[:, 0]))])
        t_m_z = float(tlm[46:58, 2].mean())
        s_m_z = float(src_lm_al[46:58, 2].mean())
        s_chin = s_skin0[(s_skin0[:, 2] < s_m_z - 0.06) & (s_skin0[:, 2] > s_m_z - 0.35) & (s_skin0[:, 1] < 0)]
        t_chin = tv[(tv[:, 2] < t_m_z - 0.06) & (tv[:, 2] > t_m_z - 0.35) & (tv[:, 1] < 0)]
        if len(s_chin) and len(t_chin):
            extra_s.append(s_chin[int(np.argmin(s_chin[:, 1]))]); extra_d.append(t_chin[int(np.argmin(t_chin[:, 1]))])

        src_ctrl = np.concatenate([src_kps, np.asarray(extra_s, dtype=np.float32)], axis=0)
        dst_ctrl = np.concatenate([dst_kps, np.asarray(extra_d, dtype=np.float32)], axis=0)
        verts_init = tps_warp_3d(src_ctrl, dst_ctrl, verts_init, reg=0.03)

    skin_init = verts_init[skin_gidx]
    eyel_init = verts_init[eyel_gidx] if len(eyel_gidx) else eyel_v0
    eyer_init = verts_init[eyer_gidx] if len(eyer_gidx) else eyer_v0
    brow_init = verts_init[brow_gidx] if len(brow_gidx) else brow_v0
    oral_init = verts_init[oral_gidx] if len(oral_gidx) else oral_v0

    w_data_base, w_lap_base, zone_ids = classify_skin_stiffness_zones(skin_init, skin_f, eyel_init, eyer_init, oral_init)
    n_skin = len(skin_init)
    lap = build_uniform_laplacian(n_skin, skin_f)
    skin_tris = padded_quads_to_tris(skin_f)

    # Precompute bilateral symmetry pairs on initial skin mesh
    mir_query = np.column_stack([-skin_init[:, 0], skin_init[:, 1], skin_init[:, 2]])
    _, mir_idx = cKDTree(skin_init).query(mir_query)
    mir_dist = np.linalg.norm(skin_init[mir_idx] - mir_query, axis=1)
    sym_valid = (mir_dist < 0.08) & (np.arange(n_skin) != mir_idx)

    # Dense target surface samples & normals
    tgt_pts, tgt_nrms = _sample_surface_pts_and_normals(
        tv, np.asarray(target_faces, dtype=np.int32), n_samples=24000
    )
    tgt_tree = cKDTree(tgt_pts)

    skin_cur = skin_init.copy()
    lap_rhs0 = lap @ skin_init.astype(np.float64)

    # Annealing schedule matching outer_skin effective W_lap: 0.60 -> 0.25 -> 0.10
    if n_iters <= 1:
        anneal = [0.35]
    else:
        anneal = np.geomspace(2.0, 0.33, n_iters).tolist()

    for it, lap_mult in enumerate(anneal):
        cur_nrm = compute_vertex_normals(skin_cur, skin_tris) if len(skin_tris) else np.tile([0.0, -1.0, 0.0], (n_skin, 1))
        k_q = min(6, len(tgt_pts))
        dists, idxs = tgt_tree.query(skin_cur, k=k_q)
        p_tgt = skin_cur.copy()
        w_match = np.ones(n_skin, dtype=np.float64)

        max_d = 0.28 if it < 2 else 0.16
        cand_nrms = tgt_nrms[idxs]
        dots = (cand_nrms * cur_nrm[:, None, :]).sum(axis=2)
        valid_cand = (dots >= 0.25) & (dists <= max_d)
        has_any = valid_cand.any(axis=1)
        best_col = np.argmax(np.where(valid_cand, 1.0 / (dists + 1e-5), -1.0), axis=1)
        matched_i = idxs[np.arange(n_skin), best_col]
        p_tgt[has_any] = tgt_pts[matched_i[has_any]]
        w_match[~has_any] = 0.0

        w_eff_data = w_data_base * w_match
        w_eff_lap = np.where(zone_ids == 2, np.maximum(w_lap_base, 2.0), w_lap_base * lap_mult)

        # Mild landmark corner anchor spring (W_lm=2.5) preventing corner drift without ring folding
        w_lm_arr = np.zeros(n_skin, dtype=np.float64)
        p_lm = np.zeros((n_skin, 3), dtype=np.float64)
        if lm_skin_vi is not None and lm_skin_tgt is not None:
            for vi, pt_t in zip(lm_skin_vi, lm_skin_tgt):
                w_lm_arr[int(vi)] = 2.5
                p_lm[int(vi)] = pt_t.astype(np.float64)

        d_mat = sparse.diags(w_eff_data, format="csc")
        lm_mat = sparse.diags(w_lm_arr, format="csc")
        l_mat = lap.T @ sparse.diags(w_eff_lap, format="csc") @ lap

        if sym_weight > 0 and np.any(sym_valid):
            sym_ref = np.column_stack([-skin_cur[mir_idx, 0], skin_cur[mir_idx, 1], skin_cur[mir_idx, 2]])
            sym_vec = np.where(sym_valid[:, None], 0.5 * (skin_cur + sym_ref), skin_cur).astype(np.float64)
            w_s_arr = np.where(sym_valid, sym_weight, 0.0)
            s_mat = sparse.diags(w_s_arr, format="csc")
        else:
            sym_vec = skin_cur.astype(np.float64)
            s_mat = sparse.csc_matrix((n_skin, n_skin), dtype=np.float64)

        a_sys = d_mat + lm_mat + l_mat + s_mat + 1e-6 * sparse.eye(n_skin, format="csc")
        b_rhs = d_mat @ p_tgt.astype(np.float64) + lm_mat @ p_lm + lap.T @ (w_eff_lap[:, None] * lap_rhs0) + s_mat @ sym_vec
        skin_cur = spsolve(a_sys, b_rhs).astype(np.float32)

    skin_fit = skin_cur
    verts_fit = verts_init.copy()
    verts_fit[skin_gidx] = skin_fit

    # 3A) Transfer Eye_L / Eye_R cleanly (anisotropic orbital box if contour landmarks are present, else similarity)
    def _fit_eye(eye_init: np.ndarray, lid_slice: Optional[slice] = None) -> np.ndarray:
        if len(eye_init) == 0:
            return eye_init
        e_ctr = eye_init.mean(axis=0)
        dists = np.linalg.norm(skin_init - e_ctr[None, :], axis=1)
        orb_mask = (dists < 0.25) & (zone_ids != 2)
        orb_idx = np.where(orb_mask)[0] if int(orb_mask.sum()) >= 6 else np.argsort(dists)[:24]
        s_e, r_e, t_e = _fit_rigid_similarity(skin_init[orb_idx], skin_fit[orb_idx])
        eye_sim = (s_e * (eye_init @ r_e.T) + t_e[None, :]).astype(np.float32)
        if tgt_landmarks_58 is not None and lid_slice is not None:
            lids = np.asarray(tgt_landmarks_58, dtype=np.float32)[lid_slice]
            tgt_cx = float(0.5 * (lids[:, 0].min() + lids[:, 0].max()))
            tgt_cz = float(0.5 * (lids[:, 2].min() + lids[:, 2].max()))
            tgt_wx = max(float(lids[:, 0].max() - lids[:, 0].min()), 0.04)
            tgt_wz = max(float(lids[:, 2].max() - lids[:, 2].min()), 0.04)
            ec = eye_sim.mean(axis=0)
            ex_w = max(float(eye_sim[:, 0].max() - eye_sim[:, 0].min()), 1e-4)
            ez_w = max(float(eye_sim[:, 2].max() - eye_sim[:, 2].min()), 1e-4)
            eye_sim[:, 0] = (eye_sim[:, 0] - ec[0]) * (tgt_wx * 1.12 / ex_w) + tgt_cx
            eye_sim[:, 2] = (eye_sim[:, 2] - ec[2]) * (tgt_wz * 1.18 / ez_w) + tgt_cz
            # Keep front iris sitting neatly inside orbital socket behind fitted eyelids
            lid_y = float(np.quantile(lids[:, 1], 0.5))
            eye_front_y = float(eye_sim[:, 1].min())
            eye_sim[:, 1] += (lid_y + 0.025) - eye_front_y
        return eye_sim.astype(np.float32)

    if len(eyel_gidx):
        verts_fit[eyel_gidx] = _fit_eye(eyel_init, slice(0, 18) if tgt_landmarks_58 is not None else None)
    if len(eyer_gidx):
        verts_fit[eyer_gidx] = _fit_eye(eyer_init, slice(18, 36) if tgt_landmarks_58 is not None else None)

    # 3B) kNN displacement transfer + positive outer clearance for Brow_Lash (if kept)
    if len(brow_gidx) and not drop_base_brow_lash:
        outer_mask = zone_ids != 2
        s_in = skin_init[outer_mask] if int(outer_mask.sum()) >= 8 else skin_init
        s_out = skin_fit[outer_mask] if int(outer_mask.sum()) >= 8 else skin_fit
        brow_fit = _transfer_knn_displacement(brow_init, s_in, s_out, k=8)
        fit_nrm = compute_vertex_normals(skin_fit, skin_tris) if len(skin_tris) else np.tile([0.0, -1.0, 0.0], (n_skin, 1))
        b_dists, b_nn = cKDTree(skin_fit).query(brow_fit)
        nn_pt = skin_fit[b_nn]
        nn_nm = fit_nrm[b_nn]
        signed = ((brow_fit - nn_pt) * nn_nm).sum(axis=1)
        need_push = (b_dists < 0.04) & (signed < 0.005)
        brow_fit[need_push] += nn_nm[need_push] * (0.006 - signed[need_push])[:, None]
        verts_fit[brow_gidx] = brow_fit

    if drop_base_brow_lash:
        keep_nb = face_parts != 3
        faces = faces[keep_nb]
        face_parts = face_parts[keep_nb]

    # 3C) Local-frame transfer for Oral (teeth/tongue/mouth pocket) + stay inside Skin head wall
    if len(oral_gidx):
        o_ctr = oral_init.mean(axis=0)
        o_dists = np.linalg.norm(skin_init - o_ctr[None, :], axis=1)
        lip_idx = np.argsort(o_dists)[:32]
        s_o, r_o, t_o = _fit_rigid_similarity(skin_init[lip_idx], skin_fit[lip_idx])
        oral_fit = (s_o * (oral_init @ r_o.T) + t_o[None, :]).astype(np.float32)
        if tgt_landmarks_58 is not None:
            lip_y = float(np.asarray(tgt_landmarks_58, dtype=np.float32)[46:58, 1].min())
            if float(oral_fit[:, 1].min()) < lip_y + 0.035:
                oral_fit[:, 1] += (lip_y + 0.035) - float(oral_fit[:, 1].min())
        verts_fit[oral_gidx] = oral_fit

    # 4) Expression deformation transfer + true LookLeft / LookRight eyeball rotation
    deltas_fit = (expr_deltas0 * scale_xyz[None, None, :]).astype(np.float32)
    ch_names = list(EXPR_CHANNELS)
    look_l_i = ch_names.index("look_left") if "look_left" in ch_names else 6
    look_r_i = ch_names.index("look_right") if "look_right" in ch_names else 7
    look_u_i = ch_names.index("look_up") if "look_up" in ch_names else 8
    look_d_i = ch_names.index("look_down") if "look_down" in ch_names else 9

    def _rot_yaw(pts: np.ndarray, ctr: np.ndarray, deg: float) -> np.ndarray:
        th = np.deg2rad(deg)
        c, s = float(np.cos(th)), float(np.sin(th))
        rel = pts - ctr[None, :]
        x = rel[:, 0] * c - rel[:, 1] * s
        y = rel[:, 0] * s + rel[:, 1] * c
        return (np.column_stack([x, y, rel[:, 2]]) + ctr[None, :] - pts).astype(np.float32)

    def _rot_pitch(pts: np.ndarray, ctr: np.ndarray, deg: float) -> np.ndarray:
        th = np.deg2rad(deg)
        c, s = float(np.cos(th)), float(np.sin(th))
        rel = pts - ctr[None, :]
        y = rel[:, 1] * c - rel[:, 2] * s
        z = rel[:, 1] * s + rel[:, 2] * c
        return (np.column_stack([rel[:, 0], y, z]) + ctr[None, :] - pts).astype(np.float32)

    deltas_fit[look_l_i] = 0.0
    deltas_fit[look_r_i] = 0.0
    for eg in (eyel_gidx, eyer_gidx):
        if len(eg) == 0:
            continue
        ep = verts_fit[eg]
        e_depth = max(float(ep[:, 1].max() - ep[:, 1].min()), 0.04)
        # Pivot center behind curved iris front for natural gaze sweep inside eye socket
        pivot = np.array([ep[:, 0].mean(), ep[:, 1].min() + max(0.55 * e_depth, 0.06), ep[:, 2].mean()], dtype=np.float32)
        deltas_fit[look_l_i, eg] = _rot_yaw(ep, pivot, -18.0)
        deltas_fit[look_r_i, eg] = _rot_yaw(ep, pivot, +18.0)
        if float(np.abs(deltas_fit[look_u_i, eg]).max()) < 1e-4:
            deltas_fit[look_u_i, eg] = _rot_pitch(ep, pivot, -12.0)
        if float(np.abs(deltas_fit[look_d_i, eg]).max()) < 1e-4:
            deltas_fit[look_d_i, eg] = _rot_pitch(ep, pivot, +12.0)

    # 5) Compute outer-shell Chamfer & topology metrics
    outer_skin_pts, _ = _sample_surface_pts_and_normals(
        skin_fit, skin_f[zone_ids[skin_f[:, 0]] == 0] if len(skin_f) else skin_f, n_samples=6000
    )
    d_st, _ = tgt_tree.query(outer_skin_pts)
    d_ts, _ = cKDTree(outer_skin_pts).query(tgt_pts[:6000])
    outer_chamfer = float(0.5 * (d_st.mean() + d_ts.mean()))

    quad_ratio, nm_edges, bnd_edges = _compute_mesh_topology_stats(verts_fit, faces)
    # Bilateral symmetry on outer skin
    mir_fit = np.column_stack([-skin_fit[:, 0], skin_fit[:, 1], skin_fit[:, 2]])
    sym_d, _ = cKDTree(skin_fit).query(mir_fit)
    sym_err = float(sym_d.mean())

    ch_max_disp = {ch_names[i]: round(float(np.linalg.norm(deltas_fit[i], axis=1).max()), 5) for i in range(len(ch_names))}
    part_counts = {int(k): int(v) for k, v in zip(*np.unique(face_parts, return_counts=True))}

    return {
        "vertices": verts_fit.astype(np.float32),
        "faces": faces,
        "face_parts": face_parts,
        "uv": base_data["uv"].astype(np.float32) if "uv" in base_data else None,
        "expr_deltas": deltas_fit,
        "zone_ids": zone_ids,
        "metrics": {
            "outer_chamfer_l1": round(outer_chamfer, 5),
            "quad_ratio": round(quad_ratio, 4),
            "non_manifold_edges": nm_edges,
            "boundary_edges": bnd_edges,
            "sym_error": round(sym_err, 5),
            "part_face_counts": part_counts,
            "channel_max_disp": ch_max_disp,
            "init_scale_xyz": [round(float(x), 4) for x in scale_xyz],
        },
    }
