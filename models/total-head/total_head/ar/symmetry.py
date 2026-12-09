"""Half-head symmetry extraction and exact centerline-seam mirroring for TotalHead-AR."""

from __future__ import annotations

from typing import Tuple

import numpy as np


def extract_half_head(
    verts: np.ndarray,
    faces: np.ndarray,
    face_parts: np.ndarray,
    seam_tol: float = 0.004,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Extract canonical left half-head (X >= 0) with centerline seam vertices snapped to X = 0.

    Args:
        verts: (V, 3) float32 in canonical [-1, 1]^3 Blender coords (+Z up, -Y front, +X left).
        faces: (F, 4) int32 (-1 padded on triangles).
        face_parts: (F,) uint8 part IDs.
        seam_tol: Snap threshold around X = 0.
    Returns:
        (half_verts, half_faces, half_parts) compacted cleanly.
    """
    verts = np.asarray(verts, dtype=np.float32)
    faces = np.asarray(faces, dtype=np.int32)
    face_parts = np.asarray(face_parts, dtype=np.uint8)

    keep_indices = []
    for fi, f in enumerate(faces):
        valid = [int(v) for v in f if v >= 0]
        if len(valid) < 3:
            continue
        cx = float(verts[valid, 0].mean())
        if cx >= -1e-4:
            keep_indices.append(fi)

    if not keep_indices:
        return (
            np.zeros((0, 3), dtype=np.float32),
            np.zeros((0, 4), dtype=np.int32),
            np.zeros((0,), dtype=np.uint8),
        )

    sub_faces = faces[keep_indices]
    sub_parts = face_parts[keep_indices]
    used = np.unique(sub_faces[sub_faces >= 0])
    remap = np.full(len(verts), -1, dtype=np.int32)
    remap[used] = np.arange(len(used), dtype=np.int32)

    half_v = verts[used].copy()
    # Snap near-centerline vertices strictly onto X = 0 and clamp kept half vertices >= 0
    seam_m = np.abs(half_v[:, 0]) <= seam_tol
    half_v[seam_m, 0] = 0.0
    half_v[:, 0] = np.maximum(half_v[:, 0], 0.0)

    # Filter out any face that became degenerate after seam snapping
    clean_faces = []
    clean_parts = []
    for f, fp in zip(sub_faces, sub_parts):
        mapped = [int(remap[v]) if v >= 0 else -1 for v in f]
        valid = [v for v in mapped if v >= 0]
        if len(set(valid)) < 3:
            continue
        if len(valid) == 3:
            clean_faces.append([valid[0], valid[1], valid[2], -1])
        else:
            # Remove consecutive duplicates if a tiny quad collapsed to a triangle
            dedup = []
            for v in valid[:4]:
                if not dedup or dedup[-1] != v:
                    dedup.append(v)
            if len(dedup) > 1 and dedup[0] == dedup[-1]:
                dedup.pop()
            if len(dedup) < 3 or len(set(dedup)) < 3:
                continue
            if len(dedup) == 3:
                clean_faces.append([dedup[0], dedup[1], dedup[2], -1])
            else:
                clean_faces.append(dedup[:4])
        clean_parts.append(int(fp))

    if not clean_faces:
        return (
            np.zeros((0, 3), dtype=np.float32),
            np.zeros((0, 4), dtype=np.int32),
            np.zeros((0,), dtype=np.uint8),
        )

    return half_v.astype(np.float32), np.asarray(clean_faces, dtype=np.int32), np.asarray(clean_parts, dtype=np.uint8)


def mirror_half_to_full(
    verts_half: np.ndarray,
    faces_half: np.ndarray,
    face_parts_half: np.ndarray,
    seam_tol: float = 0.004,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Mirror canonical left half-head (X >= 0) across X = 0, welding seam vertices & swapping L/R eye parts."""
    v_h = np.asarray(verts_half, dtype=np.float32).copy()
    f_h = np.asarray(faces_half, dtype=np.int32)
    p_h = np.asarray(face_parts_half, dtype=np.uint8)

    if len(v_h) == 0 or len(f_h) == 0:
        return v_h, f_h, p_h

    seam_mask = np.abs(v_h[:, 0]) <= seam_tol
    v_h[seam_mask, 0] = 0.0
    v_h[:, 0] = np.maximum(v_h[:, 0], 0.0)

    out_verts = [v.copy() for v in v_h]
    mirror_idx = np.empty(len(v_h), dtype=np.int32)
    for i in range(len(v_h)):
        if seam_mask[i]:
            mirror_idx[i] = i
        else:
            mirror_idx[i] = len(out_verts)
            mv = v_h[i].copy()
            mv[0] = -mv[0]
            out_verts.append(mv)

    out_faces = [f.tolist() for f in f_h]
    out_parts = [int(p) for p in p_h]

    for f, fp in zip(f_h, p_h):
        valid = [int(v) for v in f if v >= 0]
        # Reverse winding so outward surface normals are preserved after X reflection
        m_valid = [int(mirror_idx[v]) for v in reversed(valid)]
        if len(set(m_valid)) < 3:
            continue
        if len(m_valid) == 3:
            out_faces.append([m_valid[0], m_valid[1], m_valid[2], -1])
        else:
            out_faces.append(m_valid[:4])
        # Swap eye_left (1) <-> eye_right (2)
        if int(fp) == 1:
            out_parts.append(2)
        elif int(fp) == 2:
            out_parts.append(1)
        else:
            out_parts.append(int(fp))

    return (
        np.asarray(out_verts, dtype=np.float32),
        np.asarray(out_faces, dtype=np.int32),
        np.asarray(out_parts, dtype=np.uint8),
    )
