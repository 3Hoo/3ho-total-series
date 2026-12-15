"""Verification tests for live UE 5.9 GLB morph-map restoration and showcase engine verification contracts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parents[1]
for p in (REPO_ROOT / "packages" / "total-core", ROOT):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from total_head import contracts as c
from total_head.comfy_stage1 import build_stage0_ph3_cmds
from total_head.hair.hair_slot import build_hair_slot
from total_head.ue59_verify import parse_glb_morph_target_map

SHOWCASE_DIR = ROOT / "showcase"


def _glb_node_world_positions(glb_path: Path) -> dict[str, np.ndarray]:
    raw = glb_path.read_bytes()
    size, tag = struct.unpack_from("<I4s", raw, 12)
    assert tag == b"JSON"
    doc = json.loads(raw[20 : 20 + size].decode("utf-8"))
    nodes = doc.get("nodes", [])
    parent: dict[int, int] = {}
    for idx, nd in enumerate(nodes):
        for ch in nd.get("children", []):
            parent[ch] = idx

    def _local_mat(nd: dict) -> np.ndarray:
        if "matrix" in nd:
            return np.asarray(nd["matrix"], dtype=np.float64).reshape(4, 4).T
        m = np.eye(4, dtype=np.float64)
        if "scale" in nd:
            m[:3, :3] = np.diag(np.asarray(nd["scale"], dtype=np.float64))
        if "rotation" in nd:
            r = Rotation.from_quat(np.asarray(nd["rotation"], dtype=np.float64)).as_matrix()
            m[:3, :3] = r @ m[:3, :3]
        if "translation" in nd:
            m[:3, 3] = np.asarray(nd["translation"], dtype=np.float64)
        return m

    cache: dict[int, np.ndarray] = {}

    def _world_mat(i: int) -> np.ndarray:
        if i in cache:
            return cache[i]
        m = _local_mat(nodes[i])
        if i in parent:
            m = _world_mat(parent[i]) @ m
        cache[i] = m
        return m

    return {
        nd["name"]: _world_mat(idx)[:3, 3].copy()
        for idx, nd in enumerate(nodes)
        if nd.get("name")
    }


def test_parse_glb_morph_target_map_recovers_cross_mesh_duplicates():
    glb_2eye = SHOWCASE_DIR / "styleb_2eye" / "head.glb"
    assert glb_2eye.is_file(), f"Missing showcase GLB: {glb_2eye}"
    mapping = parse_glb_morph_target_map(glb_2eye)
    # Cross-mesh duplicate names (Blink_L/Blink_R on both Eyebrow_Eyelash and Skin) must all be keyed uniquely
    blink_l_keys = [k for k, v in mapping.items() if v == "Blink_L"]
    blink_r_keys = [k for k, v in mapping.items() if v == "Blink_R"]
    assert len(blink_l_keys) == 2
    assert len(blink_r_keys) == 2
    assert set(mapping.values()) == set(c.EXPORT_CONTROL_CHANNELS_M7_18)

    glb_tri = SHOWCASE_DIR / "styleb_triclops_elf" / "head.glb"
    assert glb_tri.is_file(), f"Missing triclops showcase GLB: {glb_tri}"
    tri_map = parse_glb_morph_target_map(glb_tri)
    assert set(c.EXPORT_CONTROL_CHANNELS_M7_18).issubset(set(tri_map.values()))
    assert "CenterBlink_Fix" in set(tri_map.values())


def test_showcase_cases_promoted_to_ue59_verified():
    expected_modes = {
        "styleb_2eye": "auto_hairdeck",
        "styleb_2eye_ext_hair": "external_glb",
        "styleb_triclops_elf": "none",
    }
    for case_id, hair_mode in expected_modes.items():
        cdir = SHOWCASE_DIR / case_id
        for fname in (
            "head.glb",
            "head.blend",
            "report.json",
            "asset.json",
            "bindings.json",
            "ue59_report.json",
            "ue59_azimuth_sweep.png",
            "ue59_morph_18ch_sheet.png",
            "ue59_hair_and_headturn_sheet.png",
        ):
            assert (cdir / fname).is_file(), f"Missing {fname} in {cdir}"

        rep = json.loads((cdir / "report.json").read_text(encoding="utf-8"))
        asset = json.loads((cdir / "asset.json").read_text(encoding="utf-8"))
        bindings = json.loads((cdir / "bindings.json").read_text(encoding="utf-8"))
        ue = json.loads((cdir / "ue59_report.json").read_text(encoding="utf-8"))

        assert rep["passed"] is True
        assert rep["engine_status"] == "verified"
        assert rep["verified_engine"] == "UnrealEngine-5.9.0"
        assert asset["engine_status"] == "verified"
        assert bindings["engine_status"] == "verified"
        assert rep["hair_mode"] == hair_mode
        assert len(bindings["controls"]) == 18

        assert ue["passed"] is True
        assert "5.9" in str(ue["engine_version"])
        assert ue["rhi_name"] == "D3D12"
        assert all(ue["gates"].values()), f"Failed UE 5.9 gates for {case_id}: {ue['gates']}"
        assert ue["texture_srgb"]["FaceSDF_Map"] is False
        assert ue["texture_srgb"]["ILM_Mask_Map"] is False
        assert ue["texture_compression"]["FaceSDF_Map"] == "TC_MASKS"
        assert ue["texture_compression"]["ILM_Mask_Map"] == "TC_MASKS"
        assert ue["anim_sequence_used"] is True
        assert ue["gates"]["head_turns_visibly_distinct"] is True
        assert ue["image_metrics"]["head_turn_diff_pixels_gt10"]["yaw_pm30"] >= 800
        assert ue["image_metrics"]["head_turn_diff_pixels_gt10"]["pitch_pm18"] >= 800
        assert ue["mcp_probe"]["reachable"] is True
        assert ue["missing_morph_targets"] == []
        glb_sha = hashlib.sha256((cdir / "head.glb").read_bytes()).hexdigest()
        assert ue["glb_sha256"] == glb_sha
        assert asset["sha256"]["head.glb"] == glb_sha


def test_showcase_sockets_match_manifest_submillimeter():
    summary = json.loads((SHOWCASE_DIR / "summary_report.json").read_text(encoding="utf-8"))
    for case_id in ("styleb_2eye", "styleb_2eye_ext_hair", "styleb_triclops_elf"):
        cdir = SHOWCASE_DIR / case_id
        asset = json.loads((cdir / "asset.json").read_text(encoding="utf-8"))
        rep = json.loads((cdir / "report.json").read_text(encoding="utf-8"))
        scale = float(rep.get("scale_m_per_canon", 0.22 / 1.9048))
        if case_id in summary.get("cases", {}) and "sockets_glb_drift_mm" in summary["cases"][case_id]:
            assert summary["cases"][case_id]["sockets_glb_drift_mm"]["neck_mm"] < 0.5
            assert summary["cases"][case_id]["sockets_glb_drift_mm"]["scalp_mm"] < 0.5
        pos = _glb_node_world_positions(cdir / "head.glb")
        assert "SOCKET_Neck" in pos and "SOCKET_Scalp" in pos
        neck_pts = np.asarray(asset["sockets"]["neck_16v"]["coords_canonical_xyz"], dtype=np.float64)
        neck_exp = c.blender_to_gltf(neck_pts.mean(axis=0)) * scale
        scalp_c = np.asarray(asset["sockets"]["scalp"]["center_canonical_xyz"], dtype=np.float64)
        scalp_exp = c.blender_to_gltf(scalp_c) * scale
        neck_err_mm = float(np.linalg.norm(pos["SOCKET_Neck"] - neck_exp)) * 1000.0
        scalp_err_mm = float(np.linalg.norm(pos["SOCKET_Scalp"] - scalp_exp)) * 1000.0
        assert neck_err_mm < 0.5, f"{case_id} SOCKET_Neck drift {neck_err_mm:.4f} mm"
        assert scalp_err_mm < 0.5, f"{case_id} SOCKET_Scalp drift {scalp_err_mm:.4f} mm"


def test_triclops_center_blink_fix_sign():
    bindings = json.loads((SHOWCASE_DIR / "styleb_triclops_elf" / "bindings.json").read_text(encoding="utf-8"))
    assert bindings["correctives"]["CenterBlink_Fix"] == "+min(Blink_L, Blink_R)"


def test_comfy_stage1_uses_image_var_for_split(tmp_path: Path):
    cmds = build_stage0_ph3_cmds(tmp_path / "portrait.png", tmp_path / "work")
    split_cmds = [cmd for cmd in cmds if "image-split-multiview-2x2.json" in cmd]
    assert len(split_cmds) == 2
    for cmd in split_cmds:
        var_args = [cmd[i + 1] for i, tok in enumerate(cmd[:-1]) if tok == "--var"]
        assert any(v.startswith("Image=") for v in var_args), f"Expected Image= var, got {var_args}"
        assert not any(v.startswith("input=") for v in var_args), f"Unexpected input= var in {var_args}"


def test_external_hair_rejects_noncommercial_license(tmp_path: Path):
    pts = np.array(
        [
            [-0.4, -0.4, -0.2],
            [0.4, -0.4, -0.2],
            [0.4, 0.4, 0.8],
            [-0.4, 0.4, 0.8],
        ],
        dtype=np.float64,
    )
    g = {"v": pts, "f": np.array([[0, 1, 2, 3]], dtype=np.int32), "inside": np.array([False])}
    for bad_lic in ("CC-BY-NC-4.0", "NoAI", "AGPL-3.0", "Hunyuan3D-Community"):
        with pytest.raises(ValueError):
            build_hair_slot(
                "external_glb",
                d=None,
                g=g,
                core_slots={},
                scale_m_per_canon=0.1155,
                hair_file=tmp_path / "missing.glb",
                hair_license=bad_lic,
                work_dir=tmp_path / "work",
            )


def test_build_head_cli_requires_explicit_license_for_external_hair(tmp_path: Path):
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools" / "build_head.py"),
            "--packet-dir",
            str(tmp_path / "pkt"),
            "--out",
            str(tmp_path / "out"),
            "--hair-mode",
            "external_glb",
            "--hair-file",
            str(tmp_path / "hair.glb"),
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "--hair-license" in proc.stderr
