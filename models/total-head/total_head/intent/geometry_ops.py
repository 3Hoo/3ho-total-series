"""Geometry operators for TotalHead Intent AI: UV-Hilbert ordering, Screened Poisson solver, and UV tangent differentials."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import numpy as np
import torch
from torch import nn


def _xy_to_hilbert_d(n: int, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    rx = np.zeros_like(x, dtype=np.int64)
    ry = np.zeros_like(y, dtype=np.int64)
    d = np.zeros_like(x, dtype=np.int64)
    xx = x.astype(np.int64).copy()
    yy = y.astype(np.int64).copy()
    s = n // 2
    while s > 0:
        rx[:] = (xx & s) > 0
        ry[:] = (yy & s) > 0
        d += s * s * ((3 * rx) ^ ry)
        rot_mask = ry == 0
        flip_mask = rot_mask & (rx == 1)
        xx[flip_mask] = s - 1 - xx[flip_mask]
        yy[flip_mask] = s - 1 - yy[flip_mask]
        tmp = xx[rot_mask].copy()
        xx[rot_mask] = yy[rot_mask]
        yy[rot_mask] = tmp
        s //= 2
    return d


def compute_uv_hilbert_order(
    num_vertices: int,
    faces: np.ndarray,
    uv0: np.ndarray,
    grid_size: int = 1024,
) -> Tuple[np.ndarray, np.ndarray]:
    """Order master vertices along a 1D Hilbert curve over their UV anchors (AtlasField Sec. 3.4)."""
    uv_accum = np.zeros((num_vertices, 2), dtype=np.float64)
    uv_count = np.zeros((num_vertices,), dtype=np.int64)

    faces_i = np.asarray(faces, dtype=np.int64)
    uv_f = np.asarray(uv0, dtype=np.float64)
    for corner in range(4):
        v_idx = faces_i[:, corner]
        valid = v_idx >= 0
        np.add.at(uv_accum, v_idx[valid], uv_f[valid, corner, :])
        np.add.at(uv_count, v_idx[valid], 1)

    denom = np.maximum(uv_count[:, None], 1)
    uv_mean = np.mod(uv_accum / denom, 1.0)
    gx = np.clip((uv_mean[:, 0] * grid_size).astype(np.int64), 0, grid_size - 1)
    gy = np.clip((uv_mean[:, 1] * grid_size).astype(np.int64), 0, grid_size - 1)
    h_idx = _xy_to_hilbert_d(grid_size, gx, gy)
    tie_break = np.arange(num_vertices, dtype=np.int64)
    perm = np.lexsort((tie_break, h_idx)).astype(np.int64)
    inv_perm = np.empty_like(perm)
    inv_perm[perm] = np.arange(num_vertices, dtype=np.int64)
    return perm, inv_perm


def triangulate_quad_faces_with_uv(
    faces: np.ndarray,
    face_slot: np.ndarray,
    uv0: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Split (F, 4) mixed quad/tri table into (T, 3) triangles, (T,) slots, and (T, 3, 2) corner UVs."""
    tris_list = []
    slots_list = []
    uvs_list = []
    for f_idx in range(faces.shape[0]):
        row = faces[f_idx]
        sl = face_slot[f_idx]
        uv_row = uv0[f_idx]
        tris_list.append(row[:3])
        slots_list.append(sl)
        uvs_list.append(uv_row[:3])
        if row[3] >= 0:
            tris_list.append(np.array([row[0], row[2], row[3]], dtype=np.int32))
            slots_list.append(sl)
            uvs_list.append(np.array([uv_row[0], uv_row[2], uv_row[3]], dtype=np.float32))
    return (
        np.asarray(tris_list, dtype=np.int32),
        np.asarray(slots_list, dtype=np.uint8),
        np.asarray(uvs_list, dtype=np.float32),
    )


def extract_undirected_edges(faces: np.ndarray) -> np.ndarray:
    edge_set: set[Tuple[int, int]] = set()
    for row in np.asarray(faces, dtype=np.int64):
        arity = 3 if row[3] < 0 else 4
        for j in range(arity):
            a = int(row[j])
            b = int(row[(j + 1) % arity])
            if a != b:
                edge_set.add((min(a, b), max(a, b)))
    if not edge_set:
        return np.zeros((0, 2), dtype=np.int64)
    return np.asarray(sorted(edge_set), dtype=np.int64)


