"""Comprehensive unit, AST, license, socket, topology, binary GLB, clash, assembly, and UE 5.9 tests for TotalBody."""

from __future__ import annotations

import ast
import copy
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import sys
import types

import numpy as np
import pytest

from total_body.assemble_character import validate_character_clash_report
from total_body.contracts import (
    CANONICAL_HEAD_CONTROLS_18,
    SCHEMA_BODY_ASSET,
    SCHEMA_BODY_BINDINGS,
    SCHEMA_CHARACTER_ASSET,
    UE5_HUMANOID_BONES_54,
    BodyBuildConfig,
    RingCountsSpec,
    _inspect_head_glb_inventory,
    extract_and_validate_head_licenses,
    extract_glb_world_aabb_m,
    validate_body_asset_manifest,
    validate_character_asset_manifest,
    validate_verified_body_bundle,
    validate_verified_head_bundle,
)
from total_body.retopo_body import retopologize_body_all_quad
from total_body.rig_skin import compute_anatomical_loop_weights
from total_body.sculpt_ingest import ingest_cleanroom_body_sculpt
from total_body.skintokens_bridge import compute_skintokens_hybrid_weights
from total_body.ue59_verify_body import (
    _inspect_character_glb_skin_material,
    _validate_ue59_imported_morph_inventory,
    _verify_d3d12_rhi_log,
    parse_glb_morph_target_map,
    verify_body_or_character_in_ue59,
)
from total_core.paths import resolve_refs_dir
from total_core.sockets import resolve_neck_socket_from_manifest

MODEL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = MODEL_ROOT.parents[1]
PKG_DIR = MODEL_ROOT / "total_body"
TOOLS_DIR = MODEL_ROOT / "tools"
SHOWCASE_DIR = MODEL_ROOT / "showcase"
STYLEB_HEAD_DIR = REPO_ROOT / "models" / "total-head" / "showcase" / "styleb_2eye"
CC0_HUMAN_BLEND = (
    resolve_refs_dir()
    / "blender-studio-human/x/human-base-meshes-bundle-v1.4.1/human_base_meshes_bundle.blend"
)


def _parse_glb(glb_path: Path) -> tuple[dict, bytes]:
    raw = glb_path.read_bytes()
    assert raw[:4] == b"glTF"
    json_len = struct.unpack_from("<I", raw, 12)[0]
    doc = json.loads(raw[20 : 20 + json_len].decode("utf-8"))
    bin_off = 20 + json_len
    bin_len = struct.unpack_from("<I", raw, bin_off)[0]
    bin_blob = raw[bin_off + 8 : bin_off + 8 + bin_len]
    return doc, bin_blob


def _read_glb_accessor(doc: dict, bin_blob: bytes, acc_idx: int) -> np.ndarray:
    acc = doc["accessors"][acc_idx]
    bv = doc["bufferViews"][acc["bufferView"]]
    comp_map = {
        5120: np.int8,
        5121: np.uint8,
        5122: np.int16,
        5123: np.uint16,
        5125: np.uint32,
        5126: np.float32,
    }
    type_counts = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
    dtype = np.dtype(comp_map[acc["componentType"]])
    n_comp = type_counts[acc["type"]]
    count = int(acc["count"])
    offset = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    stride = int(bv.get("byteStride", 0))
    elem_bytes = dtype.itemsize * n_comp
    if stride and stride != elem_bytes:
        out = np.empty((count, n_comp), dtype=dtype)
        for i in range(count):
            pos = offset + i * stride
            out[i] = np.frombuffer(bin_blob, dtype=dtype, count=n_comp, offset=pos)
    else:
        out = np.frombuffer(bin_blob, dtype=dtype, count=count * n_comp, offset=offset).reshape(count, n_comp)
    if acc.get("normalized"):
        if dtype == np.uint8:
            out = out.astype(np.float64) / 255.0
        elif dtype == np.uint16:
            out = out.astype(np.float64) / 65535.0
    return out.astype(np.float64)


def _count_nonstatic_glb_animation_channels(doc: dict, bin_blob: bytes) -> int:
    anims = doc.get("animations", [])
    if not anims:
        return 0
    anim = anims[0]
    samplers = anim.get("samplers", [])
    moving = 0
    for ch in anim.get("channels", []):
        samp = samplers[int(ch["sampler"])]
        vals = _read_glb_accessor(doc, bin_blob, int(samp["output"]))
        if len(vals) >= 2 and float(np.max(np.ptp(vals, axis=0))) > 0.08:
            moving += 1
    return moving


def test_zero_master_zero_cross_import_and_zero_primitive_ast_audit():
    py_files = sorted(PKG_DIR.rglob("*.py")) + sorted(TOOLS_DIR.rglob("*.py"))
    assert len(py_files) >= 14
    forbidden_tokens = (
        "masters",
        "mint_v1",
        "masters_v1",
        "akane",
        "ict_globe",
        "primitive_uv_sphere",
        "primitive_cylinder",
        "primitive_ico_sphere",
        "primitive_cube",
        "primitive_cone",
        "primitive_torus",
        "primitive_plane",
        "primitive_monkey",
    )
    forbidden_mods = ("total_head", "total_prop")
    embedded_worker_count = 0
    import_line_re = re.compile(r"^\s*(?:import|from)\s+", re.MULTILINE)

    def _audit_tree(tree: ast.AST, label: str) -> None:
        nonlocal embedded_worker_count
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_mod = alias.name.split(".")[0].lower()
                    assert root_mod not in forbidden_mods, f"{label}: cross-module import {alias.name}"
                    assert all(tok not in alias.name.lower() for tok in forbidden_tokens)
            elif isinstance(node, ast.ImportFrom):
                mod = (node.module or "").lower()
                root_mod = mod.split(".")[0]
                assert root_mod not in forbidden_mods, f"{label}: cross-module from-import {node.module}"
                assert all(tok not in mod for tok in forbidden_tokens)
            elif isinstance(node, ast.Attribute):
                attr_l = node.attr.lower()
                assert all(tok not in attr_l for tok in forbidden_tokens), f"{label}: forbidden attr {node.attr!r}"
            elif isinstance(node, ast.Name):
                id_l = node.id.lower()
                assert all(tok not in id_l for tok in forbidden_tokens), f"{label}: forbidden name {node.id!r}"
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value.lower()
                assert all(tok not in val for tok in forbidden_tokens), f"{label}: forbidden literal {node.value!r}"
                if (
                    len(node.value.splitlines()) >= 3
                    and import_line_re.search(node.value)
                    and ("bpy" in node.value or "unreal" in node.value)
                ):
                    embedded_worker_count += 1
                    inner_tree = ast.parse(node.value, filename=f"{label}:<embedded>")
                    _audit_tree(inner_tree, f"{label}:<embedded>")

    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        _audit_tree(tree, path.name)
    assert embedded_worker_count >= 8


