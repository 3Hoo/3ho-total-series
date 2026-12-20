"""Unit tests for deterministic ring-typed local topology operators."""

from __future__ import annotations

import math

import numpy as np
import trimesh

from total_retopo import (
    MeshSurface,
    audit_quad_mesh,
    build_density_step,
    build_hinge_cd_loop,
    build_muzzle_tube,
    build_orifice_concentric,
    build_socket_port,
    project_oriented_ring,
)


def _make_bent_tube_surface() -> MeshSurface:
    """Create a smooth synthetic bent tube surface for isolated unit testing."""
    thetas = np.linspace(0.0, 2.0 * math.pi, 32, endpoint=False)
    s_vals = np.linspace(-0.35, 0.35, 36)
    verts = []
    for s in s_vals:
        cx = 0.25 * s
        cy = 0.14 * (1.0 - 4.0 * s * s)
        cz = 0.9 * s
        for th in thetas:
            r = 0.16 + 0.015 * math.cos(3.0 * s)
            verts.append([cx + r * math.cos(th), cy + r * math.sin(th), cz])
    faces = []
    n_c = len(thetas)
    for r in range(len(s_vals) - 1):
        for j in range(n_c):
            jn = (j + 1) % n_c
            a, b = r * n_c + j, r * n_c + jn
            c, d = (r + 1) * n_c + jn, (r + 1) * n_c + j
            faces.append([a, b, c])
            faces.append([a, c, d])
    return MeshSurface(trimesh.Trimesh(vertices=np.asarray(verts), faces=np.asarray(faces), process=False))


def _make_tapered_snout_surface() -> MeshSurface:
    """Create a smooth closed-tip protruding snout mesh along -Y."""
    thetas = np.linspace(0.0, 2.0 * math.pi, 32, endpoint=False)
    s_vals = np.linspace(0.0, 1.0, 28)
    verts = []
    for s in s_vals:
        y = -0.6 * s
        cz = -0.05 * s * s
        rad_x = 0.30 * (1.0 - 0.58 * s) * max(0.06, math.sqrt(max(0.0, 1.0 - (s**6))))
        rad_z = 0.24 * (1.0 - 0.52 * s) * max(0.06, math.sqrt(max(0.0, 1.0 - (s**6))))
        for th in thetas:
            verts.append([rad_x * math.sin(th), y, cz + rad_z * math.cos(th)])
    faces = []
    n_c = len(thetas)
    for r in range(len(s_vals) - 1):
        for j in range(n_c):
            jn = (j + 1) % n_c
            a, b = r * n_c + j, r * n_c + jn
            c, d = (r + 1) * n_c + jn, (r + 1) * n_c + j
            faces.append([a, b, c])
            faces.append([a, c, d])
    # Seal snout tip at s=1.0
    tip_idx = len(verts)
    verts.append([0.0, -0.605, -0.05])
    base = (len(s_vals) - 1) * n_c
    for j in range(n_c):
        jn = (j + 1) % n_c
        faces.append([base + j, base + jn, tip_idx])
    return MeshSurface(trimesh.Trimesh(vertices=np.asarray(verts), faces=np.asarray(faces), process=True))


def test_hinge_cd_loop_combinatorial_invariants() -> None:
    surf = _make_bent_tube_surface()
    verts, quads, roles, info = build_hinge_cd_loop(
        surf,
        proximal=(-0.05, 0.08, -0.22),
        joint=(0.0, 0.14, 0.0),
        distal=(0.05, 0.08, 0.22),
        extensor_hint=(0.0, 1.0, 0.0),
        n_circ=18,
        c_insets=1,
        extensor_half_cols=2,
        flexor_half_cols=1,
        collapse_flexor=True,
    )
    audit = audit_quad_mesh(verts, quads, surf)
    assert info["operator"] == "hinge_cd_loop"
    assert audit["quad_pct"] == 100.0
    assert audit["non_manifold_edges"] == 0
    assert audit["winding_conflicts"] == 0
    assert audit["valence"]["v3"] == 8
    assert audit["valence"]["v5"] == 8
    assert audit["valence"]["v6+"] == 0
    assert len(roles) == len(quads)


