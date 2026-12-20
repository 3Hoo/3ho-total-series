"""Self-supervised artist topology feature extraction and OpenClare CLI guide I/O."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Sequence

import numpy as np
from scipy.spatial import cKDTree

ALLOWED_LICENSES: frozenset[str] = frozenset(
    {"cc0", "cc0-1.0", "mit", "apache-2.0", "bsd-3-clause", "bsd-2-clause"}
)


def is_license_allowed(license_name: str | None) -> bool:
    """Return True only for explicitly commercial-safe permissive/CC0 licenses."""
    if not license_name:
        return False
    norm = license_name.strip().lower().replace(" ", "-")
    banned_tokens = ("nc", "noncommercial", "noai", "agpl", "gpl", "proprietary", "unknown")
    if any(tok in norm.split("-") for tok in banned_tokens) or "noai" in norm or "nc-" in norm or "-nc" in norm:
        return False
    return norm in ALLOWED_LICENSES


def canonicalize_points(verts: np.ndarray, target_extent: float = 1.80) -> np.ndarray:
    """Center bounding box at origin and scale longest extent to `target_extent`."""
    v = np.asarray(verts, dtype=np.float64)
    mins = v.min(axis=0)
    maxs = v.max(axis=0)
    scale = target_extent / max(float(np.max(maxs - mins)), 1e-8)
    return (v - 0.5 * (mins + maxs)) * scale


def compute_tangent_frame(normals: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Deterministic orthonormal tangent frame `(t1, t2)` per vertex normal."""
    vn = np.asarray(normals, dtype=np.float64)
    vn = vn / np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-8)
    ref = np.zeros_like(vn)
    mz = np.abs(vn[:, 2]) < 0.9
    ref[mz, 2] = 1.0
    ref[~mz, 0] = 1.0
    t1 = np.cross(ref, vn)
    t1 /= np.maximum(np.linalg.norm(t1, axis=1, keepdims=True), 1e-8)
    t2 = np.cross(vn, t1)
    t2 /= np.maximum(np.linalg.norm(t2, axis=1, keepdims=True), 1e-8)
    return t1, t2


def extract_artist_targets(
    verts: np.ndarray,
    faces: Sequence[Sequence[int]],
    crease_deg: float = 32.0,
) -> dict[str, np.ndarray]:
    """Extract self-supervised 4-RoSy, density, hard-edge, and loop cues from a quad/poly mesh."""
    v = np.asarray(verts, dtype=np.float64)
    n_v = len(v)
    vn = np.zeros_like(v)
    face_normals = np.zeros((len(faces), 3), dtype=np.float64)
    edge_faces: dict[tuple[int, int], list[int]] = {}

    for fi, f in enumerate(faces):
        p0, p1, p2 = v[f[0]], v[f[1]], v[f[2]]
        fn = np.cross(p1 - p0, p2 - p0)
        if len(f) >= 4:
            fn = fn + np.cross(v[f[2]] - p0, v[f[3]] - p0)
        nlen = float(np.linalg.norm(fn))
        face_normals[fi] = fn / max(nlen, 1e-8)
        for vi in f:
            vn[vi] += fn
        nf = len(f)
        for k in range(nf):
            a, b = int(f[k]), int(f[(k + 1) % nf])
            ek = (a, b) if a < b else (b, a)
            edge_faces.setdefault(ek, []).append(fi)

    vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-8)
    t1, t2 = compute_tangent_frame(vn)

    el_sum = np.zeros(n_v, dtype=np.float64)
    el_cnt = np.zeros(n_v, dtype=np.float64)
    rosy_acc = np.zeros(n_v, dtype=np.complex128)
    is_bnd = np.zeros(n_v, dtype=np.float64)
    v_sharp = np.zeros(n_v, dtype=np.float64)

    for (a, b), flist in edge_faces.items():
        dvec = v[b] - v[a]
        d = float(np.linalg.norm(dvec))
        if d < 1e-8:
            continue
        el_sum[a] += d
        el_cnt[a] += 1.0
        el_sum[b] += d
        el_cnt[b] += 1.0

        for idx, evec in ((a, dvec), (b, -dvec)):
            ang = math.atan2(float(np.dot(evec, t2[idx])), float(np.dot(evec, t1[idx])))
            rosy_acc[idx] += complex(math.cos(4.0 * ang), math.sin(4.0 * ang))

        if len(flist) == 1:
            is_bnd[a] = 1.0
            is_bnd[b] = 1.0
        elif len(flist) >= 2:
            dot_n = float(np.clip(np.dot(face_normals[flist[0]], face_normals[flist[1]]), -1.0, 1.0))
            ang_deg = math.degrees(math.acos(dot_n))
            if ang_deg > crease_deg:
                sh = min(1.0, (ang_deg - (crease_deg - 7.0)) / 45.0)
                v_sharp[a] = max(v_sharp[a], sh)
                v_sharp[b] = max(v_sharp[b], sh)

    mean_el = el_sum / np.maximum(1.0, el_cnt)
    inv_el = 1.0 / np.maximum(1e-5, mean_el)
    p5, p95 = np.percentile(inv_el, [5.0, 95.0])
    density = np.clip((inv_el - p5) / max(1e-6, p95 - p5), 0.0, 1.0)

    mag = np.abs(rosy_acc)
    gt_rosy = np.stack(
        [
            np.where(mag > 1e-8, rosy_acc.real / np.maximum(mag, 1e-8), 1.0),
            np.where(mag > 1e-8, rosy_acc.imag / np.maximum(mag, 1e-8), 0.0),
        ],
        axis=1,
    )
    loop_cue = np.maximum(is_bnd, np.maximum(0.85 * v_sharp, (density > 0.56).astype(np.float64)))
    return {
        "vn": vn,
        "gt_rosy": gt_rosy,
        "gt_density": density,
        "gt_hard_edge": v_sharp,
        "gt_loop_cue": loop_cue,
        "is_boundary": is_bnd,
    }


