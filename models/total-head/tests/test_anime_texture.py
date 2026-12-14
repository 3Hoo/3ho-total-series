"""Pure numerical unit tests for Stage 5 Hybrid Anime Texturing & Procedural Face SDF."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head.texture import dilate_uv_margins, generate_procedural_face_sdf, rasterize_uv_attributes  # noqa: E402


class TestAnimeTexture(unittest.TestCase):
    def test_rasterize_uv_attributes_and_margin_dilation(self) -> None:
        # Simple 2-triangle quad covering UV [0.2, 0.8]^2 mapped to canonical X in [-0.5, 0.5], Z in [-0.5, 0.5]
        uv_tris = np.array(
            [
                [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8]],
                [[0.2, 0.2], [0.8, 0.8], [0.2, 0.8]],
            ],
            dtype=np.float32,
        )
        pos_tris = np.array(
            [
                [[-0.5, -0.6, -0.5], [0.5, -0.6, -0.5], [0.5, -0.6, 0.5]],
                [[-0.5, -0.6, -0.5], [0.5, -0.6, 0.5], [-0.5, -0.6, 0.5]],
            ],
            dtype=np.float32,
        )
        nrm_tris = np.broadcast_to(np.array([0.0, -1.0, 0.0], dtype=np.float32), pos_tris.shape).copy()

        pos_map, nrm_map, valid = rasterize_uv_attributes(uv_tris, pos_tris, nrm_tris, tex_size=64)
        self.assertGreater(float(valid.mean()), 0.30)
        self.assertLess(float(valid.mean()), 0.45)
        self.assertTrue(np.allclose(nrm_map[valid], np.array([0.0, -1.0, 0.0], dtype=np.float32), atol=1e-4))

        img = np.zeros((64, 64, 3), dtype=np.float32)
        img[valid] = np.array([0.9, 0.7, 0.6], dtype=np.float32)
        dil = dilate_uv_margins(img, valid, radius=6, outer_fill=np.array([0.9, 0.7, 0.6], dtype=np.float32))
        self.assertEqual(dil.shape, (64, 64, 3))
        self.assertGreater(float(dil.min()), 0.55)

    def test_procedural_face_sdf_monotonic_left_right_sweep(self) -> None:
        uv_tris = np.array(
            [
                [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9]],
                [[0.1, 0.1], [0.9, 0.9], [0.1, 0.9]],
            ],
            dtype=np.float32,
        )
        pos_tris = np.array(
            [
                [[-0.6, -0.5, -0.6], [0.6, -0.5, -0.6], [0.6, -0.5, 0.6]],
                [[-0.6, -0.5, -0.6], [0.6, -0.5, 0.6], [-0.6, -0.5, 0.6]],
            ],
            dtype=np.float32,
        )
        nrm_tris = np.broadcast_to(np.array([0.0, -1.0, 0.0], dtype=np.float32), pos_tris.shape).copy()
        pos_map, nrm_map, valid = rasterize_uv_attributes(uv_tris, pos_tris, nrm_tris, tex_size=64)

        sdf = generate_procedural_face_sdf(pos_map, nrm_map, valid, landmarks=None)
        self.assertTrue(bool(np.isfinite(sdf).all()))
        self.assertGreaterEqual(float(sdf.min()), 0.02)
        self.assertLessEqual(float(sdf.max()), 0.98)

        left_half = valid & (pos_map[:, :, 0] > 0.2)
        right_half = valid & (pos_map[:, :, 0] < -0.2)
        self.assertLess(float(sdf[left_half].mean()), float(sdf[right_half].mean()))


if __name__ == "__main__":
    unittest.main()
