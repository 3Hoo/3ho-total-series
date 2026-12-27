"""Shared Environment & Provider Capability Probe for Total Series production skills.

Checks the 4 shared environment pillars and required environment variables at Stage 0:
  0. Environment Variables ($env:BLENDER_EXE, $env:UE_EDITOR_EXE, $env:COMFY_URL, $env:UNREAL_MCP_URL)
  1. Blender (headless CLI via $env:BLENDER_EXE or PATH) & rust-blender-mcp (live bridge ping)
  2. Unreal Engine (Editor/Commandlet via $env:UE_EDITOR_EXE or PATH) & Unreal MCP
  3. Local ComfyUI server & readiness of the workflows bundled with the total-comfy skill
  4. Paid API configurations across Image Generation, Video Generation, and 3D Generation

Pure Python 3 stdlib. No hardcoded drive or installation paths. Secrets are never printed;
API keys are checked by environment variable name only.

Usage:
  uv run python skills/shared/probe_env.py
  uv run python skills/shared/probe_env.py --json-out <dir>/0_capabilities.json
  uv run python skills/shared/probe_env.py --workflow 3d-gen-trellis2-mv-visualbruno.json
  uv run python skills/shared/probe_env.py --refresh
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

DEFAULT_REGISTRY = Path(
    os.environ.get("TOTAL_PROVIDER_REGISTRY", str(Path.home() / ".game-assets" / "providers.json"))
)
# Bump when KNOWN probe specs change: older registries are re-synced on the next run (policies kept)
REGISTRY_SCHEMA = 7
SKILLS_DIR = Path(__file__).resolve().parents[1]
AGENT_SKILLS_DIR = Path(os.environ.get("AGENT_SKILLS_DIR", str(SKILLS_DIR)))
# total-comfy keeps workflow JSON next to its docs and uses no env var for the location
COMFY_WORKFLOW_DIR = (
    SKILLS_DIR / "total-comfy" / "workflows"
    if (SKILLS_DIR / "total-comfy" / "workflows").is_dir()
    else SKILLS_DIR / "comfyui-workflows" / "workflows"
)
BLENDER_SKILL_PATH = AGENT_SKILLS_DIR / "blender-skills" / "blender-core" / "SKILL.md"
UNREAL_SKILL_SEARCH_PATHS = (
    AGENT_SKILLS_DIR / "unreal-skills" / "unreal-mcp" / "SKILL.md",
    SKILLS_DIR / "unreal-skills" / "unreal-mcp" / "SKILL.md",
    Path.home() / ".agents" / "skills" / "unreal-mcp" / "SKILL.md",
    Path.home() / ".claude" / "skills" / "unreal-mcp" / "SKILL.md",
)
TASKS = (
    "image_gen",
    "image_edit",
    "multiview",
    "video_gen",
    "image_to_3d",
    "mesh_refine",
    "texture",
    "rig",
    "anim",
    "modeling",
    "unreal_engine",
    "godot_engine",
)

# Core environment variables checked at Stage 0
ENV_VARS_SPEC = [
    {
        "name": "COMFY_URL",
        "required_for": "Local ComfyUI HTTP endpoint (defaults to http://127.0.0.1:8188)",
        "is_path": False,
        "default": "http://127.0.0.1:8188",
    },
    {
        "name": "BLENDER_EXE",
        "required_for": "Blender headless CLI executable (or 'blender' on PATH)",
        "is_path": True,
        "fallback_cli": "blender",
    },
    {
        "name": "GODOT_EXE",
        "required_for": "Godot 4 console executable for total-vfx validation/capture (or 'godot' on PATH)",
        "is_path": True,
        "fallback_cli": "godot",
    },
    {
        "name": "UE_EDITOR_EXE",
        "required_for": "Unreal Engine Editor executable (or 'UnrealEditor' on PATH)",
        "is_path": True,
        "fallback_cli": "UnrealEditor",
    },
    {
        "name": "UNREAL_MCP_URL",
        "required_for": "Unreal Engine Official MCP HTTP endpoint (defaults to http://127.0.0.1:8000/mcp)",
        "is_path": False,
        "default": "http://127.0.0.1:8000/mcp",
    },
]

# Bundled total-comfy workflows mapped to tasks
COMFY_WORKFLOW_TASKS = {
    **{f"text-to-image-{model}.json": ["image_gen"] for model in ("moss", "krea2")},
    "ref-to-image-moss-snapref.json": ["image_gen"],
    "image-edit-qwen.json": ["image_edit", "multiview"],
    "image-edit-ph3.json": ["image_edit", "multiview"],
    "image-split-multiview-2x2.json": ["multiview"],
    **{f"3d-gen-{variant}.json": ["image_to_3d"] for variant in (
        "vecshape", "trellis2-visualbruno", "trellis2-mv-visualbruno",
        "trellis2", "trellis2-mv", "pixal3d", "pixal3d-mv",
    )},
    **{f"3d-refine-direct3d-v3{suffix}.json": ["mesh_refine"] for suffix in (
        "-visualbruno", "-visualbruno-mv", "", "-mv",
    )},
    "3d-texture-ultratex.json": ["texture"],
    "3d-rig-skintokens.json": ["rig"],
    "3d-animate-mocapanything.json": ["anim"],
    "video-gen-minimaxh3.json": ["video_gen"],
}
VIRTUAL_NODES = {"SetNode", "GetNode", "Reroute", "Note", "MarkdownNote", "PrimitiveNode"}
MODEL_EXTS = (".safetensors", ".gguf", ".ckpt", ".pt", ".pth", ".bin", ".onnx")


def comfy_url() -> str:
    return os.environ.get("COMFY_URL", "http://127.0.0.1:8188").rstrip("/")


def unreal_mcp_url() -> str:
    return os.environ.get("UNREAL_MCP_URL", "http://127.0.0.1:8000/mcp").rstrip("/")


def find_installed_unreal_mcp_skill() -> Path | None:
    for p in UNREAL_SKILL_SEARCH_PATHS:
        if p.is_file():
            return p
    return None


def installed_skills() -> dict:
    # Keep both paths: agents load via the managed link; diagnostics identify its target.
    paths = {
        "unreal-mcp": find_installed_unreal_mcp_skill(),
        "blender-core": BLENDER_SKILL_PATH if BLENDER_SKILL_PATH.is_file() else None,
    }
    return {
        name: {"path": str(path), "resolved_path": str(path.resolve())} if path else None
        for name, path in paths.items()
    }


def workflow_dir() -> str:
    return str(COMFY_WORKFLOW_DIR)


KNOWN = [
    # --- 1. Blender & Blender MCP ---
    {
        "id": "blender",
        "category": "dcc_3d",
        "label": "Blender (Headless CLI)",
        "access": "local",
        "cost": "free",
        "tasks": ["modeling", "texture", "rig"],
        "probe": {"cli": "{BLENDER_EXE}|blender"},
        "invoke": "blender-cli",
        "policy": "allow",
    },
    {
        "id": "blender_mcp",
        "category": "dcc_3d",
        "label": "Rust Blender MCP (live bridge)",
        "access": "local",
        "cost": "free",
        "tasks": ["modeling", "texture", "rig"],
        "probe": {"rust_blender_mcp": True},
        "invoke": "mcp__blender",
        "policy": "allow",
    },
    # --- 2. Unreal Engine & Unreal MCP ---
    {
        "id": "unreal",
        "category": "game_engine",
        "label": "Unreal Engine 5 (Editor / Commandlet)",
        "access": "local",
        "cost": "free",
        "tasks": ["unreal_engine"],
        "probe": {"cli": "{UE_EDITOR_EXE}|UnrealEditor|UnrealEditor-Cmd"},
        "invoke": "unreal-cli",
        "policy": "allow",
    },
    {
        "id": "unreal_mcp",
        "category": "game_engine",
        "label": "Unreal Engine Official MCP (ModelContextProtocol + AllToolsets)",
        "access": "local",
        "cost": "free",
        "tasks": ["unreal_engine"],
        "probe": {"mcp_http": "{UNREAL_MCP_URL}", "unreal_skill": True},
        "invoke": "unreal-mcp",
        "policy": "allow",
    },
    # --- 2B. Godot (total-vfx validation runtime when Unreal is unavailable) ---
    {
        "id": "godot",
        "category": "game_engine",
        "label": "Godot 4 (headless import / Movie Maker capture)",
        "access": "local",
        "cost": "free",
        "tasks": ["godot_engine"],
        "probe": {"cli": "{GODOT_EXE}|godot|godot4"},
        "invoke": "godot-cli",
        "policy": "allow",
    },
    # --- 3. Local ComfyUI ---
    {
        "id": "comfy_local",
        "category": "local_ai",
        "label": "Local ComfyUI (bundled total-comfy workflows)",
        "access": "local",
        "cost": "free",
        # Only tasks with a bundled workflow
        "tasks": ["image_gen", "image_edit", "multiview", "image_to_3d", "mesh_refine", "texture", "rig"],
        "probe": {
            "http": "{COMFY_URL}/system_stats",
            "comfy_workflows": True,
        },
        "invoke": "total-comfy",
        "policy": "allow",
    },
    # --- 4A. Paid APIs: Image Generation ---
    {
        "id": "comfy_api_nodes",
        "category": "paid_api_image",
        "label": "ComfyUI Partner API Nodes (gpt-image / nano-banana)",
        "access": "api_key",
        "cost": "paid",
        "tasks": ["image_gen", "image_edit", "multiview"],
        "probe": {"env": ["COMFY_ORG_API_KEY"], "http": "{COMFY_URL}/system_stats"},
        "invoke": "total-comfy",
        "policy": "ask",
    },
    {
        "id": "agy",
        "category": "paid_api_image",
        "label": "agy (Google Nano Banana / Gemini via herdr)",
        "access": "indirect",
        "cost": "paid",
        "tasks": ["image_gen", "image_edit", "multiview"],
        "probe": {"cli": "agy"},
        "invoke": "total-comfy (agy-delegation)",
        "policy": "ask",
    },
    {
        "id": "openai_image",
        "category": "paid_api_image",
        "label": "OpenAI Images API (GPT Image)",
        "access": "api_key",
        "cost": "paid",
        "tasks": ["image_gen", "image_edit"],
        "probe": {"env": ["OPENAI_API_KEY"]},
        "invoke": None,
        "policy": "ask",
    },
    {
        "id": "gemini_image",
        "category": "paid_api_image",
        "label": "Google Gemini / Imagen API",
        "access": "api_key",
        "cost": "paid",
        "tasks": ["image_gen", "image_edit"],
        "probe": {"env": ["GEMINI_API_KEY|GOOGLE_API_KEY"]},
        "invoke": None,
        "policy": "ask",
    },
    # --- 4B. Paid APIs: Video Generation ---
    {
        "id": "veo_video",
        "category": "paid_api_video",
        "label": "Google Veo Video API",
        "access": "api_key",
        "cost": "paid",
        "tasks": ["video_gen"],
        "probe": {"env": ["GEMINI_API_KEY|GOOGLE_API_KEY"]},
        "invoke": None,
        "policy": "ask",
    },
    {
        "id": "kling_video",
        "category": "paid_api_video",
        "label": "Kling Video API",
        "access": "api_key",
        "cost": "paid",
        "tasks": ["video_gen"],
        "probe": {"env": ["KLING_API_KEY"]},
        "invoke": None,
        "policy": "ask",
    },
    {
        "id": "runway_video",
        "category": "paid_api_video",
        "label": "Runway Video API",
        "access": "api_key",
        "cost": "paid",
        "tasks": ["video_gen"],
        "probe": {"env": ["RUNWAY_API_KEY|RUNWAYML_API_SECRET"]},
        "invoke": None,
        "policy": "ask",
    },
    {
        "id": "luma_video",
        "category": "paid_api_video",
        "label": "Luma Dream Machine API",
        "access": "api_key",
        "cost": "paid",
        "tasks": ["video_gen"],
        "probe": {"env": ["LUMA_API_KEY"]},
        "invoke": None,
        "policy": "ask",
    },
    # --- 4C. Paid APIs: 3D Generation ---
    {
        "id": "tripo",
        "category": "paid_api_3d",
        "label": "Tripo 3D API",
        "access": "api_key",
        "cost": "paid",
        "tasks": ["image_to_3d", "rig"],
        "probe": {"env": ["TRIPO_API_KEY"]},
        "invoke": None,
        "policy": "ask",
    },
    {
        "id": "rodin",
        "category": "paid_api_3d",
        "label": "Hyper3D Rodin API",
        "access": "api_key",
        "cost": "paid",
        "tasks": ["image_to_3d"],
        "probe": {"env": ["RODIN_API_KEY|HYPER3D_API_KEY"]},
        "invoke": None,
        "policy": "ask",
    },
    {
        "id": "meshy",
        "category": "paid_api_3d",
        "label": "Meshy 3D API",
        "access": "api_key",
        "cost": "paid",
        "tasks": ["image_to_3d", "texture"],
        "probe": {"env": ["MESHY_API_KEY"]},
        "invoke": None,
        "policy": "ask",
    },
]


def _expand(value: str) -> str:
    out = value.replace("{COMFY_URL}", comfy_url()).replace("{UNREAL_MCP_URL}", unreal_mcp_url())
    for k, v in os.environ.items():
        out = out.replace(f"{{{k}}}", v)
    return out


def _mcp_http_ok(url: str, timeout: float = 2.0) -> bool:
    """Probe an MCP Streamable HTTP endpoint (e.g. http://127.0.0.1:8000/mcp) via JSON-RPC ping."""
    expanded = _expand(url)
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8")
    req = urllib.request.Request(
        expanded,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 300
    except urllib.error.HTTPError as e:
        # MCP servers that require initialize before ping return 400/406 with JSON-RPC error body
        return e.code in (200, 202, 400, 406)
    except Exception:
        return False


def _auth_request(url: str) -> urllib.request.Request:
    # Same auth env as total-comfy/run_workflow.py (Kubeflow-proxied ComfyUI needs the session cookie).
    headers = {}
    if os.environ.get("COMFY_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['COMFY_TOKEN']}"
    if os.environ.get("COMFY_COOKIE"):
        headers["Cookie"] = os.environ["COMFY_COOKIE"]
    return urllib.request.Request(url, headers=headers)


def _http_ok(url: str, timeout: float = 3.0) -> bool:
    try:
        with urllib.request.urlopen(_auth_request(_expand(url)), timeout=timeout) as r:
            # An expired session cookie is redirected to the OIDC login page, which also returns 200.
            return 200 <= r.status < 300 and "/dex/auth" not in r.geturl()
    except Exception:
        return False


def _probe_blender_bridge() -> str | None:
    exe = shutil.which("rust-blender-mcp")
    if not exe:
        return "rust-blender-mcp not found on PATH"
    try:
        reply = subprocess.run(
            [exe, "--read-only", "call", '"Ping"'],
            capture_output=True, timeout=3, stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return "rust-blender-mcp bridge ping timed out"
    except OSError:
        return "could not run rust-blender-mcp"
    if reply.returncode:
        return f"rust-blender-mcp ping exited {reply.returncode}; check session list or run doctor"
    if reply.stdout.strip() != b"pong":
        return "unexpected reply from rust-blender-mcp; check bridge version"
    return None


def _tcp_ok(spec: str) -> bool:
    for candidate in spec.split("|"):
        candidate = _expand(candidate.strip())
        if not candidate or candidate.startswith("{"):
            continue
        host, _, port = candidate.rpartition(":")
        if not host or not port.isdigit():
            continue
        try:
            with socket.create_connection((host, int(port)), timeout=1.0):
                return True
        except OSError:
            continue
    return False


def _cli_found(spec: str) -> str | None:
    for name in spec.split("|"):
        name = name.strip()
        if not name:
            continue
        if name.startswith("{") and name.endswith("}"):
            env_key = name[1:-1]
            path = os.environ.get(env_key)
            # an installation folder is not runnable; require the executable file itself
            if path and Path(path).is_file():
                return f"${env_key} -> {path}"
            continue
        found = shutil.which(name)
        if found:
            return found
    return None


def _env_missing(names: list[str]) -> list[str]:
    missing = []
    for entry in names:
        alts = entry.split("|")
        val = next((os.environ.get(n) for n in alts if os.environ.get(n)), None)
        if not val:
            missing.append(entry)
    return missing


def check_stage0_env_vars() -> list[dict]:
    report = []
    for spec in ENV_VARS_SPEC:
        name = spec["name"]
        raw = os.environ.get(name, "").strip()
        if raw:
            if spec.get("is_path"):
                exists = Path(raw).is_file()
                status = "ok" if exists else "invalid_path"
                note = raw if exists else f"Not an executable file: {raw}"
            else:
                status = "ok"
                note = raw
        elif spec.get("default"):
            status = "default"
            note = f"unset (using default: {spec['default']})"
        elif spec.get("fallback_cli") and shutil.which(spec["fallback_cli"]):
            status = "fallback_path"
            note = f"unset (found '{spec['fallback_cli']}' on PATH: {shutil.which(spec['fallback_cli'])})"
        else:
            status = "missing"
            note = f"unset — set $env:{name}"
        report.append({"name": name, "status": status, "note": note, "purpose": spec["required_for"]})
    return report


def _workflow_needs(path: Path) -> tuple[set[str], set[str]]:
    wf = json.loads(path.read_text(encoding="utf-8"))
    subgraph_ids = {sg["id"] for sg in wf.get("definitions", {}).get("subgraphs", [])}
    nodes = list(wf.get("nodes", []))
    for sg in wf.get("definitions", {}).get("subgraphs", []):
        nodes += sg.get("nodes", [])
    types, models = set(), set()
    for n in nodes:
        if int(n.get("mode", 0)) == 4:
            continue
        t = n.get("type", "")
        if t and t not in VIRTUAL_NODES and t not in subgraph_ids:
            types.add(t)
        linked = {i.get("name") for i in n.get("inputs", []) if i.get("link") is not None}
        for key, val in (n.get("widgets_values_named") or {}).items():
            if key in linked or key in ("image", "glb_path"):
                continue
            if isinstance(val, str) and val.lower().endswith(MODEL_EXTS):
                models.add(f"{t}.{key}={val}")
        if t in subgraph_ids:
            for val in n.get("widgets_values") or []:
                if isinstance(val, str) and val.lower().endswith(MODEL_EXTS):
                    models.add(f"*.*={val}")
    return types, models


def _all_options(info: dict) -> set[str]:
    out = set()
    for spec in info.values():
        for group in ("required", "optional"):
            for entry in (spec.get("input", {}).get(group) or {}).values():
                if entry and isinstance(entry[0], list):
                    out.update(str(o).replace("\\", "/") for o in entry[0])
                elif entry and entry[0] == "COMBO" and len(entry) > 1 and isinstance(entry[1], dict):
                    out.update(str(o).replace("\\", "/") for o in entry[1].get("options", []))
    return out


def _combo_options(info: dict, node_type: str, key: str) -> list[str] | None:
    spec = info.get(node_type, {}).get("input", {})
    for group in ("required", "optional"):
        entry = spec.get(group, {}).get(key)
        if entry and isinstance(entry[0], list):
            return [str(o) for o in entry[0]]
        if entry and entry[0] == "COMBO" and len(entry) > 1 and isinstance(entry[1], dict):
            return [str(o) for o in entry[1].get("options", [])]
    return None


_OBJECT_INFO: dict = {}


def probe_comfy_workflows(wf_root: str, extra_workflows: list[str] | None = None) -> tuple[dict[str, str], list[str]]:
    if not wf_root or not Path(wf_root).is_dir():
        return {t: f"workflow directory not found ({wf_root})" for t in TASKS}, []
    try:
        if not _OBJECT_INFO:
            with urllib.request.urlopen(_auth_request(comfy_url() + "/object_info"), timeout=15) as r:
                _OBJECT_INFO.update(json.loads(r.read()))
        info = _OBJECT_INFO
    except Exception as exc:
        return {t: f"object_info failed: {exc}" for t in TASKS}, []

    wf_map = dict(COMFY_WORKFLOW_TASKS)
    for w in extra_workflows or []:
        wf_map[w] = ["custom_workflow"]

    task_state: dict[str, str] = {}
    warnings: list[str] = []
    root_path = Path(wf_root)
    for rel_or_abs, tasks in wf_map.items():
        p = Path(_expand(rel_or_abs))
        if not p.is_absolute():
            p = root_path / p
        name = p.name
        if not p.exists():
            state = f"{name} not found in {root_path}"
        else:
            types, models = _workflow_needs(p)
            missing = sorted(t for t in types if t not in info)
            state = "ok" if not missing else f"{name}: missing nodes {', '.join(missing)}"
            for m in sorted(models):
                node_type, _, rest = m.partition(".")
                key, _, value = rest.partition("=")
                options = _combo_options(info, node_type, key) if node_type != "*" else None
                if node_type == "*":
                    options = sorted(_all_options(info))
                    node_type, key = "subgraph", "widget"
                norm = value.replace("\\", "/")
                installed = [o.replace("\\", "/") for o in options or []]
                if options is not None and norm not in installed:
                    base = norm.rsplit("/", 1)[-1]
                    same_name = [o for o in installed if o.rsplit("/", 1)[-1] == base]
                    hint = f" (installed as {same_name[0]}: fix path in workflow)" if same_name else ""
                    warnings.append(f"{name}: model not found: {node_type}.{key} = {value}{hint}")
        for t in tasks:
            if task_state.get(t) != "ok":
                task_state[t] = state
    return task_state, warnings


def probe(provider: dict, wf_root: str, extra_workflows: list[str] | None = None) -> dict:
    p = provider.get("probe") or {}
    problems, detail, tasks = [], [], {}
    missing_env = _env_missing(p.get("env", []))
    if missing_env:
        problems.append("env not set: " + ", ".join(missing_env))
    if "http" in p and not _http_ok(p["http"]):
        problems.append(f"unreachable {_expand(p['http'])}")
    if "mcp_http" in p:
        if _mcp_http_ok(p["mcp_http"]):
            detail.append(f"endpoint {_expand(p['mcp_http'])}")
        else:
            problems.append(
                f"unreachable {_expand(p['mcp_http'])} (enable ModelContextProtocol + AllToolsets plugins in .uproject and run ModelContextProtocol.StartServer)"
            )
    if p.get("unreal_skill"):
        sk_path = find_installed_unreal_mcp_skill()
        if sk_path:
            detail.append(f"skill: {sk_path}")
        else:
            problems.append(
                "'unreal-mcp' skill not found; restore skills/unreal-skills link or install it explicitly (the probe never installs skills)"
            )
    if p.get("rust_blender_mcp"):
        problem = _probe_blender_bridge()
        if problem:
            problems.append(problem)
        else:
            detail.append("bridge replied; verify target PID and scene before editing")
    if "tcp" in p and not _tcp_ok(p["tcp"]):
        problems.append(f"port closed {_expand(p['tcp'])}")
    if "tcp_any" in p:
        open_ports = [ep for ep in p["tcp_any"] if _tcp_ok(ep)]
        if open_ports:
            detail.append(f"connected {_expand(open_ports[0])}")
        else:
            clean_eps = [_expand(ep) for ep in p["tcp_any"] if not _expand(ep).startswith("{")]
            problems.append(f"ports closed ({', '.join(clean_eps)})")
    if "cli" in p:
        found = _cli_found(p["cli"])
        if found:
            detail.append(found)
        else:
            problems.append(f"command/env not found ({p['cli']})")
    warnings: list[str] = []
    if p.get("comfy_workflows") and not problems:
        tasks, warnings = probe_comfy_workflows(wf_root, extra_workflows)
    if not problems and provider.get("invoke") is None:
        problems.append("api key set, no direct adapter configured (use via comfy_api_nodes or custom script)")
    status = "ok" if not problems else "unavailable"
    usable = [t for t in provider.get("tasks", []) if status == "ok" and tasks.get(t, "ok") == "ok"]
    return {
        "id": provider["id"],
        "category": provider.get("category", "other"),
        "status": status,
        "problems": problems,
        "detail": detail,
        "usable_tasks": usable,
        "task_state": tasks,
        "warnings": warnings,
    }


def load_registry(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_registry(path: Path, registry: dict) -> None:
    registry["updated"] = time.strftime("%Y-%m-%d %H:%M")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--registry", default=os.environ.get("GAME_ASSET_PROVIDERS", str(DEFAULT_REGISTRY)))
    ap.add_argument("--workflow-dir", default=workflow_dir(), help="override the bundled total-comfy/workflows directory")
    ap.add_argument("--workflow", action="append", default=[], help="extra workflow JSON path(s) to verify against ComfyUI")
    ap.add_argument(
        "--ensure-unreal-skill",
        action="store_true",
        help="require an existing unreal-mcp skill (symlink-first discovery; never installs or overwrites skills)",
    )
    ap.add_argument("--refresh", action="store_true", help="sync registry definitions with KNOWN providers")
    ap.add_argument("--json-out", default="", help="write capability report JSON")
    a = ap.parse_args(argv)
    reg_path = Path(a.registry)

    skills = installed_skills()
    if a.ensure_unreal_skill and skills["unreal-mcp"] is None:
        print(
            "Missing unreal-mcp skill. Restore the skills/unreal-skills link or install explicitly. "
            "No skills were installed or overwritten.",
            file=sys.stderr,
        )
        return 1
    print("## Installed Execution Skills (discovery only)\n")
    for name, entry in skills.items():
        print(f"- {name}: {entry['path']} -> {entry['resolved_path']}" if entry else f"- {name}: NOT FOUND")
    print()

    env_report = check_stage0_env_vars()
    print("## Stage 0 — Environment Variables Check\n")
    print("| Environment Variable | Status | Value / Resolution | Purpose |")
    print("|---|---|---|---|")
    for ev in env_report:
        print(f"| `$env:{ev['name']}` | **{ev['status']}** | `{ev['note']}` | {ev['purpose']} |")
    print()

    registry = load_registry(reg_path)
    created = registry is None
    if registry is None:
        registry = {"schema": REGISTRY_SCHEMA, "providers": list(KNOWN)}
        save_registry(reg_path, registry)

    known_by_id = {k["id"]: k for k in KNOWN}
    registered = {p["id"] for p in registry.get("providers", [])}
    missing_known = [dict(k) for k in KNOWN if k["id"] not in registered]
    if a.refresh or registry.get("schema", 1) < REGISTRY_SCHEMA:
        registry["schema"] = REGISTRY_SCHEMA
        registry.pop("repo", None)
        for idx, p in enumerate(registry.get("providers", [])):
            if p["id"] in known_by_id:
                keep_policy = p.get("policy", known_by_id[p["id"]].get("policy", "ask"))
                registry["providers"][idx] = {**known_by_id[p["id"]], "policy": keep_policy}
        if missing_known:
            registry["providers"].extend(missing_known)
        save_registry(reg_path, registry)
        missing_known = []

    results = {p["id"]: probe(p, a.workflow_dir, a.workflow) for p in registry["providers"]}
    by_id = {p["id"]: p for p in registry["providers"]}

    print(f"## Shared Tool & Provider Status ({'created' if created else 'registry'}: {reg_path})\n")
    print("| ID | Category | Access | Cost | Policy | Status | Usable Tasks / Notes |")
    print("|---|---|---|---|---|---|---|")
    for pid, r in results.items():
        p = by_id[pid]
        cat = p.get("category") or known_by_id.get(pid, {}).get("category", "other")
        info = ", ".join(r["usable_tasks"]) if r["status"] == "ok" else "; ".join(r["problems"])
        if r["detail"]:
            info = f"{info} ({', '.join(r['detail'])})" if info else ", ".join(r["detail"])
        partial = {t: s for t, s in r["task_state"].items() if s != "ok" and t in p.get("tasks", [])}
        if partial:
            info += " | unavailable: " + "; ".join(f"{t} ({s})" for t, s in partial.items())
        print(f"| `{pid}` | {cat} | {p.get('access')} | {p.get('cost')} | {p.get('policy', 'ask')} | **{r['status']}** | {info} |")

    warnings = [w for r in results.values() for w in r["warnings"]]
    if warnings:
        print("\n### ComfyUI Workflow Model Warnings\n")
        for w in warnings:
            print(f"- {w}")

    tasks = {}
    for t in TASKS:
        usable = [pid for pid, r in results.items() if t in r["usable_tasks"] and by_id[pid].get("policy") != "never"]
        usable.sort(key=lambda pid: (by_id[pid].get("access") != "local", by_id[pid].get("cost") != "free"))
        tasks[t] = [{"id": pid, "policy": by_id[pid].get("policy", "ask"), "cost": by_id[pid].get("cost")} for pid in usable]

    print("\n## Recommended Route per Task (Local-First)\n")
    for t, routes in tasks.items():
        shown = ", ".join(f"{r['id']}{' [ask]' if r['policy'] == 'ask' else ''}" for r in routes) or "NONE — fallback required"
        print(f"- **{t}**: {shown}")

    if a.json_out:
        out = Path(a.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(
                {
                    "generated": time.strftime("%Y-%m-%d %H:%M"),
                    "registry": str(reg_path),
                    "env_vars": env_report,
                    "skills": skills,
                    "providers": list(results.values()),
                    "tasks": tasks,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"\nCAPABILITIES_JSON {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
