"""Unit and E2E verification tests for `models/total-prop` on audited CC0 high-poly assets."""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import struct

import pytest

from total_prop.comfy_bridge import (
    build_stage0_ph3_sheet_cmd,
    build_stage1_multiview_3d_cmds,
    build_stage3_skintokens_cmd,
    build_stage3_ultratex_cmd,
)
from total_prop.contracts import (
    SCHEMA_PROP_ASSET,
    SCHEMA_PROP_BINDINGS,
    PropBuildConfig,
    validate_prop_asset_manifest,
    validate_prop_bindings_manifest,
)
from total_prop.pipeline import build_prop_e2e

PROP_ROOT = Path(__file__).resolve().parents[1]
PROP_PKG = PROP_ROOT / "total_prop"
SHOWCASE_DIR = PROP_ROOT / "showcase"

CHEST_SRC = Path(r"D:\3ho-blender-extensions-refs\smart-mesh-highpoly\models\jrpg_chest\jrpg_chest.blend")
BARRAMUNDI_SRC = Path(r"D:\3ho-blender-extensions-refs\auto-retopo-bench\barramundi\fish.glb")
ROCK_SRC = Path(r"D:\3ho-blender-extensions-refs\smart-mesh-highpoly\models\rock_07\rock_07.glb")


def test_zero_master_and_no_total_head_cross_imports():
    py_files = sorted(PROP_PKG.glob("*.py"))
    assert len(py_files) >= 6
    forbidden_tokens = ("masters", "mint_v1", "masters_v1", "akane", "ict_globe")
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("total_head"), f"Illegal cross-import: {alias.name}"
                    assert all(tok not in alias.name.lower() for tok in forbidden_tokens)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not mod.startswith("total_head"), f"Illegal cross-import: {mod}"
                assert all(tok not in mod.lower() for tok in forbidden_tokens)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value.lower()
                assert all(tok not in val for tok in forbidden_tokens), f"{path.name}: {node.value!r}"


def test_comfy_bridge_license_guard_and_skintokens_contract():
    with pytest.raises(PermissionError):
        build_stage3_ultratex_cmd(
            "3d/prop.glb",
            Path("front.png"),
            Path("out"),
            texture_source="premade",
            allow_flux2_klein=False,
        )
    with pytest.raises(PermissionError):
        build_stage3_ultratex_cmd(
            "3d/prop.glb",
            Path("front.png"),
            Path("out"),
            texture_source="sheet",
            sheet_views={k: Path(f"{k}.png") for k in ("back", "left", "right", "top", "bottom")},
            allow_flux2_klein=True,
            flux2_license_confirmed=False,
        )
    with pytest.raises(PermissionError):
        build_stage3_ultratex_cmd(
            "3d/prop.glb",
            Path("front.png"),
            Path("out"),
            texture_source="premade",
            allow_flux2_klein="false",  # type: ignore[arg-type]
            flux2_license_confirmed="false",  # type: ignore[arg-type]
        )
    cmd_ok = build_stage3_ultratex_cmd(
        "3d/prop.glb",
        Path("front.png"),
        Path("out"),
        texture_source="sheet",
        sheet_views={k: Path(f"{k}.png") for k in ("back", "left", "right", "top", "bottom")},
        allow_flux2_klein=True,
        flux2_license_confirmed=True,
    )
    assert "3d-texture-ultratex.json" in cmd_ok

    sk_art = build_stage3_skintokens_cmd("3d/fish.glb", Path("out"), is_humanoid_biped=False)
    assert "3850.inputs.use_skeleton=false" in sk_art
    assert "3850.inputs.bone_names=articulated" in sk_art

    sk_ue5 = build_stage3_skintokens_cmd("3d/human.glb", Path("out"), is_humanoid_biped=True)
    assert "3850.inputs.bone_names=ue5" in sk_ue5

    s0 = build_stage0_ph3_sheet_cmd(Path("concept.png"), Path("out"), prompt="orthographic 4-view prop sheet")
    assert "image-edit-ph3.json" in s0
    s1 = build_stage1_multiview_3d_cmds(
        {k: Path(f"{k}.png") for k in ("front", "back", "left", "right")},
        Path("out"),
    )
    assert len(s1) == 2 and "3d-refine-direct3d-v3-mv.json" in s1[1]


