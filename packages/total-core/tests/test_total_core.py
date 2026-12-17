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
    build_all_quad_disk_cap,
    build_crease_bevel_strips,
    build_joint_gusset_quad_band,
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
    MIN_RING_SOCKET_VERTICES,
    NECK_SOCKET_VERTEX_COUNT,
    ScalpSocketSpec,
    SocketSpec,
    canonical_frame_dict,
    canonical_neck_socket_ring,
    compute_canonical_normalization,
    measure_socket_drift_mm,
    resample_canonical_socket_ring,
    resolve_neck_socket_from_manifest,
    validate_even_socket_ring,
    validate_license_gate,
)
from total_core.paths import (
    REPO_ROOT,
    SKILLS_DIR,
    resolve_blender_bin,
    resolve_clash_check_py,
    resolve_comfy_dir,
    resolve_refs_dir,
    resolve_review_sheet_py,
    resolve_system_font,
    resolve_total_comfy_dir,
    resolve_ue_root,
    to_repo_relative_posix,
)
from total_core.uv_unwrap import pack_uv_charts, polygon_signed_area_2d, unwrap_mesh_lscm_uv

CORE_PKG = Path(__file__).resolve().parents[1] / "total_core"
STYLEB_PACKET = REPO_ROOT / "research/legacy-models/total-head/runs/m6_stage1_packets/styleb_anime_v3/packet.npz"
BARRAMUNDI_GLB = resolve_refs_dir() / "auto-retopo-bench/barramundi/fish.glb"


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
    validate_license_gate("CC0-1.0", scope="asset_source")
    validate_license_gate("ORIGINAL-COMMERCIAL", scope="asset_source")
    for prod_ok in ("MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "GPL-3.0-CLI-ISOLATED"):
        validate_license_gate(prod_ok, scope="production_core")
    with pytest.raises(ValueError):
        validate_license_gate("SAM-License", scope="asset_source")
    for non_prod in ("CC0-1.0", "ISC", "ORIGINAL-COMMERCIAL", "SAM-License", "Meta-DINOv3-License"):
        with pytest.raises(ValueError):
            validate_license_gate(non_prod, scope="production_core")
    for bad in ("Hunyuan3D", "NoAI", "CC-BY-NC-4.0", "AGPL-3.0"):
        with pytest.raises(ValueError):
            validate_license_gate(bad)

    pts_m = np.array([[-0.3, -0.1, 0.0], [0.3, 0.1, 1.5]], dtype=np.float64)
    norm_meta = compute_canonical_normalization(pts_m)
    frame_m = canonical_frame_dict(scale_m_per_unit=1.0, normalized_bounds=False, normalization=norm_meta)
    assert frame_m["unit_cube_bounds"] == [-1.0, 1.0]
    c_m = np.asarray(frame_m["normalization"]["center_m"], dtype=np.float64)
    h_m = float(frame_m["normalization"]["half_extent_m"])
    pts_canon = (pts_m - c_m[None, :]) / h_m
    assert float(np.max(np.abs(pts_canon))) <= 1.0 + 1.0e-5
    assert np.allclose(pts_canon * h_m + c_m[None, :], pts_m, atol=1.0e-5)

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


def test_variable_even_socket_rings_and_joint_cap_primitives_on_stage1_packet():
    assert MIN_RING_SOCKET_VERTICES == 8
    for bad_n in (6, 7, 15, 17):
        with pytest.raises(ValueError):
            validate_even_socket_ring(np.zeros((bad_n, 3), dtype=np.float64))
        with pytest.raises(ValueError):
            canonical_neck_socket_ring(bad_n)

    assert np.array_equal(canonical_neck_socket_ring(16), CANONICAL_NECK_SOCKET_16V)
    for n in (8, 10, 14, 16, 20, 24):
        ring_n = canonical_neck_socket_ring(n)
        assert ring_n.shape == (n, 3)
        assert abs(float(ring_n[0, 0])) < 1.0e-12
        assert abs(float(ring_n[n // 2, 0])) < 1.0e-12
        for i in range(1, n // 2):
            assert np.allclose(ring_n[i], ring_n[n - i] * np.array([-1.0, 1.0, 1.0]), atol=1.0e-10)

    # Odd-cardinality raw cut polyline (17 vertices) resamples cleanly to even 16v and 20v rings.
    theta17 = np.linspace(0.0, 2.0 * np.pi, 17, endpoint=False)
    odd_poly = np.column_stack([0.06 * np.sin(theta17), -0.06 * np.cos(theta17), np.full(17, 1.35)])
    for tgt_n in (16, 20):
        res = resample_canonical_socket_ring(odd_poly, tgt_n, mirror_x=True)
        assert res.shape == (tgt_n, 3)
        assert abs(float(res[0, 0])) < 1.0e-12

    manifest_20 = {
        "scale_m_per_canon": 0.12,
        "sockets": {
            "neck_20v": {
                "owner": "TotalBody",
                "mate": "TotalHead.Skin",
                "vertex_count": 20,
                "vertex_indices": list(range(20)),
                "coords_canonical_xyz": canonical_neck_socket_ring(20).tolist(),
            }
        },
    }
    key, sock, world_ring, scale = resolve_neck_socket_from_manifest(manifest_20)
    assert key == "neck_20v" and sock["vertex_count"] == 20 and world_ring.shape == (20, 3) and abs(scale - 0.12) < 1e-12

    # Manifest inconsistencies must fail closed (reversed roles, floats, ambiguous keys, conflicting coords).
    r16 = canonical_neck_socket_ring(16).tolist()
    r20 = canonical_neck_socket_ring(20).tolist()
    bad_manifests = [
        {"scale_m_per_canon": 0.12, "sockets": {"neck_20v": {"vertex_count": 16, "coords_canonical_xyz": r16}}},
        {"scale_m_per_canon": 0.12, "sockets": {"neck_20v": {"vertex_count": 20, "coords_canonical_xyz": r16}}},
        {"scale_m_per_canon": 0.12, "sockets": {"neck_16v": {"vertex_count": 16.75, "coords_canonical_xyz": r16}}},
        {"scale_m_per_canon": 0.12, "sockets": {"neck_16v": {"vertex_count": 16, "vertex_indices": [0.5] + list(range(1, 16)), "coords_canonical_xyz": r16}}},
        {"scale_m_per_canon": 0.12, "sockets": {"neck_16v": {"vertex_count": 16, "vertex_indices": [0] * 16, "coords_canonical_xyz": r16}}},
        {"scale_m_per_canon": -0.1, "sockets": {"neck_16v": {"vertex_count": 16, "coords_canonical_xyz": r16}}},
        {"scale_m_per_canon": 0.12, "sockets": {"neck_16v": {"owner": "", "mate": "TotalHead.Skin", "vertex_count": 16, "coords_canonical_xyz": r16}}},
        {"scale_m_per_canon": 0.12, "sockets": {"neck_16v": {"mate": "TotalHead.Skin", "vertex_count": 16, "coords_canonical_xyz": r16}}},
        {"scale_m_per_canon": 0.12, "sockets": {"neck_16v": {"owner": "TotalBody", "vertex_count": 16, "coords_canonical_xyz": r16}}},
        {"scale_m_per_canon": 0.12, "sockets": {"neck_16v": {"owner": "TotalHead.Skin", "mate": "TotalBody", "vertex_count": 16, "coords_canonical_xyz": r16}}},
        {"scale_m_per_canon": 0.12, "sockets": {"neck_16v": {"vertex_count": 16, "coords_world_xyz": r16, "coords_canonical_xyz": r16}}},
        {"ring_counts": {"neck": 20}, "sockets": {"neck_16v": {"vertex_count": 16, "coords_world_xyz": r16}}},
        {"sockets": {"neck_16v": {"vertex_count": 16, "coords_world_xyz": r16}, "neck_20v": {"vertex_count": 20, "coords_world_xyz": r20}}},
    ]
    for bm in bad_manifests:
        with pytest.raises(ValueError):
            resolve_neck_socket_from_manifest(bm)

    assert STYLEB_PACKET.is_file()
    with np.load(STYLEB_PACKET, allow_pickle=False) as d:
        surf = HighPolySurface(d["hp_vertices"], d["hp_triangles"], d["hp_normals"], d["hp_is_eyeball_dome"])
        base_neck = np.asarray(d["neck_socket_ring_3d"], dtype=np.float64)

    for n in (10, 14, 16, 20, 24):
        ring_n = resample_canonical_socket_ring(base_neck, n, mirror_x=True)
        for direction in ("+Z", "-Z"):
            collar = build_step_up_socket_collar(surf, ring_n, dz=0.055, mirror_x=True, direction=direction)
            rep = audit_manifold_topology(collar["v"], collar["f"])
            assert rep.quad_fraction == 1.0
            assert rep.nonmanifold_edges == 0
            assert rep.winding_conflicts == 0
            assert rep.degenerate_faces == 0
            assert len(collar["outer_port_ids"]) == 2 * n
            c_verts = collar["v"][3 * n :]
            n_units = n // 2
            if (n_units % 2) == 1:
                u_mid = n_units // 2
                assert np.allclose(c_verts[2 * u_mid], c_verts[2 * u_mid + 1] * np.array([-1.0, 1.0, 1.0]), atol=1.0e-10)

        cap = build_all_quad_disk_cap(ring_n, np.array([0.0, 0.0, -0.04], dtype=np.float64))
        rep_cap = audit_manifold_topology(cap["v"], cap["f"])
        assert rep_cap.quad_fraction == 1.0
        assert rep_cap.nonmanifold_edges == 0
        assert rep_cap.winding_conflicts == 0
        assert rep_cap.degenerate_faces == 0
        assert len(cap["port_ids"]) == n

    neck_mid, _ = surf.project(base_neck + np.array([0.0, 0.0, 0.075], dtype=np.float64))
    band = build_joint_gusset_quad_band(
        surf,
        neck_mid,
        axis_prox_to_dist=np.array([0.0, 0.0, 1.0]),
        bend_inward_dir=np.array([0.0, -1.0, 0.0]),
        half_span=0.045,
        enable_diamond_gusset=True,
    )
    rep_g = audit_manifold_topology(band["v"], band["f"])
    assert rep_g.quad_fraction == 1.0
    assert rep_g.nonmanifold_edges == 0
    assert rep_g.winding_conflicts == 0
    assert rep_g.degenerate_faces == 0
    assert len(band["prox_port_ids"]) == 16 and len(band["dist_port_ids"]) == 16
    assert len(band["f"]) == 2 * 16 - 4 + 12


def test_portable_path_resolvers_respect_env_and_stay_repo_rooted(monkeypatch, tmp_path):
    assert (REPO_ROOT / "AGENTS.md").is_file()
    assert SKILLS_DIR == REPO_ROOT / "skills"
    assert resolve_total_comfy_dir() == SKILLS_DIR / "total-comfy"
    assert resolve_review_sheet_py() == SKILLS_DIR / "shared" / "review_sheet.py"
    assert resolve_clash_check_py() == SKILLS_DIR / "total-3d" / "scripts" / "clash_check.py"

    custom_blender = tmp_path / "blender_custom"
    custom_ue = tmp_path / "ue_custom"
    custom_refs = tmp_path / "refs_custom"
    custom_comfy = tmp_path / "comfy_custom"
    monkeypatch.setenv("BLENDER_BIN", str(custom_blender))
    monkeypatch.setenv("UE_ROOT", str(custom_ue))
    monkeypatch.setenv("TOTAL_REFS_DIR", str(custom_refs))
    monkeypatch.setenv("COMFYUI_DIR", str(custom_comfy))
    assert resolve_blender_bin() == custom_blender
    assert resolve_ue_root() == custom_ue
    assert resolve_refs_dir() == custom_refs
    assert resolve_comfy_dir() == custom_comfy
    assert resolve_system_font().name in ("segoeui.ttf", "DejaVuSans.ttf")
    assert to_repo_relative_posix(REPO_ROOT / "packages" / "total-core" / "README.md") == "packages/total-core/README.md"
