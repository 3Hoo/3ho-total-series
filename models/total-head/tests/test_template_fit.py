"""Unit tests for Phase 1 stiffness-weighted multi-part non-rigid template fitting (pure numerical)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head.retopo.template_fit import (  # noqa: E402
    build_uniform_laplacian,
    classify_skin_stiffness_zones,
    extend_bottom_neck_loops,
    fit_multipart_archetype_to_target,
)


def _make_grid_patch_quad(nx: int, nz: int, x_lim=(-0.8, 0.8), z_lim=(-0.8, 0.8), y_fn=None):
    xs = np.linspace(x_lim[0], x_lim[1], nx, dtype=np.float32)
    zs = np.linspace(z_lim[0], z_lim[1], nz, dtype=np.float32)
    gx, gz = np.meshgrid(xs, zs, indexing="xy")
    if y_fn is None:
        gy = -0.7 * np.sqrt(np.maximum(1.0 - 0.35 * gx**2 - 0.35 * gz**2, 0.05))
    else:
        gy = y_fn(gx, gz)
    verts = np.stack([gx, gy.astype(np.float32), gz], axis=-1).reshape(-1, 3)
    faces = []
    for r in range(nz - 1):
        for c in range(nx - 1):
            i0 = r * nx + c
            i1 = i0 + 1
            i2 = i0 + nx + 1
            i3 = i0 + nx
            faces.append([i0, i1, i2, i3])
    return verts.astype(np.float32), np.asarray(faces, dtype=np.int32)


def _make_synthetic_multipart_head():
    # Closed cylindrical/spherical necked skin tube + recessed eye pockets + eyes + brow + oral
    n_phi, n_z = 24, 13
    phis = np.linspace(0.0, 2.0 * np.pi, n_phi, endpoint=False, dtype=np.float32)
    zs = np.linspace(-0.8, 0.8, n_z, dtype=np.float32)
    skin_v = []
    for z in zs:
        r = 0.72 * np.sqrt(max(1.0 - 0.65 * (z / 0.85) ** 2, 0.22))
        for ph in phis:
            x = r * np.sin(ph)
            y = r * np.cos(ph)
            # Carve shallow orbital & oral cavities on front (-Y: cos(ph) < 0)
            if abs(abs(x) - 0.28) < 0.14 and 0.08 < z < 0.34 and y < -0.2:
                y += 0.16
            if abs(x) < 0.16 and -0.45 < z < -0.25 and y < -0.2:
                y += 0.14
            skin_v.append([x, y, z])
    skin_v = np.asarray(skin_v, dtype=np.float32)
    skin_f = []
    for r in range(n_z - 1):
        for c in range(n_phi):
            c_nxt = (c + 1) % n_phi
            i0 = r * n_phi + c
            i1 = r * n_phi + c_nxt
            i2 = (r + 1) * n_phi + c_nxt
            i3 = (r + 1) * n_phi + c
            skin_f.append([i0, i1, i2, i3])
    skin_f = np.asarray(skin_f, dtype=np.int32)

    eyel_v, eyel_f = _make_grid_patch_quad(4, 4, (0.18, 0.36), (0.12, 0.28), lambda x, z: np.full_like(x, -0.58))
    eyer_v, eyer_f = _make_grid_patch_quad(4, 4, (-0.36, -0.18), (0.12, 0.28), lambda x, z: np.full_like(x, -0.58))
    brow_v, brow_f = _make_grid_patch_quad(6, 3, (-0.38, 0.38), (0.34, 0.42), lambda x, z: np.full_like(x, -0.66))
    oral_v, oral_f = _make_grid_patch_quad(4, 4, (-0.12, 0.12), (-0.42, -0.28), lambda x, z: np.full_like(x, -0.54))

    verts_list = [skin_v, eyel_v, eyer_v, brow_v, oral_v]
    faces_list = [skin_f, eyel_f, eyer_f, brow_f, oral_f]
    fp_list = []
    v_off = 0
    shifted_faces = []
    for pid, (vv, ff) in enumerate(zip(verts_list, faces_list)):
        shifted_faces.append(ff + v_off)
        fp_list.append(np.full(len(ff), pid, dtype=np.uint8))
        v_off += len(vv)

    verts = np.concatenate(verts_list, axis=0).astype(np.float32)
    faces = np.concatenate(shifted_faces, axis=0).astype(np.int32)
    face_parts = np.concatenate(fp_list, axis=0).astype(np.uint8)
    deltas = np.zeros((10, len(verts), 3), dtype=np.float32)
    deltas[2, :len(skin_v), 2] = -0.02  # simple synthetic jaw_open delta
    return {"vertices": verts, "faces": faces, "face_parts": face_parts, "expr_deltas": deltas}


class TestTemplateFit(unittest.TestCase):
    def test_uniform_laplacian_row_sums_and_neck_extension(self) -> None:
        base = _make_synthetic_multipart_head()
        n_v = len(base["vertices"])
        lap = build_uniform_laplacian(n_v, base["faces"])
        ones = np.ones((n_v, 1), dtype=np.float64)
        self.assertLess(float(np.abs(lap @ ones).max()), 1e-12)

        ext = extend_bottom_neck_loops(base, n_rings=3, ring_step=0.08)
        self.assertGreater(len(ext["vertices"]), len(base["vertices"]))
        self.assertGreater(len(ext["faces"]), len(base["faces"]))
        self.assertLess(float(ext["vertices"][:, 2].min()), float(base["vertices"][:, 2].min()) - 0.18)
        self.assertTrue(bool((ext["faces"][len(base["faces"]):, 3] >= 0).all()))

    def test_stiffness_zones_protect_inner_cavities(self) -> None:
        base = _make_synthetic_multipart_head()
        v, f, fp = base["vertices"], base["faces"], base["face_parts"]
        skin_f = f[fp == 0]
        skin_idx = np.unique(skin_f[skin_f >= 0])
        rm = np.full(len(v), -1, dtype=np.int32)
        rm[skin_idx] = np.arange(len(skin_idx))
        skin_v = v[skin_idx]
        skin_f_loc = rm[skin_f]
        eyel_v = v[np.unique(f[fp == 1])]
        eyer_v = v[np.unique(f[fp == 2])]
        oral_v = v[np.unique(f[fp == 4])]

        w_data, w_lap, zone_ids = classify_skin_stiffness_zones(skin_v, skin_f_loc, eyel_v, eyer_v, oral_v)
        self.assertTrue(bool((zone_ids == 2).any()), "Expected protected cavity vertices around eyes/mouth")
        self.assertTrue(bool((zone_ids == 0).any()), "Expected outer skin vertices")
        self.assertTrue(np.allclose(w_data[zone_ids == 2], 0.0))
        self.assertTrue(bool((w_lap[zone_ids == 2] >= 2.0).all()))
        self.assertTrue(np.allclose(w_data[zone_ids == 0], 1.0))

    def test_fit_multipart_archetype_to_target_convergence_and_gaze(self) -> None:
        base = _make_synthetic_multipart_head()
        # Construct an anisotropically stretched outer shell target
        tgt_v = base["vertices"][:312].copy()
        tgt_v[:, 0] *= 1.15
        tgt_v[:, 1] *= 0.92
        tgt_v[:, 2] *= 1.08
        tgt_f = base["faces"][base["face_parts"] == 0].copy()

        res = fit_multipart_archetype_to_target(base, tgt_v, tgt_f, n_iters=4)
        m = res["metrics"]
        self.assertEqual(m["quad_ratio"], 1.0)
        self.assertEqual(m["non_manifold_edges"], 0)
        self.assertLess(m["outer_chamfer_l1"], 0.08)
        self.assertGreater(m["channel_max_disp"]["look_left"], 0.01)
        self.assertGreater(m["channel_max_disp"]["look_right"], 0.01)
        self.assertAlmostEqual(
            m["channel_max_disp"]["look_left"],
            m["channel_max_disp"]["look_right"],
            delta=0.015,
        )

        # Verify Brow_Lash sits outward relative to fitted Skin (-Y front)
        fv = res["vertices"]
        ff = res["faces"]
        ffp = res["face_parts"]
        brow_pts = fv[np.unique(ff[ffp == 3])]
        skin_pts = fv[np.unique(ff[ffp == 0])]
        # Brow min Y should stay at least as far front (-Y) as nearest brow-region skin
        brow_band_skin = skin_pts[(skin_pts[:, 2] > brow_pts[:, 2].min() - 0.08) & (skin_pts[:, 2] < brow_pts[:, 2].max() + 0.08) & (skin_pts[:, 1] < 0)]
        self.assertLessEqual(float(brow_pts[:, 1].mean()), float(brow_band_skin[:, 1].min()) + 0.02)


if __name__ == "__main__":
    unittest.main()