def test_prop_config_rejects_noncommercial_license():
    cfg = PropBuildConfig(
        case_id="bad_lic",
        profile="static_prop",
        source_path=ROCK_SRC,
        out_dir=PROP_ROOT / "runs/test_bad_lic",
        license_id="CC-BY-NC-4.0",
    )
    with pytest.raises(ValueError):
        cfg.validate()

    cfg_ml = PropBuildConfig(
        case_id="bad_ml",
        profile="static_prop",
        source_path=ROCK_SRC,
        out_dir=PROP_ROOT / "runs/test_bad_ml",
        license_id="CC0-1.0",
        shell_backend="meshlib",
        allow_meshlib=False,
    )
    with pytest.raises(PermissionError):
        cfg_ml.validate()

    base_ok = {
        "schema": SCHEMA_PROP_ASSET,
        "case_id": "ok",
        "profile": "static_prop",
        "license": "CC0-1.0",
        "source_sha256": "0" * 64,
        "canonical_frame": {"up": "+Z", "front": "-Y", "left": "+X"},
        "zero_master_reuse": True,
        "parts": [{"name": "p", "nonmanifold_edges": 0, "degenerate_faces": 0, "p95_over_d": 0.005}],
        "quad_fraction": 0.0,
        "p95_over_d": 0.005,
        "lods": {"LOD0": {"tris": 1000, "p95_over_d": 0.005}, "LOD1": {"tris": 400, "p95_over_d": 0.008}},
    }
    validate_prop_asset_manifest(base_ok)
    for bad_patch in (
        {"p95_over_d": float("nan")},
        {"quad_fraction": 1.5},
        {"zero_master_reuse": "true"},
        {"source_sha256": "short"},
        {"canonical_frame": {}},
        {"lods": {}},
        {"parts": [{"name": "p", "nonmanifold_edges": 0.5, "degenerate_faces": 0, "p95_over_d": 0.005}]},
    ):
        with pytest.raises(ValueError):
            validate_prop_asset_manifest({**base_ok, **bad_patch})


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_glb_json(glb_path: Path) -> dict:
    raw = glb_path.read_bytes()
    json_len = struct.unpack_from("<I", raw, 12)[0]
    return json.loads(raw[20 : 20 + json_len].decode("utf-8"))


def _get_or_build_case(case_id: str, profile: str, src: Path, license_id: str, **kwargs) -> tuple[dict, Path]:
    summary_file = SHOWCASE_DIR / "summary_report.json"
    case_dir = SHOWCASE_DIR / case_id
    req_files = (
        "prop.blend",
        "prop.glb",
        "asset.json",
        "bindings.json",
        "BaseColor.png",
        "Normal.png",
        "ORM.png",
        "AO.png",
        "Roughness.png",
        "Metallic.png",
        "report.json",
    )
    if summary_file.is_file() and all((case_dir / fn).is_file() for fn in req_files):
        data = json.loads(summary_file.read_text(encoding="utf-8"))
        if case_id in data:
            rep = data[case_id]
            gltf = _read_glb_json(case_dir / "prop.glb")
            has_occ = any("occlusionTexture" in m for m in gltf.get("materials", []))
            if rep["asset"].get("source_sha256") == _sha256_file(src) and has_occ:
                return rep, case_dir / "prop.glb"
    out_dir = PROP_ROOT / "runs/pytest_e2e" / case_id
    cfg = PropBuildConfig(
        case_id=case_id,
        profile=profile,
        source_path=src,
        out_dir=out_dir,
        license_id=license_id,
        **kwargs,
    )
    return build_prop_e2e(cfg), out_dir / "prop.glb"


