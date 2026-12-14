"""Generate HairDeck-style parametric quad ribbon cards for eyebrows and eyelashes from 3D curves."""

from __future__ import annotations

from typing import Dict, List

import numpy as np
from scipy.spatial import cKDTree


def _resample_curve_3d(pts: np.ndarray, nrms: np.ndarray, hws: np.ndarray, n_along: int):
    diffs = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(diffs)])
    s /= max(float(s[-1]), 1e-6)
    t_new = np.linspace(0.0, 1.0, n_along)
    p_out = np.column_stack([np.interp(t_new, s, pts[:, c]) for c in range(3)]).astype(np.float32)
    n_out = np.column_stack([np.interp(t_new, s, nrms[:, c]) for c in range(3)]).astype(np.float32)
    n_out /= np.maximum(np.linalg.norm(n_out, axis=1, keepdims=True), 1e-6)
    w_out = np.interp(t_new, s, hws).astype(np.float32)
    return p_out, n_out, w_out


def build_ribbon_card_from_3d_curve(
    pts_3d: np.ndarray,
    nrms_3d: np.ndarray,
    half_widths: np.ndarray,
    normal_offset: float = 0.006,
    n_along: int = 16,
    n_across: int = 2,
    taper_ends: bool = True,
    flare_outer: float = 0.0,
) -> Dict[str, np.ndarray]:
    """Generate a 100% pure-quad, manifold ribbon card along a 3D facial curve with tapered anime tips."""
    p, n, w = _resample_curve_3d(
        np.asarray(pts_3d, dtype=np.float32),
        np.asarray(nrms_3d, dtype=np.float32),
        np.asarray(half_widths, dtype=np.float32),
        n_along=n_along,
    )

    tangents = np.zeros_like(p)
    tangents[1:-1] = p[2:] - p[:-2]
    tangents[0] = p[1] - p[0]
    tangents[-1] = p[-1] - p[-2]
    tangents /= np.maximum(np.linalg.norm(tangents, axis=1, keepdims=True), 1e-6)

    # Bitangent spans across the ribbon height in surface tangent plane (N x T)
    bitan = np.cross(n, tangents)
    bitan /= np.maximum(np.linalg.norm(bitan, axis=1, keepdims=True), 1e-6)

    s_u = np.linspace(0.0, 1.0, n_along, dtype=np.float32)
    taper = np.power(np.maximum(np.sin(np.pi * s_u), 0.08), 0.60).astype(np.float32) if taper_ends else np.ones(n_along, dtype=np.float32)
    eff_hw = w * taper

    # Slight anime outer wing flare on upper eyelashes if requested
    flare_n = np.power(s_u, 2.2) * np.float32(flare_outer)
    center = p + n * (np.float32(normal_offset) + flare_n)[:, None]

    v_steps = np.linspace(-1.0, 1.0, n_across + 1, dtype=np.float32)
    verts = []
    uvs = []
    for i in range(n_along):
        for j, vs in enumerate(v_steps):
            pt = center[i] + bitan[i] * (eff_hw[i] * vs)
            verts.append(pt)
            uvs.append([float(s_u[i]), float(j / max(n_across, 1))])

    stride = n_across + 1
    faces = []
    for i in range(n_along - 1):
        for j in range(n_across):
            v00 = i * stride + j
            v10 = (i + 1) * stride + j
            v11 = (i + 1) * stride + (j + 1)
            v01 = i * stride + (j + 1)
            faces.append([v00, v10, v11, v01])

    return {
        "vertices": np.asarray(verts, dtype=np.float32),
        "faces": np.asarray(faces, dtype=np.int32),
        "uv": np.asarray(uvs, dtype=np.float32),
    }


def _merge_cards(cards: List[Dict[str, np.ndarray]]) -> Dict[str, np.ndarray]:
    vs, fs, uvs = [], [], []
    v_off = 0
    for c in cards:
        vs.append(c["vertices"])
        fs.append(c["faces"] + v_off)
        uvs.append(c["uv"])
        v_off += len(c["vertices"])
    return {
        "vertices": np.concatenate(vs, axis=0).astype(np.float32),
        "faces": np.concatenate(fs, axis=0).astype(np.int32),
        "uv": np.concatenate(uvs, axis=0).astype(np.float32),
    }


def _transfer_skin_deltas_knn(query_pts: np.ndarray, skin_verts: np.ndarray, skin_deltas: np.ndarray, k: int = 6) -> np.ndarray:
    if len(query_pts) == 0 or len(skin_verts) == 0:
        return np.zeros((skin_deltas.shape[0], len(query_pts), 3), dtype=np.float32)
    tree = cKDTree(skin_verts)
    kk = min(k, len(skin_verts))
    dists, idxs = tree.query(query_pts, k=kk)
    if kk == 1:
        dists, idxs = dists[:, None], idxs[:, None]
    w = 1.0 / np.maximum(dists, 1e-4) ** 2
    w /= np.maximum(w.sum(axis=1, keepdims=True), 1e-8)
    # skin_deltas: (C, N_skin, 3)
    return np.einsum("cnkd,nk->cnd", skin_deltas[:, idxs, :], w).astype(np.float32)


def generate_facial_cards_from_contours(
    contours_3d: Dict,
    skin_verts_fitted: np.ndarray,
    skin_deltas_fitted: np.ndarray,
) -> Dict[str, Dict[str, np.ndarray]]:
    """Build parametric anime Eyebrow and Eyelash quad card meshes + blink/brow_up deltas."""
    c3 = contours_3d["curves_3d"]
    n3 = contours_3d["nrms_3d"]
    hw = contours_3d["half_widths_3d"]

    brow_cards = [
        build_ribbon_card_from_3d_curve(c3[f"brow_{s}"], n3[f"brow_{s}"], hw[f"brow_{s}"], normal_offset=0.008, n_along=14, n_across=2, taper_ends=True)
        for s in ("l", "r")
    ]
    lash_cards = []
    for s in ("l", "r"):
        lash_cards.append(
            build_ribbon_card_from_3d_curve(
                c3[f"upper_lash_{s}"], n3[f"upper_lash_{s}"], hw[f"upper_lash_{s}"] * 1.15,
                normal_offset=0.006, n_along=16, n_across=2, taper_ends=True, flare_outer=0.012,
            )
        )
        lash_cards.append(
            build_ribbon_card_from_3d_curve(
                c3[f"lower_lash_{s}"], n3[f"lower_lash_{s}"], hw[f"lower_lash_{s}"] * 0.85,
                normal_offset=0.005, n_along=12, n_across=1, taper_ends=True, flare_outer=0.0,
            )
        )

    brow_m = _merge_cards(brow_cards)
    lash_m = _merge_cards(lash_cards)

    # Zero out gaze channels (6..9) on skin reference before transfer so eyebrows/lashes never rotate with eyeballs
    skin_d_clean = skin_deltas_fitted.copy()
    skin_d_clean[6:] = 0.0
    brow_m["expr_deltas"] = _transfer_skin_deltas_knn(brow_m["vertices"], skin_verts_fitted, skin_d_clean, k=6)
    lash_m["expr_deltas"] = _transfer_skin_deltas_knn(lash_m["vertices"], skin_verts_fitted, skin_d_clean, k=6)

    return {"eyebrow": brow_m, "eyelash": lash_m}