def normal_aware_knn_indices(
    xyz: np.ndarray,
    normals: np.ndarray,
    k: int = 16,
    normal_lambda: float = 0.35,
    candidate_k: int | None = None,
) -> np.ndarray:
    """Find k nearest neighbors using `||dx|| + normal_lambda * (1 - n_i . n_j)` to isolate thin shells."""
    n = len(xyz)
    k_eff = min(k, max(1, n - 1))
    cand = min(n, max(k_eff * 3, candidate_k or k_eff * 3) + 1)
    tree = cKDTree(xyz)
    dists, nn = tree.query(xyz, k=cand)
    ndot = np.clip(np.einsum("nd,nkd->nk", normals, normals[nn]), -1.0, 1.0)
    d_eff = dists + normal_lambda * (1.0 - ndot)
    # Exclude self (column 0 if matching index, or mask equal indices)
    self_mask = nn == np.arange(n)[:, None]
    d_eff = np.where(self_mask, 1e9, d_eff)
    order = np.argsort(d_eff, axis=1)[:, :k_eff]
    return np.take_along_axis(nn, order, axis=1)


def compute_normal_aware_curvature(
    xyz: np.ndarray,
    normals: np.ndarray,
    k: int = 16,
    ndot_gate: float = 0.15,
) -> tuple[np.ndarray, np.ndarray]:
    """Estimate normal-gated scalar curvature proxy and geometric 4-RoSy direction."""
    t1, t2 = compute_tangent_frame(normals)
    nn_idx = normal_aware_knn_indices(xyz, normals, k=k, normal_lambda=0.35)

    dx = xyz[nn_idx] - xyz[:, None, :]
    dn = normals[nn_idx] - normals[:, None, :]
    ndot = np.einsum("nd,nkd->nk", normals, normals[nn_idx])
    same_side = np.clip((ndot - ndot_gate) / max(1e-6, 1.0 - ndot_gate), 0.0, 1.0)

    u = np.einsum("nkd,nd->nk", dx, t1)
    w = np.einsum("nkd,nd->nk", dx, t2)
    du = np.einsum("nkd,nd->nk", dn, t1)
    dw = np.einsum("nkd,nd->nk", dn, t2)

    r2 = np.sum(dx * dx, axis=2) + 1e-6
    bend = same_side * np.abs(u * du + w * dw) / r2
    alpha = np.arctan2(w, u)
    c4 = np.sum(bend * np.cos(4.0 * alpha), axis=1)
    s4 = np.sum(bend * np.sin(4.0 * alpha), axis=1)
    mag = np.hypot(c4, s4)
    curv_rosy = np.stack(
        [
            np.where(mag > 1e-8, c4 / np.maximum(mag, 1e-8), 1.0),
            np.where(mag > 1e-8, s4 / np.maximum(mag, 1e-8), 0.0),
        ],
        axis=1,
    )
    denom_w = np.maximum(same_side.sum(axis=1), 1.0)
    curv_mag = np.sum(same_side * np.sqrt(np.sum(dn * dn, axis=2)) / np.sqrt(r2), axis=1) / denom_w
    p5, p95 = np.percentile(curv_mag, [5.0, 95.0])
    curv_proxy = np.clip((curv_mag - p5) / max(1e-6, p95 - p5), 0.0, 1.0)
    return curv_proxy, curv_rosy