def test_project_oriented_ring_and_orifice_oblique() -> None:
    surf = MeshSurface(trimesh.creation.icosphere(subdivisions=3, radius=1.0))
    n_dir = np.array([0.75, -0.60, 0.27])
    n_dir /= np.linalg.norm(n_dir)
    ring_pts = project_oriented_ring(
        surf,
        center=n_dir * 0.98,
        normal_dir=n_dir,
        up_hint=(0.0, 0.0, 1.0),
        rx=0.22,
        rz=0.14,
        n_pts=16,
    )
    verts, quads, _, _ = build_orifice_concentric(surf, ring_pts, n_rings=2, step_h=0.07, fill_cap=True)
    audit = audit_quad_mesh(verts, quads, surf)
    assert audit["quad_pct"] == 100.0
    assert audit["non_manifold_edges"] == 0
    assert audit["winding_conflicts"] == 0
    assert audit["valence"] == {"v3": 4, "v4": audit["valence"]["v4"], "v5": 0, "v6+": 0}

    # Open hole mode keeps innermost ring open
    _, quads_open, _, info_open = build_orifice_concentric(surf, ring_pts, n_rings=2, step_h=0.07, open_hole=True)
    audit_open = audit_quad_mesh(verts[: len(ring_pts) * 3], quads_open)
    assert info_open["open_hole"] is True
    assert audit_open["non_manifold_edges"] == 0
    assert audit_open["winding_conflicts"] == 0
    assert sorted(audit_open["boundary_loops"]) == [16, 16]


def test_density_step_hides_poles_from_avoid_dir() -> None:
    surf = _make_bent_tube_surface()
    th_hi = np.linspace(0.0, 2.0 * math.pi, 24, endpoint=False)
    th_lo = np.linspace(0.0, 2.0 * math.pi, 16, endpoint=False)
    hi_pts = np.column_stack([0.16 * np.cos(th_hi), 0.12 + 0.16 * np.sin(th_hi), np.full(24, 0.10)])
    lo_pts = np.column_stack([0.16 * np.cos(th_lo), 0.12 + 0.16 * np.sin(th_lo), np.full(16, -0.10)])
    verts, quads, _, info = build_density_step(surf, hi_pts, lo_pts, avoid_dir=(0.0, -1.0, 0.0))
    audit = audit_quad_mesh(verts, quads, surf)
    assert info["diamonds"] == 4
    assert audit["quad_pct"] == 100.0
    assert audit["non_manifold_edges"] == 0
    assert audit["winding_conflicts"] == 0
    assert audit["valence"]["v6+"] == 0
    assert audit["valence"]["v3"] == 8 and audit["valence"]["v5"] == 8
    # Front (-Y) stays pole-free
    assert all(p[1] > 0.05 for p in audit["poles_v3"] + audit["poles_v5"])


def test_socket_port_exact_count_and_winding() -> None:
    surf = _make_bent_tube_surface()
    th = np.linspace(0.0, 2.0 * math.pi, 16, endpoint=False)
    ring = np.column_stack([0.16 * np.cos(th), 0.10 + 0.16 * np.sin(th), np.full(16, 0.12)])
    verts, quads, _, info = build_socket_port(surf, ring, n_rings=2, step_h=0.04, inward_axis=(0.0, 0.0, -1.0))
    audit = audit_quad_mesh(verts, quads)
    assert info["N"] == 16
    assert audit["quad_pct"] == 100.0
    assert audit["non_manifold_edges"] == 0
    assert audit["winding_conflicts"] == 0
    assert audit["boundary_loops"] == [16, 16]
    # Check outward radial normals relative to tube center (0, 0.10, z)
    q0 = verts[quads[0]]
    n0 = np.cross(q0[1] - q0[0], q0[2] - q0[0])
    r0 = q0.mean(axis=0) - np.array([0.0, 0.10, q0[:, 2].mean()])
    assert float(np.dot(n0, r0)) > 0.0


def test_muzzle_tube_snout_with_cap_and_jaw_hinge() -> None:
    surf = _make_tapered_snout_surface()
    verts, quads, _, info = build_muzzle_tube(
        surf,
        skull_base=(0.0, -0.05, 0.0),
        mid_muzzle=(0.0, -0.32, -0.015),
        snout_tip=(0.0, -0.60, -0.05),
        up_hint=(0.0, 0.0, 1.0),
        n_circ=20,
        n_rings=6,
        cap_tip=True,
        jaw_hinge=True,
    )
    audit = audit_quad_mesh(verts, quads, surf)
    assert info["operator"] == "muzzle_tube"
    assert audit["quad_pct"] == 100.0
    assert audit["non_manifold_edges"] == 0
    assert audit["winding_conflicts"] == 0
    assert audit["valence"]["v6+"] == 0
    assert audit["boundary_loops"] == [20]