def test_variable_even_ring_counts_and_commercial_license_gate(tmp_path):
    assert len(UE5_HUMANOID_BONES_54) == 54
    assert UE5_HUMANOID_BONES_54[0] == "root"

    for good_n in (8, 10, 16, 20, 24):
        spec = RingCountsSpec(neck=good_n, shoulder=good_n, hip=good_n)
        assert spec.neck == good_n

    for bad_n in (4, 6, 7, 15, 17, 19, 16.5, True):
        with pytest.raises(ValueError):
            RingCountsSpec(neck=bad_n)  # type: ignore[arg-type]

    for bad_lic in ("CC-BY-NC-4.0", "NoAI", "AGPL-3.0", "Hunyuan3D", "SAM-License", ""):
        with pytest.raises(ValueError):
            BodyBuildConfig(
                source_path=CC0_HUMAN_BLEND,
                source_license=bad_lic,
                out_dir=tmp_path / "bad_lic",
            )

    # Strict production core mode strictly matches root AGENTS.md allowlist (rejects CC0-1.0, ISC, ORIGINAL-COMMERCIAL).
    for non_prod in ("CC0-1.0", "ISC", "ORIGINAL-COMMERCIAL", "SAM-License", "Meta-DINOv3-License"):
        with pytest.raises(ValueError):
            BodyBuildConfig(
                source_path=CC0_HUMAN_BLEND,
                source_license=non_prod,
                strict_production_license=True,
                out_dir=tmp_path / f"strict_{non_prod}",
            )

    # Fail-closed head provenance: hair-component licenses or generic top-level `licenses` alone CANNOT authorize a head.
    hair_only_head = tmp_path / "hair_only_head"
    hair_only_head.mkdir()
    (hair_only_head / "asset.json").write_text(
        json.dumps({"schema": "total.head.asset_m7/1", "hair_mode": "auto_hairdeck", "licenses": ["MIT"]}),
        encoding="utf-8",
    )
    (hair_only_head / "report.json").write_text(
        json.dumps({"passed": True, "licenses": ["MIT"], "hair": {"licenses": ["Apache-2.0", "MIT", "SAM-License"]}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Missing explicit head source license"):
        extract_and_validate_head_licenses(hair_only_head)

    # Explicit head source license succeeds in evaluation scope while keeping head_source_licenses and hair_licenses distinct.
    lic_ok = extract_and_validate_head_licenses(hair_only_head, explicit_license="ORIGINAL-COMMERCIAL")
    assert lic_ok["head_license"] == "ORIGINAL-COMMERCIAL"
    assert lic_ok["head_source_licenses"] == ["ORIGINAL-COMMERCIAL"]
    assert lic_ok["hair_licenses"] == ["Apache-2.0", "MIT", "SAM-License"]

    # Strict production mode must reject SAM-License on hair even when head source is MIT.
    with pytest.raises(ValueError):
        extract_and_validate_head_licenses(hair_only_head, explicit_license="MIT", strict_production_license=True)

    cfg = BodyBuildConfig(
        source_path=CC0_HUMAN_BLEND,
        source_license="CC0-1.0",
        out_dir=tmp_path / "ok_cfg",
    )
    assert cfg.allow_meshlib is False
    assert cfg.ring_counts.neck == 16


def test_skintokens_hybrid_bridge_executes_real_voxel_skin_and_fails_closed(tmp_path):
    assert CC0_HUMAN_BLEND.is_file()
    sc = ingest_cleanroom_body_sculpt(
        CC0_HUMAN_BLEND,
        "CC0-1.0",
        tmp_path / "ingest",
        object_name="GEO-body_female_stylized",
        neck_vertices=16,
    )
    retopo = retopologize_body_all_quad(sc, RingCountsSpec())
    w_base = compute_anatomical_loop_weights(retopo)

    # Fail-closed when ComfyUI-SkinTokens directory is missing.
    with pytest.raises(FileNotFoundError):
        compute_skintokens_hybrid_weights(retopo, w_base, skintokens_dir=tmp_path / "missing_skintokens")

    # Inject a bogus cached `src.data.vertex_group` pointing outside SkinTokens; bridge must evict & bind strictly.
    bogus = types.ModuleType("src.data.vertex_group")
    bogus.__file__ = str(tmp_path / "rogue_vertex_group.py")
    sys.modules["src.data.vertex_group"] = bogus

    # Real MIT ComfyUI-SkinTokens voxel_skin execution.
    w_hyb, meta = compute_skintokens_hybrid_weights(retopo, w_base)
    b2i = {b: i for i, b in enumerate(UE5_HUMANOID_BONES_54)}
    assert meta["backend"] == "skintokens_hybrid"
    assert meta["skintokens_mit_verified"] is True
    assert meta["voxel_skin_executed"] is True
    assert Path(meta["voxel_skin_module_path"]).name == "vertex_group.py"
    assert len(meta["voxel_skin_sha256"]) == 64
    assert meta["max_weight_delta_vs_base"] > 0.01
    assert meta["neck_01_pinned"] is True
    assert float(w_hyb[:, b2i["root"]].max()) == 0.0
    assert np.allclose(w_hyb.sum(axis=1), 1.0, atol=1.0e-6)
    assert int(np.max((w_hyb > 0.0).sum(axis=1))) <= 4
    nz = w_hyb[w_hyb > 0.0]
    assert float(nz.min()) >= 1.0e-3 - 1.0e-9
    assert np.allclose(w_hyb[retopo.neck_socket_ids, b2i["neck_01"]], 1.0)


@pytest.mark.parametrize(
    ("case_name", "expected_neck_n", "expected_track", "expect_ue59"),
    [
        ("female_stylized_npr16", 16, "npr_anime", True),
        ("male_stylized_npr20", 20, "npr_anime", False),
        ("female_realistic_pbr24", 24, "pbr_realistic", True),
    ],
)
def test_showcase_body_deliverables_and_independent_glb_audit(
    case_name, expected_neck_n, expected_track, expect_ue59
):
    cdir = SHOWCASE_DIR / case_name
    glb_path = cdir / "body.glb"
    assert (cdir / "body.blend").is_file()
    assert glb_path.is_file()
    asset = json.loads((cdir / "asset.json").read_text(encoding="utf-8"))
    bindings = json.loads((cdir / "bindings.json").read_text(encoding="utf-8"))
    report = json.loads((cdir / "report.json").read_text(encoding="utf-8"))

    validate_body_asset_manifest(asset)
    assert asset["schema"] == SCHEMA_BODY_ASSET
    assert bindings["schema"] == SCHEMA_BODY_BINDINGS
    assert asset["material_track"] == expected_track
    assert report["passed"] is True
    assert all(report["gates"].values())

    # Independent binary GLB SHA256, preserved _TB_VID, skin weights >= 1e-3, non-static animation, and material track audit.
    assert hashlib.sha256(glb_path.read_bytes()).hexdigest() == asset["glb_sha256"]
    assert hashlib.sha256((cdir / "body.blend").read_bytes()).hexdigest() == asset["blend_sha256"]
    doc, bin_blob = _parse_glb(glb_path)
    prim = doc["meshes"][0]["primitives"][0]
    assert "_TB_VID" in prim["attributes"]
    weights = _read_glb_accessor(doc, bin_blob, int(prim["attributes"]["WEIGHTS_0"]))
    assert weights.shape[1] == 4
    assert np.allclose(weights.sum(axis=1), 1.0, atol=1.0e-3)
    nz_w = weights[weights > 1.0e-7]
    assert float(nz_w.min()) >= 1.0e-3 - 1.0e-6
    assert _count_nonstatic_glb_animation_channels(doc, bin_blob) >= 10

    key, sock, ring_w, _ = resolve_neck_socket_from_manifest(asset)
    assert sock["vertex_count"] == expected_neck_n
    assert ring_w.shape == (expected_neck_n, 3)
    assert key == ("neck_16v" if expected_neck_n == 16 else f"neck_{expected_neck_n}v")

    topo = report["topology"]
    assert topo["quad_fraction"] == 1.0
    assert topo["nonmanifold_edges"] == 0
    assert topo["winding_conflicts"] == 0
    assert topo["degenerate_faces"] == 0
    assert topo["boundary_edges"] == expected_neck_n
    assert topo["neck_socket_drift_mm"] < 0.05
    assert report["surface"]["p95_over_D"] <= 0.015
    for ext_key in ("hand_l", "hand_r", "foot_l", "foot_r"):
        assert report["digits"][ext_key]["digit_count"] == 5
        assert report["digits"][ext_key]["inter_digit_edges"] == 0
        assert report["digits"][ext_key]["inter_digit_tri_intersections"] == 0
        assert report["digits"][ext_key]["webbing_violations"] == 0
    assert report["uv"]["uv_flips"] == 0
    assert report["uv"]["overlaps"] == 0
    assert report["bake"]["review_sheet_pass"] is True

    for stage in ("blend", "glb"):
        aud = report["rig"][stage]
        assert aud["bone_count"] == 54
        assert aud["scale_is_one"] is True
        assert aud["root_at_origin"] is True
        assert aud["root_weighted_verts"] == 0
        assert aud["min_nonzero_weight"] >= 1.0e-3 - 1.0e-6
        assert aud["max_posed_vertex_displacement_mm"] >= 150.0
        assert aud["nonmanifold"] == 0
        assert aud["rest_neck_drift_mm"] < 0.1
        assert aud["max_posed_neck_drift_mm"] < 0.1
        assert aud["max_socket_drift_mm"] < 0.1
        assert aud["total_self_clash_frames"] == 0

    if expected_track == "pbr_realistic":
        assert any("occlusionTexture" in m for m in doc.get("materials", []))
        assert (cdir / "ORM.png").is_file()
        assert not (cdir / "ILM_Mask_Map.png").is_file()
    else:
        assert (cdir / "ILM_Mask_Map.png").is_file()
        assert not (cdir / "ORM.png").is_file()

    if expect_ue59:
        assert asset["engine_status"] == "verified"
        assert asset["verified_engine"] == "UnrealEngine-5.9.0"
        assert (cdir / "ue59_rhi_evidence.txt").is_file()
        ue_rep = json.loads((cdir / "ue59_report.json").read_text(encoding="utf-8"))
        assert ue_rep["passed"] is True
        assert ue_rep["material_track"] == expected_track
        assert ue_rep["rhi_d3d12_verified"] is True
        assert len(ue_rep["rhi_init_log_lines"]) >= 1
        assert ue_rep["mcp_live"]["list_tools_ok"] is True
        assert ue_rep["lod0_recompute_normals"] is False
        assert ue_rep["bone_count"] >= 54


def test_showcase_assembled_character_and_20v_weld():
    cdir = SHOWCASE_DIR / "assembled_styleb_female"
    glb_path = cdir / "character.glb"
    assert (cdir / "character.blend").is_file()
    assert glb_path.is_file()
    assert (SHOWCASE_DIR / "total_body_proof_sheet.png").is_file()

    asset = json.loads((cdir / "asset.json").read_text(encoding="utf-8"))
    report = json.loads((cdir / "report.json").read_text(encoding="utf-8"))
    validate_character_asset_manifest(asset)
    assert asset["schema"] == SCHEMA_CHARACTER_ASSET
    assert asset["head_license"] == "ORIGINAL-COMMERCIAL"
    assert report["passed"] is True
    assert all(report["gates"].values())
    assert len(asset["parts"]) == 7
    assert not (cdir / "ORM.png").is_file()

    # Independent binary GLB hash, MAT_Head_Skin -> Skin.png check, and non-static animation check.
    assert hashlib.sha256(glb_path.read_bytes()).hexdigest() == asset["glb_sha256"]
    assert hashlib.sha256((cdir / "character.blend").read_bytes()).hexdigest() == asset["blend_sha256"]
    validate_character_asset_manifest(asset, geometry_aabb_m=extract_glb_world_aabb_m(glb_path))
    mat_audit = _inspect_character_glb_skin_material(glb_path, cdir)
    assert mat_audit["valid"] is True
    assert mat_audit["matches_skin_png_sha256"] is True
    assert mat_audit["not_face_sdf"] is True
    assert mat_audit["skin_primitives_checked"] >= 1
    doc, bin_blob = _parse_glb(glb_path)
    assert _count_nonstatic_glb_animation_channels(doc, bin_blob) >= 10

    assert report["assembly"]["pre_snap_neck_residual_mm"] <= 1.0
    assert report["assembly"]["max_posed_neck_crack_mm"] < 0.05
    assert report["assembly"]["nonseam_body_skin_clashes"] == {}
    assert report["assembly"]["new_hair_skin_clashes"] == {}
    assert report["glb_audit"]["part_count"] == 7
    assert report["glb_audit"]["exact_controls_match"] is True
    assert report["glb_audit"]["min_morph_displacement_mm"] >= 0.25
    assert report["glb_audit"]["max_posed_displacement_mm"] >= 150.0
    assert report["glb_audit"]["max_posed_neck_crack_mm"] < 0.1
    assert report["glb_audit"]["max_morph_neck_crack_mm"] < 0.1
    assert report["glb_audit"]["neck_body_exported_records"] >= 16
    assert report["glb_audit"]["neck_skin_exported_records"] >= 16
    assert report["glb_audit"]["neck_all_records_pinned_neck_01"] is True
    assert report["clash_check"]["pass"] is True
    assert report["clash_check"]["check_same_bone"] is True
    assert report["clash_check"]["schema_valid"] is True
    assert report["clash_check"]["supplemental_covers_all_ignored"] is True
    assert report["clash_check"]["clashes"] == []
    assert report["clash_check"]["total_new_clashes"] == 0
    assert report["clash_check"]["clash_script_returncode"] == 0
    assert asset["engine_status"] == "verified"
    assert asset["verified_engine"] == "UnrealEngine-5.9.0"
    assert (cdir / "ue59_rhi_evidence.txt").is_file()

    ue_rep = json.loads((cdir / "ue59_report.json").read_text(encoding="utf-8"))
    assert ue_rep["passed"] is True
    assert ue_rep["rhi_d3d12_verified"] is True
    assert len(ue_rep["rhi_init_log_lines"]) >= 1
    assert ue_rep["glb_material_audit"]["valid"] is True
    assert ue_rep["glb_material_audit"]["matches_skin_png_sha256"] is True
    assert ue_rep["mcp_live"]["list_tools_ok"] is True
    assert ue_rep["morph_count"] >= 18
    assert ue_rep["morph_diff_pixels_gt12"] >= 300
    assert ue_rep["lod0_recompute_normals"] is False

    # Verify retained 5th showcase bundle (assembled_male_20v) has full binary artifacts in showcase/.
    m20_dir = SHOWCASE_DIR / "assembled_male_20v"
    assert (m20_dir / "character.blend").is_file()
    assert (m20_dir / "character.glb").is_file()
    m20_asset = json.loads((m20_dir / "asset.json").read_text(encoding="utf-8"))
    m20_report = json.loads((m20_dir / "report.json").read_text(encoding="utf-8"))
    validate_character_asset_manifest(m20_asset, geometry_aabb_m=extract_glb_world_aabb_m(m20_dir / "character.glb"))
    assert hashlib.sha256((m20_dir / "character.glb").read_bytes()).hexdigest() == m20_asset["glb_sha256"]
    m20_mat = _inspect_character_glb_skin_material(m20_dir / "character.glb", m20_dir)
    assert m20_mat["valid"] is True
    assert m20_mat["matches_skin_png_sha256"] is True
    assert m20_mat["not_face_sdf"] is True
    assert m20_mat["skin_primitives_checked"] >= 1
    assert m20_report["clash_check"]["clashes"] == []
    assert m20_report["glb_audit"]["neck_body_exported_records"] >= 20
    assert m20_report["glb_audit"]["neck_skin_exported_records"] >= 20
    assert m20_report["glb_audit"]["neck_all_records_pinned_neck_01"] is True

    summary = json.loads((SHOWCASE_DIR / "summary_report.json").read_text(encoding="utf-8"))
    assert summary["all_passed"] is True
    weld20 = summary["cases"]["assembled_male_20v_weld"]
    assert weld20["passed"] is True
    assert weld20["assembly"]["neck_vertex_count"] == 20
    assert weld20["assembly"]["max_posed_neck_crack_mm"] < 0.05


def _write_glb(path: Path, doc: dict, bin_blob: bytes) -> None:
    jb = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    jb += b" " * ((4 - len(jb) % 4) % 4)
    bb = bin_blob + b"\x00" * ((4 - len(bin_blob) % 4) % 4)
    total_len = 12 + 8 + len(jb) + 8 + len(bb)
    header = struct.pack("<III", 0x46546C67, 2, total_len)
    jchunk = struct.pack("<II", len(jb), 0x4E4F534A) + jb
    bchunk = struct.pack("<II", len(bb), 0x004E4942) + bb
    path.write_bytes(header + jchunk + bchunk)


def test_independent_negative_gates_for_materials_clash_bundles_rhi_and_aabb(tmp_path):
    # Reassigning Skin primitive to MAT_Body (keeping unused MAT_Head_Skin) or removing Skin.png must fail.
    char_src = SHOWCASE_DIR / "assembled_styleb_female"
    mat_dir = tmp_path / "mat_neg"
    mat_dir.mkdir()
    shutil.copyfile(char_src / "Skin.png", mat_dir / "Skin.png")
    shutil.copyfile(char_src / "FaceSDF_Map.png", mat_dir / "FaceSDF_Map.png")
    doc, blob = _parse_glb(char_src / "character.glb")
    body_mat_idx = next(i for i, m in enumerate(doc["materials"]) if m.get("name") == "MAT_Body")
    bad_doc = copy.deepcopy(doc)
    for nd in bad_doc["nodes"]:
        if "mesh" in nd and str(nd.get("name", "")).split(".")[0] == "Skin":
            for prim in bad_doc["meshes"][nd["mesh"]]["primitives"]:
                prim["material"] = body_mat_idx
    bad_glb = mat_dir / "reassigned.glb"
    _write_glb(bad_glb, bad_doc, blob)
    res_reassigned = _inspect_character_glb_skin_material(bad_glb, mat_dir)
    assert res_reassigned["valid"] is False

    (mat_dir / "Skin.png").unlink()
    res_missing_png = _inspect_character_glb_skin_material(char_src / "character.glb", mat_dir)
    assert res_missing_png["valid"] is False
    assert res_missing_png["matches_skin_png_sha256"] is False

    # Strict clash_check validation rejects string sampled, malformed rest_pairs_ignored, and mismatched counts.
    parts7 = ["Body", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Hair", "Oral", "Skin"]
    valid_clash = {
        "pass": True,
        "checked_objects": parts7,
        "actions_checked": [{"name": "Character_ROM_And_Expressions", "frame_start": 0, "frame_end": 71, "sampled": 72}],
        "rest_pairs_ignored": [["Body", "Skin"], ["Hair", "Skin"]],
        "clash_count": 0,
        "clashes": [],
    }
    ok_s, ok_cov, _ = validate_character_clash_report(valid_clash, parts7, "auto_hairdeck")
    assert ok_s is True and ok_cov is True

    bad_clash_cases = [
        {**valid_clash, "actions_checked": [{"sampled": "72"}], "rest_pairs_ignored": [["Oral", "Skin", "unknown"]]},
        {**valid_clash, "rest_pairs_ignored": [["Oral", "Skin", "unknown"]]},
        {**valid_clash, "actions_checked": [{"name": "WrongAction", "frame_start": 0, "frame_end": 71, "sampled": 72}]},
        {**valid_clash, "actions_checked": [{"name": "Character_ROM_And_Expressions", "frame_start": 0, "frame_end": 71, "sampled": "72"}]},
        {**valid_clash, "clash_count": 1, "clashes": []},
    ]
    for bc in bad_clash_cases:
        s_ok, _, _ = validate_character_clash_report(bc, parts7, "auto_hairdeck")
        assert s_ok is False

    # Independent single-field mutations against an otherwise valid PBR body bundle copy.
    pbr_copy = tmp_path / "pbr_valid"
    shutil.copytree(SHOWCASE_DIR / "female_realistic_pbr24", pbr_copy)
    validate_verified_body_bundle(pbr_copy)

    def _mutate_json(path: Path, fn) -> None:
        d = json.loads(path.read_text(encoding="utf-8"))
        fn(d)
        path.write_text(json.dumps(d, indent=2), encoding="utf-8")

    # Wrong report schema
    b_bad_rep_schema = tmp_path / "b_bad_rep_schema"
    shutil.copytree(pbr_copy, b_bad_rep_schema)
    _mutate_json(b_bad_rep_schema / "report.json", lambda d: d.__setitem__("schema", "wrong"))
    with pytest.raises(ValueError, match="report schema"):
        validate_verified_body_bundle(b_bad_rep_schema)

    # Wrong bindings schema
    b_bad_bind_schema = tmp_path / "b_bad_bind_schema"
    shutil.copytree(pbr_copy, b_bad_bind_schema)
    _mutate_json(b_bad_bind_schema / "bindings.json", lambda d: d.__setitem__("schema", "wrong"))
    with pytest.raises(ValueError, match="bindings schema"):
        validate_verified_body_bundle(b_bad_bind_schema)

    # Fabricated gates
    b_fab_gates = tmp_path / "b_fab_gates"
    shutil.copytree(pbr_copy, b_fab_gates)
    _mutate_json(b_fab_gates / "report.json", lambda d: d.__setitem__("gates", {"irrelevant": True}))
    with pytest.raises(ValueError, match="missing required gates"):
        validate_verified_body_bundle(b_fab_gates)

    # Missing Roughness.png on PBR bundle
    b_no_rough = tmp_path / "b_no_rough"
    shutil.copytree(pbr_copy, b_no_rough)
    (b_no_rough / "Roughness.png").unlink()
    with pytest.raises(FileNotFoundError, match="Roughness.png"):
        validate_verified_body_bundle(b_no_rough)

    # Reversed AABB, zero-sized AABB with half_extent=0.001, and geometry-disagreeing AABB.
    valid_body_asset = json.loads((pbr_copy / "asset.json").read_text(encoding="utf-8"))
    rev_asset = copy.deepcopy(valid_body_asset)
    rev_n = rev_asset["canonical_frame"]["normalization"]
    rev_n["aabb_min_m"], rev_n["aabb_max_m"] = rev_n["aabb_max_m"], rev_n["aabb_min_m"]
    with pytest.raises(ValueError, match="strictly ordered"):
        validate_body_asset_manifest(rev_asset)

    zero_asset = copy.deepcopy(valid_body_asset)
    zero_asset["canonical_frame"]["normalization"] = {
        "center_m": [0.0, 0.0, 0.0],
        "half_extent_m": 0.001,
        "aabb_min_m": [0.0, 0.0, 0.0],
        "aabb_max_m": [0.0, 0.0, 0.0],
    }
    with pytest.raises(ValueError):
        validate_body_asset_manifest(zero_asset)

    b_shifted_aabb = tmp_path / "b_shifted_aabb"
    shutil.copytree(pbr_copy, b_shifted_aabb)
    def _shift_aabb(d):
        n = d["canonical_frame"]["normalization"]
        n["aabb_min_m"][0] += 0.005
        n["aabb_max_m"][0] += 0.005
        n["center_m"][0] += 0.005
    _mutate_json(b_shifted_aabb / "asset.json", _shift_aabb)
    with pytest.raises(ValueError, match="disagrees with delivered geometry"):
        validate_verified_body_bundle(b_shifted_aabb)

    # Independent single-field mutations against an otherwise valid head bundle copy.
    head_copy = tmp_path / "head_valid"
    shutil.copytree(STYLEB_HEAD_DIR, head_copy)
    validate_verified_head_bundle(head_copy, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Stripped sha256 map (head.blend + head.glb only)
    h_strip_sha = tmp_path / "h_strip_sha"
    shutil.copytree(head_copy, h_strip_sha)
    _mutate_json(
        h_strip_sha / "asset.json",
        lambda d: d.__setitem__("sha256", {"head.blend": d["sha256"]["head.blend"], "head.glb": d["sha256"]["head.glb"]}),
    )
    with pytest.raises(ValueError, match="missing required sha256 entries"):
        validate_verified_head_bundle(h_strip_sha, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Renamed 18 facial controls must fail manifest contract validation.
    h_bad_ctrl = tmp_path / "h_bad_ctrl"
    shutil.copytree(head_copy, h_bad_ctrl)
    fake_18 = [f"Fake_{i}" for i in range(18)]
    assert len(CANONICAL_HEAD_CONTROLS_18) == 18
    _mutate_json(h_bad_ctrl / "asset.json", lambda d: d.__setitem__("controls", fake_18))
    _mutate_json(h_bad_ctrl / "bindings.json", lambda d: d.__setitem__("controls", fake_18))
    with pytest.raises(ValueError, match="canonical 18-channel"):
        validate_verified_head_bundle(h_bad_ctrl, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Contradictory hair_mode='none' on a hair-bearing head cannot bypass component licenses or Hair.png coverage.
    h_fake_none = tmp_path / "h_fake_none"
    shutil.copytree(head_copy, h_fake_none)
    _mutate_json(h_fake_none / "report.json", lambda d: d.__setitem__("hair_mode", "none"))
    rep_sha_new = hashlib.sha256((h_fake_none / "report.json").read_bytes()).hexdigest()
    def _set_none_and_rep_sha(d):
        d["hair_mode"] = "none"
        d["sha256"]["report.json"] = rep_sha_new
    _mutate_json(h_fake_none / "asset.json", _set_none_and_rep_sha)
    with pytest.raises(ValueError):
        extract_and_validate_head_licenses(h_fake_none, explicit_license="MIT", strict_production_license=True)
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_fake_none, explicit_head_license="MIT", strict_production_license=True)

    # Also test suppressing Hair.png hash & bindings while head.glb/parts/hair_triangles still carry Hair.
    h_fake_none2 = tmp_path / "h_fake_none2"
    shutil.copytree(h_fake_none, h_fake_none2)
    _mutate_json(h_fake_none2 / "bindings.json", lambda d: d["textures"].pop("Hair.png", None))
    bind_sha_new = hashlib.sha256((h_fake_none2 / "bindings.json").read_bytes()).hexdigest()
    def _drop_hair_sha(d):
        d["sha256"].pop("Hair.png", None)
        d["sha256"]["bindings.json"] = bind_sha_new
    _mutate_json(h_fake_none2 / "asset.json", _drop_hair_sha)
    (h_fake_none2 / "Hair.png").unlink()
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_fake_none2, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Unreferenced Hair mesh probe: remove Hair node's 'mesh' ref while keeping unreferenced Hair mesh in doc['meshes'].
    h_unref = tmp_path / "h_unref_hair"
    shutil.copytree(head_copy, h_unref)
    h_doc, h_blob = _parse_glb(h_unref / "head.glb")
    for nd in h_doc["nodes"]:
        if str(nd.get("name", "")).split(".")[0] == "Hair":
            nd.pop("mesh", None)
            nd["name"] = "RemovedSlot"
        elif str(nd.get("name", "")).startswith("HairGen"):
            nd["name"] = f"Empty_{nd['name'].split('_')[-1]}"
    _write_glb(h_unref / "head.glb", h_doc, h_blob)
    (h_unref / "Hair.png").unlink()
    _mutate_json(h_unref / "bindings.json", lambda d: (d["textures"].pop("Hair.png", None), d.__setitem__("bones", [b for b in d["bones"] if not b.startswith("HairGen")])))
    _mutate_json(h_unref / "report.json", lambda d: (d.__setitem__("hair_mode", "none"), d.__setitem__("hair_triangles", 0), d.__setitem__("hair", None)))
    def _sync_unref_asset(d):
        d["hair_mode"] = "none"
        d["hair_triangles"] = 0
        d["parts"] = [p for p in d["parts"] if p != "Hair"]
        d["sha256"].pop("Hair.png", None)
        for fn in ("head.glb", "report.json", "bindings.json"):
            d["sha256"][fn] = hashlib.sha256((h_unref / fn).read_bytes()).hexdigest()
    _mutate_json(h_unref / "asset.json", _sync_unref_asset)
    with pytest.raises(ValueError):
        extract_and_validate_head_licenses(h_unref, explicit_license="MIT", strict_production_license=True)
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_unref, explicit_head_license="MIT", strict_production_license=True)

    # Node-name spoofing probe: delete Hair mesh definition and redirect Hair node to Oral mesh.
    h_spoof = tmp_path / "h_spoof_node"
    shutil.copytree(head_copy, h_spoof)
    s_doc, s_blob = _parse_glb(h_spoof / "head.glb")
    hair_m_idx = next(i for i, m in enumerate(s_doc["meshes"]) if m.get("name") == "Hair")
    s_doc["meshes"].pop(hair_m_idx)
    oral_m_idx = next(i for i, m in enumerate(s_doc["meshes"]) if m.get("name") == "Oral")
    for nd in s_doc["nodes"]:
        if "mesh" in nd:
            if nd["mesh"] == hair_m_idx:
                nd["mesh"] = oral_m_idx
            elif nd["mesh"] > hair_m_idx:
                nd["mesh"] -= 1
    _write_glb(h_spoof / "head.glb", s_doc, s_blob)
    _mutate_json(
        h_spoof / "asset.json",
        lambda d: d["sha256"].__setitem__("head.glb", hashlib.sha256((h_spoof / "head.glb").read_bytes()).hexdigest()),
    )
    with pytest.raises(ValueError, match="strict 1:1 bijection"):
        validate_verified_head_bundle(h_spoof, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Concealed Hair-in-Oral primitive probe: append Hair primitive into Oral under hair_mode='none'.
    h_conceal = tmp_path / "h_conceal_hair_in_oral"
    shutil.copytree(head_copy, h_conceal)
    c_doc, c_blob = _parse_glb(h_conceal / "head.glb")
    c_hair_mi = next(i for i, m in enumerate(c_doc["meshes"]) if m.get("name") == "Hair")
    c_hair_prims = copy.deepcopy(c_doc["meshes"][c_hair_mi]["primitives"])
    c_doc["meshes"].pop(c_hair_mi)
    c_oral_mi = next(i for i, m in enumerate(c_doc["meshes"]) if m.get("name") == "Oral")
    c_doc["meshes"][c_oral_mi]["primitives"].extend(c_hair_prims)
    for nd in c_doc["nodes"]:
        if str(nd.get("name", "")).split(".")[0] == "Hair":
            nd.pop("mesh", None)
            nd["name"] = "RemovedSlot"
        elif str(nd.get("name", "")).startswith("HairGen"):
            nd["name"] = f"Empty_{nd['name'].split('_')[-1]}"
        elif "mesh" in nd and nd["mesh"] > c_hair_mi:
            nd["mesh"] -= 1
    _write_glb(h_conceal / "head.glb", c_doc, c_blob)
    (h_conceal / "Hair.png").unlink()
    _mutate_json(h_conceal / "bindings.json", lambda d: (d["textures"].pop("Hair.png", None), d.__setitem__("bones", [b for b in d["bones"] if not b.startswith("HairGen")])))
    _mutate_json(h_conceal / "report.json", lambda d: (d.__setitem__("hair_mode", "none"), d.__setitem__("hair_triangles", 0), d.__setitem__("hair", None)))
    def _sync_conceal_asset(d):
        d["hair_mode"] = "none"
        d["hair_triangles"] = 0
        d["parts"] = [p for p in d["parts"] if p != "Hair"]
        d["sha256"].pop("Hair.png", None)
        for fn in ("head.glb", "report.json", "bindings.json"):
            d["sha256"][fn] = hashlib.sha256((h_conceal / fn).read_bytes()).hexdigest()
    _mutate_json(h_conceal / "asset.json", _sync_conceal_asset)
    with pytest.raises(ValueError):
        extract_and_validate_head_licenses(h_conceal, explicit_license="MIT", strict_production_license=True)
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_conceal, explicit_head_license="MIT", strict_production_license=True)

    # Substituted Oral geometry in Hair mesh & degenerate primitive array probes ([None], [{}], [{"attributes": {}}]).
    for tag, prim_override in (
        ("oral_in_hair", "COPY_ORAL"),
        ("null_prim", [None]),
        ("empty_prim", [{}]),
        ("empty_attrs", [{"attributes": {}}]),
    ):
        h_sub = tmp_path / f"h_sub_{tag}"
        shutil.copytree(head_copy, h_sub)
        sub_doc, sub_blob = _parse_glb(h_sub / "head.glb")
        sub_hair_mi = next(i for i, m in enumerate(sub_doc["meshes"]) if m.get("name") == "Hair")
        sub_oral_mi = next(i for i, m in enumerate(sub_doc["meshes"]) if m.get("name") == "Oral")
        sub_doc["meshes"][sub_hair_mi]["primitives"] = (
            copy.deepcopy(sub_doc["meshes"][sub_oral_mi]["primitives"]) if prim_override == "COPY_ORAL" else prim_override
        )
        _write_glb(h_sub / "head.glb", sub_doc, sub_blob)
        _mutate_json(
            h_sub / "asset.json",
            lambda d: d["sha256"].__setitem__("head.glb", hashlib.sha256((h_sub / "head.glb").read_bytes()).hexdigest()),
        )
        with pytest.raises(ValueError):
            validate_verified_head_bundle(h_sub, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Hair-geometry-as-Oral under hair_mode='none' (with Oral_NPR material & recomputed hashes) must fail both entrypoints.
    h_hair_as_oral = tmp_path / "h_hair_as_oral"
    shutil.copytree(head_copy, h_hair_as_oral)
    ho_doc, ho_blob = _parse_glb(h_hair_as_oral / "head.glb")
    ho_hair_mi = next(i for i, m in enumerate(ho_doc["meshes"]) if m.get("name") == "Hair")
    ho_oral_mi = next(i for i, m in enumerate(ho_doc["meshes"]) if m.get("name") == "Oral")
    ho_hair_prim = copy.deepcopy(ho_doc["meshes"][ho_hair_mi]["primitives"][0])
    ho_hair_prim["material"] = ho_doc["meshes"][ho_oral_mi]["primitives"][0]["material"]
    # Truncate Hair index count to 2048 * 3 so total_quads stays 5587, and remove Hair mesh/material/image/texture.
    ho_doc["accessors"][ho_hair_prim["indices"]]["count"] = 2048 * 3
    ho_doc["meshes"][ho_oral_mi]["primitives"] = [ho_hair_prim]
    ho_hair_mat = next(i for i, m in enumerate(ho_doc["materials"]) if "Hair" in m.get("name", ""))
    ho_hair_img = next(i for i, im in enumerate(ho_doc["images"]) if im.get("name") == "Hair")
    ho_doc["meshes"].pop(ho_hair_mi)
    ho_doc["materials"].pop(ho_hair_mat)
    ho_doc["images"].pop(ho_hair_img)
    for m in ho_doc["meshes"]:
        for pr in m["primitives"]:
            if pr["material"] > ho_hair_mat:
                pr["material"] -= 1
    for tx in ho_doc["textures"]:
        if tx["source"] > ho_hair_img:
            tx["source"] -= 1
    for nd in ho_doc["nodes"]:
        if str(nd.get("name", "")).split(".")[0] == "Hair":
            nd.pop("mesh", None)
            nd["name"] = "RemovedSlot"
        elif str(nd.get("name", "")).startswith("HairGen"):
            nd["name"] = f"Empty_{nd['name'].split('_')[-1]}"
        elif "mesh" in nd and nd["mesh"] > ho_hair_mi:
            nd["mesh"] -= 1
    _write_glb(h_hair_as_oral / "head.glb", ho_doc, ho_blob)
    (h_hair_as_oral / "Hair.png").unlink()
    _mutate_json(h_hair_as_oral / "bindings.json", lambda d: (d["textures"].pop("Hair.png", None), d.__setitem__("bones", [b for b in d["bones"] if not b.startswith("HairGen")])))
    def _mut_ho_rep(d):
        d["hair_mode"] = "none"
        d["hair_triangles"] = 0
        d["hair"] = None
        d["blend"]["parts"].pop("Hair", None)
        d["glb"]["parts"].pop("Hair", None)
    _mutate_json(h_hair_as_oral / "report.json", _mut_ho_rep)
    def _mut_ho_asset(d):
        d["hair_mode"] = "none"
        d["hair_triangles"] = 0
        d["parts"] = [p for p in d["parts"] if p != "Hair"]
        d["sha256"].pop("Hair.png", None)
        for fn in ("head.glb", "report.json", "bindings.json"):
            d["sha256"][fn] = hashlib.sha256((h_hair_as_oral / fn).read_bytes()).hexdigest()
    _mutate_json(h_hair_as_oral / "asset.json", _mut_ho_asset)
    with pytest.raises(ValueError):
        extract_and_validate_head_licenses(h_hair_as_oral, explicit_license="MIT", strict_production_license=True)
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_hair_as_oral, explicit_head_license="MIT", strict_production_license=True)

    # glTF accessor bounds, buffer index, sparse override, degenerate indices, and license validation on [None].
    for acc_tag in ("zero_indices", "short_pos_bv", "short_idx_bv", "bad_buffer_idx", "sparse_override", "null_prim_lic_only"):
        h_acc = tmp_path / f"h_acc_{acc_tag}"
        shutil.copytree(head_copy, h_acc)
        a_doc, a_blob_ro = _parse_glb(h_acc / "head.glb")
        a_blob = bytearray(a_blob_ro)
        a_hair_mi = next(i for i, m in enumerate(a_doc["meshes"]) if m.get("name") == "Hair")
        a_pr = a_doc["meshes"][a_hair_mi]["primitives"][0]
        if acc_tag == "zero_indices":
            i_acc = a_doc["accessors"][a_pr["indices"]]
            i_bv = a_doc["bufferViews"][i_acc["bufferView"]]
            off0 = i_bv.get("byteOffset", 0) + i_acc.get("byteOffset", 0)
            bpe = {5121: 1, 5123: 2, 5125: 4}[i_acc["componentType"]]
            a_blob[off0 : off0 + i_acc["count"] * bpe] = b"\x00" * (i_acc["count"] * bpe)
        elif acc_tag == "short_pos_bv":
            p_acc = a_doc["accessors"][a_pr["attributes"]["POSITION"]]
            a_doc["bufferViews"][p_acc["bufferView"]]["byteLength"] = 12
        elif acc_tag == "short_idx_bv":
            i_acc = a_doc["accessors"][a_pr["indices"]]
            a_doc["bufferViews"][i_acc["bufferView"]]["byteLength"] = 2
        elif acc_tag == "bad_buffer_idx":
            p_acc = a_doc["accessors"][a_pr["attributes"]["POSITION"]]
            a_doc["bufferViews"][p_acc["bufferView"]]["buffer"] = 1
        elif acc_tag == "sparse_override":
            i_acc = a_doc["accessors"][a_pr["indices"]]
            i_acc["sparse"] = {"count": 1, "indices": {"bufferView": 0, "componentType": 5123}, "values": {"bufferView": 0}}
        elif acc_tag == "null_prim_lic_only":
            a_doc["meshes"][a_hair_mi]["primitives"] = [None]
            _mutate_json(h_acc / "report.json", lambda d: d["hair"].__setitem__("licenses", ["MIT"]))
        _write_glb(h_acc / "head.glb", a_doc, bytes(a_blob))
        _mutate_json(
            h_acc / "asset.json",
            lambda d: d["sha256"].__setitem__("head.glb", hashlib.sha256((h_acc / "head.glb").read_bytes()).hexdigest()),
        )
        if acc_tag == "null_prim_lic_only":
            with pytest.raises(ValueError):
                extract_and_validate_head_licenses(h_acc, explicit_license="MIT", strict_production_license=True)
        else:
            with pytest.raises(ValueError):
                validate_verified_head_bundle(h_acc, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Reindexed Oral geometry padded with repeated triangles as Hair (distinct POSITION SHA-256, 3568 tris).
    h_reidx = tmp_path / "h_reindexed_oral_as_hair"
    shutil.copytree(head_copy, h_reidx)
    r_doc, r_blob_ro = _parse_glb(h_reidx / "head.glb")
    r_blob = bytearray(r_blob_ro)
    r_hair_mi = next(i for i, m in enumerate(r_doc["meshes"]) if m.get("name") == "Hair")
    r_oral_mi = next(i for i, m in enumerate(r_doc["meshes"]) if m.get("name") == "Oral")
    r_oral_pr = r_doc["meshes"][r_oral_mi]["primitives"][0]
    r_hair_pr = r_doc["meshes"][r_hair_mi]["primitives"][0]
    # Decode Oral positions & indices, reverse vertex order, pad triangles to 3568 by repeating Oral triangles.
    op_acc = r_doc["accessors"][r_oral_pr["attributes"]["POSITION"]]
    op_bv = r_doc["bufferViews"][op_acc["bufferView"]]
    op_off = op_bv.get("byteOffset", 0) + op_acc.get("byteOffset", 0)
    op_arr = np.frombuffer(r_blob_ro, dtype="<f4", count=op_acc["count"] * 3, offset=op_off).reshape(-1, 3).copy()
    op_rev = op_arr[::-1].copy()
    oi_acc = r_doc["accessors"][r_oral_pr["indices"]]
    oi_bv = r_doc["bufferViews"][oi_acc["bufferView"]]
    oi_off = oi_bv.get("byteOffset", 0) + oi_acc.get("byteOffset", 0)
    oi_dt = {5121: np.uint8, 5123: np.uint16, 5125: np.uint32}[oi_acc["componentType"]]
    oi_tris = np.frombuffer(r_blob_ro, dtype=oi_dt, count=oi_acc["count"], offset=oi_off).reshape(-1, 3).copy()
    oi_rev = (len(op_arr) - 1 - oi_tris).astype(np.uint16)
    pad_tris = np.vstack([oi_rev, oi_rev[: 3568 - len(oi_rev)]]).astype(np.uint16)
    while len(r_blob) % 4:
        r_blob.append(0)
    new_pos_off = len(r_blob)
    new_pos_bytes = op_rev.tobytes()
    r_blob.extend(new_pos_bytes)
    while len(r_blob) % 4:
        r_blob.append(0)
    new_idx_off = len(r_blob)
    new_idx_bytes = pad_tris.tobytes()
    r_blob.extend(new_idx_bytes)
    r_doc["buffers"][0]["byteLength"] = len(r_blob)
    new_pos_bv_i = len(r_doc["bufferViews"])
    r_doc["bufferViews"].append({"buffer": 0, "byteOffset": new_pos_off, "byteLength": len(new_pos_bytes)})
    new_idx_bv_i = len(r_doc["bufferViews"])
    r_doc["bufferViews"].append({"buffer": 0, "byteOffset": new_idx_off, "byteLength": len(new_idx_bytes)})
    r_doc["accessors"][r_hair_pr["attributes"]["POSITION"]] = {
        "bufferView": new_pos_bv_i,
        "componentType": 5126,
        "count": len(op_rev),
        "type": "VEC3",
    }
    r_doc["accessors"][r_hair_pr["indices"]] = {
        "bufferView": new_idx_bv_i,
        "componentType": 5123,
        "count": int(pad_tris.size),
        "type": "SCALAR",
    }
    _write_glb(h_reidx / "head.glb", r_doc, bytes(r_blob))
    _mutate_json(
        h_reidx / "asset.json",
        lambda d: d["sha256"].__setitem__("head.glb", hashlib.sha256((h_reidx / "head.glb").read_bytes()).hexdigest()),
    )
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_reidx, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Skinned-node transform Hair-as-Oral probe (scale=[0.1,0.1,0.1], translation=[0,-0.05,0.055] on skinned Oral node).
    h_sk_oral = tmp_path / "h_skinned_hair_as_oral"
    shutil.copytree(h_hair_as_oral, h_sk_oral)
    sko_doc, sko_blob = _parse_glb(h_sk_oral / "head.glb")
    for nd in sko_doc["nodes"]:
        if str(nd.get("name", "")).split(".")[0] == "Oral":
            nd["scale"] = [0.1, 0.1, 0.1]
            nd["translation"] = [0.0, -0.05, 0.055]
    _write_glb(h_sk_oral / "head.glb", sko_doc, sko_blob)
    _mutate_json(
        h_sk_oral / "asset.json",
        lambda d: d["sha256"].__setitem__("head.glb", hashlib.sha256((h_sk_oral / "head.glb").read_bytes()).hexdigest()),
    )
    with pytest.raises(ValueError):
        extract_and_validate_head_licenses(h_sk_oral, explicit_license="MIT", strict_production_license=True)
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_sk_oral, explicit_head_license="MIT", strict_production_license=True)

    # Reindexed Eye_L substituted into skinned Hair node with translation=[0, 0.06, 0].
    h_eye_hair = tmp_path / "h_eye_as_hair_translated"
    shutil.copytree(head_copy, h_eye_hair)
    eh_doc, eh_blob_ro = _parse_glb(h_eye_hair / "head.glb")
    eh_blob = bytearray(eh_blob_ro)
    eh_hair_mi = next(i for i, m in enumerate(eh_doc["meshes"]) if m.get("name") == "Hair")
    eh_eye_mi = next(i for i, m in enumerate(eh_doc["meshes"]) if m.get("name") == "Eye_L")
    eh_eye_pr = eh_doc["meshes"][eh_eye_mi]["primitives"][0]
    eh_hair_pr = eh_doc["meshes"][eh_hair_mi]["primitives"][0]
    ep_acc = eh_doc["accessors"][eh_eye_pr["attributes"]["POSITION"]]
    ep_bv = eh_doc["bufferViews"][ep_acc["bufferView"]]
    ep_off = ep_bv.get("byteOffset", 0) + ep_acc.get("byteOffset", 0)
    ep_arr = np.frombuffer(eh_blob_ro, dtype="<f4", count=ep_acc["count"] * 3, offset=ep_off).reshape(-1, 3).copy()
    ep_rev = ep_arr[::-1].copy()
    ei_acc = eh_doc["accessors"][eh_eye_pr["indices"]]
    ei_bv = eh_doc["bufferViews"][ei_acc["bufferView"]]
    ei_off = ei_bv.get("byteOffset", 0) + ei_acc.get("byteOffset", 0)
    ei_dt = {5121: np.uint8, 5123: np.uint16, 5125: np.uint32}[ei_acc["componentType"]]
    ei_tris = np.frombuffer(eh_blob_ro, dtype=ei_dt, count=ei_acc["count"], offset=ei_off).reshape(-1, 3).copy()
    ei_rev = (len(ep_arr) - 1 - ei_tris).astype(np.uint16)
    while len(eh_blob) % 4:
        eh_blob.append(0)
    eh_p_off = len(eh_blob)
    eh_blob.extend(ep_rev.tobytes())
    while len(eh_blob) % 4:
        eh_blob.append(0)
    eh_i_off = len(eh_blob)
    eh_blob.extend(ei_rev.tobytes())
    eh_doc["buffers"][0]["byteLength"] = len(eh_blob)
    eh_p_bv = len(eh_doc["bufferViews"])
    eh_doc["bufferViews"].append({"buffer": 0, "byteOffset": eh_p_off, "byteLength": len(ep_rev.tobytes())})
    eh_i_bv = len(eh_doc["bufferViews"])
    eh_doc["bufferViews"].append({"buffer": 0, "byteOffset": eh_i_off, "byteLength": len(ei_rev.tobytes())})
    eh_hair_pr["attributes"] = copy.deepcopy(eh_eye_pr["attributes"])
    eh_hair_pr["attributes"]["POSITION"] = len(eh_doc["accessors"])
    eh_doc["accessors"].append({"bufferView": eh_p_bv, "componentType": 5126, "count": len(ep_rev), "type": "VEC3"})
    eh_hair_pr["indices"] = len(eh_doc["accessors"])
    eh_doc["accessors"].append({"bufferView": eh_i_bv, "componentType": 5123, "count": int(ei_rev.size), "type": "SCALAR"})
    for nd in eh_doc["nodes"]:
        if str(nd.get("name", "")).split(".")[0] == "Hair":
            nd["translation"] = [0.0, 0.06, 0.0]
    _write_glb(h_eye_hair / "head.glb", eh_doc, bytes(eh_blob))
    def _sync_eh_rep(d):
        d["hair_triangles"] = 1280
        d["hair"]["triangles"] = 1280
        d["hair"]["licenses"] = ["MIT"]
        d["blend"]["parts"]["Hair"]["triangles"] = 1280
        d["glb"]["parts"]["Hair"]["triangles"] = 1280
    _mutate_json(h_eye_hair / "report.json", _sync_eh_rep)
    def _sync_eh_asset(d):
        d["hair_triangles"] = 1280
        for fn in ("head.glb", "report.json"):
            d["sha256"][fn] = hashlib.sha256((h_eye_hair / fn).read_bytes()).hexdigest()
    _mutate_json(h_eye_hair / "asset.json", _sync_eh_asset)
    with pytest.raises(ValueError):
        extract_and_validate_head_licenses(h_eye_hair, explicit_license="MIT", strict_production_license=True)
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_eye_hair, explicit_head_license="MIT", strict_production_license=True)

    # Default morph collapsing geometry (-POSITION at weight 1.0) on Hair AND on Oral.
    for morph_part in ("Hair", "Oral"):
        h_mcol = tmp_path / f"h_morph_collapse_{morph_part}"
        shutil.copytree(head_copy, h_mcol)
        mc_doc, mc_blob_ro = _parse_glb(h_mcol / "head.glb")
        mc_blob = bytearray(mc_blob_ro)
        mc_mi = next(i for i, m in enumerate(mc_doc["meshes"]) if m.get("name") == morph_part)
        mc_pr = mc_doc["meshes"][mc_mi]["primitives"][0]
        mp_acc = mc_doc["accessors"][mc_pr["attributes"]["POSITION"]]
        mp_bv = mc_doc["bufferViews"][mp_acc["bufferView"]]
        mp_off = mp_bv.get("byteOffset", 0) + mp_acc.get("byteOffset", 0)
        mp_neg = (-np.frombuffer(mc_blob_ro, dtype="<f4", count=mp_acc["count"] * 3, offset=mp_off).reshape(-1, 3)).astype("<f4")
        while len(mc_blob) % 4:
            mc_blob.append(0)
        neg_off = len(mc_blob)
        mc_blob.extend(mp_neg.tobytes())
        mc_doc["buffers"][0]["byteLength"] = len(mc_blob)
        neg_bv = len(mc_doc["bufferViews"])
        mc_doc["bufferViews"].append({"buffer": 0, "byteOffset": neg_off, "byteLength": len(mp_neg.tobytes())})
        neg_acc = len(mc_doc["accessors"])
        mc_doc["accessors"].append({"bufferView": neg_bv, "componentType": 5126, "count": len(mp_neg), "type": "VEC3"})
        mc_pr.setdefault("targets", []).append({"POSITION": neg_acc})
        w_list = list(mc_doc["meshes"][mc_mi].get("weights") or [0.0] * (len(mc_pr["targets"]) - 1))
        w_list.append(1.0)
        mc_doc["meshes"][mc_mi]["weights"] = w_list
        _write_glb(h_mcol / "head.glb", mc_doc, bytes(mc_blob))
        _mutate_json(
            h_mcol / "asset.json",
            lambda d: d["sha256"].__setitem__("head.glb", hashlib.sha256((h_mcol / "head.glb").read_bytes()).hexdigest()),
        )
        with pytest.raises(ValueError):
            extract_and_validate_head_licenses(h_mcol, explicit_license="ORIGINAL-COMMERCIAL")
        with pytest.raises(ValueError):
            validate_verified_head_bundle(h_mcol, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Binary GLB 2.0 container framing & non-POSITION attribute bufferView bounds (8 probes, both entrypoints).
    for c_tag in (
        "ver_1",
        "bad_total_len",
        "bad_bin_type",
        "bin_len_overflow",
        "external_uri",
        "short_joints0",
        "short_weights0",
        "short_texcoord0",
    ):
        h_bin = tmp_path / f"h_bin_{c_tag}"
        shutil.copytree(head_copy, h_bin)
        glb_p = h_bin / "head.glb"
        if c_tag in ("ver_1", "bad_total_len", "bad_bin_type", "bin_len_overflow"):
            raw_mut = bytearray(glb_p.read_bytes())
            jlen_m = struct.unpack_from("<I", raw_mut, 12)[0]
            boff_m = 20 + jlen_m
            blen_m = struct.unpack_from("<I", raw_mut, boff_m)[0]
            if c_tag == "ver_1":
                struct.pack_into("<I", raw_mut, 4, 1)
            elif c_tag == "bad_total_len":
                struct.pack_into("<I", raw_mut, 8, 12)
            elif c_tag == "bad_bin_type":
                raw_mut[boff_m + 4 : boff_m + 8] = b"NOPE"
            elif c_tag == "bin_len_overflow":
                struct.pack_into("<I", raw_mut, boff_m, blen_m + 16)
            glb_p.write_bytes(bytes(raw_mut))
        else:
            b_doc, b_blob = _parse_glb(glb_p)
            if c_tag == "external_uri":
                b_doc["buffers"][0]["uri"] = "absent.bin"
            else:
                attr_key = {"short_joints0": "JOINTS_0", "short_weights0": "WEIGHTS_0", "short_texcoord0": "TEXCOORD_0"}[c_tag]
                acc_i_s = b_doc["meshes"][0]["primitives"][0]["attributes"][attr_key]
                b_doc["bufferViews"][b_doc["accessors"][acc_i_s]["bufferView"]]["byteLength"] = 4
            _write_glb(glb_p, b_doc, b_blob)
        _mutate_json(
            h_bin / "asset.json",
            lambda d: d["sha256"].__setitem__("head.glb", hashlib.sha256(glb_p.read_bytes()).hexdigest()),
        )
        with pytest.raises(ValueError):
            extract_and_validate_head_licenses(h_bin, explicit_license="ORIGINAL-COMMERCIAL")
        with pytest.raises(ValueError):
            validate_verified_head_bundle(h_bin, explicit_head_license="ORIGINAL-COMMERCIAL")

    # RHI verification rejects adapter-only, substring oldrhiname, and all conflicting RHI formats.
    for ue_case in ("female_stylized_npr16", "female_realistic_pbr24", "assembled_styleb_female"):
        txt = (SHOWCASE_DIR / ue_case / "ue59_rhi_evidence.txt").read_text(encoding="utf-8")
        assert _verify_d3d12_rhi_log(txt)["rhi_d3d12_ok"] is True

    real_rhi_txt = (SHOWCASE_DIR / "female_stylized_npr16" / "ue59_rhi_evidence.txt").read_text(encoding="utf-8")
    assert _verify_d3d12_rhi_log("LogD3D12RHI: Chosen D3D12 Adapter 0")["rhi_d3d12_ok"] is False
    assert _verify_d3d12_rhi_log('LogCsvProfiler: Metadata set : oldrhiname="D3D12"')["rhi_d3d12_ok"] is False
    for conflict_line in (
        'LogCsvProfiler: Display: Metadata set : rhiname="D3D11"',
        'LogCsvProfiler: Display: Metadata set : rhiname = "D3D11"',
        "LogRHI: RHI Selected: D3D11",
        "LogRHI: Display: Using D3D11 RHI",
        "LogInit: Using NULLRHI",
        "LogInit: Using NullRHI",
    ):
        assert _verify_d3d12_rhi_log(f"{real_rhi_txt}\n{conflict_line}")["rhi_d3d12_ok"] is False

    # Missing GLB revokes stale status BEFORE raising.
    ue_revoke_dir = tmp_path / "ue_revoke"
    shutil.copytree(SHOWCASE_DIR / "female_stylized_npr16", ue_revoke_dir)
    (ue_revoke_dir / "body.glb").unlink()
    with pytest.raises(FileNotFoundError):
        verify_body_or_character_in_ue59(ue_revoke_dir, glb_name="body.glb", is_character=False)
    for fname in ("asset.json", "bindings.json", "report.json"):
        revoked = json.loads((ue_revoke_dir / fname).read_text(encoding="utf-8"))
        assert revoked["engine_status"] == "pending"
        assert revoked["verified_engine"] is None
    assert json.loads((ue_revoke_dir / "report.json").read_text(encoding="utf-8"))["passed"] is False
    assert json.loads((ue_revoke_dir / "ue59_report.json").read_text(encoding="utf-8"))["passed"] is False

    # Interrupted revocation: corrupting ANY one of the 4 JSON files still revokes ALL readable siblings AND raises ValueError.
    for corrupt_target in ("asset.json", "bindings.json", "report.json", "ue59_report.json"):
        c_dir = tmp_path / f"corrupt_{corrupt_target.replace('.', '_')}"
        shutil.copytree(SHOWCASE_DIR / "female_stylized_npr16", c_dir)
        (c_dir / corrupt_target).write_text("{corrupt json", encoding="utf-8")
        with pytest.raises(ValueError, match="Manifest error"):
            verify_body_or_character_in_ue59(c_dir, glb_name="body.glb", is_character=False)
        for sibling in ("asset.json", "bindings.json", "report.json"):
            if sibling == corrupt_target:
                continue
            sdoc = json.loads((c_dir / sibling).read_text(encoding="utf-8"))
            assert sdoc["engine_status"] == "pending"
            assert sdoc["verified_engine"] is None
            if sibling == "report.json":
                assert sdoc["passed"] is False
        if corrupt_target == "ue59_report.json":
            assert not (c_dir / "ue59_report.json").exists()
        else:
            assert json.loads((c_dir / "ue59_report.json").read_text(encoding="utf-8"))["passed"] is False

    # Deep adversarial probes for RHI failures, Skin material overrides, binary morphs, skeletal provenance, and quantized weights.
    # Negated/failed D3D12 init and default-RHI conflict declarations.
    assert _verify_d3d12_rhi_log("Not Creating D3D12 RHI")["rhi_d3d12_ok"] is False
    assert _verify_d3d12_rhi_log("LogD3D12RHI: Error: Failed Creating D3D12 RHI")["rhi_d3d12_ok"] is False
    for extra_conflict in (
        "Using Vulkan as default RHI.",
        "LogD3D12RHI: Error: Failed Creating D3D12 RHI",
        "DefaultGraphicsRHI=DefaultGraphicsRHI_Vulkan",
        "Using BogusBackend as default RHI.",
    ):
        assert _verify_d3d12_rhi_log(f"{real_rhi_txt}\n{extra_conflict}")["rhi_d3d12_ok"] is False

    # Unreachable decoy Skin mesh + renamed Face with MAT_Body, plus image/texCoord/scene/URI/buffer0 probes.
    mat_dir2 = tmp_path / "mat_neg2"
    mat_dir2.mkdir()
    shutil.copyfile(char_src / "Skin.png", mat_dir2 / "Skin.png")
    shutil.copyfile(char_src / "FaceSDF_Map.png", mat_dir2 / "FaceSDF_Map.png")
    c_doc, c_blob = _parse_glb(char_src / "character.glb")
    assert _inspect_character_glb_skin_material(char_src / "character.glb", mat_dir2)["valid"] is True

    # Decoy unreachable Skin + visible Face bound to MAT_Body
    decoy_doc = copy.deepcopy(c_doc)
    sk_mi = next(i for i, m in enumerate(decoy_doc["meshes"]) if str(m.get("name", "")).split(".")[0] == "Skin")
    sk_ni = next(i for i, nd in enumerate(decoy_doc["nodes"]) if nd.get("mesh") == sk_mi)
    decoy_mesh = copy.deepcopy(decoy_doc["meshes"][sk_mi])
    decoy_doc["meshes"][sk_mi]["name"] = "Face"
    decoy_doc["nodes"][sk_ni]["name"] = "Face"
    for pr in decoy_doc["meshes"][sk_mi]["primitives"]:
        pr["material"] = body_mat_idx
    decoy_mi = len(decoy_doc["meshes"])
    decoy_doc["meshes"].append(decoy_mesh)
    decoy_doc["nodes"].append({"name": "Skin", "mesh": decoy_mi, "skin": 0})
    decoy_glb = mat_dir2 / "decoy_skin.glb"
    _write_glb(decoy_glb, decoy_doc, c_blob)
    assert _inspect_character_glb_skin_material(decoy_glb, mat_dir2)["valid"] is False

    for h7_tag in ("img_buf1", "bad_texcoord", "missing_scene", "external_img_uri", "undersized_buf0"):
        m7_doc = copy.deepcopy(c_doc)
        sk_m7 = next(m for m in m7_doc["meshes"] if str(m.get("name", "")).split(".")[0] == "Skin")
        sk_mat_i = sk_m7["primitives"][0]["material"]
        sk_tex_i = m7_doc["materials"][sk_mat_i]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
        sk_img_i = m7_doc["textures"][sk_tex_i]["source"]
        if h7_tag == "img_buf1":
            m7_doc["bufferViews"][m7_doc["images"][sk_img_i]["bufferView"]]["buffer"] = 1
        elif h7_tag == "bad_texcoord":
            m7_doc["materials"][sk_mat_i]["pbrMetallicRoughness"]["baseColorTexture"]["texCoord"] = 5
        elif h7_tag == "missing_scene":
            m7_doc.pop("scene", None)
        elif h7_tag == "external_img_uri":
            m7_doc["images"][sk_img_i]["uri"] = "Skin.png"
        elif h7_tag == "undersized_buf0":
            m7_doc["buffers"][0]["byteLength"] = 16
        m7_glb = mat_dir2 / f"h7_{h7_tag}.glb"
        _write_glb(m7_glb, m7_doc, c_blob)
        assert _inspect_character_glb_skin_material(m7_glb, mat_dir2)["valid"] is False

    # Binary GLB morph targetNames substituted with 18 fake names, or canonical names with zeroed POSITION deltas.
    def _sync_head_glb_sha(hdir_p: Path) -> None:
        _mutate_json(
            hdir_p / "asset.json",
            lambda d: d["sha256"].__setitem__("head.glb", hashlib.sha256((hdir_p / "head.glb").read_bytes()).hexdigest()),
        )

    h_fake_tn = tmp_path / "h_h3_fake_target_names"
    shutil.copytree(head_copy, h_fake_tn)
    ft_doc, ft_blob = _parse_glb(h_fake_tn / "head.glb")
    fake_map = {c: f"FakeCtrl_{i:02d}" for i, c in enumerate(CANONICAL_HEAD_CONTROLS_18)}
    for m in ft_doc["meshes"]:
        tn = (m.get("extras") or {}).get("targetNames")
        if tn:
            m["extras"]["targetNames"] = [fake_map.get(str(x), f"Fake_{x}") for x in tn]
    _write_glb(h_fake_tn / "head.glb", ft_doc, ft_blob)
    _sync_head_glb_sha(h_fake_tn)
    with pytest.raises(ValueError):
        extract_and_validate_head_licenses(h_fake_tn, explicit_license="ORIGINAL-COMMERCIAL")
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_fake_tn, explicit_head_license="ORIGINAL-COMMERCIAL")

    h_zero_m = tmp_path / "h_h3_zeroed_morphs"
    shutil.copytree(head_copy, h_zero_m)
    zm_doc, zm_blob_ro = _parse_glb(h_zero_m / "head.glb")
    zm_blob = bytearray(zm_blob_ro)
    for m in zm_doc["meshes"]:
        for pr in m.get("primitives", []):
            for tgt in pr.get("targets", []):
                ai = tgt.get("POSITION")
                if ai is None:
                    continue
                acc = zm_doc["accessors"][ai]
                if "bufferView" in acc:
                    bv = zm_doc["bufferViews"][acc["bufferView"]]
                    off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
                    ln = acc["count"] * 12
                    zm_blob[off : off + ln] = b"\x00" * ln
                if "sparse" in acc and acc["sparse"]:
                    sp = acc["sparse"]
                    vbv = zm_doc["bufferViews"][sp["values"]["bufferView"]]
                    voff = vbv.get("byteOffset", 0) + sp["values"].get("byteOffset", 0)
                    vln = sp["count"] * 12
                    zm_blob[voff : voff + vln] = b"\x00" * vln
    _write_glb(h_zero_m / "head.glb", zm_doc, bytes(zm_blob))
    _sync_head_glb_sha(h_zero_m)
    with pytest.raises(ValueError):
        extract_and_validate_head_licenses(h_zero_m, explicit_license="ORIGINAL-COMMERCIAL")
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_zero_m, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Verify parse_glb_morph_target_map also rejects fake morph names on character.glb.
    c_fake_doc = copy.deepcopy(c_doc)
    for m in c_fake_doc["meshes"]:
        tn = (m.get("extras") or {}).get("targetNames")
        if tn:
            m["extras"]["targetNames"] = [fake_map.get(str(x), f"Fake_{x}") for x in tn]
    c_fake_glb = mat_dir2 / "char_fake_morphs.glb"
    _write_glb(c_fake_glb, c_fake_doc, c_blob)
    with pytest.raises(ValueError):
        parse_glb_morph_target_map(c_fake_glb, require_canonical_18=True)

    # Unreferenced decoy vertices inflating Hair breadth, Hair displaced +2m, swapped eye joints,
    # duplicate eye.L joint name, secondary scene, empty default scene, sparse target, misaligned sparse float,
    # FLOAT normalized weights, 4 undeclared BIN bytes, and asset.version='1.0'.
    # (i) Reindexed Eye_L baked +0.06 Y with head weights + 2 unreferenced decoy vertices matching Hair bounds
    h_unref_v = tmp_path / "h_h8_eye_as_hair_unref_verts"
    shutil.copytree(head_copy, h_unref_v)
    uv_doc, uv_blob_ro = _parse_glb(h_unref_v / "head.glb")
    uv_blob = bytearray(uv_blob_ro)
    uv_hair_mi = next(i for i, m in enumerate(uv_doc["meshes"]) if m.get("name") == "Hair")
    uv_eye_mi = next(i for i, m in enumerate(uv_doc["meshes"]) if m.get("name") == "Eye_L")
    uv_eye_pr = uv_doc["meshes"][uv_eye_mi]["primitives"][0]
    uv_hair_pr = uv_doc["meshes"][uv_hair_mi]["primitives"][0]
    head_j_idx = next(
        k for k, ji in enumerate(uv_doc["skins"][0]["joints"]) if uv_doc["nodes"][ji].get("name") == "head"
    )
    ep_acc2 = uv_doc["accessors"][uv_eye_pr["attributes"]["POSITION"]]
    ep_bv2 = uv_doc["bufferViews"][ep_acc2["bufferView"]]
    ep_arr2 = np.frombuffer(
        uv_blob_ro, dtype="<f4", count=ep_acc2["count"] * 3, offset=ep_bv2.get("byteOffset", 0) + ep_acc2.get("byteOffset", 0)
    ).reshape(-1, 3).copy()
    ep_arr2[:, 1] += 0.06
    decoy_pts = np.array([[-0.132, -0.096, -0.118], [0.135, 0.155, 0.125]], dtype="<f4")
    ep_ext = np.vstack([ep_arr2, decoy_pts]).astype("<f4")
    n_ext = len(ep_ext)
    nrm_ext = np.tile(np.array([[0.0, 1.0, 0.0]], dtype="<f4"), (n_ext, 1))
    tc_ext = np.zeros((n_ext, 2), dtype="<f4")
    j_ext = np.zeros((n_ext, 4), dtype=np.uint8)
    j_ext[:, 0] = head_j_idx
    w_ext = np.zeros((n_ext, 4), dtype="<f4")
    w_ext[:, 0] = 1.0
    ei_acc2 = uv_doc["accessors"][uv_eye_pr["indices"]]
    ei_bv2 = uv_doc["bufferViews"][ei_acc2["bufferView"]]
    ei_dt2 = {5121: np.uint8, 5123: np.uint16, 5125: np.uint32}[ei_acc2["componentType"]]
    ei_arr2 = np.frombuffer(
        uv_blob_ro, dtype=ei_dt2, count=ei_acc2["count"], offset=ei_bv2.get("byteOffset", 0) + ei_acc2.get("byteOffset", 0)
    ).astype(np.uint16).copy()

    def _append_acc(doc_t: dict, blob_t: bytearray, arr_t: np.ndarray, ctype: int, tp: str) -> int:
        while len(blob_t) % 4:
            blob_t.append(0)
        off_t = len(blob_t)
        raw_b = np.ascontiguousarray(arr_t).tobytes()
        blob_t.extend(raw_b)
        bv_idx_t = len(doc_t["bufferViews"])
        doc_t["bufferViews"].append({"buffer": 0, "byteOffset": off_t, "byteLength": len(raw_b)})
        acc_idx_t = len(doc_t["accessors"])
        doc_t["accessors"].append({"bufferView": bv_idx_t, "componentType": ctype, "count": int(arr_t.shape[0]), "type": tp})
        return acc_idx_t

    uv_hair_pr["attributes"] = {
        "POSITION": _append_acc(uv_doc, uv_blob, ep_ext, 5126, "VEC3"),
        "NORMAL": _append_acc(uv_doc, uv_blob, nrm_ext, 5126, "VEC3"),
        "TEXCOORD_0": _append_acc(uv_doc, uv_blob, tc_ext, 5126, "VEC2"),
        "TEXCOORD_1": _append_acc(uv_doc, uv_blob, tc_ext, 5126, "VEC2"),
        "JOINTS_0": _append_acc(uv_doc, uv_blob, j_ext, 5121, "VEC4"),
        "WEIGHTS_0": _append_acc(uv_doc, uv_blob, w_ext, 5126, "VEC4"),
    }
    uv_hair_pr["indices"] = _append_acc(uv_doc, uv_blob, ei_arr2, 5123, "SCALAR")
    uv_doc["buffers"][0]["byteLength"] = len(uv_blob)
    _write_glb(h_unref_v / "head.glb", uv_doc, bytes(uv_blob))
    def _sync_uv_rep(d):
        d["hair_triangles"] = 1280
        d["hair"]["triangles"] = 1280
        d["blend"]["parts"]["Hair"]["triangles"] = 1280
        d["glb"]["parts"]["Hair"]["triangles"] = 1280
    _mutate_json(h_unref_v / "report.json", _sync_uv_rep)
    def _sync_uv_asset(d):
        d["hair_triangles"] = 1280
        for fn in ("head.glb", "report.json"):
            d["sha256"][fn] = hashlib.sha256((h_unref_v / fn).read_bytes()).hexdigest()
    _mutate_json(h_unref_v / "asset.json", _sync_uv_asset)
    with pytest.raises(ValueError):
        extract_and_validate_head_licenses(h_unref_v, explicit_license="ORIGINAL-COMMERCIAL")
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_unref_v, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Remaining single-field/binary glTF mutations (both head entrypoints).
    for h8_tag in (
        "hair_shift_2m",
        "swap_eye_joints",
        "dup_eyeL_on_hair_joint",
        "secondary_scene",
        "empty_default_scene",
        "sparse_target",
        "sparse_misaligned",
        "float_norm_weights",
        "extra_4_bin_bytes",
        "asset_ver_1",
    ):
        h8_dir = tmp_path / f"h_h8_{h8_tag}"
        shutil.copytree(head_copy, h8_dir)
        d8, b8_ro = _parse_glb(h8_dir / "head.glb")
        b8 = bytearray(b8_ro)
        if h8_tag == "hair_shift_2m":
            hm_pr = next(m for m in d8["meshes"] if m["name"] == "Hair")["primitives"][0]
            pa = d8["accessors"][hm_pr["attributes"]["POSITION"]]
            pbv = d8["bufferViews"][pa["bufferView"]]
            poff = pbv.get("byteOffset", 0) + pa.get("byteOffset", 0)
            pts = np.frombuffer(b8_ro, dtype="<f4", count=pa["count"] * 3, offset=poff).reshape(-1, 3).copy()
            pts[:, 0] += 2.0
            b8[poff : poff + len(pts.tobytes())] = pts.tobytes()
        elif h8_tag == "swap_eye_joints":
            el_ni = next(i for i, nd in enumerate(d8["nodes"]) if nd.get("name") == "eye.L")
            er_ni = next(i for i, nd in enumerate(d8["nodes"]) if nd.get("name") == "eye.R")
            d8["nodes"][el_ni]["name"], d8["nodes"][er_ni]["name"] = "eye.R", "eye.L"
        elif h8_tag == "dup_eyeL_on_hair_joint":
            hg_ni = next(i for i, nd in enumerate(d8["nodes"]) if str(nd.get("name", "")).startswith("HairGen_"))
            d8["nodes"][hg_ni]["name"] = "eye.L"
        elif h8_tag == "secondary_scene":
            hr_ni = next(i for i, nd in enumerate(d8["nodes"]) if nd.get("name") == "Hair")
            for nd in d8["nodes"]:
                if "children" in nd and hr_ni in nd["children"]:
                    nd["children"] = [c for c in nd["children"] if c != hr_ni]
            d8["scenes"].append({"name": "Extra", "nodes": [hr_ni]})
        elif h8_tag == "empty_default_scene":
            d8["scenes"][0]["nodes"] = []
        elif h8_tag == "sparse_target":
            sp_acc = next(a for a in d8["accessors"] if "sparse" in a)
            d8["bufferViews"][sp_acc["sparse"]["values"]["bufferView"]]["target"] = 34962
        elif h8_tag == "sparse_misaligned":
            sp_acc = next(a for a in d8["accessors"] if "sparse" in a)
            sp_acc["sparse"]["values"]["byteOffset"] = 2
            d8["bufferViews"][sp_acc["sparse"]["values"]["bufferView"]]["byteLength"] += 2
            b8.extend(b"\x00\x00\x00\x00")
            d8["buffers"][0]["byteLength"] = len(b8)
        elif h8_tag == "float_norm_weights":
            w_acc_i = d8["meshes"][0]["primitives"][0]["attributes"]["WEIGHTS_0"]
            d8["accessors"][w_acc_i]["normalized"] = True
        elif h8_tag == "extra_4_bin_bytes":
            b8.extend(b"\x00\x00\x00\x00")  # buffers[0].byteLength intentionally unchanged -> 4 extra BIN bytes
        elif h8_tag == "asset_ver_1":
            d8["asset"]["version"] = "1.0"
        _write_glb(h8_dir / "head.glb", d8, bytes(b8))
        _sync_head_glb_sha(h8_dir)
        with pytest.raises(ValueError):
            extract_and_validate_head_licenses(h8_dir, explicit_license="ORIGINAL-COMMERCIAL")
        with pytest.raises(ValueError):
            validate_verified_head_bundle(h8_dir, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Concealed closed Hair components spliced into Eyebrow_Eyelash primitive (even with valid head joint & extended morphs).
    h_conceal = tmp_path / "h_h4_concealed_hair_in_eyebrow"
    shutil.copytree(head_copy, h_conceal)
    hc_doc, hc_blob_ro = _parse_glb(h_conceal / "head.glb")
    hc_blob = bytearray(hc_blob_ro)
    hc_eb_mi = next(i for i, m in enumerate(hc_doc["meshes"]) if m["name"] == "Eyebrow_Eyelash")
    hc_hr_mi = next(i for i, m in enumerate(hc_doc["meshes"]) if m["name"] == "Hair")
    hc_eb_pr = hc_doc["meshes"][hc_eb_mi]["primitives"][0]
    hc_hr_pr = hc_doc["meshes"][hc_hr_mi]["primitives"][0]
    # Read Eyebrow & Hair base vertices/indices and splice a closed Hair copy shifted +0.002m into Eyebrow_Eyelash
    def _read_vec(doc_r: dict, blob_r: bytes, ai_r: int, dtype_r, cols_r: int) -> np.ndarray:
        a_r = doc_r["accessors"][ai_r]
        bv_r = doc_r["bufferViews"][a_r["bufferView"]]
        arr_r = np.frombuffer(blob_r, dtype=dtype_r, count=a_r["count"] * cols_r, offset=bv_r.get("byteOffset", 0) + a_r.get("byteOffset", 0))
        return arr_r.reshape(-1, cols_r).copy() if cols_r > 1 else arr_r.copy()

    eb_pos = _read_vec(hc_doc, hc_blob_ro, hc_eb_pr["attributes"]["POSITION"], "<f4", 3)
    hr_pos = _read_vec(hc_doc, hc_blob_ro, hc_hr_pr["attributes"]["POSITION"], "<f4", 3) + np.array([0.002, 0.0, 0.0], dtype="<f4")
    eb_idx = _read_vec(hc_doc, hc_blob_ro, hc_eb_pr["indices"], np.uint16, 1).astype(np.uint16)
    hr_idx = (_read_vec(hc_doc, hc_blob_ro, hc_hr_pr["indices"], np.uint16, 1).astype(np.uint32) + len(eb_pos)).astype(np.uint16)
    comb_pos = np.vstack([eb_pos, hr_pos]).astype("<f4")
    comb_idx = np.concatenate([eb_idx, hr_idx]).astype(np.uint16)
    n_comb = len(comb_pos)
    eb_j_idx = next(k for k, ji in enumerate(hc_doc["skins"][0]["joints"]) if hc_doc["nodes"][ji].get("name") == "head")
    hc_eb_pr["attributes"] = {
        "POSITION": _append_acc(hc_doc, hc_blob, comb_pos, 5126, "VEC3"),
        "NORMAL": _append_acc(hc_doc, hc_blob, np.tile(np.array([[0.0, 0.0, 1.0]], dtype="<f4"), (n_comb, 1)), 5126, "VEC3"),
        "TEXCOORD_0": _append_acc(hc_doc, hc_blob, np.zeros((n_comb, 2), dtype="<f4"), 5126, "VEC2"),
        "TEXCOORD_1": _append_acc(hc_doc, hc_blob, np.zeros((n_comb, 2), dtype="<f4"), 5126, "VEC2"),
        "JOINTS_0": _append_acc(hc_doc, hc_blob, np.column_stack([np.full(n_comb, eb_j_idx, dtype=np.uint8), np.zeros((n_comb, 3), dtype=np.uint8)]), 5121, "VEC4"),
        "WEIGHTS_0": _append_acc(hc_doc, hc_blob, np.column_stack([np.ones(n_comb, dtype="<f4"), np.zeros((n_comb, 3), dtype="<f4")]), 5126, "VEC4"),
    }
    hc_eb_pr["indices"] = _append_acc(hc_doc, hc_blob, comb_idx, 5123, "SCALAR")
    # Extend each Eyebrow morph target accessor count to n_comb (dense zeros padded on Hair vertices)
    for ti_e, tgt_e in enumerate(hc_eb_pr["targets"]):
        old_a = hc_doc["accessors"][tgt_e["POSITION"]]
        d_ext = np.zeros((n_comb, 3), dtype="<f4")
        d_ext[ti_e % len(eb_pos), 1] = 0.008
        tgt_e["POSITION"] = _append_acc(hc_doc, hc_blob, d_ext, 5126, "VEC3")
    hc_doc["buffers"][0]["byteLength"] = len(hc_blob)
    _write_glb(h_conceal / "head.glb", hc_doc, bytes(hc_blob))
    comb_eb_q = len(comb_idx) // 6
    def _sync_hc_rep(d):
        d["blend"]["parts"]["Eyebrow_Eyelash"]["quads"] = comb_eb_q
        d["glb"]["parts"]["Eyebrow_Eyelash"]["quads"] = comb_eb_q
        d["total_quads"] = sum(d["glb"]["parts"][p]["quads"] for p in ("Skin", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral"))
    _mutate_json(h_conceal / "report.json", _sync_hc_rep)
    new_tot_q = json.loads((h_conceal / "report.json").read_text(encoding="utf-8"))["total_quads"]
    def _sync_hc_asset(d):
        d["total_quads"] = new_tot_q
        for fn in ("head.glb", "report.json"):
            d["sha256"][fn] = hashlib.sha256((h_conceal / fn).read_bytes()).hexdigest()
    _mutate_json(h_conceal / "asset.json", _sync_hc_asset)
    with pytest.raises(ValueError):
        extract_and_validate_head_licenses(h_conceal, explicit_license="ORIGINAL-COMMERCIAL")
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_conceal, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Body & character effective skinned/morphed AABB and accessor bounds validation.
    for b_tag in (
        "neg_morph_collapse",
        "ibm_shift_250mm",
        "pos_shift_plus_node_trs",
        "zero_weights",
        "removed_skin",
        "short_pos_bv",
        "short_joints_bv",
        "short_weights_bv",
        "short_tc_bv",
        "short_idx_bv",
        "short_ibm_bv",
    ):
        bm_dir = tmp_path / f"b_m13_{b_tag}"
        shutil.copytree(pbr_copy, bm_dir)
        bd, bb_ro = _parse_glb(bm_dir / "body.glb")
        bb = bytearray(bb_ro)
        b_pr = bd["meshes"][0]["primitives"][0]
        b_ni = next(i for i, nd in enumerate(bd["nodes"]) if nd.get("mesh") == 0)
        if b_tag == "neg_morph_collapse":
            bp_acc = bd["accessors"][b_pr["attributes"]["POSITION"]]
            bp_bv = bd["bufferViews"][bp_acc["bufferView"]]
            bp_arr = np.frombuffer(bb_ro, dtype="<f4", count=bp_acc["count"] * 3, offset=bp_bv.get("byteOffset", 0) + bp_acc.get("byteOffset", 0)).reshape(-1, 3)
            neg_ai = _append_acc(bd, bb, (-bp_arr).astype("<f4"), 5126, "VEC3")
            b_pr["targets"] = [{"POSITION": neg_ai}]
            bd["meshes"][0]["weights"] = [1.0]
            bd["buffers"][0]["byteLength"] = len(bb)
        elif b_tag == "ibm_shift_250mm":
            ia = bd["accessors"][bd["skins"][0]["inverseBindMatrices"]]
            ibv = bd["bufferViews"][ia["bufferView"]]
            ioff = ibv.get("byteOffset", 0) + ia.get("byteOffset", 0)
            ibms = np.frombuffer(bb_ro, dtype="<f4", count=ia["count"] * 16, offset=ioff).reshape(-1, 4, 4).copy()
            ibms[:, 3, 1] += 0.25
            bb[ioff : ioff + len(ibms.tobytes())] = ibms.tobytes()
        elif b_tag == "pos_shift_plus_node_trs":
            pa = bd["accessors"][b_pr["attributes"]["POSITION"]]
            pbv = bd["bufferViews"][pa["bufferView"]]
            poff = pbv.get("byteOffset", 0) + pa.get("byteOffset", 0)
            pts = np.frombuffer(bb_ro, dtype="<f4", count=pa["count"] * 3, offset=poff).reshape(-1, 3).copy()
            pts[:, 1] += 0.25
            bb[poff : poff + len(pts.tobytes())] = pts.tobytes()
            bd["nodes"][b_ni]["translation"] = [0.0, -0.25, 0.0]
        elif b_tag == "zero_weights":
            wa = bd["accessors"][b_pr["attributes"]["WEIGHTS_0"]]
            wbv = bd["bufferViews"][wa["bufferView"]]
            woff = wbv.get("byteOffset", 0) + wa.get("byteOffset", 0)
            bb[woff : woff + wa["count"] * 16] = b"\x00" * (wa["count"] * 16)
        elif b_tag == "removed_skin":
            bd["nodes"][b_ni].pop("skin", None)
        elif b_tag in ("short_pos_bv", "short_joints_bv", "short_weights_bv", "short_tc_bv"):
            ak = {"short_pos_bv": "POSITION", "short_joints_bv": "JOINTS_0", "short_weights_bv": "WEIGHTS_0", "short_tc_bv": "TEXCOORD_0"}[b_tag]
            bd["bufferViews"][bd["accessors"][b_pr["attributes"][ak]]["bufferView"]]["byteLength"] = 4
        elif b_tag == "short_idx_bv":
            bd["bufferViews"][bd["accessors"][b_pr["indices"]]["bufferView"]]["byteLength"] = 4
        elif b_tag == "short_ibm_bv":
            bd["bufferViews"][bd["accessors"][bd["skins"][0]["inverseBindMatrices"]]["bufferView"]]["byteLength"] = 16
        _write_glb(bm_dir / "body.glb", bd, bytes(bb))
        _mutate_json(
            bm_dir / "asset.json",
            lambda d: d.__setitem__("glb_sha256", hashlib.sha256((bm_dir / "body.glb").read_bytes()).hexdigest()),
        )
        with pytest.raises(ValueError):
            validate_verified_body_bundle(bm_dir)

    # Assembled character with collapsed Hair morph must be rejected by extract_glb_world_aabb_m.
    ch_doc = copy.deepcopy(c_doc)
    ch_blob = bytearray(c_blob)
    ch_hr_mi = next(i for i, m in enumerate(ch_doc["meshes"]) if m["name"] == "Hair")
    ch_hr_pr = ch_doc["meshes"][ch_hr_mi]["primitives"][0]
    hp_a = ch_doc["accessors"][ch_hr_pr["attributes"]["POSITION"]]
    hp_bv = ch_doc["bufferViews"][hp_a["bufferView"]]
    hp_arr = np.frombuffer(c_blob, dtype="<f4", count=hp_a["count"] * 3, offset=hp_bv.get("byteOffset", 0) + hp_a.get("byteOffset", 0)).reshape(-1, 3)
    ch_neg_ai = _append_acc(ch_doc, ch_blob, (-hp_arr).astype("<f4"), 5126, "VEC3")
    ch_hr_pr["targets"] = [{"POSITION": ch_neg_ai}]
    ch_doc["meshes"][ch_hr_mi]["weights"] = [1.0]
    ch_doc["buffers"][0]["byteLength"] = len(ch_blob)
    ch_bad_glb = mat_dir2 / "char_hair_morph_collapse.glb"
    _write_glb(ch_bad_glb, ch_doc, bytes(ch_blob))
    with pytest.raises(ValueError):
        extract_glb_world_aabb_m(ch_bad_glb)

    # Passive RHI initialization failures, optional articles, and explicit DynamicRHI assignments.
    for ue_case in ("female_stylized_npr16", "female_realistic_pbr24", "assembled_styleb_female"):
        base_rhi = (SHOWCASE_DIR / ue_case / "ue59_rhi_evidence.txt").read_text(encoding="utf-8")
        for passive_conflict in (
            "LogRHI: Display: Failed to initialize the D3D12 RHI.",
            "LogD3D12RHI: Warning: D3D12 RHI could not be initialized.",
            "LogRHI: Display: DynamicRHI=Vulkan",
        ):
            assert _verify_d3d12_rhi_log(f"{base_rhi}\n{passive_conflict}")["rhi_d3d12_ok"] is False

    # Exact UE imported morph inventory enforcement rejects 17 controls, fake names, and 19th unexpected morph.
    canon_map = {f"0:{i}": nm for i, nm in enumerate(CANONICAL_HEAD_CONTROLS_18)}
    assert _validate_ue59_imported_morph_inventory(
        {"morph_count": 18, "morph_names": list(CANONICAL_HEAD_CONTROLS_18)}, canon_map, is_character=True
    ) is True
    assert _validate_ue59_imported_morph_inventory(
        {"morph_count": 17, "morph_names": list(CANONICAL_HEAD_CONTROLS_18[:17])}, canon_map, is_character=True
    ) is False
    assert _validate_ue59_imported_morph_inventory(
        {"morph_count": 18, "morph_names": [f"Fake_{i}" for i in range(18)]}, canon_map, is_character=True
    ) is False
    assert _validate_ue59_imported_morph_inventory(
        {"morph_count": 19, "morph_names": [*CANONICAL_HEAD_CONTROLS_18, "UnexpectedExtra"]},
        canon_map,
        is_character=True,
    ) is False

    # Signed-zero (-0.0 vs +0.0) identical gaze controls must fail duplicate and directional morph validation.
    h_sz = tmp_path / "h_signed_zero_gaze"
    shutil.copytree(head_copy, h_sz)
    sz_doc, sz_blob_ro = _parse_glb(h_sz / "head.glb")
    sz_blob = bytearray(sz_blob_ro)
    for en in ("Eye_L", "Eye_R"):
        em = next(m for m in sz_doc["meshes"] if m["name"] == en)
        e_tgts = em["primitives"][0]["targets"]
        a0 = sz_doc["accessors"][e_tgts[0]["POSITION"]]
        bv0 = sz_doc["bufferViews"][a0["bufferView"]]
        base_d = np.frombuffer(sz_blob_ro, dtype="<f4", count=a0["count"] * 3, offset=bv0.get("byteOffset", 0) + a0.get("byteOffset", 0)).reshape(-1, 3).copy()
        for ti_g in range(1, len(e_tgts)):
            d_mut = base_d.copy()
            zero_mask = d_mut == 0.0
            z_idx = np.argwhere(zero_mask)
            if len(z_idx) >= ti_g:
                r_z, c_z = z_idx[ti_g - 1]
                d_mut[r_z, c_z] = np.float32(-0.0)
            ai_g = e_tgts[ti_g]["POSITION"]
            ag = sz_doc["accessors"][ai_g]
            bvg = sz_doc["bufferViews"][ag["bufferView"]]
            off_g = bvg.get("byteOffset", 0) + ag.get("byteOffset", 0)
            sz_blob[off_g : off_g + len(d_mut.tobytes())] = d_mut.tobytes()
    _write_glb(h_sz / "head.glb", sz_doc, bytes(sz_blob))
    _sync_head_glb_sha(h_sz)
    assert _inspect_head_glb_inventory(h_sz / "head.glb", head_dir=h_sz)["bijection_valid"] is False
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_sz, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Quantized UINT16 skin weights summing to 64512/65535 with position compensation must fail body AABB validation.
    b_q16 = tmp_path / "b_quantized_u16_weights"
    shutil.copytree(pbr_copy, b_q16)
    qd, qb_ro = _parse_glb(b_q16 / "body.glb")
    qb = bytearray(qb_ro)
    q_pr = qd["meshes"][0]["primitives"][0]
    q_wa = qd["accessors"][q_pr["attributes"]["WEIGHTS_0"]]
    q_wbv = qd["bufferViews"][q_wa["bufferView"]]
    wf = np.frombuffer(qb_ro, dtype="<f4", count=q_wa["count"] * 4, offset=q_wbv.get("byteOffset", 0) + q_wa.get("byteOffset", 0)).reshape(-1, 4).copy()
    wu16 = np.rint(wf * 64512.0).astype(np.int64)
    wu16[:, 0] += 64512 - wu16.sum(axis=1)
    wu16 = np.clip(wu16, 0, 65535).astype("<u2")
    q_w_ai = _append_acc(qd, qb, wu16, 5123, "VEC4")
    qd["accessors"][q_w_ai]["normalized"] = True
    q_pr["attributes"]["WEIGHTS_0"] = q_w_ai
    q_pa = qd["accessors"][q_pr["attributes"]["POSITION"]]
    q_pbv = qd["bufferViews"][q_pa["bufferView"]]
    q_poff = q_pbv.get("byteOffset", 0) + q_pa.get("byteOffset", 0)
    q_pts = (np.frombuffer(qb_ro, dtype="<f4", count=q_pa["count"] * 3, offset=q_poff).reshape(-1, 3) * (65535.0 / 64512.0)).astype("<f4")
    qb[q_poff : q_poff + len(q_pts.tobytes())] = q_pts.tobytes()
    qd["buffers"][0]["byteLength"] = len(qb)
    _write_glb(b_q16 / "body.glb", qd, bytes(qb))
    with pytest.raises(ValueError):
        extract_glb_world_aabb_m(b_q16 / "body.glb")
    _mutate_json(b_q16 / "asset.json", lambda d: d.__setitem__("glb_sha256", hashlib.sha256((b_q16 / "body.glb").read_bytes()).hexdigest()))
    with pytest.raises(ValueError):
        validate_verified_body_bundle(b_q16)

    # Skin material overrides: KHR_texture_transform UV override, MASK + zero alpha, zeroed TEXCOORD_1, missing mimeType.
    for mat_mut_tag in ("khr_tex_transform", "mask_zero_alpha", "zero_uv1", "missing_mime"):
        md = copy.deepcopy(c_doc)
        mb = bytearray(c_blob)
        sm = next(m for m in md["meshes"] if m["name"] == "Skin")
        spr = sm["primitives"][0]
        smat = md["materials"][spr["material"]]
        if mat_mut_tag == "khr_tex_transform":
            md["extensionsUsed"] = list(set(md.get("extensionsUsed", [])) | {"KHR_texture_transform"})
            md["extensionsRequired"] = ["KHR_texture_transform"]
            smat["pbrMetallicRoughness"]["baseColorTexture"]["extensions"] = {"KHR_texture_transform": {"texCoord": 7}}
        elif mat_mut_tag == "mask_zero_alpha":
            smat["alphaMode"] = "MASK"
            smat["pbrMetallicRoughness"]["baseColorFactor"] = [1.0, 1.0, 1.0, 0.0]
        elif mat_mut_tag == "zero_uv1":
            ua = md["accessors"][spr["attributes"]["TEXCOORD_1"]]
            ubv = md["bufferViews"][ua["bufferView"]]
            uoff = ubv.get("byteOffset", 0) + ua.get("byteOffset", 0)
            mb[uoff : uoff + ua["count"] * 8] = b"\x00" * (ua["count"] * 8)
        elif mat_mut_tag == "missing_mime":
            ti_s = smat["pbrMetallicRoughness"]["baseColorTexture"]["index"]
            md["images"][md["textures"][ti_s]["source"]].pop("mimeType", None)
        mut_glb = mat_dir2 / f"skin_mat_{mat_mut_tag}.glb"
        _write_glb(mut_glb, md, bytes(mb))
        assert _inspect_character_glb_skin_material(mut_glb, mat_dir2)["valid"] is False

    # Detached Hair (+290 mm vertical gap), invalid skin.skeleton=eye.L, POSITION target=34963, and root-weighted Body.
    for skel_tag in ("hair_float_290mm", "skeleton_eyeL", "pos_target_index"):
        hs_dir = tmp_path / f"h_skel_{skel_tag}"
        shutil.copytree(head_copy, hs_dir)
        sd, sb_ro = _parse_glb(hs_dir / "head.glb")
        sb = bytearray(sb_ro)
        if skel_tag == "hair_float_290mm":
            hpr = next(m for m in sd["meshes"] if m["name"] == "Hair")["primitives"][0]
            pa = sd["accessors"][hpr["attributes"]["POSITION"]]
            pbv = sd["bufferViews"][pa["bufferView"]]
            poff = pbv.get("byteOffset", 0) + pa.get("byteOffset", 0)
            pts = np.frombuffer(sb_ro, dtype="<f4", count=pa["count"] * 3, offset=poff).reshape(-1, 3).copy()
            pts[:, 1] += 0.29
            sb[poff : poff + len(pts.tobytes())] = pts.tobytes()
        elif skel_tag == "skeleton_eyeL":
            sd["skins"][0]["skeleton"] = next(i for i, nd in enumerate(sd["nodes"]) if nd.get("name") == "eye.L")
        elif skel_tag == "pos_target_index":
            pa0 = sd["accessors"][sd["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
            sd["bufferViews"][pa0["bufferView"]]["target"] = 34963
        _write_glb(hs_dir / "head.glb", sd, bytes(sb))
        _sync_head_glb_sha(hs_dir)
        assert _inspect_head_glb_inventory(hs_dir / "head.glb", head_dir=hs_dir)["bijection_valid"] is False
        with pytest.raises(ValueError):
            validate_verified_head_bundle(hs_dir, explicit_head_license="ORIGINAL-COMMERCIAL")

    b_root_w = tmp_path / "b_root_weighted"
    shutil.copytree(pbr_copy, b_root_w)
    rd, rb_ro = _parse_glb(b_root_w / "body.glb")
    rb = bytearray(rb_ro)
    r_pr = rd["meshes"][0]["primitives"][0]
    root_ji = next(k for k, ni in enumerate(rd["skins"][0]["joints"]) if rd["nodes"][ni].get("name") == "root")
    ja_r = rd["accessors"][r_pr["attributes"]["JOINTS_0"]]
    jbv_r = rd["bufferViews"][ja_r["bufferView"]]
    joff_r = jbv_r.get("byteOffset", 0) + ja_r.get("byteOffset", 0)
    j_dt_r = np.uint8 if ja_r["componentType"] == 5121 else np.uint16
    j_new = np.zeros((ja_r["count"], 4), dtype=j_dt_r)
    j_new[:, 0] = root_ji
    rb[joff_r : joff_r + len(j_new.tobytes())] = j_new.tobytes()
    wa_r = rd["accessors"][r_pr["attributes"]["WEIGHTS_0"]]
    wbv_r = rd["bufferViews"][wa_r["bufferView"]]
    woff_r = wbv_r.get("byteOffset", 0) + wa_r.get("byteOffset", 0)
    w_new = np.zeros((wa_r["count"], 4), dtype="<f4")
    w_new[:, 0] = 1.0
    rb[woff_r : woff_r + len(w_new.tobytes())] = w_new.tobytes()
    _write_glb(b_root_w / "body.glb", rd, bytes(rb))
    with pytest.raises(ValueError):
        extract_glb_world_aabb_m(b_root_w / "body.glb")
    _mutate_json(b_root_w / "asset.json", lambda d: d.__setitem__("glb_sha256", hashlib.sha256((b_root_w / "body.glb").read_bytes()).hexdigest()))
    with pytest.raises(ValueError):
        validate_verified_body_bundle(b_root_w)

    # Connected Hair-in-Skin transfer on hairless 20v head (when available) and on Style B head must fail both GLB anatomy & .blend parity.
    hairless_20v_src = MODEL_ROOT / "runs" / "head_styleb_20v"
    if hairless_20v_src.is_dir():
        h20_mut = tmp_path / "h20_hair_in_skin_parity"
        shutil.copytree(hairless_20v_src, h20_mut)
        d20, b20_ro = _parse_glb(h20_mut / "head.glb")
        b20 = bytearray(b20_ro)
        sk20_pr = next(m for m in d20["meshes"] if m["name"] == "Skin")["primitives"][0]
        # Invert one upper-cranium triangle winding / displace vertex to simulate a bridged Hair fold and desync .blend
        sk_pa = d20["accessors"][sk20_pr["attributes"]["POSITION"]]
        sk_pbv = d20["bufferViews"][sk_pa["bufferView"]]
        sk_poff = sk_pbv.get("byteOffset", 0) + sk_pa.get("byteOffset", 0)
        sk_pts20 = np.frombuffer(b20_ro, dtype="<f4", count=sk_pa["count"] * 3, offset=sk_poff).reshape(-1, 3).copy()
        top_v = int(np.argmax(sk_pts20[:, 1]))
        sk_pts20[top_v, 1] += 0.05
        b20[sk_poff : sk_poff + len(sk_pts20.tobytes())] = sk_pts20.tobytes()
        _write_glb(h20_mut / "head.glb", d20, bytes(b20))
        _sync_head_glb_sha(h20_mut)
        with pytest.raises(ValueError):
            extract_and_validate_head_licenses(h20_mut, explicit_license="MIT", strict_production_license=True)
        with pytest.raises(ValueError):
            validate_verified_head_bundle(h20_mut, explicit_head_license="MIT", strict_production_license=True)

    # Black COLOR_0 vertex-color override and collapsed per-triangle UV coverage on Skin must fail.
    for shade_tag in ("black_color0", "collapsed_skin_uvs"):
        sd_m = copy.deepcopy(c_doc)
        sb_m = bytearray(c_blob)
        sk_m_pr = next(m for m in sd_m["meshes"] if m["name"] == "Skin")["primitives"][0]
        sk_v_cnt = int(sd_m["accessors"][sk_m_pr["attributes"]["POSITION"]]["count"])
        if shade_tag == "black_color0":
            blk = np.tile(np.array([[0.0, 0.0, 0.0, 1.0]], dtype="<f4"), (sk_v_cnt, 1))
            sk_m_pr["attributes"]["COLOR_0"] = _append_acc(sd_m, sb_m, blk, 5126, "VEC4")
            sd_m["buffers"][0]["byteLength"] = len(sb_m)
        else:
            ti_acc = sd_m["accessors"][sk_m_pr["indices"]]
            ti_bv = sd_m["bufferViews"][ti_acc["bufferView"]]
            ti_dt = {5121: np.uint8, 5123: np.uint16, 5125: np.uint32}[ti_acc["componentType"]]
            t0 = np.frombuffer(
                c_blob, dtype=ti_dt, count=3, offset=ti_bv.get("byteOffset", 0) + ti_acc.get("byteOffset", 0)
            )
            uv_col = np.zeros((sk_v_cnt, 2), dtype="<f4")
            uv_col[int(t0[0])] = [0.0, 0.0]
            uv_col[int(t0[1])] = [1.0, 0.0]
            uv_col[int(t0[2])] = [0.0, 1.0]
            uv1_acc = sd_m["accessors"][sk_m_pr["attributes"]["TEXCOORD_1"]]
            uv1_bv = sd_m["bufferViews"][uv1_acc["bufferView"]]
            uv1_off = uv1_bv.get("byteOffset", 0) + uv1_acc.get("byteOffset", 0)
            sb_m[uv1_off : uv1_off + len(uv_col.tobytes())] = uv_col.tobytes()
        s_glb = mat_dir2 / f"skin_shade_{shade_tag}.glb"
        _write_glb(s_glb, sd_m, bytes(sb_m))
        assert _inspect_character_glb_skin_material(s_glb, mat_dir2)["valid"] is False

    # Sibling mesh node as skin.skeleton and vertically displaced body root with compensated pelvis + IBMs must fail.
    for sib_name in ("Hair", "Eye_L"):
        h_sib = tmp_path / f"h_sib_skel_{sib_name}"
        shutil.copytree(head_copy, h_sib)
        hd_s, hb_s = _parse_glb(h_sib / "head.glb")
        hd_s["skins"][0]["skeleton"] = next(i for i, nd in enumerate(hd_s["nodes"]) if nd.get("name") == sib_name)
        _write_glb(h_sib / "head.glb", hd_s, hb_s)
        _sync_head_glb_sha(h_sib)
        with pytest.raises(ValueError):
            validate_verified_head_bundle(h_sib, explicit_head_license="ORIGINAL-COMMERCIAL")

    b_sib = tmp_path / "b_sib_skel_body"
    shutil.copytree(pbr_copy, b_sib)
    bd_s, bb_s = _parse_glb(b_sib / "body.glb")
    bd_s["skins"][0]["skeleton"] = next(i for i, nd in enumerate(bd_s["nodes"]) if nd.get("name") == "Body")
    _write_glb(b_sib / "body.glb", bd_s, bb_s)
    with pytest.raises(ValueError):
        extract_glb_world_aabb_m(b_sib / "body.glb")

    b_root_up = tmp_path / "b_root_up_250mm"
    shutil.copytree(pbr_copy, b_root_up)
    bd_u, bb_u_ro = _parse_glb(b_root_up / "body.glb")
    bb_u = bytearray(bb_u_ro)
    root_ni = next(i for i, nd in enumerate(bd_u["nodes"]) if nd.get("name") == "root")
    pelv_ni = next(i for i, nd in enumerate(bd_u["nodes"]) if nd.get("name") == "pelvis")
    root_ji_u = bd_u["skins"][0]["joints"].index(root_ni)
    rt = list(bd_u["nodes"][root_ni].get("translation", [0.0, 0.0, 0.0]))
    pt = list(bd_u["nodes"][pelv_ni].get("translation", [0.0, 0.0, 0.0]))
    rt[1] += 0.25
    pt[1] -= 0.25
    bd_u["nodes"][root_ni]["translation"] = rt
    bd_u["nodes"][pelv_ni]["translation"] = pt
    ibm_acc = bd_u["accessors"][bd_u["skins"][0]["inverseBindMatrices"]]
    ibm_bv = bd_u["bufferViews"][ibm_acc["bufferView"]]
    ibm_off = ibm_bv.get("byteOffset", 0) + ibm_acc.get("byteOffset", 0)
    ibms_u = np.frombuffer(bb_u_ro, dtype="<f4", count=ibm_acc["count"] * 16, offset=ibm_off).reshape(-1, 4, 4).copy()
    ibms_u[root_ji_u, 3, 1] -= 0.25
    bb_u[ibm_off : ibm_off + len(ibms_u.tobytes())] = ibms_u.tobytes()
    _write_glb(b_root_up / "body.glb", bd_u, bytes(bb_u))
    with pytest.raises(ValueError):
        extract_glb_world_aabb_m(b_root_up / "body.glb")
    _mutate_json(
        b_root_up / "asset.json",
        lambda d: d.__setitem__("glb_sha256", hashlib.sha256((b_root_up / "body.glb").read_bytes()).hexdigest()),
    )
    with pytest.raises(ValueError):
        validate_verified_body_bundle(b_root_up)

    # Binocular divergence: swapping LookLeft and LookRight payloads on Eye_R only must fail.
    h_div = tmp_path / "h_binocular_diverge"
    shutil.copytree(head_copy, h_div)
    hd_d, hb_d = _parse_glb(h_div / "head.glb")
    er_m = next(m for m in hd_d["meshes"] if m["name"] == "Eye_R")
    er_tn = er_m["extras"]["targetNames"]
    ll_i, lr_i = er_tn.index("LookLeft"), er_tn.index("LookRight")
    er_tgts = er_m["primitives"][0]["targets"]
    er_tgts[ll_i], er_tgts[lr_i] = er_tgts[lr_i], er_tgts[ll_i]
    _write_glb(h_div / "head.glb", hd_d, hb_d)
    _sync_head_glb_sha(h_div)
    with pytest.raises(ValueError):
        extract_and_validate_head_licenses(h_div, explicit_license="ORIGINAL-COMMERCIAL")
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_div, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Mutating .blend poly_offset_indices [0,4,8] -> [0,3,8] (3-gon + 5-gon) and 0.693mm diagonal shift must fail.
    import zstandard as zstd

    b_po = tmp_path / "b_blend_poly_offsets"
    shutil.copytree(pbr_copy, b_po)
    with (b_po / "body.blend").open("rb") as fh_b:
        raw_blend = bytearray(zstd.ZstdDecompressor().stream_reader(fh_b).read())
    pat_po = struct.pack("<4i", 0, 4, 8, 12)
    po_hit = raw_blend.find(pat_po)
    assert po_hit >= 0
    raw_blend[po_hit : po_hit + 16] = struct.pack("<4i", 0, 3, 8, 12)
    (b_po / "body.blend").write_bytes(zstd.ZstdCompressor().compress(bytes(raw_blend)))
    _mutate_json(
        b_po / "asset.json",
        lambda d: d.__setitem__("blend_sha256", hashlib.sha256((b_po / "body.blend").read_bytes()).hexdigest()),
    )
    with pytest.raises(ValueError):
        validate_verified_body_bundle(b_po)

    b_diag = tmp_path / "b_diag_0693mm"
    shutil.copytree(pbr_copy, b_diag)
    bd_g, bb_g_ro = _parse_glb(b_diag / "body.glb")
    bb_g = bytearray(bb_g_ro)
    g_pa = bd_g["accessors"][bd_g["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
    g_bv = bd_g["bufferViews"][g_pa["bufferView"]]
    g_off = g_bv.get("byteOffset", 0) + g_pa.get("byteOffset", 0)
    g_pts = np.frombuffer(bb_g_ro, dtype="<f4", count=g_pa["count"] * 3, offset=g_off).reshape(-1, 3).copy()
    g_pts[0] += np.array([0.0004, 0.0004, 0.0004], dtype="<f4")
    bb_g[g_off : g_off + len(g_pts.tobytes())] = g_pts.tobytes()
    _write_glb(b_diag / "body.glb", bd_g, bytes(bb_g))
    _mutate_json(
        b_diag / "asset.json",
        lambda d: d.__setitem__("glb_sha256", hashlib.sha256((b_diag / "body.glb").read_bytes()).hexdigest()),
    )
    with pytest.raises(ValueError):
        validate_verified_body_bundle(b_diag)

    # Neck socket tolerance (< 0.1 mm) on both Body and Head, plus Head skin_vertex_indices integrity.
    b_nk_75 = tmp_path / "b_neck_075mm"
    shutil.copytree(pbr_copy, b_nk_75)
    def _shift_body_neck(d):
        sk_k = next(k for k in d["sockets"] if k.startswith("neck"))
        d["sockets"][sk_k]["coords_world_xyz"][0][0] += 0.00075
    _mutate_json(b_nk_75 / "asset.json", _shift_body_neck)
    with pytest.raises(ValueError):
        validate_verified_body_bundle(b_nk_75)

    for head_nk_tag in ("fake_indices", "shift_canonical"):
        h_nk = tmp_path / f"h_neck_{head_nk_tag}"
        shutil.copytree(head_copy, h_nk)
        if head_nk_tag == "fake_indices":
            def _fake_head_neck(d):
                sk_k = next(k for k in d["sockets"] if k.startswith("neck"))
                d["sockets"][sk_k]["skin_vertex_indices"] = list(range(16))
            _mutate_json(h_nk / "asset.json", _fake_head_neck)
        else:
            def _shift_head_neck(d):
                sk_k = next(k for k in d["sockets"] if k.startswith("neck"))
                d["sockets"][sk_k]["coords_canonical_xyz"][0][0] += 0.05
            _mutate_json(h_nk / "asset.json", _shift_head_neck)
        with pytest.raises(ValueError):
            extract_and_validate_head_licenses(h_nk, explicit_license="ORIGINAL-COMMERCIAL")
        with pytest.raises(ValueError):
            validate_verified_head_bundle(h_nk, explicit_head_license="ORIGINAL-COMMERCIAL")

    # Stripped animations, stale UE verification digest, and standalone PBR material texture slot tampering must fail.
    b_no_anim = tmp_path / "b_no_anim"
    shutil.copytree(SHOWCASE_DIR / "female_stylized_npr16", b_no_anim)
    ba_doc, ba_blob = _parse_glb(b_no_anim / "body.glb")
    ba_doc.pop("animations", None)
    _write_glb(b_no_anim / "body.glb", ba_doc, ba_blob)
    _mutate_json(
        b_no_anim / "asset.json",
        lambda d: (
            d.__setitem__("glb_sha256", hashlib.sha256((b_no_anim / "body.glb").read_bytes()).hexdigest()),
            d.__setitem__("engine_status", "pending"),
            d.__setitem__("verified_engine", None),
        ),
    )
    _mutate_json(b_no_anim / "bindings.json", lambda d: (d.__setitem__("engine_status", "pending"), d.__setitem__("verified_engine", None)))
    _mutate_json(b_no_anim / "report.json", lambda d: (d.__setitem__("engine_status", "pending"), d.__setitem__("verified_engine", None)))
    with pytest.raises(ValueError):
        validate_verified_body_bundle(b_no_anim)

    b_stale_ue = tmp_path / "b_stale_ue"
    shutil.copytree(pbr_copy, b_stale_ue)
    _mutate_json(b_stale_ue / "ue59_report.json", lambda d: d.__setitem__("glb_sha256", "0" * 64))
    with pytest.raises(ValueError):
        validate_verified_body_bundle(b_stale_ue)

    h_stale_ue = tmp_path / "h_stale_ue"
    shutil.copytree(head_copy, h_stale_ue)
    _mutate_json(h_stale_ue / "ue59_report.json", lambda d: d.__setitem__("glb_sha256", "0" * 64))
    with pytest.raises(ValueError):
        validate_verified_head_bundle(h_stale_ue, explicit_head_license="ORIGINAL-COMMERCIAL")

    for pbr_tag in ("drop_occlusion", "normal_as_basecolor"):
        b_pbr_m = tmp_path / f"b_pbr_{pbr_tag}"
        shutil.copytree(pbr_copy, b_pbr_m)
        pm_doc, pm_blob = _parse_glb(b_pbr_m / "body.glb")
        m0 = pm_doc["materials"][0]
        if pbr_tag == "drop_occlusion":
            m0.pop("occlusionTexture", None)
        else:
            m0["pbrMetallicRoughness"]["baseColorTexture"]["index"] = m0["normalTexture"]["index"]
        _write_glb(b_pbr_m / "body.glb", pm_doc, pm_blob)
        new_sha = hashlib.sha256((b_pbr_m / "body.glb").read_bytes()).hexdigest()
        _mutate_json(b_pbr_m / "asset.json", lambda d: d.__setitem__("glb_sha256", new_sha))
        _mutate_json(b_pbr_m / "ue59_report.json", lambda d: d.__setitem__("glb_sha256", new_sha))
        with pytest.raises(ValueError):
            validate_verified_body_bundle(b_pbr_m)

    # Explicit D3D12 initialization warnings/failures and suffixed backend names must fail across all genuine RHI logs.
    for ue_case in ("female_stylized_npr16", "female_realistic_pbr24", "assembled_styleb_female"):
        base_rhi = (SHOWCASE_DIR / ue_case / "ue59_rhi_evidence.txt").read_text(encoding="utf-8")
        assert _verify_d3d12_rhi_log(base_rhi)["rhi_d3d12_ok"] is True
        for explicit_fail in (
            "LogD3D12RHI: Warning: Failed to initialize D3D12.",
            "LogD3D12RHI: Warning: D3D12 device creation failed.",
            "LogRHI: Display: Failed to initialize the RHI (D3D12).",
            "LogRHI: Display: RHI=VulkanRHI",
            "LogRHI: Using Forced RHI: Vulkan",
            "LogD3D12RHI: Display: Device creation failed.",
        ):
            assert _verify_d3d12_rhi_log(f"{base_rhi}\n{explicit_fail}")["rhi_d3d12_ok"] is False

    # Benign D3D12 capability lines and retained full UE 5.9 project logs must pass RHI verification.
    benign_full_lines = "\n".join(
        [
            (SHOWCASE_DIR / "female_stylized_npr16" / "ue59_rhi_evidence.txt").read_text(encoding="utf-8"),
            "[2026.12.15-17.07.18:685][  0]LogD3D12RHI:   Max supported Feature Level 12_1, shader model 6.2, binding tier 3, wave ops supported, atomic64 unsupported",
            "[2026.12.15-17.07.18:880][  0]LogD3D12RHI: Stencil ref from pixel shader is not supported",
            "[2026.12.15-17.07.18:938][  0]LogD3D12RHI: Skipped NVAPI RT queries since we the feature level is below SM6",
            "LogRHI: Using Forced RHI: D3D12",
        ]
    )
    assert _verify_d3d12_rhi_log(benign_full_lines)["rhi_d3d12_ok"] is True
    for proj_log in sorted((MODEL_ROOT / "runs" / "ue59_verify_proj" / "Saved" / "Logs").glob("TotalBodyVerify*.log")):
        assert _verify_d3d12_rhi_log(proj_log.read_text(encoding="utf-8", errors="ignore"))["rhi_d3d12_ok"] is True

    # Skin baseColorFactor tint, omitted metallicFactor default (1.0), and PBR emissiveFactor without texture must fail.
    for factor_tag in ("red_tint", "omit_metallic"):
        fd_m = copy.deepcopy(c_doc)
        sk_f_pr = next(m for m in fd_m["meshes"] if m["name"] == "Skin")["primitives"][0]
        sk_f_mat = fd_m["materials"][sk_f_pr["material"]]
        if factor_tag == "red_tint":
            sk_f_mat["pbrMetallicRoughness"]["baseColorFactor"] = [1.0, 0.0, 0.0, 1.0]
        else:
            sk_f_mat["pbrMetallicRoughness"].pop("metallicFactor", None)
        f_glb = mat_dir2 / f"skin_factor_{factor_tag}.glb"
        _write_glb(f_glb, fd_m, c_blob)
        assert _inspect_character_glb_skin_material(f_glb, mat_dir2)["valid"] is False

    b_pbr_ef = tmp_path / "b_pbr_emissive_factor"
    shutil.copytree(pbr_copy, b_pbr_ef)
    ef_doc, ef_blob = _parse_glb(b_pbr_ef / "body.glb")
    ef_doc["materials"][0]["emissiveFactor"] = [1.0, 1.0, 1.0]
    _write_glb(b_pbr_ef / "body.glb", ef_doc, ef_blob)
    ef_sha = hashlib.sha256((b_pbr_ef / "body.glb").read_bytes()).hexdigest()
    _mutate_json(b_pbr_ef / "asset.json", lambda d: d.__setitem__("glb_sha256", ef_sha))
    _mutate_json(b_pbr_ef / "ue59_report.json", lambda d: d.__setitem__("glb_sha256", ef_sha))
    with pytest.raises(ValueError):
        validate_verified_body_bundle(b_pbr_ef)

    # Scaled leaf socket node (SOCKET_Neck.scale=[2,2,2]) must fail node transform validation.
    b_leaf_sc = tmp_path / "b_leaf_socket_scale"
    shutil.copytree(pbr_copy, b_leaf_sc)
    ls_doc, ls_blob = _parse_glb(b_leaf_sc / "body.glb")
    for nd in ls_doc["nodes"]:
        if nd.get("name") == "SOCKET_Neck":
            nd["scale"] = [2.0, 2.0, 2.0]
    _write_glb(b_leaf_sc / "body.glb", ls_doc, ls_blob)
    with pytest.raises(ValueError):
        extract_glb_world_aabb_m(b_leaf_sc / "body.glb")
    ls_sha = hashlib.sha256((b_leaf_sc / "body.glb").read_bytes()).hexdigest()
    _mutate_json(b_leaf_sc / "asset.json", lambda d: d.__setitem__("glb_sha256", ls_sha))
    _mutate_json(b_leaf_sc / "ue59_report.json", lambda d: d.__setitem__("glb_sha256", ls_sha))
    with pytest.raises(ValueError):
        validate_verified_body_bundle(b_leaf_sc)

    # Reversing one Blender quad's winding must fail oriented corner connectivity parity.
    from total_body.contracts import parse_and_validate_blend_meshes

    b_flip = tmp_path / "b_blend_quad_flip"
    shutil.copytree(pbr_copy, b_flip)
    cv0 = parse_and_validate_blend_meshes(b_flip / "body.blend")["Body"]["corner_vert"][:4]
    with (b_flip / "body.blend").open("rb") as fh_f:
        raw_flip = bytearray(zstd.ZstdDecompressor().stream_reader(fh_f).read())
    pat_cv = struct.pack("<4i", int(cv0[0]), int(cv0[1]), int(cv0[2]), int(cv0[3]))
    cv_hit = raw_flip.find(pat_cv)
    assert cv_hit >= 0
    raw_flip[cv_hit : cv_hit + 16] = struct.pack("<4i", int(cv0[0]), int(cv0[3]), int(cv0[2]), int(cv0[1]))
    (b_flip / "body.blend").write_bytes(zstd.ZstdCompressor().compress(bytes(raw_flip)))
    _mutate_json(
        b_flip / "asset.json",
        lambda d: d.__setitem__("blend_sha256", hashlib.sha256((b_flip / "body.blend").read_bytes()).hexdigest()),
    )
    with pytest.raises(ValueError):
        validate_verified_body_bundle(b_flip)

    # Displaced seam record (0.156 mm Euclidean) and 0.9991 neck pinning on Body and Head must fail.
    b_seam = tmp_path / "b_neck_seam_drift"
    shutil.copytree(pbr_copy, b_seam)
    sm_doc, sm_blob_ro = _parse_glb(b_seam / "body.glb")
    sm_blob = bytearray(sm_blob_ro)
    sm_pr = sm_doc["meshes"][0]["primitives"][0]
    sm_va = sm_doc["accessors"][sm_pr["attributes"]["_TB_VID"]]
    sm_vbv = sm_doc["bufferViews"][sm_va["bufferView"]]
    sm_vids = np.rint(
        np.frombuffer(sm_blob_ro, dtype="<f4", count=sm_va["count"], offset=sm_vbv.get("byteOffset", 0) + sm_va.get("byteOffset", 0))
    ).astype(np.int64)
    neck_vid_dup = next(
        v for v in json.loads((b_seam / "asset.json").read_text(encoding="utf-8"))["sockets"]["neck_24v"]["vertex_indices"]
        if int(np.sum(sm_vids == v)) >= 2
    )
    dup_rec_idx = int(np.flatnonzero(sm_vids == neck_vid_dup)[1])
    sm_pa = sm_doc["accessors"][sm_pr["attributes"]["POSITION"]]
    sm_pbv = sm_doc["bufferViews"][sm_pa["bufferView"]]
    sm_poff = sm_pbv.get("byteOffset", 0) + sm_pa.get("byteOffset", 0)
    sm_pts = np.frombuffer(sm_blob_ro, dtype="<f4", count=sm_pa["count"] * 3, offset=sm_poff).reshape(-1, 3).copy()
    sm_pts[dup_rec_idx] += np.array([0.00009, 0.00009, 0.00009], dtype="<f4")
    sm_blob[sm_poff : sm_poff + len(sm_pts.tobytes())] = sm_pts.tobytes()
    _write_glb(b_seam / "body.glb", sm_doc, bytes(sm_blob))
    sm_sha = hashlib.sha256((b_seam / "body.glb").read_bytes()).hexdigest()
    _mutate_json(b_seam / "asset.json", lambda d: d.__setitem__("glb_sha256", sm_sha))
    _mutate_json(b_seam / "ue59_report.json", lambda d: d.__setitem__("glb_sha256", sm_sha))
    with pytest.raises(ValueError):
        validate_verified_body_bundle(b_seam)

    b_pin = tmp_path / "b_neck_pin_09991"
    shutil.copytree(pbr_copy, b_pin)
    pn_doc, pn_blob_ro = _parse_glb(b_pin / "body.glb")
    pn_blob = bytearray(pn_blob_ro)
    pn_pr = pn_doc["meshes"][0]["primitives"][0]
    pn_wa = pn_doc["accessors"][pn_pr["attributes"]["WEIGHTS_0"]]
    pn_wbv = pn_doc["bufferViews"][pn_wa["bufferView"]]
    pn_woff = pn_wbv.get("byteOffset", 0) + pn_wa.get("byteOffset", 0)
    pn_w = np.frombuffer(pn_blob_ro, dtype="<f4", count=pn_wa["count"] * 4, offset=pn_woff).reshape(-1, 4).copy()
    pn_ja = pn_doc["accessors"][pn_pr["attributes"]["JOINTS_0"]]
    pn_jbv = pn_doc["bufferViews"][pn_ja["bufferView"]]
    pn_joff = pn_jbv.get("byteOffset", 0) + pn_ja.get("byteOffset", 0)
    pn_jdt = np.uint8 if pn_ja["componentType"] == 5121 else np.uint16
    pn_j = np.frombuffer(pn_blob_ro, dtype=pn_jdt, count=pn_ja["count"] * 4, offset=pn_joff).reshape(-1, 4).copy()
    n01_ji = next(k for k, ni in enumerate(pn_doc["skins"][0]["joints"]) if pn_doc["nodes"][ni]["name"] == "neck_01")
    sp3_ji = next(k for k, ni in enumerate(pn_doc["skins"][0]["joints"]) if pn_doc["nodes"][ni]["name"] == "spine_03")
    pn_j[dup_rec_idx] = [n01_ji, sp3_ji, 0, 0]
    pn_w[dup_rec_idx] = [0.9991, 0.0009, 0.0, 0.0]
    pn_blob[pn_joff : pn_joff + len(pn_j.tobytes())] = pn_j.tobytes()
    pn_blob[pn_woff : pn_woff + len(pn_w.tobytes())] = pn_w.tobytes()
    _write_glb(b_pin / "body.glb", pn_doc, bytes(pn_blob))
    pn_sha = hashlib.sha256((b_pin / "body.glb").read_bytes()).hexdigest()
    _mutate_json(b_pin / "asset.json", lambda d: d.__setitem__("glb_sha256", pn_sha))
    _mutate_json(b_pin / "ue59_report.json", lambda d: d.__setitem__("glb_sha256", pn_sha))
    with pytest.raises(ValueError):
        validate_verified_body_bundle(b_pin)

    # Static ROM with alternating q/-q signs, duplicate timestamps, zero quaternion, duplicate channel target, and cubic scale tangents must fail.
    for anim_tag in ("sign_flip_static", "dup_timestamp", "zero_quat", "dup_channel", "cubic_scale_tangents"):
        b_an = tmp_path / f"b_anim_{anim_tag}"
        shutil.copytree(pbr_copy, b_an)
        ad, ab_ro = _parse_glb(b_an / "body.glb")
        ab = bytearray(ab_ro)
        an0 = ad["animations"][0]
        if anim_tag == "sign_flip_static":
            for ch in an0["channels"]:
                tp = ch["target"]["path"]
                sp = an0["samplers"][ch["sampler"]]
                oa = ad["accessors"][sp["output"]]
                obv = ad["bufferViews"][oa["bufferView"]]
                ooff = obv.get("byteOffset", 0) + oa.get("byteOffset", 0)
                if tp == "rotation":
                    q_arr = np.frombuffer(ab_ro, dtype="<f4", count=oa["count"] * 4, offset=ooff).reshape(-1, 4).copy()
                    q0 = q_arr[0].copy()
                    for k_f in range(len(q_arr)):
                        q_arr[k_f] = -q0 if (k_f % 2 == 1) else q0
                    ab[ooff : ooff + len(q_arr.tobytes())] = q_arr.tobytes()
                elif tp == "translation":
                    t_arr = np.frombuffer(ab_ro, dtype="<f4", count=oa["count"] * 3, offset=ooff).reshape(-1, 3).copy()
                    t_arr[:] = t_arr[0]
                    ab[ooff : ooff + len(t_arr.tobytes())] = t_arr.tobytes()
        elif anim_tag == "dup_timestamp":
            ia0 = ad["accessors"][an0["samplers"][0]["input"]]
            ibv0 = ad["bufferViews"][ia0["bufferView"]]
            ioff0 = ibv0.get("byteOffset", 0) + ia0.get("byteOffset", 0)
            ts = np.frombuffer(ab_ro, dtype="<f4", count=ia0["count"], offset=ioff0).copy()
            ts[1] = ts[0]
            ab[ioff0 : ioff0 + len(ts.tobytes())] = ts.tobytes()
        elif anim_tag == "zero_quat":
            rot_ch = next(c for c in an0["channels"] if c["target"]["path"] == "rotation")
            oa = ad["accessors"][an0["samplers"][rot_ch["sampler"]]["output"]]
            obv = ad["bufferViews"][oa["bufferView"]]
            ooff = obv.get("byteOffset", 0) + oa.get("byteOffset", 0)
            ab[ooff : ooff + 16] = b"\x00" * 16
        elif anim_tag == "dup_channel":
            an0["channels"].append(copy.deepcopy(an0["channels"][0]))
        elif anim_tag == "cubic_scale_tangents":
            sc_ch = next(c for c in an0["channels"] if c["target"]["path"] == "scale")
            sc_sp = an0["samplers"][sc_ch["sampler"]]
            sc_in_cnt = int(ad["accessors"][sc_sp["input"]]["count"])
            cub_vals = np.zeros((sc_in_cnt, 3, 3), dtype="<f4")
            cub_vals[:, 1, :] = 1.0
            cub_vals[0, 2, :] = 1.5
            cub_vals[-1, 0, :] = -1.5
            sc_sp["interpolation"] = "CUBICSPLINE"
            sc_sp["output"] = _append_acc(ad, ab, cub_vals.reshape(-1, 3), 5126, "VEC3")
            ad["buffers"][0]["byteLength"] = len(ab)
        _write_glb(b_an / "body.glb", ad, bytes(ab))
        an_sha = hashlib.sha256((b_an / "body.glb").read_bytes()).hexdigest()
        _mutate_json(b_an / "asset.json", lambda d: d.__setitem__("glb_sha256", an_sha))
        _mutate_json(b_an / "ue59_report.json", lambda d: d.__setitem__("glb_sha256", an_sha))
        with pytest.raises(ValueError):
            validate_verified_body_bundle(b_an)
