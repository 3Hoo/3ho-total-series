from __future__ import annotations

import numpy as np

from total_head.contracts import (
    STAGE1_HIGHPOLY_M6_SCHEMA_V1,
    validate_stage1_highpoly_m6_packet,
)


def _dummy_valid_m6_packet():
    meta = {
        "schema": STAGE1_HIGHPOLY_M6_SCHEMA_V1,
        "run_id": "test_m6",
        "sample_id": "styleb_v3",
        "image_sha256": "a" * 64,
        "stage1_glb_sha256": "b" * 64,
        "stage1_pipeline": "ph3_2pass->trellis2_mv->cumesh_dc_quad->direct3d_v3_1.1_mv",
        "head_height_m": 0.22,
        "scale_m_per_canon": 0.1155,
        "symmetric_x": True,
    }
    n_v = 2400
    n_f = 4600
    rng = np.random.default_rng(42)
    arrays = {
        "hp_vertices": rng.uniform(-0.8, 0.8, size=(n_v, 3)).astype(np.float32),
        "hp_triangles": rng.integers(0, n_v, size=(n_f, 3), dtype=np.int32),
        "hp_normals": np.tile(np.array([[0.0, -1.0, 0.0]], dtype=np.float32), (n_v, 1)),
        "hp_is_eyeball_dome": np.zeros((n_v,), dtype=np.uint8),
        "eyelid_upper_3d": np.zeros((2, 24, 3), dtype=np.float32),
        "eyelid_lower_3d": np.zeros((2, 24, 3), dtype=np.float32),
        "orbital_outer_3d": np.zeros((2, 32, 3), dtype=np.float32),
        "mouth_upper_3d": np.zeros((21, 3), dtype=np.float32),
        "mouth_lower_3d": np.zeros((21, 3), dtype=np.float32),
        "nose_bridge_3d": np.zeros((16, 3), dtype=np.float32),
        "nose_alar_3d": np.zeros((17, 3), dtype=np.float32),
        "jawline_3d": np.zeros((25, 3), dtype=np.float32),
        "ear_attach_loop_3d": np.zeros((2, 24, 3), dtype=np.float32),
        "ear_helix_3d": np.zeros((2, 24, 3), dtype=np.float32),
        "neck_socket_ring_3d": np.zeros((16, 3), dtype=np.float32),
        "eyeball_center_3d": np.array([[0.30, -0.35, -0.12], [-0.30, -0.35, -0.12]], dtype=np.float32),
        "eyeball_radius": np.array([0.18, 0.18], dtype=np.float32),
        "iris_forward_dir_3d": np.array([[0.0, -1.0, 0.0], [0.0, -1.0, 0.0]], dtype=np.float32),
        "iris_radius": np.array([0.105, 0.105], dtype=np.float32),
        "pupil_radius": np.array([0.045, 0.045], dtype=np.float32),
        "eye_texture_rgba": np.zeros((2, 512, 512, 4), dtype=np.uint8),
        "lash_upper_bezier_3d": np.zeros((2, 32, 3), dtype=np.float32),
        "lash_upper_width": np.full((2, 32), 0.025, dtype=np.float32),
        "lash_upper_normal_3d": np.tile(np.array([[[0.0, -1.0, 0.0]]], dtype=np.float32), (2, 32, 1)),
        "lash_lower_bezier_3d": np.zeros((2, 20, 3), dtype=np.float32),
        "lash_lower_width": np.full((2, 20), 0.010, dtype=np.float32),
        "lash_color_rgb": np.full((2, 3), 0.12, dtype=np.float32),
        "brow_bezier_3d": np.zeros((2, 24, 3), dtype=np.float32),
        "brow_halfwidth": np.full((2, 24), 0.018, dtype=np.float32),
        "brow_normal_3d": np.tile(np.array([[[0.0, -1.0, 0.0]]], dtype=np.float32), (2, 24, 1)),
        "brow_color_rgb": np.full((2, 3), 0.25, dtype=np.float32),
        "ortho_views_rgb": np.zeros((4, 512, 512, 3), dtype=np.uint8),
        "ortho_views_alpha": np.zeros((4, 512, 512), dtype=np.uint8),
        "ortho_bounds_uv": np.array([[-0.75, 0.75, -0.95, 0.95]] * 4, dtype=np.float32),
    }
    return meta, arrays


def test_stage1_highpoly_m6_contract_accepts_valid_packet():
    meta, arrays = _dummy_valid_m6_packet()
    validate_stage1_highpoly_m6_packet(meta, arrays)


def test_stage1_highpoly_m6_contract_rejects_bad_eyeball_radius():
    meta, arrays = _dummy_valid_m6_packet()
    arrays["eyeball_radius"] = np.array([0.001, 0.18], dtype=np.float32)
    try:
        validate_stage1_highpoly_m6_packet(meta, arrays)
    except ValueError as exc:
        assert "eyeball_radius" in str(exc)
    else:
        raise AssertionError("Expected ValueError for invalid eyeball_radius")
