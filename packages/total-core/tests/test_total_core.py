"""Unit and integration tests for shared `total_core` primitives on real audited assets."""

from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pytest
import trimesh

import total_core
from total_core.geometry import (
    HighPolySurface,
    audit_manifold_topology,
    build_crease_bevel_strips,
    build_step_up_socket_collar,
    clean_quad_topology,
    extract_dihedral_crease_chains,
    extract_dihedral_creases,
    extract_single_exterior_shell,
)
from total_core.port_quad import DEFAULT_CLI, solve_port_locked_quads
from total_core.sockets import (
    CANONICAL_NECK_SOCKET_16V,
    CANONICAL_SCALE_M_PER_UNIT,
    NECK_SOCKET_VERTEX_COUNT,
    ScalpSocketSpec,
    SocketSpec,
    canonical_frame_dict,
    measure_socket_drift_mm,
    validate_license_gate,
)
from total_core.uv_unwrap import pack_uv_charts, polygon_signed_area_2d, unwrap_mesh_lscm_uv

REPO_ROOT = Path(__file__).resolve().parents[3]
CORE_PKG = Path(__file__).resolve().parents[1] / "total_core"
STYLEB_PACKET = REPO_ROOT / "models/total-head/runs/m6_stage1_packets/styleb_anime_v3/packet.npz"
BARRAMUNDI_GLB = Path(r"D:\3ho-blender-extensions-refs\auto-retopo-bench\barramundi\fish.glb")


def _load_glb_mesh(path: Path) -> tuple[np.ndarray, np.ndarray]:
    scene = trimesh.load(path, force="scene")
    meshes = list(scene.geometry.values()) if isinstance(scene, trimesh.Scene) else [scene]
    combined = trimesh.util.concatenate(meshes)
    return np.asarray(combined.vertices, dtype=np.float64), np.asarray(combined.faces, dtype=np.int32)


def test_zero_master_ast_audit_across_total_core():
    py_files = sorted(CORE_PKG.glob("*.py"))
    assert len(py_files) >= 5
    forbidden = ("masters", "mint_v1", "masters_v1", "akane", "ict_globe")
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert all(tok not in alias.name.lower() for tok in forbidden)
            elif isinstance(node, ast.ImportFrom):
                mod = (node.module or "").lower()
                assert all(tok not in mod for tok in forbidden)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value.lower()
                assert all(tok not in val for tok in forbidden), f"{path.name}: {node.value!r}"


def test_canonical_sockets_and_license_gate():
    assert total_core.NECK_SOCKET_VERTEX_COUNT == NECK_SOCKET_VERTEX_COUNT == 16
    frame = canonical_frame_dict(scale_m_per_unit=0.12)
    assert frame["up"] == "+Z" and frame["front"] == "-Y" and frame["left"] == "+X"

    ring = np.zeros((16, 3), dtype=np.float64)
    ring[:, 0] = np.cos(np.linspace(0, 2 * np.pi, 16, endpoint=False))
    ring[:, 1] = np.sin(np.linspace(0, 2 * np.pi, 16, endpoint=False))
    spec = SocketSpec(
        name="neck_16v",
        kind="ring",
        owner="TotalBody",
        mate="TotalHead.Skin",
        coords_xyz=ring,
        vertex_indices=np.arange(16, dtype=np.int32),
    )
    manifest = spec.to_manifest()
    assert manifest["vertex_count"] == 16
    assert measure_socket_drift_mm(ring, ring + 1.0e-5, scale_m_per_unit=1.0) < 0.02

    validate_license_gate("CC0-1.0")
    validate_license_gate("MIT")
    validate_license_gate("SAM-License")
    validate_license_gate("Meta-DINOv3-License")
    for bad in ("Hunyuan3D", "NoAI", "CC-BY-NC-4.0", "AGPL-3.0"):
        with pytest.raises(ValueError):
            validate_license_gate(bad)

    assert CANONICAL_NECK_SOCKET_16V.shape == (16, 3)
    assert np.all(np.isfinite(CANONICAL_NECK_SOCKET_16V))
    assert float(CANONICAL_SCALE_M_PER_UNIT) > 0.05
    # Verify X-symmetry of the canonical 16-vertex neck collar
    assert abs(float(CANONICAL_NECK_SOCKET_16V[:, 0].mean())) < 1.0e-3
    scalp = ScalpSocketSpec(
        center_xyz=np.array([0.0, 0.0, 0.12]),
        radii_xyz=np.array([0.52, 0.78, 0.85]),
        hairline_ring_xyz=np.zeros((24, 3), dtype=np.float64),
    )
    sm = scalp.to_manifest()
    assert sm["owner"] == "TotalHead.Skin" and sm["mate"] == "TotalHead.Hair"
    assert sm["hairline_ring_count"] == 24