def derive_vertex_primary_slot(num_vertices: int, faces: np.ndarray, face_slot: np.ndarray) -> np.ndarray:
    counts = np.zeros((num_vertices, 5), dtype=np.int32)
    for c_idx in range(4):
        vid = faces[:, c_idx]
        valid = vid >= 0
        np.add.at(counts, (vid[valid], face_slot[valid]), 1)
    return counts.argmax(axis=1).astype(np.int64)


def _build_cotangent_laplacian(v0: np.ndarray, tris: np.ndarray) -> np.ndarray:
    n = v0.shape[0]
    lap = np.zeros((n, n), dtype=np.float64)
    p0 = v0[tris[:, 0]].astype(np.float64)
    p1 = v0[tris[:, 1]].astype(np.float64)
    p2 = v0[tris[:, 2]].astype(np.float64)

    def _cot(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        cross_norm = np.linalg.norm(np.cross(a, b), axis=-1)
        dot_val = np.sum(a * b, axis=-1)
        return np.clip(dot_val / np.maximum(cross_norm, 1e-8), -20.0, 20.0)

    w2 = 0.5 * np.maximum(_cot(p0 - p2, p1 - p2), 1e-3)
    w0 = 0.5 * np.maximum(_cot(p1 - p0, p2 - p0), 1e-3)
    w1 = 0.5 * np.maximum(_cot(p2 - p1, p0 - p1), 1e-3)

    for i_idx, j_idx, w in ((0, 1, w2), (1, 2, w0), (2, 0, w1)):
        vi = tris[:, i_idx]
        vj = tris[:, j_idx]
        np.add.at(lap, (vi, vj), -w)
        np.add.at(lap, (vj, vi), -w)
        np.add.at(lap, (vi, vi), w)
        np.add.at(lap, (vj, vj), w)
    return lap


@dataclass(frozen=True)
class MasterTopologyCache:
    master_id: str
    topology_sha256: str
    num_vertices: int
    num_faces: int


class MasterGeometryContext(nn.Module):
    """Precomputed float32 Cholesky Screened-Poisson solver, UV tangent Jacobian operator, and Hilbert order."""

    def __init__(
        self,
        master_id: str,
        topology_sha256: str,
        v0: np.ndarray,
        faces: np.ndarray,
        face_slot: np.ndarray,
        uv0: np.ndarray,
        delta0: np.ndarray,
        loops: Optional[Dict[str, np.ndarray]] = None,
        lambda_biharmonic: float = 0.35,
        anchor_weight: float = 1.0,
        neck_extra_anchor: float = 4.0,
    ) -> None:
        super().__init__()
        self.meta = MasterTopologyCache(
            master_id=master_id,
            topology_sha256=topology_sha256,
            num_vertices=int(v0.shape[0]),
            num_faces=int(faces.shape[0]),
        )
        n_verts = int(v0.shape[0])
        tris, tri_slots, tri_uv = triangulate_quad_faces_with_uv(faces, face_slot, uv0)
        edges = extract_undirected_edges(faces)
        vert_slots = derive_vertex_primary_slot(n_verts, faces, face_slot)
        perm, inv_perm = compute_uv_hilbert_order(n_verts, faces, uv0)

        lap = _build_cotangent_laplacian(v0, tris)
        w_diag = np.full((n_verts,), anchor_weight, dtype=np.float64)
        if loops and "neck" in loops and len(loops["neck"]) > 0:
            w_diag[np.asarray(loops["neck"], dtype=np.int64)] += neck_extra_anchor

        # Screened biharmonic SPD system: (W + lambda * L^T L) dv = W * target_anchor + sqrt(lambda) * L^T * diff_coord
        sys_mat = np.diag(w_diag) + float(lambda_biharmonic) * (lap.T @ lap)
        chol = np.linalg.cholesky(sys_mat).astype(np.float32)

        # Precompute 2x2 inverse UV edge matrices for UV tangent partial derivatives (du_x, dv_x) per non-degenerate UV triangle.
        duv1 = (tri_uv[:, 1, :] - tri_uv[:, 0, :]).astype(np.float64)
        duv2 = (tri_uv[:, 2, :] - tri_uv[:, 0, :]).astype(np.float64)
        det = duv1[:, 0] * duv2[:, 1] - duv1[:, 1] * duv2[:, 0]
        uv_valid = np.abs(det) > 1e-8
        inv_duv = np.zeros((tris.shape[0], 2, 2), dtype=np.float32)
        safe_det = np.where(uv_valid, det, 1.0)
        inv_duv[:, 0, 0] = (duv2[:, 1] / safe_det).astype(np.float32)
        inv_duv[:, 0, 1] = (-duv1[:, 1] / safe_det).astype(np.float32)
        inv_duv[:, 1, 0] = (-duv2[:, 0] / safe_det).astype(np.float32)
        inv_duv[:, 1, 1] = (duv1[:, 0] / safe_det).astype(np.float32)
        inv_duv[~uv_valid] = 0.0

        v_nrm = self._compute_vertex_normals_np(v0, tris)

        self.register_buffer("v0", torch.from_numpy(np.asarray(v0, dtype=np.float32)))
        self.register_buffer("v_normals", torch.from_numpy(v_nrm))
        self.register_buffer("delta0", torch.from_numpy(np.asarray(delta0, dtype=np.float32)))
        self.register_buffer("tris", torch.from_numpy(tris.astype(np.int64)))
        self.register_buffer("tri_slots", torch.from_numpy(tri_slots.astype(np.int64)))
        self.register_buffer("edges", torch.from_numpy(edges.astype(np.int64)))
        self.register_buffer("vert_slots", torch.from_numpy(vert_slots.astype(np.int64)))
        self.register_buffer("hilbert_perm", torch.from_numpy(perm))
        self.register_buffer("inv_hilbert_perm", torch.from_numpy(inv_perm))
        self.register_buffer("lap_t", torch.from_numpy(lap.T.astype(np.float32)))
        self.register_buffer("anchor_w", torch.from_numpy(w_diag.astype(np.float32)))
        self.register_buffer("chol_factor", torch.from_numpy(chol))
        self.register_buffer("uv_inv_duv", torch.from_numpy(inv_duv))
        self.register_buffer("uv_tri_valid", torch.from_numpy(uv_valid.astype(np.float32)))
        self.lambda_biharmonic = float(lambda_biharmonic)

        self.loop_indices: Dict[str, torch.Tensor] = {}
        if loops:
            for k, arr in loops.items():
                buf_name = f"loop_{k}"
                t_idx = torch.from_numpy(np.asarray(arr, dtype=np.int64))
                self.register_buffer(buf_name, t_idx)
                self.loop_indices[k] = t_idx

    @staticmethod
    def _compute_vertex_normals_np(v0: np.ndarray, tris: np.ndarray) -> np.ndarray:
        vn = np.zeros_like(v0, dtype=np.float64)
        p0, p1, p2 = v0[tris[:, 0]], v0[tris[:, 1]], v0[tris[:, 2]]
        fn = np.cross(p1 - p0, p2 - p0)
        for c_idx in range(3):
            np.add.at(vn, tris[:, c_idx], fn)
        nrm = np.linalg.norm(vn, axis=-1, keepdims=True)
        vn = np.where(nrm > 1e-8, vn / np.maximum(nrm, 1e-8), np.array([[0.0, -1.0, 0.0]]))
        return vn.astype(np.float32)

    def solve_screened_poisson(
        self,
        anchor_disp: torch.Tensor,
        diff_lap_residual: torch.Tensor,
    ) -> torch.Tensor:
        """Solve (W + lambda L^T L) dv = W * anchor_disp + lambda * L^T * diff_lap_residual in fp32."""
        orig_dtype = anchor_disp.dtype
        anc32 = anchor_disp.float()
        res32 = diff_lap_residual.float()
        w_term = self.anchor_w[None, :, None] * anc32
        l_term = self.lambda_biharmonic * torch.matmul(self.lap_t, res32)
        rhs = w_term + l_term
        solved = torch.cholesky_solve(rhs, self.chol_factor)
        return solved.to(orig_dtype)

    def compute_uv_tangents(self, verts: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Compute (du_x, dv_x, unit_normal) over UV-parameterized triangles (AtlasField Eq. 3)."""
        p0 = verts[:, self.tris[:, 0], :]
        p1 = verts[:, self.tris[:, 1], :]
        p2 = verts[:, self.tris[:, 2], :]
        dp1 = p1 - p0
        dp2 = p2 - p0
        inv = self.uv_inv_duv
        du_x = inv[None, :, 0, 0:1] * dp1 + inv[None, :, 0, 1:2] * dp2
        dv_x = inv[None, :, 1, 0:1] * dp1 + inv[None, :, 1, 1:2] * dp2
        raw_n = torch.cross(dp1, dp2, dim=-1)
        unit_n = raw_n / raw_n.norm(dim=-1, keepdim=True).clamp_min(1e-8)
        return du_x, dv_x, unit_n
