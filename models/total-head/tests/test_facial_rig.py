"""Pure numerical unit tests for Stage 4 Facial Rigging and Track 2B v2.2 adaptive QuadWild helpers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head.retopo.quad_remesh import compute_adaptive_scale_fact  # noqa: E402
from total_head.rig import detect_facial_landmarks, compute_rig_bones_and_weights  # noqa: E402


def _make_canonical_face_point_mesh(snouted: bool = False):
    """Build pure numerical vertex/tri arrays on an ellipsoid surface for landmark & weight math checks (no rendering)."""
    u = np.linspace(0.0, np.pi, 18)
    v = np.linspace(0.0, 2.0 * np.pi, 28, endpoint=False)
    uu, vv = np.meshgrid(u, v, indexing="ij")
    sx = 0.70 * np.sin(uu) * np.cos(vv)
    sy = (1.15 if snouted else 0.70) * np.sin(uu) * np.sin(vv)
    sz = (0.70 if snouted else 0.94) * np.cos(uu)
    pts = np.stack([sx, sy, sz], axis=-1).reshape(-1, 3).astype(np.float32)

    n_u, n_v = len(u), len(v)
    tris = []
    for i in range(n_u - 1):
        for j in range(n_v):
            jn = (j + 1) % n_v
            a = i * n_v + j
            b = (i + 1) * n_v + j
            c = (i + 1) * n_v + jn
            d = i * n_v + jn
            tris.append([a, b, c])
            tris.append([a, c, d])
    skin_f = np.asarray(tris, dtype=np.int32)
    skin_fp = np.zeros((len(skin_f),), dtype=np.uint8)

    if not snouted:
        # Add Eye_L (+X) and Eye_R (-X) small triangle clusters purely as vertex/face arrays
        eye_v = np.array(
            [
                [0.24, -0.35, 0.25], [0.34, -0.35, 0.25], [0.29, -0.45, 0.25], [0.29, -0.35, 0.35],
                [-0.24, -0.35, 0.25], [-0.34, -0.35, 0.25], [-0.29, -0.45, 0.25], [-0.29, -0.35, 0.35],
            ],
            dtype=np.float32,
        )
        b = len(pts)
        pts = np.concatenate([pts, eye_v], axis=0)
        ef = np.array(
            [
                [b + 0, b + 1, b + 2], [b + 0, b + 2, b + 3],
                [b + 4, b + 5, b + 6], [b + 4, b + 6, b + 7],
            ],
            dtype=np.int32,
        )
        skin_f = np.concatenate([skin_f, ef], axis=0)
        skin_fp = np.concatenate([skin_fp, np.array([1, 1, 2, 2], dtype=np.uint8)], axis=0)
    else:
        # Add tall lateral ear vertices (+X and -X) protruding above cranium midline
        ear_v = np.array(
            [
                [0.32, 0.15, 0.78], [0.46, 0.15, 0.78], [0.39, 0.15, 0.98],
                [-0.32, 0.15, 0.78], [-0.46, 0.15, 0.78], [-0.39, 0.15, 0.98],
            ] * 8,
            dtype=np.float32,
        )
        b = len(pts)
        pts = np.concatenate([pts, ear_v], axis=0)
        ef = np.array([[b + i * 3, b + i * 3 + 1, b + i * 3 + 2] for i in range(16)], dtype=np.int32)
        skin_f = np.concatenate([skin_f, ef], axis=0)
        skin_fp = np.concatenate([skin_fp, np.zeros((len(ef),), dtype=np.uint8)], axis=0)

    return pts, skin_f, skin_fp


class TestFacialRig(unittest.TestCase):
    def test_landmarks_vertical_order_and_symmetry(self) -> None:
        v, f, fp = _make_canonical_face_point_mesh(snouted=False)
        lm = detect_facial_landmarks(v, f, fp)
        self.assertFalse(lm["is_snouted"])
        self.assertGreater(lm["head_top"][2], lm["eye_l"][2])
        self.assertGreater(lm["eye_l"][2], lm["nose_tip"][2])
        self.assertGreater(lm["nose_tip"][2], lm["mouth_center"][2])
        self.assertGreater(lm["mouth_center"][2], lm["chin_tip"][2])
        self.assertAlmostEqual(lm["eye_l"][0], -lm["eye_r"][0], places=4)
        self.assertAlmostEqual(lm["mouth_l"][0], -lm["mouth_r"][0], places=4)

    def test_skinning_partition_of_unity_top4_and_conditional_ears(self) -> None:
        # Humanoid weights
        v, f, fp = _make_canonical_face_point_mesh(snouted=False)
        lm = detect_facial_landmarks(v, f, fp)
        rig = compute_rig_bones_and_weights(v, f, fp, lm)
        bnames = rig["bone_names"]
        self.assertNotIn("Ear_L", bnames)
        jaw_idx = bnames.index("Jaw")
        eye_l_idx = bnames.index("Eye_L")

        for pname, w in rig["part_weights"].items():
            row_sums = w.sum(axis=1)
            self.assertLess(float(np.max(np.abs(row_sums - 1.0))), 1e-5, msg=pname)
            nnz = (w > 1e-6).sum(axis=1)
            self.assertLessEqual(int(nnz.max()), 4, msg=pname)

        # Eye_L weight must be 1.0 on Eye_L bone
        self.assertTrue(np.allclose(rig["part_weights"]["Eye_L"][:, eye_l_idx], 1.0))

        # Jaw must have zero bleed onto upper face (z > eye_l.z)
        skin_v = v[rig["part_vertex_indices"]["Skin"]]
        upper = skin_v[:, 2] > lm["eye_l"][2]
        self.assertEqual(float(rig["part_weights"]["Skin"][upper, jaw_idx].max()), 0.0)

        # Snouted animal head with protruding ears emits Ear_L and Ear_R
        vs, fs, fps = _make_canonical_face_point_mesh(snouted=True)
        lms = detect_facial_landmarks(vs, fs, fps)
        self.assertTrue(lms["is_snouted"])
        self.assertTrue(lms["has_top_ears"])
        rigs = compute_rig_bones_and_weights(vs, fs, fps, lms)
        self.assertIn("Ear_L", rigs["bone_names"])
        self.assertIn("Ear_R", rigs["bone_names"])

    def test_adaptive_quadwild_scale_calibration(self) -> None:
        # Too few faces (1015 vs 2400) -> smaller scaleFact for finer quads
        sf_finer = compute_adaptive_scale_fact(2.8, 1015, 2400)
        self.assertLess(sf_finer, 2.8)
        self.assertGreater(sf_finer, 1.0)
        # Too many faces (5200 vs 2400) -> larger scaleFact for coarser quads
        sf_coarser = compute_adaptive_scale_fact(2.0, 5200, 2400)
        self.assertGreater(sf_coarser, 2.0)
        self.assertLessEqual(sf_coarser, 9.0)


if __name__ == "__main__":
    unittest.main()