def test_step_up_collar_and_crease_bevel_on_stage1_packet():
    assert STYLEB_PACKET.is_file(), f"Missing audited Stage-1 packet: {STYLEB_PACKET}"
    with np.load(STYLEB_PACKET, allow_pickle=False) as d:
        surf = HighPolySurface(d["hp_vertices"], d["hp_triangles"], d["hp_normals"], d["hp_is_eyeball_dome"])
        collar = build_step_up_socket_collar(surf, d["neck_socket_ring_3d"], dz=0.068, mirror_x=True)
        jaw = np.asarray(d["jawline_3d"][:11], dtype=np.float64)

    rep_c = audit_manifold_topology(collar["v"], collar["f"])
    assert rep_c.quad_fraction == 1.0
    assert rep_c.nonmanifold_edges == 0
    assert rep_c.winding_conflicts == 0
    assert rep_c.degenerate_faces == 0
    assert len(collar["outer_port_ids"]) == 32

    bevel = build_crease_bevel_strips(surf, jaw, half_width=0.014, closed=False)
    rep_b = audit_manifold_topology(bevel["v"], bevel["f"])
    assert rep_b.quad_fraction == 1.0
    assert rep_b.nonmanifold_edges == 0
    assert rep_b.winding_conflicts == 0
    assert rep_b.degenerate_faces == 0


def test_port_quad_and_lscm_uv_on_cc0_barramundi_tri_and_quad():
    assert BARRAMUNDI_GLB.is_file(), f"Missing CC0 BarramundiFish asset: {BARRAMUNDI_GLB}"
    assert DEFAULT_CLI.is_file(), f"Missing compiled quadloom.exe at {DEFAULT_CLI}"

    v_tri, f_tri = _load_glb_mesh(BARRAMUNDI_GLB)
    sharp = extract_dihedral_creases(v_tri, f_tri, angle_deg=35.0)
    chains = extract_dihedral_crease_chains(v_tri, f_tri, angle_deg=35.0, min_chain_edges=2)
    assert sharp.ndim == 2 and sharp.shape[1] == 2
    assert isinstance(chains, list)

    uv_tri, stats_tri = unwrap_mesh_lscm_uv(v_tri, f_tri, dihedral_deg=42.0)
    assert uv_tri.shape == (len(f_tri), 3, 2)
    assert stats_tri["face_arity"] == 3
    assert stats_tri["uv_flips"] == 0
    assert stats_tri["overlaps"] == 0
    assert float(polygon_signed_area_2d(uv_tri.astype(np.float64)).min()) > 0.0

    pq = solve_port_locked_quads(
        v_tri,
        f_tri,
        target_quads=900,
        mirror_x=False,
        use_angle=True,
        angle_deg=38.0,
        smoothing=16,
    )
    v_q, f_q, _, _ = clean_quad_topology(pq.vertices, pq.quads)
    rep_q = audit_manifold_topology(v_q, f_q)
    assert rep_q.quad_fraction == 1.0
    assert rep_q.nonmanifold_edges == 0
    assert rep_q.winding_conflicts == 0
    assert rep_q.degenerate_faces == 0

    uv_q, stats_q = unwrap_mesh_lscm_uv(v_q, f_q, dihedral_deg=42.0)
    assert uv_q.shape == (len(f_q), 4, 2)
    assert stats_q["face_arity"] == 4
    assert stats_q["uv_flips"] == 0
    assert stats_q["overlaps"] == 0


def test_meshlib_license_guard_and_mixed_arity_uv_rejection():
    with pytest.raises(PermissionError):
        extract_single_exterior_shell(
            np.zeros((3, 3), dtype=np.float64),
            np.array([[0, 1, 2]], dtype=np.int32),
            backend="meshlib",
            allow_meshlib=False,
        )
    with pytest.raises(PermissionError):
        extract_single_exterior_shell(
            np.zeros((3, 3), dtype=np.float64),
            np.array([[0, 1, 2]], dtype=np.int32),
            backend="meshlib",
            allow_meshlib="false",  # type: ignore[arg-type]
        )

    tri_chart = (np.array([0], dtype=np.int32), np.array([[[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]]), "CONFORMAL")
    quad_chart = (
        np.array([1], dtype=np.int32),
        np.array([[[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]]),
        "CONFORMAL",
    )
    with pytest.raises(ValueError, match="Homogeneous face arity"):
        pack_uv_charts([tri_chart, quad_chart], np.array([0.5, 1.0], dtype=np.float64))
