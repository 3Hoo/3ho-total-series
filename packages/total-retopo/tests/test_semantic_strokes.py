"""Unit tests for landmark-driven SemanticStrokeSet generation in total_retopo."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import trimesh

from total_retopo.semantic_strokes import (
    FaceLandmarks,
    HingeJointLandmarks,
    MeshSurface,
    OrthoViewFrame,
    SemanticStroke,
    SemanticStrokeSet,
    TorsoLandmarks,
    _parallel_transport_frame,
    generate_face_strokes,
    generate_hinge_joint_strokes,
    generate_torso_strokes,
    project_uv_landmarks,
)


def _bent_oblique_tube(radius: float = 0.04) -> trimesh.Trimesh:
    """Create a clean closed oblique 3D bent tube simulating an A-pose arm/elbow."""
    n_len = 25
    n_circ = 24
    s_vals = np.linspace(0.0, 1.0, n_len)
    # Tilted 30 deg in +X and bent slightly in +Y at the elbow joint
    c_pts = np.column_stack([
        0.20 + 0.12 * s_vals,
        0.02 - 0.03 * np.abs(s_vals - 0.5) + 0.015,
        1.14 - 0.22 * s_vals,
    ])
    _, t_arr, u_arr, v_arr = _parallel_transport_frame(c_pts[0], c_pts[n_len // 2], c_pts[-1], np.array([0.0, 1.0, 0.0]), n_samples=n_len)

    verts = []
    thetas = np.linspace(0.0, 2.0 * math.pi, n_circ, endpoint=False)
    for i in range(n_len):
        for th in thetas:
            verts.append(c_pts[i] + radius * (math.cos(th) * u_arr[i] + math.sin(th) * v_arr[i]))
    faces = []
    for i in range(n_len - 1):
        for j in range(n_circ):
            a = i * n_circ + j
            b = i * n_circ + (j + 1) % n_circ
            c = (i + 1) * n_circ + (j + 1) % n_circ
            d = (i + 1) * n_circ + j
            faces.append([a, b, c])
            faces.append([a, c, d])
    return trimesh.Trimesh(vertices=np.asarray(verts), faces=np.asarray(faces), process=True)


def test_parallel_transport_frame_orthonormal() -> None:
    c, t, u, v = _parallel_transport_frame(
        np.array([0.21, 0.03, 1.12]),
        np.array([0.25, 0.025, 1.04]),
        np.array([0.30, 0.005, 0.96]),
        np.array([0.0, 1.0, 0.0]),
        n_samples=21,
    )
    assert c.shape == (21, 3)
    for i in range(len(c)):
        assert abs(np.linalg.norm(t[i]) - 1.0) < 1e-6
        assert abs(np.linalg.norm(u[i]) - 1.0) < 1e-6
        assert abs(np.linalg.norm(v[i]) - 1.0) < 1e-6
        assert abs(np.dot(t[i], u[i])) < 1e-6
        assert abs(np.dot(u[i], v[i])) < 1e-6
        assert abs(np.dot(t[i], v[i])) < 1e-6


def test_ortho_uv_projection_and_json_roundtrip(tmp_path: Path) -> None:
    sphere = trimesh.creation.icosphere(subdivisions=3, radius=0.5)
    surf = MeshSurface(sphere)
    frame = OrthoViewFrame(
        center=(0.0, 0.0, 0.0),
        right=(1.0, 0.0, 0.0),
        up=(0.0, 0.0, 1.0),
        forward=(0.0, 1.0, 0.0),
        ortho_scale=1.2,
    )
    pts = project_uv_landmarks(surf, {"center": (0.5, 0.5), "right_up": (0.65, 0.35)}, frame)
    assert abs(pts["center"][0]) < 0.02
    assert pts["center"][1] < -0.45
    assert pts["right_up"][0] > 0.1 and pts["right_up"][2] > 0.1

    s = SemanticStroke(
        name="test_ring",
        role="inner_loop",
        zone="face",
        points=np.array([[0.0, -0.5, 0.0], [0.1, -0.48, 0.1]]),
        normals=np.array([[0.0, -1.0, 0.0], [0.2, -0.98, 0.0]]),
        closed=True,
    )
    ss = SemanticStrokeSet(zone="face", edge_length=0.05, strokes=[s], metadata={"ok": True})
    jpath = tmp_path / "strokes.json"
    ss.to_json(jpath)
    loaded = SemanticStrokeSet.from_json(jpath)
    assert loaded.zone == "face"
    assert len(loaded.strokes) == 1
    assert np.allclose(loaded.strokes[0].points, s.points)


def test_oblique_hinge_joint_strokes_on_synthetic_arm() -> None:
    arm = _bent_oblique_tube(radius=0.038)
    surf = MeshSurface(arm)
    lm = HingeJointLandmarks(
        joint_name="elbow_L",
        proximal=(0.22, 0.025, 1.11),
        joint=(0.26, 0.030, 1.03),
        distal=(0.30, 0.010, 0.95),
        extensor_hint=(0.0, 1.0, 0.0),
    )
    ss = generate_hinge_joint_strokes(surf, lm, edge_length=0.0135)
    names = {st.name for st in ss.strokes}
    assert "elbow_L_ring_prox" in names
    assert "elbow_L_ring_dist" in names
    assert "elbow_L_cap_inner" in names
    assert "elbow_L_cap_cloop" in names
    assert "elbow_L_flexor_crease" in names
    # Verify every stroke point lies close to the oblique tube surface
    for st in ss.strokes:
        assert len(st.points) >= 2
        _, dists, _ = surf.prox.on_surface(st.points)
        assert float(dists.max()) < 0.004


def test_face_and_torso_generation_on_ellipsoid() -> None:
    # Stretched ellipsoid approximating head/torso front surface
    ell = trimesh.creation.icosphere(subdivisions=3, radius=0.8)
    surf = MeshSurface(ell)
    flm = FaceLandmarks(
        eye_inner=(0.12, 0.25),
        eye_outer=(0.36, 0.25),
        eye_upper=(0.24, 0.32),
        eye_lower=(0.24, 0.19),
        brow_peak=(0.24, 0.40),
        nose_bridge=(0.0, 0.22),
        nose_tip=(0.0, 0.0),
        nostril_wing=(0.10, -0.04),
        mouth_center=(0.0, -0.20),
        mouth_corner=(0.18, -0.20),
        upper_lip=(0.0, -0.15),
        lower_lip=(0.0, -0.25),
        chin=(0.0, -0.45),
    )
    fss = generate_face_strokes(surf, flm, edge_length=0.05)
    assert any(st.name == "eye_inner" for st in fss.strokes)
    assert any(st.name == "eye_outer_mirror" for st in fss.strokes)
    assert any(st.name == "nasolabial" for st in fss.strokes)

    tlm = TorsoLandmarks(
        navel=(0.0, 0.0),
        waist_z=0.10,
        waist_half_width=0.18,
        hip_half_width=0.22,
        pelvis_bottom_z=-0.22,
        underbust_z=0.22,
        sternum_top_z=0.45,
        breast_apex=(0.12, 0.32),
        breast_radius_x=0.08,
        breast_radius_z=0.07,
        chest_half_width=0.24,
    )
    tss = generate_torso_strokes(surf, tlm, edge_length=0.03)
    tnames = {st.name for st in tss.strokes}
    assert "navel_inner" in tnames
    assert "breast_inner" in tnames
    assert "breast_outer_mirror" in tnames
