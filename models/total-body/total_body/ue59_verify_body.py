"""Live Unreal Engine 5.9 D3D12 & MCP verification harness for TotalBody and TotalCharacter."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import threading
import time
from typing import Any
import urllib.request

import numpy as np
from PIL import Image, ImageDraw

from total_body.contracts import (
    CANONICAL_HEAD_CONTROLS_18,
    EXPECTED_HEAD_PART_MORPH_TARGETS,
    atomic_write_json,
    evaluate_validated_glb_scene,
)

from total_core.paths import resolve_ue_root, to_repo_relative_posix

DEFAULT_UE59_ROOT = resolve_ue_root()
MODEL_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_UE59_PROJECT_DIR = MODEL_ROOT / "runs" / "ue59_verify_proj"
WORKER_SCRIPT = MODEL_ROOT / "tools" / "ue59_verify_body_worker.py"


def parse_glb_morph_target_map(glb_path: Path, *, require_canonical_18: bool = False) -> dict[str, str]:
    ev = evaluate_validated_glb_scene(Path(glb_path))
    mapping = dict(ev["morph_target_map"])
    if require_canonical_18:
        found = set(mapping.values())
        expected = set(CANONICAL_HEAD_CONTROLS_18)
        if found != expected:
            missing = sorted(expected - found)
            extra = sorted(found - expected)
            raise ValueError(
                f"GLB {glb_path} morph targets do not match canonical 18-channel contract "
                f"(missing={missing}, extra={extra})"
            )
    return mapping


def ensure_ue59_project(project_dir: Path = DEFAULT_UE59_PROJECT_DIR, mcp_port: int = 8160) -> Path:
    project_dir = Path(project_dir)
    project_dir.mkdir(parents=True, exist_ok=True)
    uproject = project_dir / "TotalBodyVerify.uproject"
    uproject_doc = {
        "FileVersion": 3,
        "EngineAssociation": "5.9",
        "Category": "",
        "Description": "TotalBody & TotalCharacter automated UE 5.9 D3D12 + MCP verification harness",
        "Plugins": [
            {"Name": "ModelContextProtocol", "Enabled": True},
            {"Name": "AllToolsets", "Enabled": True},
            {"Name": "PythonScriptPlugin", "Enabled": True},
            {"Name": "EditorScriptingUtilities", "Enabled": True},
            {"Name": "Interchange", "Enabled": True},
            {"Name": "InterchangeEditor", "Enabled": True},
        ],
    }
    uproject.write_text(json.dumps(uproject_doc, indent=2) + "\n", encoding="utf-8")

    cfg_dir = project_dir / "Config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "DefaultEngine.ini").write_text(
        "\n".join(
            [
                "[/Script/WindowsTargetPlatform.WindowsTargetSettings]",
                "DefaultGraphicsRHI=DefaultGraphicsRHI_DX12",
                "",
                "[/Script/Engine.RendererSettings]",
                "r.DefaultFeature.AutoExposure=False",
                "r.DefaultFeature.Bloom=False",
                "r.DefaultFeature.MotionBlur=False",
                "r.CustomDepth=3",
                "r.Tonemapper.Sharpen=0",
                "",
                "[SystemSettings]",
                "r.MorphTarget.Mode=0",
                "r.MorphTarget.ForceUpdate=1",
                "r.SkinCache.DefaultBehavior=0",
                "",
            ]
        ),
        encoding="utf-8",
    )

    user_cfg_dir = project_dir / "Saved" / "Config" / "WindowsEditor"
    user_cfg_dir.mkdir(parents=True, exist_ok=True)
    (user_cfg_dir / "EditorPerProjectUserSettings.ini").write_text(
        "\n".join(
            [
                "[/Script/ModelContextProtocol.ModelContextProtocolSettings]",
                "bAutoStartServer=True",
                f"ServerPortNumber={int(mcp_port)}",
                "ServerUrlPath=/mcp",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return uproject


def probe_ue59_mcp_endpoint(url: str = "http://127.0.0.1:8160/mcp", timeout_s: float = 5.0) -> dict[str, Any]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }

    def _rpc(payload: dict, session_id: str | None = None) -> tuple[dict, str | None]:
        req_headers = dict(headers)
        if session_id:
            req_headers["Mcp-Session-Id"] = session_id
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), headers=req_headers, method="POST"
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            sid = resp.headers.get("Mcp-Session-Id") or session_id
            body = resp.read().decode("utf-8", errors="replace").strip()
            if body.startswith("data:"):
                lines = [ln[5:].strip() for ln in body.splitlines() if ln.startswith("data:")]
                body = lines[-1] if lines else "{}"
            return (json.loads(body) if body else {}), sid

    try:
        init_res, sid = _rpc(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "total_body_ue59_verifier", "version": "1.0"},
                },
            }
        )
        tools_res, _ = _rpc(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            session_id=sid,
        )
        res_obj = tools_res.get("result")
        tools_list = res_obj.get("tools") if isinstance(res_obj, dict) else None
        ok = isinstance(tools_list, list) and len(tools_list) > 0 and not bool(res_obj.get("isError", False))
        return {
            "reachable": True,
            "url": url,
            "server_info": init_res.get("result", {}).get("serverInfo"),
            "tool_count": len(tools_list) if isinstance(tools_list, list) else 0,
            "list_tools_ok": ok,
        }
    except Exception as exc:
        return {"reachable": False, "url": url, "error": str(exc)}


def _compose_sheet(
    tiles: list[tuple[str, Path]],
    out_png: Path,
    *,
    cols: int,
    header_title: str,
    header_subtitle: str,
    tile_size: int = 448,
) -> Path:
    rows = (len(tiles) + cols - 1) // cols
    w = cols * tile_size
    h = 74 + rows * (tile_size + 28)
    sheet = Image.new("RGB", (w, h), (16, 20, 26))
    dr = ImageDraw.Draw(sheet)
    dr.text((16, 12), header_title, fill=(240, 246, 255))
    dr.text((16, 38), header_subtitle, fill=(130, 242, 178))
    for idx, (label, path) in enumerate(tiles):
        r, ci = divmod(idx, cols)
        x0 = ci * tile_size
        y0 = 74 + r * (tile_size + 28)
        dr.rectangle([x0, y0, x0 + tile_size - 2, y0 + 26], fill=(28, 34, 44))
        dr.text((x0 + 8, y0 + 6), label, fill=(235, 242, 252))
        im = Image.open(path).convert("RGB").resize((tile_size, tile_size), Image.Resampling.LANCZOS)
        sheet.paste(im, (x0, y0 + 28))
    sheet.save(out_png)
    return out_png


def _allocate_free_localhost_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _inspect_character_glb_skin_material(glb_path: Path, asset_dir: Path) -> dict[str, Any]:
    """Resolves Skin mesh primitives in character.glb and requires embedded Skin.png SHA-256 equality (never FaceSDF_Map)."""
    asset_dir = Path(asset_dir)
    skin_png = asset_dir / "Skin.png"
    sdf_png = asset_dir / "FaceSDF_Map.png"
    if not skin_png.is_file() or skin_png.stat().st_size == 0:
        return {
            "valid": False,
            "reason": f"Missing reference Skin.png at {skin_png}",
            "matches_skin_png_sha256": False,
            "not_face_sdf": False,
            "skin_primitives_checked": 0,
        }
    if not sdf_png.is_file() or sdf_png.stat().st_size == 0:
        return {
            "valid": False,
            "reason": f"Missing reference FaceSDF_Map.png at {sdf_png}",
            "matches_skin_png_sha256": False,
            "not_face_sdf": False,
            "skin_primitives_checked": 0,
        }
    skin_sha = hashlib.sha256(skin_png.read_bytes()).hexdigest()
    sdf_sha = hashlib.sha256(sdf_png.read_bytes()).hexdigest()

    try:
        ev = evaluate_validated_glb_scene(glb_path)
    except Exception as exc:
        return {
            "valid": False,
            "reason": f"Invalid GLB scene/container: {exc}",
            "matches_skin_png_sha256": False,
            "not_face_sdf": False,
            "skin_primitives_checked": 0,
        }

    core6 = {"Body", "Skin", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral"}
    with_hair7 = core6 | {"Hair"}
    mesh_set = set(ev["mesh_bases"])
    asset_json = asset_dir / "asset.json"
    if asset_json.is_file():
        try:
            a_doc = json.loads(asset_json.read_text(encoding="utf-8"))
        except Exception as exc:
            return {
                "valid": False,
                "reason": f"Unreadable character asset.json in {asset_dir}: {exc}",
                "matches_skin_png_sha256": False,
                "not_face_sdf": False,
                "skin_primitives_checked": 0,
            }
        hm = a_doc.get("hair_mode") if isinstance(a_doc, dict) else None
        if hm not in ("auto_hairdeck", "external_glb", "none"):
            return {
                "valid": False,
                "reason": f"Unsupported character hair_mode={hm!r} in {asset_json}",
                "matches_skin_png_sha256": False,
                "not_face_sdf": False,
                "skin_primitives_checked": 0,
            }
        expected_parts = core6 if hm == "none" else with_hair7
        if mesh_set != expected_parts:
            return {
                "valid": False,
                "reason": f"character.glb default-scene parts {sorted(mesh_set)} != expected {sorted(expected_parts)}",
                "matches_skin_png_sha256": False,
                "not_face_sdf": False,
                "skin_primitives_checked": 0,
            }
    elif mesh_set not in (core6, with_hair7):
        return {
            "valid": False,
            "reason": f"character.glb default-scene parts {sorted(mesh_set)} do not match canonical 6/7-part character set",
            "matches_skin_png_sha256": False,
            "not_face_sdf": False,
            "skin_primitives_checked": 0,
        }

    skin_info = ev["mesh_info"]["Skin"]
    skin_j = skin_info["active_joints"]
    if "head" not in skin_j or not skin_j.issubset({"head", "neck", "neck_01", "neck_02"}):
        return {
            "valid": False,
            "reason": f"Skin mesh active joints {sorted(skin_j)} violate facial skinning provenance",
            "matches_skin_png_sha256": False,
            "not_face_sdf": False,
            "skin_primitives_checked": 0,
        }
    if set(skin_info["target_names"]) != set(EXPECTED_HEAD_PART_MORPH_TARGETS["Skin"]):
        return {
            "valid": False,
            "reason": "Skin mesh missing canonical 14 facial morph targets",
            "matches_skin_png_sha256": False,
            "not_face_sdf": False,
            "skin_primitives_checked": 0,
        }

    other_mats: set[int] = set()
    other_imgs: set[int] = set()
    for m_base, m_data in ev["mesh_info"].items():
        if m_base == "Skin":
            continue
        other_mats.update(m_data["used_mat_indices"])
        other_imgs.update(m_data["used_img_indices"])

    prim_reports: list[dict[str, Any]] = []
    for pi, pm in enumerate(skin_info["prim_materials"]):
        mat_name = str(pm["mat_name"])
        if mat_name.split(".")[0] != "MAT_Head_Skin":
            return {
                "valid": False,
                "reason": f"Skin primitive {pi} is bound to {mat_name!r}, expected 'MAT_Head_Skin'",
                "material_name": mat_name,
                "matches_skin_png_sha256": False,
                "not_face_sdf": False,
                "skin_primitives_checked": len(prim_reports),
            }
        if pm["has_emissive"]:
            return {
                "valid": False,
                "reason": f"Skin primitive {pi} material {mat_name!r} carries forbidden emissiveTexture override",
                "material_name": mat_name,
                "matches_skin_png_sha256": False,
                "not_face_sdf": False,
                "has_emissive_override": True,
                "skin_primitives_checked": len(prim_reports),
            }
        if int(pm["mat_idx"]) in other_mats or int(pm["base_color_img_idx"]) in other_imgs:
            return {
                "valid": False,
                "reason": f"Skin primitive {pi} shares material or image with another mesh part",
                "material_name": mat_name,
                "matches_skin_png_sha256": False,
                "not_face_sdf": False,
                "skin_primitives_checked": len(prim_reports),
            }
        img_name = str(pm["base_color_img_name"])
        img_sha = str(pm["base_color_img_sha256"])
        not_sdf = ("facesdf" not in img_name.lower()) and (img_sha != sdf_sha)
        matches_skin = img_sha == skin_sha
        prim_reports.append(
            {
                "material_name": mat_name,
                "base_color_image_name": img_name,
                "base_color_image_sha256": img_sha,
                "matches_skin_png_sha256": bool(matches_skin),
                "not_face_sdf": bool(not_sdf),
            }
        )

    all_match = bool(prim_reports) and all(r["matches_skin_png_sha256"] for r in prim_reports)
    all_not_sdf = bool(prim_reports) and all(r["not_face_sdf"] for r in prim_reports)
    first = prim_reports[0]
    return {
        "valid": bool(all_match and all_not_sdf),
        "skin_primitives_checked": len(prim_reports),
        "material_name": first["material_name"],
        "base_color_image_name": first["base_color_image_name"],
        "base_color_image_sha256": first["base_color_image_sha256"],
        "matches_skin_png_sha256": bool(all_match),
        "not_face_sdf": bool(all_not_sdf),
        "has_emissive_override": False,
    }


def _validate_ue59_imported_morph_inventory(
    raw_rep: dict[str, Any],
    morph_map: dict[str, str],
    *,
    is_character: bool,
) -> bool:
    """Requires exact 18-control canonical morph inventory for characters and zero morphs for bodies."""
    raw_cnt = raw_rep.get("morph_count")
    if isinstance(raw_cnt, bool) or not isinstance(raw_cnt, int):
        return False
    raw_mnames = raw_rep.get("morph_names")
    if not is_character:
        return raw_cnt == 0 and (raw_mnames is None or raw_mnames == [])
    if (
        not isinstance(raw_mnames, list)
        or len(raw_mnames) != len(CANONICAL_HEAD_CONTROLS_18)
        or not all(isinstance(x, str) and x.strip() for x in raw_mnames)
        or len(set(raw_mnames)) != len(CANONICAL_HEAD_CONTROLS_18)
    ):
        return False
    expected_set = set(CANONICAL_HEAD_CONTROLS_18)
    return (
        raw_cnt == len(CANONICAL_HEAD_CONTROLS_18)
        and set(raw_mnames) == expected_set
        and set(morph_map.values()) == expected_set
    )


_AFFIRM_CREATE_D3D12_LINE_RE = re.compile(
    r"^\s*(?:\[[^\]]+\]\s*)*LogD3D12RHI:\s*(?:Display:\s*)?Creating\s+D3D12\s+RHI(?:\s+with\s+Max\s+Feature\s+Level\s+[A-Za-z0-9_]+)?\s*$",
    re.IGNORECASE,
)
_AFFIRM_CSV_D3D12_LINE_RE = re.compile(
    r'^\s*(?:\[[^\]]+\]\s*)*LogCsvProfiler:\s*(?:Display:\s*)?Metadata\s+set\s*:\s*(?:verbatim)?rhiname\s*=\s*"D3D12"\s*$',
    re.IGNORECASE,
)
_LOG_PREFIX_RE = re.compile(
    r"^\s*(?:\[[^\]]+\]\s*)*(?:Log[A-Za-z0-9_]+:\s*(?:(?:Display|Log|Verbose|VeryVerbose|Warning|Error|Fatal):\s*)?)?",
    re.IGNORECASE,
)
_LOG_RHI_WARN_OR_ERR_RE = re.compile(r"\bLog(?:D3D12RHI|RHI):\s*(?:Warning|Error|Fatal)\b", re.IGNORECASE)
_LOG_RHI_LOGGER_RE = re.compile(r"^\s*(?:\[[^\]]+\]\s*)*Log(?:D3D12RHI|RHI):", re.IGNORECASE)
_D3D12_OR_RHI_TOKEN_RE = re.compile(r"\b(?:D3D12(?:_?RHI)?|DX12(?:_?RHI)?|DirectX\s*12|Dynamic\s*RHI|RHI)\b", re.IGNORECASE)
_RHI_CORE_SUBJECT_RE = re.compile(
    r"\b(?:device|adapter|swapchain|initializ(?:e|ed|ing|ation)|creat(?:e|ed|ing|ion))\b",
    re.IGNORECASE,
)
_BENIGN_D3D12_INFO_RE = re.compile(
    r"^(?:Not\s+using\s+(?:driver-optimized\s+)?pipeline\s+state\s+disk\s+cache\s+per\s+r\.D3D12\.PSO\.(?:DriverOptimized)?DiskCache=0|"
    r"Metadata\s+set\s*:\s*commandline\s*=)",
    re.IGNORECASE,
)
_NEG_OR_FAILURE_WORD_RE = re.compile(
    r"\b(?:not|no|never|without|fail(?:ed|ing|ure|s)?|unable|cannot|can't|couldn't|could\s+not|won't|wouldn't|"
    r"error|fatal|unavailable|unsupported|disabl(?:ed|ing)|fallback|abort(?:ed|ing)?|refus(?:ed|ing)|"
    r"skip(?:ped|ping)?|reject(?:ed|ing)?|missing|invalid)\b",
    re.IGNORECASE,
)
_ANY_RHINAME_RE = re.compile(r'(?<![A-Za-z0-9_])(?:verbatim)?rhiname\s*=\s*"([^"]*)"', re.IGNORECASE)
_NON_D3D12_RHI_FAMILY_RE = re.compile(
    r"(?<![A-Za-z0-9_])-(?:nullrhi|d3d11|dx11|vulkan|opengl\d*|metal)(?![A-Za-z0-9_])"
    r"|\b(?:D3D11|DX11|DirectX\s*11|Vulkan|OpenGL\d*|Metal)(?:_?RHI|Drv)?\b"
    r"|\bLog(?:D3D11RHI|VulkanRHI|OpenGLDrv|MetalRHI)\b"
    r"|\b(?:Null|Software|Dummy|Headless)\s*_?\s*RHI\b",
    re.IGNORECASE,
)
_GENERIC_RHI_KV_RE = re.compile(
    r'(?<![A-Za-z0-9_.])(?:RHI|DynamicRHI|DefaultGraphicsRHI|RequestedRHI|ChosenRHI|ActiveRHI|SelectedRHI|DefaultRHI|CurrentRHI|TargetRHI|FallbackRHI)\s*(?:[:=]|is)\s*"?(?:DefaultGraphicsRHI_)?([A-Za-z0-9_]+)"?',
    re.IGNORECASE,
)
_RHI_SELECTED_RE = re.compile(
    r"\b(?:RHI\s+Selected|Selected\s+RHI|Active\s+RHI|Default\s+RHI|Current\s+RHI|Target\s+RHI|Fallback\s+RHI|Forced\s+RHI|Preferred\s+RHI)\s*(?:[:=]|is)\s*([A-Za-z0-9_]+)",
    re.IGNORECASE,
)
_ACTION_RHI_RE = re.compile(
    r"\b(?:Creating|Using|Selected|Choosing|Initializing|Loading|Fallback(?:\s+to)?|Switching\s+to)\s+([A-Za-z0-9_]+)(?:\s+as\s+(?:the\s+)?(?:default|active|selected|target|current))?\s+RHI(?!\s*[:=])\b",
    re.IGNORECASE,
)
_ALLOWED_D3D12_KV_TOKENS = frozenset({"DX12", "DX12RHI", "D3D12", "D3D12RHI"})
_ALLOWED_ACTION_RHI_TOKENS = frozenset({"D3D12", "D3D12RHI", "DX12", "DYNAMIC", "PLATFORM", "HARDWARE"})


def _verify_d3d12_rhi_log(log_text: str) -> dict[str, Any]:
    """Requires line-anchored affirmative D3D12 RHI initialization and rejects active/passive init failures or conflicting RHIs."""
    lines = log_text.splitlines()
    rhi_init_lines = [
        ln.strip()
        for ln in lines
        if _AFFIRM_CREATE_D3D12_LINE_RE.match(ln) or _AFFIRM_CSV_D3D12_LINE_RE.match(ln)
    ][:8]
    has_affirmative = len(rhi_init_lines) > 0

    conflicts: list[str] = []
    rhi_all_lines: list[str] = []
    for ln in lines:
        stripped = ln.strip()
        if not stripped:
            continue
        line_conflict = False
        msg_body = _LOG_PREFIX_RE.sub("", stripped)
        if _LOG_RHI_WARN_OR_ERR_RE.search(stripped):
            conflicts.append(stripped)
            line_conflict = True
        elif (
            not _BENIGN_D3D12_INFO_RE.search(msg_body)
            and _NEG_OR_FAILURE_WORD_RE.search(msg_body)
            and (
                _D3D12_OR_RHI_TOKEN_RE.search(msg_body)
                or (_LOG_RHI_LOGGER_RE.search(stripped) and _RHI_CORE_SUBJECT_RE.search(msg_body))
            )
        ):
            conflicts.append(stripped)
            line_conflict = True
        if (
            len(rhi_all_lines) < 80
            and (
                line_conflict
                or _AFFIRM_CREATE_D3D12_LINE_RE.match(ln)
                or _AFFIRM_CSV_D3D12_LINE_RE.match(ln)
                or _ANY_RHINAME_RE.search(ln)
                or _NON_D3D12_RHI_FAMILY_RE.search(ln)
                or _GENERIC_RHI_KV_RE.search(ln)
                or _RHI_SELECTED_RE.search(ln)
                or any(tok in ln for tok in ("LogD3D12RHI", "LogRHI"))
            )
        ):
            rhi_all_lines.append(stripped)

    for m in _ANY_RHINAME_RE.finditer(log_text):
        if m.group(1).strip().upper() != "D3D12":
            conflicts.append(m.group(0))
    for m in _NON_D3D12_RHI_FAMILY_RE.finditer(log_text):
        conflicts.append(m.group(0))
    for m in _GENERIC_RHI_KV_RE.finditer(log_text):
        if m.group(1).strip().upper() not in _ALLOWED_D3D12_KV_TOKENS:
            conflicts.append(m.group(0))
    for m in _RHI_SELECTED_RE.finditer(log_text):
        if m.group(1).strip().upper() not in _ALLOWED_D3D12_KV_TOKENS:
            conflicts.append(m.group(0))
    for m in _ACTION_RHI_RE.finditer(log_text):
        if m.group(1).strip().upper() not in _ALLOWED_ACTION_RHI_TOKENS:
            conflicts.append(m.group(0))

    gpu_match = re.search(r'gpu\s*=\s*"([^"]+)"', log_text, flags=re.IGNORECASE)
    gpu_adapter = gpu_match.group(1) if gpu_match else None
    rhi_d3d12_ok = bool(has_affirmative and not conflicts)
    return {
        "rhi_d3d12_ok": rhi_d3d12_ok,
        "rhi_init_lines": rhi_init_lines,
        "rhi_all_lines": rhi_all_lines,
        "gpu_adapter": gpu_adapter,
        "conflicting_rhi": conflicts,
    }


def _set_manifest_engine_status(asset_dir: Path, *, passed: bool) -> None:
    """Updates/revokes every readable manifest independently; raises combined errors only after all siblings are processed."""
    if not asset_dir.is_dir():
        return
    errors: list[tuple[str, Exception]] = []
    for fname in ("asset.json", "bindings.json", "report.json"):
        fpath = asset_dir / fname
        if not fpath.is_file():
            continue
        try:
            doc = json.loads(fpath.read_text(encoding="utf-8"))
            if not isinstance(doc, dict):
                raise ValueError(f"{fname} root JSON must be an object, got {type(doc).__name__}")
            doc["engine_status"] = "verified" if passed else "pending"
            doc["verified_engine"] = "UnrealEngine-5.9.0" if passed else None
            if fname == "report.json":
                if not passed:
                    doc["passed"] = False
                elif isinstance(doc.get("gates"), dict) and doc["gates"]:
                    doc["passed"] = all(bool(v) for v in doc["gates"].values())
            atomic_write_json(fpath, doc)
        except Exception as exc:
            errors.append((fname, exc))

    if not passed:
        ue_rep_path = asset_dir / "ue59_report.json"
        if ue_rep_path.is_file():
            try:
                udoc = json.loads(ue_rep_path.read_text(encoding="utf-8"))
                if not isinstance(udoc, dict):
                    raise ValueError("ue59_report.json root JSON must be an object")
                udoc["passed"] = False
                udoc["verified_engine"] = None
                udoc["engine_status"] = "pending"
                atomic_write_json(ue_rep_path, udoc)
            except Exception as exc:
                errors.append(("ue59_report.json", exc))
                try:
                    ue_rep_path.unlink(missing_ok=True)
                except Exception as exc2:
                    errors.append(("ue59_report.json(unlink)", exc2))

    if errors:
        detail = "; ".join(f"{fn}: {e}" for fn, e in errors)
        raise ValueError(f"Manifest error(s) after revoking readable manifests in {asset_dir}: {detail}") from errors[0][1]


def verify_body_or_character_in_ue59(
    asset_dir: Path,
    *,
    glb_name: str = "body.glb",
    case_id: str | None = None,
    is_character: bool = False,
    ue_root: Path = DEFAULT_UE59_ROOT,
    project_dir: Path = DEFAULT_UE59_PROJECT_DIR,
    mcp_port: int = 0,
) -> dict[str, Any]:
    """Imports body.glb or character.glb into live UE 5.9 D3D12 + MCP and promotes engine_status to 'verified'."""
    asset_dir = Path(asset_dir).resolve()
    # Unconditionally revoke every readable manifest BEFORE input preflight so missing GLBs or corrupt JSON never leave stale approval.
    _set_manifest_engine_status(asset_dir, passed=False)
    try:
        return _run_ue59_verification_impl(
            asset_dir,
            glb_name=glb_name,
            case_id=case_id,
            is_character=is_character,
            ue_root=ue_root,
            project_dir=project_dir,
            mcp_port=mcp_port,
        )
    except Exception:
        try:
            _set_manifest_engine_status(asset_dir, passed=False)
        except Exception:
            pass
        raise


def _run_ue59_verification_impl(
    asset_dir: Path,
    *,
    glb_name: str,
    case_id: str | None,
    is_character: bool,
    ue_root: Path,
    project_dir: Path,
    mcp_port: int,
) -> dict[str, Any]:
    glb_path = asset_dir / glb_name
    if not glb_path.is_file():
        raise FileNotFoundError(f"Missing {glb_name} in {asset_dir}")

    glb_mat_audit = _inspect_character_glb_skin_material(glb_path, asset_dir) if is_character else {"valid": True}

    ue_editor_cmd = Path(ue_root) / "Engine" / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe"
    if not ue_editor_cmd.is_file():
        raise FileNotFoundError(f"Unreal Engine 5.9 not found at {ue_editor_cmd}")

    # Allocate a dedicated free localhost port so the responding MCP server is guaranteed to belong to this UE process.
    chosen_port = int(mcp_port) if int(mcp_port) > 0 else _allocate_free_localhost_port()
    mcp_url = f"http://127.0.0.1:{chosen_port}/mcp"
    pre_probe = probe_ue59_mcp_endpoint(mcp_url, timeout_s=1.0)
    if pre_probe.get("reachable"):
        raise RuntimeError(f"MCP port {chosen_port} is already occupied before launching UE 5.9")

    uproject = ensure_ue59_project(project_dir, mcp_port=chosen_port)
    resolved_case = case_id or asset_dir.name
    tiles_dir = asset_dir / "ue59_tiles"
    shutil.rmtree(tiles_dir, ignore_errors=True)
    tiles_dir.mkdir(parents=True, exist_ok=True)
    raw_report_path = asset_dir / "ue59_worker_raw.json"
    job_cfg_path = asset_dir / "ue59_job.json"

    morph_map = parse_glb_morph_target_map(glb_path, require_canonical_18=bool(is_character))
    bindings = json.loads((asset_dir / "bindings.json").read_text(encoding="utf-8"))
    material_track = str(bindings.get("material_track", bindings.get("body_track", "npr_anime")))
    job_cfg = {
        "case_id": resolved_case,
        "asset_dir": str(asset_dir),
        "glb_path": str(glb_path),
        "is_character": bool(is_character),
        "material_track": material_track,
        "tiles_dir": str(tiles_dir),
        "raw_report_path": str(raw_report_path),
        "glb_morph_map": morph_map,
        "expected_controls": list(bindings.get("controls", ())),
        "mcp_url": mcp_url,
    }
    atomic_write_json(job_cfg_path, job_cfg)

    cmd = [
        str(ue_editor_cmd),
        uproject.as_posix(),
        "-d3d12",
        "-RenderOffScreen",
        "-unattended",
        "-nop4",
        "-nosplash",
        "-NoSound",
        "-stdout",
        "-dpcvars=r.MorphTarget.Mode=0,r.MorphTarget.ForceUpdate=1",
        "-ModelContextProtocolStartServer",
        f"-ModelContextProtocolPort={chosen_port}",
        f"-ExecutePythonScript={WORKER_SCRIPT.as_posix()}",
    ]
    run_env = dict(os.environ, TOTAL_BODY_UE59_JOB=str(job_cfg_path))
    live_mcp: dict[str, Any] = {"reachable": False, "url": mcp_url}

    stop_probe = threading.Event()

    def _poll_mcp() -> None:
        while not stop_probe.is_set():
            res = probe_ue59_mcp_endpoint(mcp_url, timeout_s=2.0)
            if res.get("reachable"):
                live_mcp.clear()
                live_mcp.update(res)
                if res.get("list_tools_ok"):
                    return
            stop_probe.wait(1.0)

    probe_thread = threading.Thread(target=_poll_mcp, daemon=True)
    t0 = time.monotonic()
    probe_thread.start()
    log_path = asset_dir / "ue59_verify.log"
    try:
        with log_path.open("w", encoding="utf-8") as log:
            proc = subprocess.run(cmd, env=run_env, stdout=log, stderr=subprocess.STDOUT, timeout=360)
    finally:
        stop_probe.set()
        probe_thread.join(timeout=3.0)
    elapsed_s = round(time.monotonic() - t0, 2)

    if proc.returncode != 0 or not raw_report_path.is_file():
        raise RuntimeError(f"UE 5.9 worker failed (rc={proc.returncode}); see {log_path}")

    raw_rep = json.loads(raw_report_path.read_text(encoding="utf-8"))
    captures = raw_rep["captures"]

    def _load(p: str) -> np.ndarray:
        return np.asarray(Image.open(p).convert("RGB"), dtype=np.float32) / 255.0

    imgs = {c["label"]: _load(c["png"]) for c in captures}
    min_std = min(float(arr.std()) for arr in imgs.values())

    rest_img = imgs["Front_Rest"]
    pose_diffs: dict[str, int] = {}
    for c in captures:
        lbl = c["label"]
        if lbl.startswith("Pose_"):
            diff_px = int((np.abs(imgs[lbl] - rest_img).max(axis=-1) * 255.0 > 12.0).sum())
            pose_diffs[lbl] = diff_px
    poses_visibly_distinct = bool(pose_diffs) and all(v >= 1200 for v in pose_diffs.values())

    morph_diff_px: int | None = None
    morph_renders_distinct = True
    if is_character:
        morph_diff_px = int(
            (np.abs(imgs["Head_Morph_CloseUp"] - imgs["Head_Neutral_CloseUp"]).max(axis=-1) * 255.0 > 12.0).sum()
        )
        morph_renders_distinct = morph_diff_px >= 300

    sheet_path = asset_dir / "ue59_body_and_character_sheet.png"
    _compose_sheet(
        [(c["label"], Path(c["png"])) for c in captures],
        sheet_path,
        cols=3,
        header_title=f"Unreal Engine 5.9 Live D3D12 Verification — {resolved_case} ({material_track})",
        header_subtitle=(
            f"Engine={raw_rep['engine_version']} | Bones={raw_rep['bone_count']} | "
            f"Morphs={raw_rep['morph_count']} | RecomputeNormals={raw_rep['lod0_recompute_normals']} | "
            f"Anim={raw_rep.get('anim_asset_name', '')} | MinStd={min_std:.3f}"
        ),
    )

    log_text = log_path.read_text(encoding="utf-8", errors="ignore")
    rhi_check = _verify_d3d12_rhi_log(log_text)
    rhi_init_lines = rhi_check["rhi_init_lines"]
    rhi_all_lines = rhi_check["rhi_all_lines"]
    (asset_dir / "ue59_rhi_evidence.txt").write_text("\n".join(rhi_all_lines) + "\n", encoding="utf-8")
    gpu_adapter = rhi_check["gpu_adapter"]
    rhi_d3d12_ok = bool(rhi_check["rhi_d3d12_ok"])
    engine_ver = str(raw_rep.get("engine_version", ""))
    engine_59_ok = engine_ver.startswith("5.9.")
    mcp_in_proc = raw_rep.get("mcp_probe", {})
    mcp_ok = bool(live_mcp.get("list_tools_ok") is True and int(live_mcp.get("tool_count", 0)) >= 1)
    morph_gate = _validate_ue59_imported_morph_inventory(raw_rep, morph_map, is_character=bool(is_character))
    delivered_anim_ok = bool(raw_rep.get("imported_from_glb_anim") is True and float(raw_rep.get("anim_length_s", 0.0)) > 0.1)

    gates = {
        "ue59_engine_version_and_d3d12": engine_59_ok and rhi_d3d12_ok,
        "ue59_skeletal_mesh_valid": bool(raw_rep["bone_count"] >= 54),
        "ue59_lod0_recompute_normals_false": raw_rep["lod0_recompute_normals"] is False,
        "ue59_glb_materials_valid": bool(glb_mat_audit.get("valid", False)),
        "ue59_delivered_glb_anim_imported": delivered_anim_ok,
        "ue59_morph_targets_valid": morph_gate,
        "ue59_d3d12_renders_nonblank": min_std > 0.02,
        "ue59_poses_visibly_distinct": poses_visibly_distinct,
        "ue59_morph_renders_distinct": morph_renders_distinct,
        "ue59_mcp_server_verified": mcp_ok,
    }
    passed = all(gates.values())
    glb_sha = hashlib.sha256(glb_path.read_bytes()).hexdigest()

    ue_report = {
        "schema": "total.body.ue59_verify/1",
        "case_id": resolved_case,
        "glb_name": glb_name,
        "glb_sha256": glb_sha,
        "is_character": bool(is_character),
        "material_track": material_track,
        "passed": passed,
        "engine_version": engine_ver,
        "verified_engine": "UnrealEngine-5.9.0" if passed else None,
        "rhi_name": "D3D12" if rhi_d3d12_ok else None,
        "gpu_adapter": gpu_adapter,
        "rhi_d3d12_verified": rhi_d3d12_ok,
        "rhi_init_log_lines": rhi_init_lines,
        "rhi_evidence_file": "ue59_rhi_evidence.txt",
        "glb_material_audit": glb_mat_audit,
        "mcp_port": chosen_port,
        "elapsed_s": elapsed_s,
        "bone_count": raw_rep["bone_count"],
        "morph_count": raw_rep["morph_count"],
        "lod0_recompute_normals": raw_rep["lod0_recompute_normals"],
        "anim_asset_name": raw_rep.get("anim_asset_name"),
        "anim_length_s": raw_rep.get("anim_length_s"),
        "min_render_std": round(min_std, 5),
        "pose_diff_pixels_gt12": pose_diffs,
        "morph_diff_pixels_gt12": morph_diff_px,
        "mcp_live": live_mcp,
        "mcp_in_process": mcp_in_proc,
        "sheet_png": to_repo_relative_posix(sheet_path),
        "gates": gates,
    }
    atomic_write_json(asset_dir / "ue59_report.json", ue_report)
    _set_manifest_engine_status(asset_dir, passed=passed)

    return ue_report
