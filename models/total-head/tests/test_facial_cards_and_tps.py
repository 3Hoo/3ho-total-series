"""Unit tests for C-HairDeck facial ribbon cards, 3D TPS warp, and Skin debris cleanup (pure numerical)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head.retopo.facial_cards import build_ribbon_card_from_3d_curve  # noqa: E402
from total_head.retopo.template_fit import strip_floating_skin_debris, tps_warp_3d  # noqa: E402


class TestFacialCardsAndTPS(unittest.TestCase):
    def test_build_ribbon_card_from_3d_curve(self) -> None:
        x = np.linspace(0.10, 0.45, 9, dtype=np.float32)
        y = -0.70 + 0.18 * (x - 0.10) ** 2
        z = 0.25 + 0.08 * np.sin(np.pi * (x - 0.10) / 0.35)
        pts = np.column_stack([x, y, z]).astype(np.float32)
        nrms = np.tile([0.0, -1.0, 0.0], (9, 1)).astype(np.float32)
        hws = np.full(9, 0.03, dtype=np.float32)

        card = build_ribbon_card_from_3d_curve(pts, nrms, hws, normal_offset=0.01, n_along=14, n_across=2, taper_ends=True)
        v = card["vertices"]
        f = card["faces"]
        uv = card["uv"]

        self.assertEqual(f.shape[1], 4)
        self.assertEqual(len(f), (14 - 1) * 2)
        self.assertGreater(float(v[:, 1].min()), -0.72)
        self.assertLess(float(v[:, 1].max()), -0.66)
        self.assertTrue(bool((uv >= 0.0).all() and (uv <= 1.0).all()))

        # Check manifold edges (no >2 faces per edge)
        ec = {}
        for poly in f:
            for i in range(4):
                a, b = int(poly[i]), int(poly[(i + 1) % 4])
                e = (a, b) if a < b else (b, a)
                ec[e] = ec.get(e, 0) + 1
        self.assertEqual(sum(1 for c in ec.values() if c > 2), 0)

        # Midpoint cross-section span should be wider than end cross-section span
        stride = 3
        end_span = float(np.linalg.norm(v[stride - 1] - v[0]))
        mid_i = 7 * stride
        mid_span = float(np.linalg.norm(v[mid_i + stride - 1] - v[mid_i]))
        self.assertGreater(mid_span, end_span * 1.5)

    def test_tps_warp_3d_interpolation(self) -> None:
        src = np.array(
            [
                [-1.0, 0.0, 0.0],
                [1.0, 0.0, 0.0],
                [0.0, -1.0, 0.0],
                [0.0, 1.0, 0.0],
                [0.0, 0.0, -1.0],
                [0.0, 0.0, 1.0],
                [0.5, 0.5, 0.5],
                [-0.5, -0.5, -0.5],
            ],
            dtype=np.float32,
        )
        dst = src.copy()
        dst[:, 0] *= 1.35
        dst[:, 2] += 0.15 * dst[:, 0] ** 2
        warped_ctrl = tps_warp_3d(src, dst, src, reg=1e-6)
        self.assertLess(float(np.abs(warped_ctrl - dst).max()), 1e-3)

        q = np.array([[0.25, -0.25, 0.10]], dtype=np.float32)
        wq = tps_warp_3d(src, dst, q, reg=1e-6)
        self.assertEqual(wq.shape, (1, 3))
        self.assertGreater(float(wq[0, 0]), 0.25)

    def test_strip_floating_skin_debris(self) -> None:
        # Build main Skin grid (6x6 = 36 verts), tiny Skin debris (4 verts), and Eye grid (4x4 = 16 verts)
        def grid(nx, nz, off_z):
            xs, zs = np.meshgrid(np.linspace(-0.5, 0.5, nx), np.linspace(-0.5 + off_z, 0.5 + off_z, nz))
            vv = np.column_stack([xs.ravel(), np.zeros(nx * nz), zs.ravel()]).astype(np.float32)
            ff = []
            for r in range(nz - 1):
                for c in range(nx - 1):
                    i0 = r * nx + c
                    ff.append([i0, i0 + 1, i0 + nx + 1, i0 + nx])
            return vv, np.asarray(ff, dtype=np.int32)

        v0, f0 = grid(6, 6, 0.0)
        vd, fd = grid(2, 2, 2.0)  # tiny 4-vert debris Skin quad
        ve, fe = grid(4, 4, -2.0)

        verts = np.concatenate([v0, vd, ve], axis=0)
        faces = np.concatenate([f0, fd + len(v0), fe + len(v0) + len(vd)], axis=0)
        fp = np.concatenate(
            [np.zeros(len(f0), dtype=np.uint8), np.zeros(len(fd), dtype=np.uint8), np.ones(len(fe), dtype=np.uint8)]
        )
        uv = np.zeros((len(verts), 2), dtype=np.float32)
        deltas = np.zeros((10, len(verts), 3), dtype=np.float32)

        cleaned = strip_floating_skin_debris(
            {"vertices": verts, "faces": faces, "face_parts": fp, "uv": uv, "expr_deltas": deltas},
            min_comp_verts=20,
        )
        self.assertEqual(len(cleaned["faces"]), len(f0) + len(fe))
        self.assertEqual(int((cleaned["face_parts"] == 0).sum()), len(f0))
        self.assertEqual(int((cleaned["face_parts"] == 1).sum()), len(fe))


if __name__ == "__main__":
    unittest.main()