def sample_surface_biased(
    verts: np.ndarray,
    faces: Sequence[Sequence[int]],
    targets: dict[str, np.ndarray],
    n_samples: int = 4096,
    sharp_ratio: float = 0.25,
    seed: int = 42,
) -> dict[str, np.ndarray]:
    """Sample surface points with area-uniform + sharp-edge/boundary importance weighting."""
    rng = np.random.default_rng(seed)
    v = np.asarray(verts, dtype=np.float64)
    tris = []
    for f in faces:
        if len(f) == 4:
            tris.append([f[0], f[1], f[2]])
            tris.append([f[0], f[2], f[3]])
        else:
            tris.append([f[0], f[1], f[2]])
    tris_arr = np.asarray(tris, dtype=np.int64)
    p0, p1, p2 = v[tris_arr[:, 0]], v[tris_arr[:, 1]], v[tris_arr[:, 2]]
    areas = 0.5 * np.linalg.norm(np.cross(p1 - p0, p2 - p0), axis=1)
    p_area = areas / np.maximum(areas.sum(), 1e-12)

    tri_edge = np.maximum(
        targets["gt_hard_edge"][tris_arr].max(axis=1),
        targets["is_boundary"][tris_arr].max(axis=1),
    )
    bias_w = areas * (0.1 + 3.0 * tri_edge)
    p_bias = bias_w / np.maximum(bias_w.sum(), 1e-12)

    n_sharp = int(round(sharp_ratio * n_samples))
    n_unif = n_samples - n_sharp
    tri_choice = np.concatenate(
        [
            rng.choice(len(tris_arr), size=n_unif, replace=True, p=p_area),
            rng.choice(len(tris_arr), size=n_sharp, replace=True, p=p_bias),
        ]
    )
    rng.shuffle(tri_choice)

    r1 = np.sqrt(rng.random(n_samples))
    r2 = rng.random(n_samples)
    w0 = (1.0 - r1)[:, None]
    w1 = (r1 * (1.0 - r2))[:, None]
    w2 = (r1 * r2)[:, None]

    i0, i1, i2 = tris_arr[tri_choice, 0], tris_arr[tri_choice, 1], tris_arr[tri_choice, 2]
    s_xyz = w0 * v[i0] + w1 * v[i1] + w2 * v[i2]
    s_vn = w0 * targets["vn"][i0] + w1 * targets["vn"][i1] + w2 * targets["vn"][i2]
    s_vn /= np.maximum(np.linalg.norm(s_vn, axis=1, keepdims=True), 1e-8)

    s_rosy = w0 * targets["gt_rosy"][i0] + w1 * targets["gt_rosy"][i1] + w2 * targets["gt_rosy"][i2]
    s_rosy /= np.maximum(np.linalg.norm(s_rosy, axis=1, keepdims=True), 1e-8)

    ws = np.stack([w0[:, 0], w1[:, 0], w2[:, 0]], axis=1)
    best_c = np.argmax(ws, axis=1)
    cid = np.where(best_c == 0, i0, np.where(best_c == 1, i1, i2))

    s_dens = (
        w0[:, 0] * targets["gt_density"][i0]
        + w1[:, 0] * targets["gt_density"][i1]
        + w2[:, 0] * targets["gt_density"][i2]
    )
    s_hard = targets["gt_hard_edge"][cid]
    s_loop = targets["gt_loop_cue"][cid]
    s_bnd = targets["is_boundary"][cid]

    curv_proxy, curv_rosy = compute_normal_aware_curvature(s_xyz, s_vn, k=16)
    return {
        "xyz": s_xyz.astype(np.float32),
        "normals": s_vn.astype(np.float32),
        "gt_rosy": s_rosy.astype(np.float32),
        "gt_density": s_dens.astype(np.float32),
        "gt_hard_edge": s_hard.astype(np.float32),
        "gt_loop_cue": s_loop.astype(np.float32),
        "dihedral_sharp": s_hard.astype(np.float32),
        "is_boundary": s_bnd.astype(np.float32),
        "curv_proxy": curv_proxy.astype(np.float32),
        "curv_rosy": curv_rosy.astype(np.float32),
    }


