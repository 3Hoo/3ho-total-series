"""Live Unreal Engine 5.9 D3D12 & MCP verification harness for TotalHead."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import time
from typing import Any
import urllib.request

import numpy as np
from PIL import Image, ImageDraw

from total_core.paths import resolve_ue_root, to_repo_relative_posix
from total_head import contracts as c

DEFAULT_UE59_ROOT = resolve_ue_root()
REPO_MODEL_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_UE59_PROJECT_DIR = REPO_MODEL_ROOT / "runs" / "ue59_verify_proj"
WORKER_SCRIPT = REPO_MODEL_ROOT / "tools" / "ue59_verify_worker.py"


def parse_glb_morph_target_map(glb_path: Path) -> dict[str, str]:
    """Extracts deterministic `mesh_idx:morph_idx -> canonical_target_name` map from a GLB JSON chunk."""
    raw = Path(glb_path).read_bytes()
    if len(raw) < 20 or raw[:4] != b"glTF":
        raise ValueError(f"Invalid GLB header: {glb_path}")
    size, tag = struct.unpack_from("<I4s", raw, 12)
    if tag != b"JSON":
        raise ValueError(f"Expected JSON chunk in GLB: {glb_path}")
    doc = json.loads(raw[20 : 20 + size].decode("utf-8"))
    mapping: dict[str, str] = {}
    for m_idx, mesh in enumerate(doc.get("meshes", [])):
        names = mesh.get("extras", {}).get("targetNames")
        if not names:
            continue
        for t_idx, name in enumerate(names):
            mapping[f"{m_idx}:{t_idx}"] = str(name)
    return mapping


def ensure_ue59_verify_project(project_dir: Path = DEFAULT_UE59_PROJECT_DIR, mcp_port: int = 8159) -> Path:
    """Bootstraps a clean content-only UE 5.9 verification project with D3D12, CustomStencil, Python, and MCP."""
    project_dir = Path(project_dir)
    project_dir.mkdir(parents=True, exist_ok=True)
    uproject = project_dir / "TotalHeadVerify.uproject"
    uproject_doc = {
        "FileVersion": 3,
        "EngineAssociation": "5.9",
        "Category": "",
        "Description": "TotalHead automated UE 5.9 D3D12 + MCP live verification harness",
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


def probe_ue59_mcp_endpoint(url: str = "http://127.0.0.1:8159/mcp", timeout_s: float = 5.0) -> dict[str, Any]:
    """Probes a running UE 5.9 ModelContextProtocol HTTP endpoint with initialize + list_toolsets."""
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
                    "clientInfo": {"name": "total_head_ue59_verifier", "version": "1.0"},
                },
            }
        )
        tools_res, _ = _rpc(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/list",
                "params": {},
            },
            session_id=sid,
        )
        res_obj = tools_res.get("result")
        tools_list = res_obj.get("tools") if isinstance(res_obj, dict) else None
        list_ok = (
            isinstance(tools_list, list)
            and len(tools_list) > 0
            and not bool(res_obj.get("isError", False))
        )
        return {
            "reachable": True,
            "url": url,
            "server_info": init_res.get("result", {}).get("serverInfo"),
            "meta": init_res.get("result", {}).get("_meta"),
            "tool_count": len(tools_list) if isinstance(tools_list, list) else 0,
            "list_toolsets_ok": list_ok,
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
        r, c_i = divmod(idx, cols)
        x0 = c_i * tile_size
        y0 = 74 + r * (tile_size + 28)
        dr.rectangle([x0, y0, x0 + tile_size - 2, y0 + 26], fill=(28, 34, 44))
        dr.text((x0 + 8, y0 + 6), label, fill=(235, 242, 252))
        im = Image.open(path).convert("RGB").resize((tile_size, tile_size), Image.Resampling.LANCZOS)
        sheet.paste(im, (x0, y0 + 28))
    sheet.save(out_png)
    return out_png


def _analyze_ue59_tiles(tiles_dir: Path, raw_worker_report: dict[str, Any]) -> dict[str, Any]:
    """Computes quantitative pixel metrics on UE 5.9 D3D12 captures and assembles 3 verification sheets."""
    az_entries = raw_worker_report["captures"]["azimuth"]
    morph_entries = raw_worker_report["captures"]["morphs"]
    hair_entries = raw_worker_report["captures"]["hair_and_turns"]

    def _load(p: str) -> np.ndarray:
        return np.asarray(Image.open(p).convert("RGB"), dtype=np.float32) / 255.0

    min_std = 999.0
    for group in (az_entries, morph_entries, hair_entries):
        for item in group:
            arr = _load(item["png"])
            min_std = min(min_std, float(arr.std()))

    az_by_deg = {int(item["azimuth_deg"]): _load(item["png"]) for item in az_entries}
    h, w = next(iter(az_by_deg.values())).shape[:2]
    luma_w = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    cheek_left_slice = (slice(int(h * 0.40), int(h * 0.65)), slice(int(w * 0.52), int(w * 0.68)))
    cheek_right_slice = (slice(int(h * 0.40), int(h * 0.65)), slice(int(w * 0.32), int(w * 0.48)))
    az_balance: dict[str, float] = {}
    for deg in sorted(az_by_deg):
        lum = az_by_deg[deg] @ luma_w
        az_balance[str(deg)] = round(
            float(lum[cheek_left_slice].mean() - lum[cheek_right_slice].mean()), 5
        )
    sweep_contrast = float(abs(az_balance.get("90", 0.0) - az_balance.get("-90", 0.0)))

    neutral_arr = _load(morph_entries[0]["png"])
    morph_deltas: dict[str, float] = {}
    morph_max_deltas: dict[str, float] = {}
    morph_changed_px: dict[str, int] = {}
    morph_imgs: dict[str, np.ndarray] = {}
    for item in morph_entries[1:]:
        arr = _load(item["png"])
        morph_imgs[item["label"]] = arr
        diff = np.abs(arr - neutral_arr)
        morph_deltas[item["label"]] = round(float(diff.mean() * 255.0), 4)
        morph_max_deltas[item["label"]] = round(float(diff.max() * 255.0), 2)
        morph_changed_px[item["label"]] = int((diff.max(axis=-1) * 255.0 > 10.0).sum())
    expected_18_present = all(ch in morph_deltas for ch in c.EXPORT_CONTROL_CHANNELS_M7_18)
    all_morphs_visible = expected_18_present and all(
        morph_deltas[k] > 0.01 and morph_max_deltas[k] >= 30.0 and morph_changed_px[k] >= 40
        for k in morph_deltas
    )
    blink_lr_diff_px = 0
    if "Blink_L" in morph_imgs and "Blink_R" in morph_imgs:
        blink_lr_diff_px = int((np.abs(morph_imgs["Blink_L"] - morph_imgs["Blink_R"]).max(axis=-1) * 255.0 > 10.0).sum())
    blink_lr_distinct = "Blink_L" in morph_imgs and "Blink_R" in morph_imgs and blink_lr_diff_px >= 200

    hair_imgs = {item["label"]: _load(item["png"]) for item in hair_entries}
    turn_keys = ("HeadBone_Yaw+30", "HeadBone_Yaw-30", "HeadBone_Pitch+18", "HeadBone_Pitch-18")
    head_turn_diffs: dict[str, int] = {}
    if all(k in hair_imgs for k in turn_keys):
        pair_map = (
            ("yaw_pm30", "HeadBone_Yaw+30", "HeadBone_Yaw-30"),
            ("pitch_pm18", "HeadBone_Pitch+18", "HeadBone_Pitch-18"),
            ("yaw_p_vs_pitch_p", "HeadBone_Yaw+30", "HeadBone_Pitch+18"),
            ("yaw_p_vs_pitch_m", "HeadBone_Yaw+30", "HeadBone_Pitch-18"),
            ("yaw_m_vs_pitch_p", "HeadBone_Yaw-30", "HeadBone_Pitch+18"),
            ("yaw_m_vs_pitch_m", "HeadBone_Yaw-30", "HeadBone_Pitch-18"),
        )
        for p_name, k1, k2 in pair_map:
            head_turn_diffs[p_name] = int(
                (np.abs(hair_imgs[k1] - hair_imgs[k2]).max(axis=-1) * 255.0 > 10.0).sum()
            )
    head_turns_visibly_distinct = (
        len(head_turn_diffs) == 6 and all(v >= 800 for v in head_turn_diffs.values())
    )

    # Assemble 3 contact sheets into asset directory (parent of tiles_dir)
    out_dir = tiles_dir.parent
    eng_ver = raw_worker_report.get("engine_version", "5.9.0")
    case_id = raw_worker_report.get("case_id", out_dir.name)

    az_sheet = _compose_sheet(
        [(item["label"], Path(item["png"])) for item in az_entries],
        out_dir / "ue59_azimuth_sweep.png",
        cols=len(az_entries),
        header_title=f"UE 5.9 LIVE D3D12 VERIFICATION - {case_id} FaceSDF 7-Azimuth Light Sweep ({eng_ver})",
        header_subtitle=f"MSM_Unlit + FaceSDF_Map (sRGB=False, TC_Masks) + ILM_Mask_Map | +/-90deg Cheek Balance Delta = {sweep_contrast:.4f}",
        tile_size=360,
    )
    morph_sheet = _compose_sheet(
        [(item["label"], Path(item["png"])) for item in morph_entries],
        out_dir / "ue59_morph_18ch_sheet.png",
        cols=5,
        header_title=f"UE 5.9 LIVE D3D12 VERIFICATION - {case_id} 18-Channel Morph Targets + Compounds ({eng_ver})",
        header_subtitle=f"Imported Morphs = {len(raw_worker_report['imported_morph_targets'])} | All 18 Channels Active = {all_morphs_visible} | Blink_L/R Distinct = {blink_lr_distinct} | min_tile_std = {min_std:.4f}",
        tile_size=360,
    )
    hair_sheet = _compose_sheet(
        [(item["label"], Path(item["png"])) for item in hair_entries],
        out_dir / "ue59_hair_and_headturn_sheet.png",
        cols=min(4, max(1, len(hair_entries))),
        header_title=f"UE 5.9 LIVE D3D12 VERIFICATION - {case_id} Hair Slot, Bangs-Over-Brow & Head-Turn Poses ({eng_ver})",
        header_subtitle=f"hair_mode={raw_worker_report.get('hair_mode')} | hair_bones={len(raw_worker_report.get('hair_bones_found', []))} | recompute_normals=False",
        tile_size=400,
    )

    return {
        "min_tile_std": round(min_std, 5),
        "azimuth_cheek_balance": az_balance,
        "azimuth_pm90_contrast": round(sweep_contrast, 5),
        "morph_mean_abs_diff_rgb255": morph_deltas,
        "morph_max_abs_diff_rgb255": morph_max_deltas,
        "morph_changed_pixels_gt10": morph_changed_px,
        "all_morphs_visible": all_morphs_visible,
        "blink_lr_diff_pixels_gt10": blink_lr_diff_px,
        "blink_lr_distinct": blink_lr_distinct,
        "head_turn_diff_pixels_gt10": head_turn_diffs,
        "head_turns_visibly_distinct": head_turns_visibly_distinct,
        "sheets": {
            "azimuth": to_repo_relative_posix(az_sheet),
            "morphs": to_repo_relative_posix(morph_sheet),
            "hair_and_turns": to_repo_relative_posix(hair_sheet),
        },
    }


def verify_head_in_ue59(
    asset_dir: Path,
    *,
    case_id: str | None = None,
    ue_root: Path = DEFAULT_UE59_ROOT,
    project_dir: Path = DEFAULT_UE59_PROJECT_DIR,
    mcp_port: int = 8159,
    probe_mcp_editor: bool = True,
) -> dict[str, Any]:
    """Imports head.glb into live Unreal Engine 5.9 (D3D12 GPU RHI), renders 3 proof sheets, and promotes engine_status."""
    asset_dir = Path(asset_dir).resolve()
    glb_path = asset_dir / "head.glb"
    bindings_path = asset_dir / "bindings.json"
    asset_json_path = asset_dir / "asset.json"
    report_path = asset_dir / "report.json"
    if not glb_path.is_file():
        raise FileNotFoundError(f"Missing head.glb in {asset_dir}")
    if not bindings_path.is_file():
        raise FileNotFoundError(f"Missing bindings.json in {asset_dir}")
    if not report_path.is_file():
        raise FileNotFoundError(f"Missing report.json in {asset_dir}")

    ue_editor_cmd = Path(ue_root) / "Engine" / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe"
    ue_editor_gui = Path(ue_root) / "Engine" / "Binaries" / "Win64" / "UnrealEditor.exe"
    if not ue_editor_cmd.is_file():
        raise FileNotFoundError(f"Unreal Engine 5.9 not found at {ue_editor_cmd}")

    uproject = ensure_ue59_verify_project(project_dir, mcp_port=mcp_port)
    resolved_case = case_id or asset_dir.name
    tiles_dir = asset_dir / "ue59_tiles"
    shutil.rmtree(tiles_dir, ignore_errors=True)
    tiles_dir.mkdir(parents=True, exist_ok=True)
    raw_report_path = asset_dir / "ue59_worker_raw.json"
    for stale_path in (
        raw_report_path,
        asset_dir / "ue59_report.json",
        asset_dir / "ue59_azimuth_sweep.png",
        asset_dir / "ue59_morph_18ch_sheet.png",
        asset_dir / "ue59_hair_and_headturn_sheet.png",
    ):
        if stale_path.is_file():
            stale_path.unlink()
    job_cfg_path = asset_dir / "ue59_job.json"

    bindings = json.loads(bindings_path.read_text(encoding="utf-8"))
    hair_mode_val = str(json.loads(report_path.read_text(encoding="utf-8")).get("hair_mode", "none"))
    has_hair_val = hair_mode_val != "none"
    if has_hair_val and not (asset_dir / "Hair.png").is_file():
        raise FileNotFoundError(f"hair_mode={hair_mode_val!r} requires Hair.png in {asset_dir}")
    morph_map = parse_glb_morph_target_map(glb_path)
    job_cfg = {
        "case_id": resolved_case,
        "asset_dir": str(asset_dir),
        "glb_path": str(glb_path),
        "tiles_dir": str(tiles_dir),
        "raw_report_path": str(raw_report_path),
        "expected_controls": list(bindings["controls"]),
        "has_hair": has_hair_val,
        "hair_mode": hair_mode_val,
        "glb_morph_map": morph_map,
        "mcp_url": f"http://127.0.0.1:{int(mcp_port)}/mcp",
    }
    c.atomic_write_json(job_cfg_path, job_cfg)

    log_path = asset_dir / "ue59_verify.log"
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
        f"-ModelContextProtocolPort={int(mcp_port)}",
        f"-ExecutePythonScript={WORKER_SCRIPT.as_posix()}",
    ]
    run_env = dict(os.environ, TOTAL_HEAD_UE59_JOB=str(job_cfg_path))
    mcp_url = f"http://127.0.0.1:{int(mcp_port)}/mcp"
    live_mcp_status: dict[str, Any] = {"reachable": False, "url": mcp_url}

    import threading

    stop_probe = threading.Event()

    def _poll_mcp() -> None:
        while not stop_probe.is_set():
            res = probe_ue59_mcp_endpoint(mcp_url, timeout_s=2.0)
            if res.get("reachable"):
                live_mcp_status.clear()
                live_mcp_status.update(res)
                if res.get("list_toolsets_ok"):
                    return
            stop_probe.wait(1.0)

    probe_thread = threading.Thread(target=_poll_mcp, daemon=True) if probe_mcp_editor else None
    t0 = time.monotonic()
    with log_path.open("w", encoding="utf-8") as log_f:
        proc = subprocess.Popen(cmd, env=run_env, stdout=log_f, stderr=subprocess.STDOUT)
        if probe_thread is not None:
            probe_thread.start()
        try:
            proc.wait(timeout=900)
        finally:
            stop_probe.set()
            if probe_thread is not None:
                probe_thread.join(timeout=3.0)
    elapsed_s = round(time.monotonic() - t0, 2)

    if proc.returncode != 0 or not raw_report_path.is_file():
        from tools.eval_m7_procedural_retopo import write_deliverable_manifests

        rep_fail = json.loads(report_path.read_text(encoding="utf-8"))
        rep_fail["engine_status"] = "failed"
        rep_fail["verified_engine"] = None
        rep_fail.pop("ue59_verify", None)
        c.atomic_write_json(report_path, rep_fail)
        write_deliverable_manifests(asset_dir, resolved_case, engine_status="failed", verified_engine=None)
        log_text = log_path.read_text(encoding="utf-8", errors="replace")
        saved_log = Path(project_dir) / "Saved" / "Logs" / "TotalHeadVerify.log"
        if len(log_text.splitlines()) < 30 and saved_log.is_file():
            log_text = saved_log.read_text(encoding="utf-8", errors="replace")
        tail = log_text[-4000:]
        raise RuntimeError(
            f"UE 5.9 verification failed (exit {proc.returncode}) for {resolved_case}; log tail:\n{tail}"
        )

    raw_rep = json.loads(raw_report_path.read_text(encoding="utf-8"))
    mcp_status = live_mcp_status if live_mcp_status.get("reachable") else (raw_rep.get("mcp_probe") or {"reachable": False})

    # Optional dedicated GUI-process MCP probe if commandlet mode did not tick the HTTP server
    if probe_mcp_editor and not (mcp_status.get("reachable") and mcp_status.get("list_toolsets_ok")) and ue_editor_gui.is_file():
        mcp_url = f"http://127.0.0.1:{int(mcp_port)}/mcp"
        editor_proc = subprocess.Popen(
            [
                str(ue_editor_gui),
                str(uproject),
                "-d3d12",
                "-RenderOffScreen",
                "-unattended",
                "-nop4",
                "-nosplash",
                "-NoSound",
                "-ModelContextProtocolStartServer",
                f"-ModelContextProtocolPort={int(mcp_port)}",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 75.0
            while time.monotonic() < deadline:
                res_p = probe_ue59_mcp_endpoint(mcp_url, timeout_s=3.0)
                if res_p.get("reachable"):
                    mcp_status = res_p
                    if res_p.get("list_toolsets_ok"):
                        break
                if editor_proc.poll() is not None:
                    break
                time.sleep(2.0)
        finally:
            editor_proc.terminate()
            try:
                editor_proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                editor_proc.kill()

    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
    d3d12_log_confirmed = (
        "Creating D3D12 RHI" in log_text or 'rhiname="D3D12"' in log_text or "Chosen D3D12 Adapter" in log_text
    )
    gpu_match = re.search(r'gpu="([^"]+)"', log_text)
    gpu_adapter = gpu_match.group(1) if gpu_match else None

    img_metrics = _analyze_ue59_tiles(tiles_dir, raw_rep)

    expected_18 = set(c.EXPORT_CONTROL_CHANNELS_M7_18) | set(bindings["controls"])
    imported_morphs = set(raw_rep.get("imported_morph_targets", []))
    missing_morphs = sorted(expected_18 - imported_morphs)

    m7_report_passed = (
        report_path.is_file() and bool(json.loads(report_path.read_text(encoding="utf-8")).get("passed", False))
    )

    tex_comp = raw_rep.get("texture_compression", {})
    restored_count = int(raw_rep.get("restored_morph_node_count", -1))

    gates = {
        "m7_roundtrip_passed": m7_report_passed,
        "ue59_version": "5.9" in str(raw_rep.get("engine_version", "")),
        "gpu_d3d12_rhi": (not bool(raw_rep.get("null_rhi", True))) and d3d12_log_confirmed,
        "all_18_morphs_imported": (
            len(missing_morphs) == 0
            and set(c.EXPORT_CONTROL_CHANNELS_M7_18).issubset(imported_morphs)
            and restored_count == len(morph_map)
        ),
        "sdf_ilm_linear_non_color": (
            raw_rep.get("texture_srgb", {}).get("FaceSDF_Map") is False
            and raw_rep.get("texture_srgb", {}).get("ILM_Mask_Map") is False
            and tex_comp.get("FaceSDF_Map") == "TC_MASKS"
            and tex_comp.get("ILM_Mask_Map") == "TC_MASKS"
        ),
        "recompute_normals_disabled": raw_rep.get("recompute_normals") is False,
        "frames_non_black": img_metrics["min_tile_std"] > 0.015,
        "all_morphs_visibly_active": bool(img_metrics["all_morphs_visible"]),
        "blink_lr_distinct": bool(img_metrics["blink_lr_distinct"]),
        "sdf_azimuth_responsive": img_metrics["azimuth_pm90_contrast"] > 0.008,
        "hair_and_anim_verified": (
            bool(raw_rep.get("anim_sequence_used", False))
            and (
                (not job_cfg["has_hair"])
                or (
                    bool(raw_rep.get("hair_material_bound", False))
                    and (job_cfg["hair_mode"] != "auto_hairdeck" or len(raw_rep.get("hair_bones_found", [])) > 0)
                )
            )
        ),
        "head_turns_visibly_distinct": bool(img_metrics["head_turns_visibly_distinct"]),
        "mcp_live_reachable": (not probe_mcp_editor)
        or (bool(mcp_status.get("reachable")) and bool(mcp_status.get("list_toolsets_ok"))),
    }
    passed = all(gates.values())
    verified_engine = "UnrealEngine-5.9.0" if passed else None
    engine_status = "verified" if passed else "failed"

    ue59_report = {
        "schema": "total.head.ue59_verify/1",
        "case_id": resolved_case,
        "passed": passed,
        "engine_status": engine_status,
        "verified_engine": verified_engine,
        "engine_version": raw_rep.get("engine_version"),
        "rhi_name": "D3D12" if d3d12_log_confirmed else raw_rep.get("rhi_name"),
        "gpu_adapter": gpu_adapter,
        "elapsed_s": elapsed_s,
        "glb_sha256": hashlib.sha256(glb_path.read_bytes()).hexdigest(),
        "restored_morph_node_count": restored_count,
        "expected_morph_node_count": len(morph_map),
        "imported_morph_targets": raw_rep.get("imported_morph_targets", []),
        "missing_morph_targets": missing_morphs,
        "skeleton_bones": raw_rep.get("skeleton_bones", []),
        "hair_bones_found": raw_rep.get("hair_bones_found", []),
        "anim_sequence_used": bool(raw_rep.get("anim_sequence_used", False)),
        "texture_srgb": raw_rep.get("texture_srgb", {}),
        "texture_compression": tex_comp,
        "mcp_probe": mcp_status,
        "gates": gates,
        "image_metrics": img_metrics,
    }
    c.atomic_write_json(asset_dir / "ue59_report.json", ue59_report)

    if report_path.is_file():
        rep = json.loads(report_path.read_text(encoding="utf-8"))
        rep["engine_status"] = engine_status
        rep["verified_engine"] = verified_engine
        rep["ue59_verify"] = {
            "passed": passed,
            "engine_version": raw_rep.get("engine_version"),
            "imported_morph_count": len(raw_rep.get("imported_morph_targets", [])),
            "sheets": img_metrics["sheets"],
        }
        c.atomic_write_json(report_path, rep)

    from tools.eval_m7_procedural_retopo import write_deliverable_manifests

    write_deliverable_manifests(
        asset_dir,
        resolved_case,
        engine_status=engine_status,
        verified_engine=verified_engine,
    )
    return ue59_report
