"""Contract and geometry invariant unit tests for M5 Smear-Free Constructive Packet (total.head.constructive_m5/1)."""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head import contracts as c  # noqa: E402


def test_validate_constructive_m5_packet_roundtrip() -> None:
    k_eye = 3
    k_brow = 2
    n_p = 256
    meta = {
        "schema": c.CONSTRUCTIVE_M5_SCHEMA_V1,
        "run_id": "m5_unit_test",
        "sample_id": "triclops_3mode_test",
        "image_sha256": "a" * 64,
        "mouth_enabled": False,
        "num_eyes": k_eye,
        "num_brows": k_brow,
        "eye_modes": list(c.CONSTRUCTIVE_EYE_MODES),
        "camera": {
            "camera_to_canonical_4x4": np.eye(4, dtype=np.float32).tolist(),
            "projection_gl_4x4": np.eye(4, dtype=np.float32).tolist(),
            "image_hw": [256, 256],
        },
    }
    nrm = np.tile(np.array([[0.0, -1.0, 0.0]], dtype=np.float32), (n_p, 1))
    arrays = {
        "cranium_pts_3d": np.random.uniform(-0.6, 0.6, size=(n_p, 3)).astype(np.float32),
        "cranium_normals_3d": nrm,
        "cranium_weights": np.ones((n_p,), dtype=np.float32),
        "neck_ring_3d": np.zeros((16, 3), dtype=np.float32),
        "skin_albedo_rgb": np.array([0.92, 0.80, 0.76], dtype=np.float32),
        "eye_mode_id": np.array([0, 1, 2], dtype=np.int32),
        "eye_rot_rad": np.array([0.0, 0.0, 1.5707964], dtype=np.float32),
        "eye_aperture_upper_2d": np.full((k_eye, 32, 2), 0.5, dtype=np.float32),
        "eye_aperture_lower_2d": np.full((k_eye, 32, 2), 0.5, dtype=np.float32),
        "eye_lash_outer_2d": np.full((k_eye, 32, 2), 0.52, dtype=np.float32),
        "eye_iris_ellipse_2d": np.tile(np.array([[0.5, 0.5, 0.04, 0.05]], dtype=np.float32), (k_eye, 1)),
        "eye_pupil_params": np.tile(np.array([[0.38, 0.45, 0.0]], dtype=np.float32), (k_eye, 1)),
        "eye_palette_rgb": np.full((k_eye, 4, 3), 0.5, dtype=np.float32),
        "eye_rgba_atlas": np.full((k_eye, 128, 128, 4), 255, dtype=np.uint8),
        "eye_uv_box_2d": np.tile(np.array([[0.4, 0.4, 0.6, 0.6]], dtype=np.float32), (k_eye, 1)),
        "brow_centerline_2d": np.full((k_brow, 24, 2), 0.4, dtype=np.float32),
        "brow_halfwidth_2d": np.full((k_brow, 24), 0.012, dtype=np.float32),
        "brow_color_rgb": np.full((k_brow, 3), 0.25, dtype=np.float32),
        "brow_amodal_completed": np.array([0, 1], dtype=np.uint8),
    }
    c.validate_constructive_m5_packet(meta, arrays)


if __name__ == "__main__":
    test_validate_constructive_m5_packet_roundtrip()
    print("TEST_M5_PERCEPTION_CONTRACT_OK")