def test_cc0_jrpg_chest_moving_prop_e2e():
    assert CHEST_SRC.is_file(), f"Missing CC0 jrpg_chest asset: {CHEST_SRC}"
    rep, glb_path = _get_or_build_case("jrpg_chest", "moving_prop", CHEST_SRC, "CC0-1.0", tex_size=1024, target_quads_total=2600)
    asset = rep["asset"]
    bindings = rep["bindings"]
    validate_prop_asset_manifest(asset)
    validate_prop_bindings_manifest(bindings)

    gltf = _read_glb_json(glb_path)
    assert any("occlusionTexture" in m for m in gltf.get("materials", []))
    assert asset["schema"] == SCHEMA_PROP_ASSET
    assert bindings["schema"] == SCHEMA_PROP_BINDINGS
    assert asset["quad_fraction"] == 1.0
    assert asset["p95_over_d"] <= 0.015
    assert all(p["nonmanifold_edges"] == 0 and p["degenerate_faces"] == 0 for p in asset["parts"])
    assert len(asset["parts"]) == 6
    assert rep["bake"]["pbr_gate"]["exit_code"] == 0
    assert rep["clash"]["novel_clashes"] == 0
    assert rep["roundtrip"]["root_bones"] == ["root"]
    assert rep["roundtrip"]["scale_unit_ok"] is True
    assert rep["max_socket_drift_mm"] < 0.1
    assert bindings["engine_status"] == "pending"


def test_cc0_barramundi_organic_prop_e2e():
    assert BARRAMUNDI_SRC.is_file(), f"Missing CC0 barramundi asset: {BARRAMUNDI_SRC}"
    rep, glb_path = _get_or_build_case("barramundi", "organic_prop", BARRAMUNDI_SRC, "CC0", tex_size=1024, target_quads_total=1400)
    asset = rep["asset"]
    bindings = rep["bindings"]
    validate_prop_asset_manifest(asset)
    validate_prop_bindings_manifest(bindings)

    gltf = _read_glb_json(glb_path)
    assert any("occlusionTexture" in m for m in gltf.get("materials", []))
    assert asset["quad_fraction"] == 1.0
    assert asset["p95_over_d"] <= 0.015
    assert all(p["nonmanifold_edges"] == 0 and p["degenerate_faces"] == 0 for p in asset["parts"])
    assert rep["bake"]["pbr_gate"]["exit_code"] == 0
    assert rep["clash"]["novel_clashes"] == 0
    assert rep["roundtrip"]["organic_self_intersections"] == 0
    assert rep["roundtrip"]["root_bones"] == ["root"]
    assert bindings["bones"] == ["root", "chain_00", "chain_01", "chain_02", "chain_03", "chain_04"]
    assert rep["max_socket_drift_mm"] < 0.1
    assert bindings["engine_status"] == "pending"


def test_cc0_rock07_static_prop_lod_e2e():
    assert ROCK_SRC.is_file(), f"Missing CC0 rock_07 asset: {ROCK_SRC}"
    rep, glb_path = _get_or_build_case("rock_07", "static_prop", ROCK_SRC, "CC0", tex_size=1024, lod0_tris=1800, lod1_tris=600)
    asset = rep["asset"]
    bindings = rep["bindings"]
    validate_prop_asset_manifest(asset)
    validate_prop_bindings_manifest(bindings)

    gltf = _read_glb_json(glb_path)
    assert any("occlusionTexture" in m for m in gltf.get("materials", []))
    assert asset["p95_over_d"] <= 0.012
    assert "LOD0" in asset["lods"] and "LOD1" in asset["lods"]
    assert asset["lods"]["LOD1"]["tris"] < asset["lods"]["LOD0"]["tris"]
    assert len(asset["collision_meshes"]) >= 1
    assert asset["collision_meshes"][0].startswith("UCX_")
    assert rep["bake"]["pbr_gate"]["exit_code"] == 0
    assert rep["roundtrip"]["collision_count"] >= 1
    assert rep["roundtrip"]["scale_unit_ok"] is True
    assert asset["sockets"]["SOCKET_Ground"]["coords_xyz"] == [0.0, 0.0, 0.0]
    assert rep["max_socket_drift_mm"] < 0.1
    assert bindings["engine_status"] == "pending"
