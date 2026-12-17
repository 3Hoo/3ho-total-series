"""Milestone 7 (`T14`) tests: zero-master AST audit, procedural bevel strip rule, and port-locked cross-field Skin."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import numpy as np
import pytest

from total_head import contracts as c
from total_head.retopo_m7 import SCHEMA_SKIN_PROCEDURAL_M7, validate_skin_procedural_m7
from total_head.retopo_m7.procedural_skin import HighPolySurface, build_crease_bevel_strips, build_procedural_skin_m7

ROOT = Path(__file__).resolve().parents[1]
PACKET_DIR = ROOT / "runs/m6_stage1_packets/styleb_anime_v3"
M7_PKG = ROOT / "total_head/retopo_m7"


def test_zero_master_dependency_across_retopo_m7():
    assert SCHEMA_SKIN_PROCEDURAL_M7 == "total.head.skin_procedural_m7/1"
    py_files = sorted(M7_PKG.glob("*.py"))
    assert len(py_files) >= 4
    forbidden_tokens = ("masters", "mint_v1", "masters_v1", "akane", "ict_globe")
    for path in py_files:
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert all(tok not in alias.name for tok in forbidden_tokens), f"{path.name}: forbidden import {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert all(tok not in mod for tok in forbidden_tokens), f"{path.name}: forbidden from-import {mod}"
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value.lower()
                assert all(tok not in val for tok in forbidden_tokens), f"{path.name}: forbidden string literal {node.value!r}"


def test_procedural_crease_bevel_strip_rule():
    d = c.load_npz_strict(PACKET_DIR / "packet.npz")
    surf = HighPolySurface(d["hp_vertices"], d["hp_triangles"], d["hp_normals"], d["hp_is_eyeball_dome"])
    jaw_curve = np.asarray(d["jawline_3d"][:11], dtype=np.float64)
    bevel = build_crease_bevel_strips(surf, jaw_curve, half_width=0.014, closed=False)
    v, f = bevel["v"], bevel["f"]
    assert f.shape == (2 * (len(jaw_curve) - 1), 4)
    assert len(v) == 3 * len(jaw_curve)

    edge_uses: dict[tuple[int, int], int] = {}
    dir_edges: set[tuple[int, int]] = set()
    for q in f:
        assert len(set(int(x) for x in q)) == 4
        for k in range(4):
            a, b = int(q[k]), int(q[(k + 1) % 4])
            assert (a, b) not in dir_edges, "Winding conflict inside procedural bevel strip"
            dir_edges.add((a, b))
            key = (a, b) if a < b else (b, a)
            edge_uses[key] = edge_uses.get(key, 0) + 1
    assert all(cnt <= 2 for cnt in edge_uses.values())


def test_port_locked_procedural_skin_m7_on_stage1_packet():
    meta = json.loads((PACKET_DIR / "meta.json").read_text(encoding="utf-8"))
    d = c.load_npz_strict(PACKET_DIR / "packet.npz")
    g = build_procedural_skin_m7(d, target_field_quads=1850, mirror_x=True)
    validate_skin_procedural_m7(g)

    v, f, inside = g["v"], g["f"], g["inside"]
    assert f.ndim == 2 and f.shape[1] == 4
    assert 1700 <= len(f) <= 3200
    assert g["solver_report"]["max_port_drift"] < 1.0e-9

    # Strict 2-manifold & consistent outward winding check:
    edge_uses: dict[tuple[int, int], int] = {}
    dir_edges: set[tuple[int, int]] = set()
    for q in f:
        assert len(set(int(x) for x in q)) == 4
        for k in range(4):
            a, b = int(q[k]), int(q[(k + 1) % 4])
            assert (a, b) not in dir_edges, "Opposing quad winding detected across welded port seam"
            dir_edges.add((a, b))
            key = (a, b) if a < b else (b, a)
            edge_uses[key] = edge_uses.get(key, 0) + 1
    assert sum(1 for cnt in edge_uses.values() if cnt > 2) == 0
    # Open boundaries: 16 neck + 2*20 inner eye cuff + 24 inner oral cuff = 80 edges
    assert sum(1 for cnt in edge_uses.values() if cnt == 1) == 80

    # TotalBody 16-vertex neck socket accuracy <= 0.01 mm:
    scale_mm = float(meta["scale_m_per_canon"]) * 1000.0
    neck_err_mm = float(np.max(np.linalg.norm(v[g["neck"]] - d["neck_socket_ring_3d"], axis=1))) * scale_mm
    assert neck_err_mm < 0.01

    # Exterior Skin -> Stage-1 high-poly P95/D <= 0.010 and ear helix fidelity < 0.50 mm:
    surf = HighPolySurface(d["hp_vertices"], d["hp_triangles"], d["hp_normals"], d["hp_is_eyeball_dome"])
    f_ext = f[~(inside | np.isin(f, g["cuff"]).any(axis=1))]
    tris = np.vstack([f_ext[:, [0, 1, 2]], f_ext[:, [0, 2, 3]]])
    a, b, c0 = v[tris[:, 0]], v[tris[:, 1]], v[tris[:, 2]]
    area = np.linalg.norm(np.cross(b - a, c0 - a), axis=1)
    rng = np.random.default_rng(42)
    ix = rng.choice(len(tris), 16384, p=area / area.sum())
    pts = np.einsum("ij,ijk->ik", rng.dirichlet(np.ones(3), len(ix)), v[tris[ix]])
    dist = np.linalg.norm(surf.project(pts)[0] - pts, axis=1)
    head_d = float(d["hp_vertices"][:, 2].max() - d["hp_vertices"][:, 2].min())
    p95 = float(np.percentile(dist, 95))
    assert p95 / head_d <= 0.010

    import open3d as o3d

    sc = o3d.t.geometry.RaycastingScene()
    sc.add_triangles(v.astype(np.float32), tris.astype(np.uint32))
    ear_pts = np.asarray(d["ear_helix_3d"][0], dtype=np.float32)
    ear_d = np.linalg.norm(sc.compute_closest_points(ear_pts)["points"].numpy() - ear_pts, axis=1) * scale_mm
    assert float(ear_d.max()) < 0.50


def test_port_locked_procedural_skin_m7_variable_20v_neck_socket():
    d = c.load_npz_strict(PACKET_DIR / "packet.npz")
    g20 = build_procedural_skin_m7(d, target_field_quads=1850, mirror_x=True, neck_socket_vertices=20)
    validate_skin_procedural_m7(g20)
    assert len(g20["neck"]) == 20
    assert g20["f"].ndim == 2 and g20["f"].shape[1] == 4
    assert g20["solver_report"]["max_port_drift"] < 1.0e-9
    edge_uses: dict[tuple[int, int], int] = {}
    dir_edges: set[tuple[int, int]] = set()
    for q in g20["f"]:
        assert len(set(int(x) for x in q)) == 4
        for k in range(4):
            a, b = int(q[k]), int(q[(k + 1) % 4])
            assert (a, b) not in dir_edges
            dir_edges.add((a, b))
            key = (a, b) if a < b else (b, a)
            edge_uses[key] = edge_uses.get(key, 0) + 1
    assert sum(1 for cnt in edge_uses.values() if cnt > 2) == 0
    # 20 neck + 2*20 eye inner cuff + 24 oral inner cuff = 84 boundary edges
    assert sum(1 for cnt in edge_uses.values() if cnt == 1) == 84

    # Explicit neck_socket_vertices=16 is bitwise identical to default None on 16v packet,
    # and resamples a 20v-ring packet back down to 16v.
    g16_none = build_procedural_skin_m7(d, target_field_quads=1850, mirror_x=True, neck_socket_vertices=None)
    g16_explicit = build_procedural_skin_m7(d, target_field_quads=1850, mirror_x=True, neck_socket_vertices=16)
    assert np.array_equal(g16_none["v"], g16_explicit["v"])
    assert np.array_equal(g16_none["f"], g16_explicit["f"])
    assert np.array_equal(g16_none["neck"], g16_explicit["neck"])

    d20 = dict(d)
    d20["neck_socket_ring_3d"] = g20["v"][g20["neck"]].copy()
    g_down16 = build_procedural_skin_m7(d20, target_field_quads=1850, mirror_x=True, neck_socket_vertices=16)
    assert len(g_down16["neck"]) == 16

    from total_head.pipeline_m7 import HeadBuildConfig
    from total_head.retopo_m7.assemble_m7 import assemble_m7

    cfg_pos = HeadBuildConfig(
        Path("out"), "cid", None, None, "none", None, None, "ORIGINAL-COMMERCIAL", 0, 1850, False
    )
    assert cfg_pos.mirror_x is False and cfg_pos.neck_socket_vertices == 16

    # Strict integer validation throughout the TotalHead entry path (no int() truncation of floats/bools).
    for bad_n in (16.75, 20.0, True, "16", 15, 6):
        with pytest.raises(ValueError):
            HeadBuildConfig(Path("out"), neck_socket_vertices=bad_n)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            assemble_m7(Path("out"), neck_socket_vertices=bad_n)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            build_procedural_skin_m7(d, target_field_quads=1850, mirror_x=True, neck_socket_vertices=bad_n)  # type: ignore[arg-type]
