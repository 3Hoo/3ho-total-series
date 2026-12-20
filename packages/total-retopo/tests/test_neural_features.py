"""Unit tests for total_retopo.neural feature extraction, thin-shell isolation, and license gates."""

from __future__ import annotations

import numpy as np

from total_retopo.neural.features import (
    compute_normal_aware_curvature,
    extract_artist_targets,
    is_license_allowed,
    normal_aware_knn_indices,
    read_cross_field,
    rosy_to_tangent_dirs,
    write_cross_field,
    write_density,
    write_guide_curves,
)


def _planar_quad_grid(nx: int = 8, ny: int = 8, angle_deg: float = 0.0) -> tuple[np.ndarray, list[list[int]]]:
    xs = np.linspace(-1.0, 1.0, nx + 1)
    ys = np.linspace(-1.0, 1.0, ny + 1)
    rad = np.deg2rad(angle_deg)
    ca, sa = np.cos(rad), np.sin(rad)
    verts = []
    for y in ys:
        for x in xs:
            verts.append([x * ca - y * sa, x * sa + y * ca, 0.0])
    faces = []
    for j in range(ny):
        for i in range(nx):
            a = j * (nx + 1) + i
            faces.append([a, a + 1, a + nx + 2, a + nx + 1])
    return np.asarray(verts, dtype=np.float64), faces


def test_4rosy_90deg_rotational_invariance() -> None:
    v0, f0 = _planar_quad_grid(8, 8, angle_deg=0.0)
    v90, f90 = _planar_quad_grid(8, 8, angle_deg=90.0)
    v45, f45 = _planar_quad_grid(8, 8, angle_deg=45.0)

    t0 = extract_artist_targets(v0, f0)
    t90 = extract_artist_targets(v90, f90)
    t45 = extract_artist_targets(v45, f45)

    # Interior grid vertex (row=4, col=4) -> idx = 4*9 + 4 = 40
    center = 4 * 9 + 4
    dot_0_90 = float(np.dot(t0["gt_rosy"][center], t90["gt_rosy"][center]))
    dot_0_45 = float(np.dot(t0["gt_rosy"][center], t45["gt_rosy"][center]))
    assert dot_0_90 > 0.999, f"90 deg rotation must leave 4-RoSy identical, got dot={dot_0_90}"
    assert dot_0_45 < -0.999, f"45 deg rotation must flip 4-RoSy sign, got dot={dot_0_45}"


def test_normal_aware_knn_isolates_thin_shell_sides() -> None:
    # Build two parallel 6x6 sheets separated by 0.002 along Z with opposite normals (+Z vs -Z)
    xs = np.linspace(-0.5, 0.5, 6)
    ys = np.linspace(-0.5, 0.5, 6)
    front = np.array([[x, y, 0.001] for y in ys for x in xs], dtype=np.float64)
    back = np.array([[x, y, -0.001] for y in ys for x in xs], dtype=np.float64)
    xyz = np.vstack([front, back])
    normals = np.vstack([np.tile([0.0, 0.0, 1.0], (len(front), 1)), np.tile([0.0, 0.0, -1.0], (len(back), 1))])

    nn = normal_aware_knn_indices(xyz, normals, k=8, normal_lambda=0.35, candidate_k=24)
    n_front = len(front)
    # Every neighbor of front vertices must stay strictly on front side (< n_front)
    assert np.all(nn[:n_front] < n_front), "Normal-Aware kNN leaked onto opposite thin-shell face"
    assert np.all(nn[n_front:] >= n_front), "Normal-Aware kNN leaked from back onto front face"

    curv_proxy, curv_rosy = compute_normal_aware_curvature(xyz, normals, k=8)
    assert curv_proxy.shape == (len(xyz),)
    assert curv_rosy.shape == (len(xyz), 2)


def test_openclare_crossfield_and_density_roundtrip(tmp_path) -> None:
    rng = np.random.default_rng(7)
    normals = rng.normal(size=(24, 3))
    normals /= np.linalg.norm(normals, axis=1, keepdims=True)
    rosy = rng.normal(size=(24, 2))
    dirs, weights = rosy_to_tangent_dirs(rosy, normals)

    # Tangent orthogonality check
    dots = np.abs(np.sum(dirs * normals, axis=1))
    assert np.all(dots < 1e-6)
    assert np.all((weights >= 0.25) & (weights <= 1.0))

    cf_path = write_cross_field(tmp_path / "field.txt", dirs, weights)
    r_dirs, r_weights = read_cross_field(cf_path)
    assert np.allclose(dirs, r_dirs, atol=1e-5)
    assert np.allclose(weights, r_weights, atol=1e-5)

    d_path = write_density(tmp_path / "dens.txt", np.linspace(-0.2, 1.3, 10))
    vals = [float(x) for x in d_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert vals[0] == 0.0 and vals[-1] == 1.0 and len(vals) == 10

    c_path = write_guide_curves(tmp_path / "curves.txt", [np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]])])
    txt = c_path.read_text(encoding="utf-8")
    assert "closed" in txt and "free" in txt


def test_commercial_license_allowlist_gate() -> None:
    for ok_lic in ("CC0", "cc0-1.0", "MIT", "Apache-2.0", "BSD-3-Clause", "bsd-2-clause"):
        assert is_license_allowed(ok_lic), f"Expected permissive license '{ok_lic}' to pass"
    for bad_lic in ("CC-BY-NC-SA-4.0", "CC-BY-NC", "NoAI", "AGPL-3.0", "GPL-3.0", "unknown", "", None):
        assert not is_license_allowed(bad_lic), f"Expected restricted license '{bad_lic}' to be rejected"