def build_point_features(
    xyz: np.ndarray,
    normals: np.ndarray,
    curv_proxy: np.ndarray,
    dihedral_sharp: np.ndarray,
    is_boundary: np.ndarray,
) -> np.ndarray:
    """Assemble 12-channel per-point feature tensor `[x,y,z,|x|,nx,ny,nz,curv,sharp,bnd,r_xy,z]`."""
    ax = np.abs(xyz[..., 0:1])
    r_xy = np.linalg.norm(xyz[..., :2], axis=-1, keepdims=True)
    z_rel = xyz[..., 2:3]
    return np.concatenate(
        [
            xyz,
            ax,
            normals,
            curv_proxy[..., None],
            dihedral_sharp[..., None],
            is_boundary[..., None],
            r_xy,
            z_rel,
        ],
        axis=-1,
    ).astype(np.float32)


def rosy_to_tangent_dirs(rosy_2d: np.ndarray, normals: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Decode `(cos 4θ, sin 4θ)` vectors back into 3D unit tangent directions + confidence weights."""
    t1, t2 = compute_tangent_frame(normals)
    r = np.asarray(rosy_2d, dtype=np.float64)
    mag = np.linalg.norm(r, axis=1)
    theta = 0.25 * np.arctan2(r[:, 1], r[:, 0])
    dirs = np.cos(theta)[:, None] * t1 + np.sin(theta)[:, None] * t2
    dirs /= np.maximum(np.linalg.norm(dirs, axis=1, keepdims=True), 1e-8)
    conf = np.clip(0.35 + 0.65 * mag, 0.25, 1.0)
    return dirs, conf


def write_cross_field(path: str | Path, dirs: np.ndarray, weights: np.ndarray) -> Path:
    """Write `dx dy dz weight` lines for OpenClare `--cross-field`."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{d[0]:.6f} {d[1]:.6f} {d[2]:.6f} {float(w):.5f}" for d, w in zip(dirs, weights)]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def read_cross_field(path: str | Path) -> tuple[np.ndarray, np.ndarray]:
    """Read `dx dy dz weight` lines back into `(dirs, weights)` arrays."""
    dirs, weights = [], []
    for ln in Path(path).read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        dx, dy, dz, w = [float(x) for x in s.split()[:4]]
        dirs.append([dx, dy, dz])
        weights.append(w)
    return np.asarray(dirs, dtype=np.float64), np.asarray(weights, dtype=np.float64)


def write_density(path: str | Path, density: np.ndarray) -> Path:
    """Write normalized `[0, 1]` density weights one per line for OpenClare `--density`."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    d = np.clip(np.asarray(density, dtype=np.float64), 0.0, 1.0)
    p.write_text("\n".join(f"{float(x):.5f}" for x in d) + "\n", encoding="utf-8")
    return p


def write_guide_curves(
    path: str | Path,
    curves: Sequence[np.ndarray],
    closed: bool = True,
    sharp: bool = False,
    free: bool = True,
) -> Path:
    """Write guide polylines in OpenClare `--curves` format."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    chunks = []
    for pts in curves:
        lines = [f"{pt[0]:.6f} {pt[1]:.6f} {pt[2]:.6f}" for pt in pts]
        if closed:
            lines.append("closed")
        if sharp:
            lines.append("sharp")
        if free:
            lines.append("free")
        chunks.append("\n".join(lines))
    p.write_text("\n\n".join(chunks) + ("\n" if chunks else ""), encoding="utf-8")
    return p
