"""Run a ComfyUI API-format or UI-format workflow over HTTP and download its outputs. Stdlib only.

Supports both:
1. API-format JSON workflows:
     python run_workflow.py txt2img_sdxl.json --out <out_dir> `
       --set 6.inputs.text="ice crystal" --set 3.inputs.seed=42
2. UI-format JSON workflows (with SetNode/GetNode virtual links and Native Subgraphs):
     python run_workflow.py ImageEdit.json --list-vars
     python run_workflow.py ImageEdit.json --out <out_dir> `
       --var EditPrompt="delight, flat albedo" --var ModelSwitch=qwen --var Resolution=2048 `
       --var InputImage=<part.png>

Options:
  --list-vars       Inspect workflow description (sidecar .md + Note/MarkdownNote nodes), SetNode variables,
                    direct inputs, output nodes, and link health without running
  --var NAME=VAL    Override the upstream input node feeding SetNode 'NAME' (auto-uploads local image paths for LoadImage)
  --set PATH=VAL    Dot-path override on the compiled API workflow JSON
  --check-nodes     Compare compiled node types with the live server; no uploads or job submission
  --dump-api PATH   Write compiled API JSON to PATH and exit without submitting to ComfyUI
"""
import argparse
import json
import mimetypes
import os
import re
import struct
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib
from pathlib import Path

VIRTUAL_SKIP_TYPES = {"SetNode", "GetNode", "Reroute", "Note", "MarkdownNote"}
WIDGET_SCALAR_TYPES = {"INT", "FLOAT", "STRING", "BOOLEAN", "COMBO", "COMFY_DYNAMICCOMBO_V3"}
CONTROL_AFTER_GEN_VALUES = {"fixed", "increment", "decrement", "randomize"}

# Fallback widget order when /object_info is not reachable (e.g., offline --dump-api tests)
FALLBACK_WIDGET_MAP = {
    "LoadImage": ["image"],
    "SaveImage": ["filename_prefix"],
    "PrimitiveString": ["value"],
    "PrimitiveStringMultiline": ["value"],
    "PrimitiveInt": ["value"],
    "PrimitiveFloat": ["value"],
    "PrimitiveBoolean": ["value"],
    "ImageEditResolution3Ho": ["resolution"],
    "StringCompare": ["string_a", "string_b", "mode", "case_sensitive"],
    "StringConcatenate": ["string_a", "string_b", "delimiter"],
    "ComfySwitchNode": ["switch"],
    "KSampler": ["seed", "steps", "cfg", "sampler_name", "scheduler", "denoise"],
    "EmptyLatentImage": ["width", "height", "batch_size"],
    "CLIPTextEncode": ["text"],
    "CheckpointLoaderSimple": ["ckpt_name"],
    "UNETLoader": ["unet_name", "weight_dtype"],
    "CLIPLoader": ["clip_name", "type", "device"],
    "VAELoader": ["vae_name"],
}


MAX_POLL_ERRORS = 10  # consecutive transient /history failures tolerated while a job runs


def request(url, data=None, token=None, timeout=30, content_type="application/json"):
    headers = {}
    if content_type:
        headers["Content-Type"] = content_type
    if token:
        headers["Authorization"] = f"Bearer {token}"
    # Proxied servers (e.g. Kubeflow notebook behind Dex OIDC) authenticate by browser session cookie.
    if os.environ.get("COMFY_COOKIE"):
        headers["Cookie"] = os.environ["COMFY_COOKIE"]
    if isinstance(data, (dict, list)):
        body = json.dumps(data).encode("utf-8")
    else:
        body = data
    req = urllib.request.Request(url, data=body, headers=headers, method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        # Login proxies answer an expired session with a redirect to their sign-in page
        if r.url != url:
            raise RuntimeError(f"{url} redirected to {r.url}: session expired, refresh COMFY_COOKIE")
        return r.read()


def upload_image(base_url: str, file_path: Path, token: str | None = None) -> str:
    """Upload a local image file to ComfyUI /upload/image and return its server filename."""
    boundary = f"----ComfyBoundary{uuid.uuid4().hex}"
    mime = mimetypes.guess_type(file_path.name)[0] or "image/png"
    file_bytes = file_path.read_bytes()
    parts = [
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="image"; filename="{file_path.name}"\r\n'
        f"Content-Type: {mime}\r\n\r\n".encode("utf-8"),
        file_bytes,
        f"\r\n--{boundary}\r\n"
        f'Content-Disposition: form-data; name="overwrite"\r\n\r\n'
        f"true\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    body = b"".join(parts)
    raw = request(
        f"{base_url}/upload/image",
        data=body,
        token=token,
        timeout=60,
        content_type=f"multipart/form-data; boundary={boundary}",
    )
    res = json.loads(raw)
    sub = res.get("subfolder", "")
    name = res.get("name", file_path.name)
    return f"{sub}/{name}" if sub else name


def parse_val(raw: str):
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def normalize_links(links_raw: list) -> dict[int, tuple[int, int, int, int]]:
    """Return {link_id: (origin_id, origin_slot, target_id, target_slot)} for both list and dict link formats."""
    out = {}
    for l in links_raw or []:
        if isinstance(l, list) and len(l) >= 5:
            out[int(l[0])] = (int(l[1]), int(l[2]), int(l[3]), int(l[4]))
        elif isinstance(l, dict) and "id" in l:
            out[int(l["id"])] = (
                int(l["origin_id"]),
                int(l["origin_slot"]),
                int(l["target_id"]),
                int(l["target_slot"]),
            )
    return out


DIRECT_INPUT_TYPES = {"LoadImage", "UltraTexLoadMesh", "SkinTokensLoadMesh", "Load3D", "Load3DAdvanced", "UltraTexBake", "LoadImagesFromFolderKJ"}
OUTPUT_NODE_TYPES = {
    "SaveImage", "SaveVideo", "Save3DAdvanced", "UltraTexBake", "SaveGLB", "SaveText3Ho", "Preview3D",
    "SkinTokensRigPreviewer", "SQuadGenRetopology3Ho", "Hi3DExport", "Trellis2ExportMesh",
    "HairDeckSaveGLB", "HairDeckRiggedGLB",
}


def extract_workflow_description(wf: dict, wf_path: Path | None = None) -> dict:
    """Extract workflow documentation from a sidecar <workflow>.md file and/or in-graph Note/MarkdownNote nodes."""
    sidecar_md_path = wf_path.with_suffix(".md") if wf_path is not None else None
    sidecar_text = ""
    if sidecar_md_path and sidecar_md_path.exists() and sidecar_md_path.is_file():
        sidecar_text = sidecar_md_path.read_text(encoding="utf-8").strip()

    notes = []
    all_nodes = list(wf.get("nodes", []))
    for sg in wf.get("definitions", {}).get("subgraphs", []):
        if isinstance(sg, dict):
            all_nodes.extend(sg.get("nodes", []))

    for n in all_nodes:
        ntype = n.get("type", "")
        if ntype in ("Note", "MarkdownNote"):
            wv = n.get("widgets_values") or []
            text = str(wv[0]).strip() if isinstance(wv, list) and wv else ""
            if text:
                notes.append({
                    "node_id": n.get("id"),
                    "type": ntype,
                    "title": n.get("title") or ntype,
                    "text": text,
                })

    sources = []
    if sidecar_text:
        sources.append("sidecar_md")
    if notes:
        sources.append("workflow_notes")

    status = "ok" if sources else "missing_description"
    return {
        "status": status,
        "sources": sources,
        "sidecar_md": str(sidecar_md_path) if sidecar_text else None,
        "sidecar_text": sidecar_text,
        "notes": notes,
    }


def inspect_ui_variables(wf: dict, wf_path: Path | None = None) -> dict:
    """Scan workflow description, SetNode/GetNode variables, standalone input nodes, and output nodes."""
    nodes = wf.get("nodes", [])
    node_map = {int(n["id"]): n for n in nodes}
    link_map = normalize_links(wf.get("links", []))

    variables = {}
    gets_by_var: dict[str, list[int]] = {}
    covered_source_ids: set[int] = set()

    for nid, n in sorted(node_map.items()):
        if int(n.get("mode", 0)) in (2, 4):
            continue
        ntype = n.get("type", "")
        wv = n.get("widgets_values") or []
        var_name = str(wv[0]) if isinstance(wv, list) and wv else ""
        if ntype == "SetNode" and var_name:
            in_ports = n.get("inputs") or []
            in_link = in_ports[0].get("link") if in_ports else None
            src_info = None
            if in_link is not None and int(in_link) in link_map:
                src_id, src_slot, _, _ = link_map[int(in_link)]
                covered_source_ids.add(src_id)
                src_node = node_map.get(src_id, {})
                src_wv = src_node.get("widgets_values")
                cur_val = src_wv[0] if isinstance(src_wv, list) and src_wv else src_wv
                options = (
                    [str(o) for o in src_wv[2:] if str(o)]
                    if src_node.get("type") == "CustomCombo" and isinstance(src_wv, list) and len(src_wv) > 2
                    else None
                )
                src_info = {
                    "node_id": src_id,
                    "type": src_node.get("type"),
                    "slot": src_slot,
                    "title": src_node.get("title"),
                    "value": cur_val,
                    **({"options": options} if options else {}),
                }
            variables[var_name] = {
                "set_node_id": nid,
                "source": src_info,
            }
        elif ntype == "GetNode" and var_name:
            gets_by_var.setdefault(var_name, []).append(nid)

    for vname, vinfo in variables.items():
        vinfo["get_node_ids"] = gets_by_var.get(vname, [])

    direct_inputs = []
    output_nodes = []
    for nid, n in sorted(node_map.items()):
        if int(n.get("mode", 0)) != 0:
            continue
        ntype = n.get("type", "")
        wv = n.get("widgets_values")
        if nid not in covered_source_ids and ntype in DIRECT_INPUT_TYPES:
            direct_inputs.append(
                {
                    "node_id": nid,
                    "type": ntype,
                    "title": n.get("title"),
                    "widgets_values": wv,
                }
            )
        if ntype in OUTPUT_NODE_TYPES or ntype.startswith("Save"):
            output_nodes.append(
                {
                    "node_id": nid,
                    "type": ntype,
                    "title": n.get("title"),
                    "widgets_values": wv,
                }
            )

    orphan_gets = {k: v for k, v in gets_by_var.items() if k not in variables}
    unused_sets = [k for k, v in variables.items() if not v["get_node_ids"]]
    description = extract_workflow_description(wf, wf_path)

    return {
        "description": description,
        "variables": variables,
        "direct_inputs": direct_inputs,
        "output_nodes": output_nodes,
        "orphan_gets": orphan_gets,
        "unused_sets": unused_sets,
    }


def apply_ui_var_overrides(
    wf: dict,
    var_exprs: list[str],
    base_url: str,
    token: str | None = None,
    can_upload: bool = True,
):
    """Apply --var NAME=VALUE overrides by tracing SetNode(NAME), node title, node id, or unambiguous input type."""
    if not var_exprs:
        return
    nodes = wf.get("nodes", [])
    node_map = {int(n["id"]): n for n in nodes}
    link_map = normalize_links(wf.get("links", []))

    set_by_name: dict[str, dict] = {}
    set_by_lower: dict[str, dict] = {}
    title_by_name: dict[str, dict] = {}
    title_by_lower: dict[str, dict] = {}
    by_type: dict[str, list[dict]] = {}
    for n in nodes:
        if int(n.get("mode", 0)) == 0:
            by_type.setdefault(n.get("type", ""), []).append(n)
        if n.get("type") == "SetNode":
            wv = n.get("widgets_values") or []
            if isinstance(wv, list) and wv:
                sname = str(wv[0])
                set_by_name[sname] = n
                set_by_lower[sname.lower()] = n
        if n.get("title"):
            tname = str(n["title"])
            title_by_name[tname] = n
            title_by_lower[tname.lower()] = n

    for expr in var_exprs:
        var_name, sep, raw_val = expr.partition("=")
        if not sep:
            sys.exit(f"--var requires NAME=VALUE, got: {expr}")
        val = parse_val(raw_val)
        vlow = var_name.lower()

        target_node = None
        widget_idx = 0
        set_node = set_by_name.get(var_name) or set_by_lower.get(vlow)
        if set_node is not None:
            in_ports = set_node.get("inputs") or []
            in_link = in_ports[0].get("link") if in_ports else None
            if in_link is not None and int(in_link) in link_map:
                src_id, src_slot, _, _ = link_map[int(in_link)]
                target_node = node_map.get(src_id)
                if target_node and target_node.get("type") == "LoadImage" and src_slot == 1:
                    sys.exit(
                        f"--var {var_name}: '{var_name}' reads slot 1 (MASK/alpha) of LoadImage #{src_id}; "
                        f"pass an RGBA image to the main image variable instead of overriding '{var_name}' separately"
                    )
                if target_node and target_node.get("type") == "ImageEditResolution3Ho":
                    t_in = target_node.get("inputs") or []
                    t_link = t_in[0].get("link") if t_in else None
                    if t_link is not None and int(t_link) in link_map:
                        target_node = node_map.get(link_map[int(t_link)][0], target_node)
        elif var_name in title_by_name or vlow in title_by_lower:
            target_node = title_by_name.get(var_name) or title_by_lower.get(vlow)
        elif var_name.isdigit() and int(var_name) in node_map:
            target_node = node_map[int(var_name)]
        elif vlow in ("image", "inputimage", "referenceimage", "sheet") and len(by_type.get("LoadImage", [])) == 1:
            target_node = by_type["LoadImage"][0]
        elif vlow in ("mesh", "meshpath", "glbpath", "model_file"):
            for mtype in ("UltraTexLoadMesh", "Load3D", "SkinTokensLoadMesh"):
                if len(by_type.get(mtype, [])) == 1:
                    target_node = by_type[mtype][0]
                    break
        elif vlow in ("savepath", "filename_prefix") and len(by_type.get("UltraTexBake", [])) == 1:
            target_node = by_type["UltraTexBake"][0]
            widget_idx = 1
        elif vlow in ("uv_mode", "uvmode") and len(by_type.get("UltraTexPrep", [])) == 1:
            target_node = by_type["UltraTexPrep"][0]
            widget_idx = 3

        if target_node is None:
            sys.exit(f"--var {var_name}: no matching SetNode, titled node, or unique input node found in workflow")

        ttype = target_node.get("type", "")
        if ttype in GATED_LOADERS and isinstance(val, str):
            p = Path(val)
            if p.exists() and p.is_file():
                val = upload_image(base_url, p.resolve(), token) if can_upload else p.name
        elif ttype in ("UltraTexLoadMesh", "SkinTokensLoadMesh") and isinstance(val, str):
            p = Path(val)
            if p.exists():
                val = str(p.resolve())

        wv = target_node.get("widgets_values")
        if isinstance(wv, list) and len(wv) > widget_idx:
            if ttype in ("CustomCombo", "ImageEditResolution3Ho"):
                sval = str(val)
                if ttype == "CustomCombo":
                    valid_opts = [str(o) for o in wv[2:] if str(o)]
                    if valid_opts and sval not in valid_opts:
                        sys.exit(f"--var {var_name}={val!r}: invalid CustomCombo option; valid choices: {valid_opts}")
                wv[widget_idx] = sval
            else:
                wv[widget_idx] = val
        else:
            target_node["widgets_values"] = [val]


# Widgets the frontend sends with every prompt but never saves in widgets_values, with the value
# that passes server validation (ImageCompare's compare_view is a required, socketless preview).
UNSAVED_WIDGETS = {"IMAGECOMPARE": ""}


def map_node_widgets(node: dict, obj_info: dict) -> dict:
    """Map a UI node's widgets to its named inputs dict: the saved widgets_values (with V3 dotted-key
    flattening) plus the unsaved widgets the frontend would send. A list value is wrapped as
    {"__value__": [...]} like the frontend does, because the server reads a bare list as a link."""
    out = {name: {"__value__": value} if isinstance(value, list) else value
           for name, value in map_saved_widgets(node, obj_info).items()}
    for inp in node.get("inputs") or []:
        if "widget" in inp and inp.get("link") is None and inp.get("type") in UNSAVED_WIDGETS:
            out.setdefault(inp["name"], UNSAVED_WIDGETS[inp["type"]])
    return out


def map_saved_widgets(node: dict, obj_info: dict) -> dict:
    """Map a UI node's widgets_values array to its named inputs dict (with V3 dotted-key flattening)."""
    cls = node.get("type", "")
    wv = node.get("widgets_values")
    if not wv:
        return {}
    if isinstance(wv, dict):
        return dict(wv)

    # 1. Primary path: ComfyUI v0.4 UI nodes explicitly list widget ports in order in node["inputs"]
    wports = [inp for inp in (node.get("inputs") or []) if "widget" in inp]
    if wports:
        out = {}
        idx = 0
        control_tokens = set(CONTROL_AFTER_GEN_VALUES) | {
            "image",
            "upload3dmodel",
            "uploadExtraResources",
            "clear",
        }
        for pidx, p in enumerate(wports):
            if idx >= len(wv):
                break
            out[p["name"]] = wv[idx]
            idx += 1
            rem_ports = len(wports) - (pidx + 1)
            while (len(wv) - idx) > rem_ports and isinstance(wv[idx], str) and wv[idx] in control_tokens:
                idx += 1
        return out

    # 2. Fallback path for nodes without explicit widget ports on node["inputs"] (e.g. Primitive*, LoadImage)
    info = obj_info.get(cls)
    if not info:
        names = FALLBACK_WIDGET_MAP.get(cls, [])
        out = {}
        idx = 0
        for name in names:
            if idx >= len(wv):
                break
            out[name] = wv[idx]
            idx += 1
            if name in ("seed", "noise_seed", "value") and idx < len(wv) and str(wv[idx]) in CONTROL_AFTER_GEN_VALUES:
                idx += 1
        return out

    req = info.get("input", {}).get("required", {})
    opt = info.get("input", {}).get("optional", {})
    all_specs = list(req.items()) + list(opt.items())
    non_widget_ports = {inp["name"] for inp in (node.get("inputs") or []) if "widget" not in inp}

    out = {}
    idx = 0
    for name, spec in all_specs:
        if idx >= len(wv):
            break
        t = spec[0] if isinstance(spec, list) and spec else None
        cfg = spec[1] if isinstance(spec, list) and len(spec) > 1 and isinstance(spec[1], dict) else {}
        is_widget = isinstance(t, list) or t in WIDGET_SCALAR_TYPES or bool(cfg.get("image_upload"))
        if not is_widget or name in non_widget_ports:
            continue

        val = wv[idx]
        idx += 1

        if t == "COMFY_DYNAMICCOMBO_V3":
            out[name] = val
            for opt_entry in cfg.get("options", []):
                if opt_entry.get("key") == val:
                    sub_req = opt_entry.get("inputs", {}).get("required", {})
                    for sname, sspec in sub_req.items():
                        st = sspec[0] if isinstance(sspec, list) and sspec else None
                        if st == "COMFY_AUTOGROW_V3":
                            continue
                        if (isinstance(st, list) or st in WIDGET_SCALAR_TYPES) and idx < len(wv):
                            out[f"{name}.{sname}"] = wv[idx]
                            idx += 1
                    break
        else:
            out[name] = val
            if (
                (t == "INT" or name in ("seed", "noise_seed") or cfg.get("control_after_generate"))
                and idx < len(wv)
                and isinstance(wv[idx], str)
                and wv[idx] in CONTROL_AFTER_GEN_VALUES
            ):
                idx += 1
            elif cfg.get("image_upload") and idx < len(wv) and wv[idx] == "image":
                idx += 1
    return out


def compile_scope(
    nodes: list[dict],
    links_raw: list,
    subgraphs_by_id: dict[str, dict],
    obj_info: dict,
    prefix: str = "",
    boundary_inputs: dict[int, tuple | object] | None = None,
) -> tuple[dict[str, dict], dict[int, tuple | object]]:
    """Compile a UI graph scope (root or subgraph) into flat API prompt entries and boundary output mappings."""
    boundary_inputs = boundary_inputs or {}
    node_map = {int(n["id"]): n for n in nodes if int(n.get("mode", 0)) in (0, 4)}
    link_map = normalize_links(links_raw)

    # Map SetNode var_name -> incoming link_id
    set_links: dict[str, int] = {}
    for nid, n in node_map.items():
        if n.get("type") == "SetNode":
            wv = n.get("widgets_values") or []
            var_name = str(wv[0]) if isinstance(wv, list) and wv else ""
            in_ports = n.get("inputs") or []
            if var_name and in_ports and in_ports[0].get("link") is not None:
                set_links[var_name] = int(in_ports[0]["link"])

    def resolve_link(link_id: int, visited: set[int] | None = None):
        """Return ('link', (api_node_id_str, slot_int)) or ('literal', value) or None."""
        visited = visited or set()
        if link_id in visited or link_id not in link_map:
            return None
        visited.add(link_id)
        orig_id, orig_slot, _, _ = link_map[link_id]

        # Subgraph boundary input (-10)
        if orig_id == -10:
            return boundary_inputs.get(orig_slot)

        orig_node = node_map.get(orig_id)
        if not orig_node:
            return None
        otype = orig_node.get("type", "")

        # Pass through bypassed nodes (mode == 4, Ctrl+B in ComfyUI)
        if int(orig_node.get("mode", 0)) == 4:
            in_ports = orig_node.get("inputs") or []
            out_ports = orig_node.get("outputs") or []
            out_type = out_ports[orig_slot].get("type", "*") if orig_slot < len(out_ports) else "*"
            # For LODTailorBakeForger, slot 0 (baked_glb) corresponds to low_poly (input 1)
            if otype == "LODTailorBakeForger" and orig_slot == 0:
                for inp in in_ports:
                    if inp.get("name") == "low_poly" and inp.get("link") is not None:
                        return resolve_link(int(inp["link"]), visited)
            for inp in in_ports:
                if inp.get("link") is not None and (inp.get("type") == out_type or out_type == "*" or inp.get("type") == "*"):
                    return resolve_link(int(inp["link"]), visited)
            for inp in in_ports:
                if inp.get("link") is not None:
                    return resolve_link(int(inp["link"]), visited)
            return None

        if otype == "GetNode":
            wv = orig_node.get("widgets_values") or []
            var_name = str(wv[0]) if isinstance(wv, list) and wv else ""
            if var_name in set_links:
                return resolve_link(set_links[var_name], visited)
            return None

        if otype in ("SetNode", "Reroute"):
            in_ports = orig_node.get("inputs") or []
            if in_ports and in_ports[0].get("link") is not None:
                return resolve_link(int(in_ports[0]["link"]), visited)
            return None

        # Inline CustomCombo because backend /object_info has empty options: []
        if otype == "CustomCombo":
            wv = orig_node.get("widgets_values") or [""]
            choice_str = str(wv[0]) if wv else ""
            if orig_slot == 0:
                return ("literal", choice_str)
            opts = wv[2:] if len(wv) > 2 else []
            idx_val = opts.index(choice_str) if choice_str in opts else 0
            return ("literal", idx_val)

        # Subgraph instance node
        if otype in subgraphs_by_id:
            sg_outs = expanded_subgraph_outputs.get(orig_id, {})
            return sg_outs.get(orig_slot)

        return ("link", [f"{prefix}{orig_id}", int(orig_slot)])

    api_prompt: dict[str, dict] = {}
    expanded_subgraph_outputs: dict[int, dict[int, tuple]] = {}

    # 1. Expand any subgraph instance nodes first
    for nid, n in sorted(node_map.items()):
        if int(n.get("mode", 0)) != 0:
            continue
        ntype = n.get("type", "")
        if ntype not in subgraphs_by_id:
            continue
        sg_def = subgraphs_by_id[ntype]
        sg_inputs_map: dict[int, tuple] = {}
        n_inputs = n.get("inputs") or []
        n_wv = n.get("widgets_values") or []
        wv_idx = 0

        for slot_idx, inp_port in enumerate(n_inputs):
            has_widget = "widget" in inp_port
            w_val = None
            if has_widget and isinstance(n_wv, list) and wv_idx < len(n_wv):
                w_val = n_wv[wv_idx]
                wv_idx += 1
                if (
                    inp_port.get("name") in ("seed", "noise_seed")
                    and wv_idx < len(n_wv)
                    and str(n_wv[wv_idx]) in CONTROL_AFTER_GEN_VALUES
                ):
                    wv_idx += 1

            if inp_port.get("link") is not None:
                resolved = resolve_link(int(inp_port["link"]))
                if resolved is not None:
                    sg_inputs_map[slot_idx] = resolved
            elif w_val is not None:
                sg_inputs_map[slot_idx] = ("literal", w_val)

        sub_prefix = f"{prefix}{nid}:"
        sub_api, sub_outs = compile_scope(
            sg_def.get("nodes", []),
            sg_def.get("links", []),
            subgraphs_by_id,
            obj_info,
            prefix=sub_prefix,
            boundary_inputs=sg_inputs_map,
        )
        api_prompt.update(sub_api)
        expanded_subgraph_outputs[nid] = sub_outs

    # 2. Compile regular nodes in this scope
    for nid, n in sorted(node_map.items()):
        if int(n.get("mode", 0)) != 0:
            continue
        ntype = n.get("type", "")
        if ntype in VIRTUAL_SKIP_TYPES or ntype == "CustomCombo" or ntype in subgraphs_by_id:
            continue

        inputs_dict = map_node_widgets(n, obj_info)
        for inp_port in n.get("inputs") or []:
            lid = inp_port.get("link")
            if lid is None:
                continue
            resolved = resolve_link(int(lid))
            if resolved is None:
                continue
            kind, payload = resolved
            inputs_dict[inp_port["name"]] = payload

        entry = {"class_type": ntype, "inputs": inputs_dict}
        if n.get("title"):
            entry["_meta"] = {"title": n["title"]}
        api_prompt[f"{prefix}{nid}"] = entry

    # 3. Resolve boundary outputs (target_id == -20) if inside a subgraph
    boundary_outputs: dict[int, tuple] = {}
    for lid, (_, _, tgt_id, tgt_slot) in link_map.items():
        if tgt_id == -20:
            res = resolve_link(lid)
            if res is not None:
                boundary_outputs[tgt_slot] = res

    return api_prompt, boundary_outputs


def compile_ui_to_api(wf: dict, obj_info: dict) -> dict:
    nodes = wf.get("nodes", [])
    if not nodes:
        sys.exit("this is an empty UI-format workflow; export it with 'Export (API)' in ComfyUI or add nodes")
    sgs = {
        str(sg["id"]): sg
        for sg in wf.get("definitions", {}).get("subgraphs", [])
        if isinstance(sg, dict) and "id" in sg
    }
    api_prompt, _ = compile_scope(nodes, wf.get("links", []), sgs, obj_info)
    return api_prompt


_DATE_TOKEN = re.compile(r"%date:([^%]+)%")
_DATE_PARTS = re.compile(r"yyyy|yy|MM|M|dd|d|hh|h|mm|m|ss|s")


def expand_date_tokens(api_prompt: dict, now: time.struct_time | None = None) -> None:
    """Expand the ComfyUI frontend's %date:FORMAT% in string inputs (the backend only knows %year% etc.).

    The UI does this at queue time; without it, e.g. 'x/%date:yyyyMMdd-hhmmss%/y' reaches SaveImage
    verbatim and ':' breaks the path on Windows. One timestamp is used for the whole prompt.
    """
    t = now or time.localtime()
    values = {
        "yyyy": f"{t.tm_year:04d}", "yy": f"{t.tm_year % 100:02d}", "MM": f"{t.tm_mon:02d}", "M": str(t.tm_mon),
        "dd": f"{t.tm_mday:02d}", "d": str(t.tm_mday), "hh": f"{t.tm_hour:02d}", "h": str(t.tm_hour),
        "mm": f"{t.tm_min:02d}", "m": str(t.tm_min), "ss": f"{t.tm_sec:02d}", "s": str(t.tm_sec),
    }

    def fmt(match: re.Match) -> str:
        return _DATE_PARTS.sub(lambda part: values[part.group(0)], match.group(1))

    for node in api_prompt.values():
        inputs = node.get("inputs", {}) if isinstance(node, dict) else {}
        for key, val in inputs.items():
            if isinstance(val, str) and "%date:" in val:
                inputs[key] = _DATE_TOKEN.sub(fmt, val)


def _combo_options(spec) -> list | None:
    """Options of a combo input spec: legacy [[...], cfg] or V3 ["COMBO", {"options": [...]}]."""
    if not isinstance(spec, list) or not spec:
        return None
    if isinstance(spec[0], list):
        return spec[0]
    if spec[0] == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict):
        return spec[1].get("options")
    return None


def match_combo_path_separators(api_prompt: dict, obj_info: dict) -> None:
    """Rewrite combo values saved on another OS ('qwen\\x.safetensors' vs 'qwen/x.safetensors') to the server's spelling.

    Model lists come from the server's filesystem, so a workflow saved on Windows fails validation on Linux
    and vice versa. A value is changed only when it is not an option and exactly one option matches it
    with separators unified.
    """
    for node in api_prompt.values():
        if not isinstance(node, dict):
            continue
        spec_in = (obj_info.get(node.get("class_type")) or {}).get("input", {})
        specs = {**spec_in.get("required", {}), **spec_in.get("optional", {})}
        inputs = node.get("inputs", {})
        for key, val in inputs.items():
            if not isinstance(val, str) or ("\\" not in val and "/" not in val):
                continue
            options = _combo_options(specs.get(key))
            if not options or val in options:
                continue
            want = val.replace("\\", "/")
            hits = {o for o in options if isinstance(o, str) and o.replace("\\", "/") == want}
            if len(hits) == 1:
                inputs[key] = hits.pop()


# Loader inputs the server validates even when an If/Else switch leaves them unused.
GATED_LOADERS = {"LoadImage": "image", "LoadVideo": "file", "LoadLatent": "latent"}


def gated_missing_inputs(api_prompt: dict, obj_info: dict) -> list[str]:
    """Loader nodes whose file is not on the server and whose output only feeds If/Else switches.

    Optional slots (ref_count, continue, use_guide) are such nodes: the server validates them even when their
    switch is off. A loader that feeds anything else is a real input, so a missing file must stay an error.
    """
    consumers: dict[str, set[str]] = {}
    for node in api_prompt.values():
        if not isinstance(node, dict):
            continue
        for val in node.get("inputs", {}).values():
            if isinstance(val, list) and len(val) == 2:
                consumers.setdefault(str(val[0]), set()).add(node.get("class_type", ""))
    missing = []
    for nid, node in api_prompt.items():
        kind = node.get("class_type") if isinstance(node, dict) else None
        if kind not in GATED_LOADERS or consumers.get(nid) != {"ComfySwitchNode"}:
            continue
        key = GATED_LOADERS[kind]
        spec = obj_info.get(kind, {}).get("input", {}).get("required", {}).get(key)
        options = _combo_options(spec)
        value = str(node.get("inputs", {}).get(key))
        # Files addressed as "name [output]" are not in the input folder list; the server checks them itself.
        if options is not None and (options or kind != "LoadImage") and value not in options and not value.endswith("]"):
            missing.append(nid)
    return missing


def fill_gated_placeholders(api_prompt: dict, obj_info: dict, base_url: str, token: str | None) -> None:
    """Point unused optional loader slots at an uploaded placeholder so validation passes without dummy files."""
    kinds = {n.get("class_type") for n in api_prompt.values() if isinstance(n, dict)} & set(GATED_LOADERS)
    # obj_info was fetched before --var uploads; re-read the input folder list so just-uploaded files count.
    obj_info = dict(obj_info)
    for kind in kinds:
        try:
            obj_info.update(json.loads(request(f"{base_url}/object_info/{kind}", token=token, timeout=10)))
        except Exception:
            pass
    nids = gated_missing_inputs(api_prompt, obj_info)
    if not nids:
        return
    row = b"\x00\x00\x00\x00"  # filter byte + one black RGB pixel
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(row)) + chunk(b"IEND", b""))
    # Only LoadImage is decoded by the UI; the server just checks that the other two exist.
    files = {"LoadImage": ("_comfy_placeholder.png", png), "LoadVideo": ("_comfy_placeholder.mp4", b"0"),
             "LoadLatent": ("_comfy_placeholder.latent", b"0")}
    names: dict[str, str] = {}
    for nid in nids:
        kind = api_prompt[nid]["class_type"]
        if kind not in names:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / files[kind][0]
                path.write_bytes(files[kind][1])
                names[kind] = upload_image(base_url, path, token)
        api_prompt[nid]["inputs"][GATED_LOADERS[kind]] = names[kind]
        print("PLACEHOLDER", nid)


def output_files(node_out: dict) -> list[dict]:
    """The files one node of a finished job left: images, 3D files, and those told only by
    their address (SkinTokensRigPreviewer: `/view?filename=...`). Previews of an input are not results."""
    items = [i for key in ("images", "audio", "3d", "gltf", "meshes") for i in node_out.get(key, [])]
    for address in node_out.get("skintokens_mesh", []):
        items.append(dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address).query)))
    return [i for i in items if isinstance(i, dict) and i.get("filename") and i.get("type") != "input"]


def fetch_output(base: str, filename: str, subfolder: str, ftype: str, token: str | None, timeout: int) -> bytes:
    subfolder = subfolder.replace("\\", "/")
    if "/" in subfolder:
        # The notebook proxy rewrites slashes in queries; stock ComfyUI has no path-style route.
        path = "/".join(map(urllib.parse.quote, (ftype, subfolder, filename)))
        try:
            return request(f"{base}/view/{path}", token=token, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
    query = urllib.parse.urlencode({"filename": filename, "subfolder": subfolder, "type": ftype})
    return request(f"{base}/view?{query}", token=token, timeout=timeout)


def apply_set(wf: dict, expr: str):
    path, _, raw = expr.partition("=")
    value = parse_val(raw)
    keys = path.split(".")
    node = wf
    for k in keys[:-1]:
        if k not in node:
            sys.exit(f"--set {path}: '{k}' not found (node ids are the top-level keys of the API JSON)")
        node = node[k]
    node[keys[-1]] = value


def resolve_workflow(value: str) -> Path:
    path = Path(value)
    if path.name == value:
        catalog = Path(__file__).resolve().parent / "workflows"
        active = catalog / path
        archived = catalog / "deprecated" / path
        path = archived if not active.is_file() and archived.is_file() else active
    return path.resolve()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("workflow", help="Bundled .json filename or explicit path to a ComfyUI workflow")
    p.add_argument("--out", default="", help="Output directory for downloaded images/meshes")
    p.add_argument("--set", action="append", default=[], help="Dot-path override on API JSON (e.g. 6.inputs.text=foo)")
    p.add_argument(
        "--var",
        action="append",
        default=[],
        help="SetNode variable override on UI JSON (e.g. --var EditPrompt='delight' --var InputImage=part.png)",
    )
    p.add_argument("--check-nodes", action="store_true", help="Check only node availability on the live server")
    p.add_argument("--list-vars", action="store_true", help="Inspect SetNode/GetNode variables in UI workflow and exit")
    p.add_argument("--dump-api", default="", help="Write compiled API JSON to path and exit without running")
    p.add_argument("--url", default=os.environ.get("COMFY_URL", "http://127.0.0.1:8188"))
    p.add_argument("--timeout", type=float, default=600, help="Seconds to wait for the job")
    p.add_argument("--poll", type=float, default=1.0)
    a = p.parse_args(argv)
    if a.check_nodes and (a.list_vars or a.dump_api or a.out):
        p.error("--check-nodes cannot be combined with --list-vars, --dump-api or --out")
    token = os.environ.get("COMFY_TOKEN")
    base = a.url.rstrip("/")

    wf_path = resolve_workflow(a.workflow)
    with wf_path.open(encoding="utf-8") as f:
        wf = json.load(f)

    is_ui = "nodes" in wf and "links" in wf
    obj_info = {}

    if a.list_vars:
        if not is_ui:
            desc = extract_workflow_description({"nodes": []}, wf_path)
            report = {"format": "api", "description": desc, "nodes": {k: v.get("class_type") for k, v in wf.items() if isinstance(v, dict)}}
        else:
            report = inspect_ui_variables(wf, wf_path)
        print("VARS_OK " + json.dumps(report, ensure_ascii=False, indent=2))
        if report["description"]["status"] == "missing_description":
            print(
                "WARN_MISSING_DESCRIPTION: No sidecar .md file or in-graph Note/MarkdownNote found for this workflow. "
                "Verify the input/output contract with the user before executing.",
                file=sys.stderr,
            )
        return

    if is_ui and not wf.get("nodes"):
        sys.exit("this is a UI-format workflow with no nodes; export it with 'Export (API)' in ComfyUI")
    server_live = False
    if is_ui or a.check_nodes:
        try:
            obj_info = json.loads(request(f"{base}/object_info", token=token, timeout=5))
            server_live = True
        except (OSError, ValueError, RuntimeError) as exc:
            if a.check_nodes:
                sys.exit(f"NODE_CHECK_UNAVAILABLE: /object_info: {exc}")
        if a.check_nodes and (not isinstance(obj_info, dict) or not obj_info):
            sys.exit("NODE_CHECK_UNAVAILABLE: empty or invalid /object_info")
    if is_ui:
        apply_ui_var_overrides(wf, a.var, base, token=token, can_upload=server_live and not (a.dump_api or a.check_nodes))
        wf = compile_ui_to_api(wf, obj_info)
    elif a.var:
        sys.exit("--var is only supported for UI-format workflows with SetNode; use --set for API-format JSON")

    for s in a.set:
        apply_set(wf, s)
    if a.check_nodes:
        if not isinstance(wf, dict) or not wf:
            sys.exit("NODE_CHECK_INVALID: empty or invalid API graph")
        types = set()
        for node_id, node in wf.items():
            kind = node.get("class_type") if isinstance(node, dict) else None
            if not isinstance(kind, str) or not kind:
                sys.exit(f"NODE_CHECK_INVALID: missing class_type on node {node_id}")
            types.add(kind)
        missing = sorted(types.difference(obj_info))
        if missing:
            sys.exit("MISSING_NODES: " + ", ".join(missing))
        print(f"NODE_TYPES_OK {len(types)} types; models, inputs and execution not checked")
        return
    expand_date_tokens(wf)
    match_combo_path_separators(wf, obj_info)

    if a.dump_api:
        out_api = Path(a.dump_api).resolve()
        out_api.parent.mkdir(parents=True, exist_ok=True)
        out_api.write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")
        print("DUMP_API_OK", str(out_api))
        return

    if not a.out:
        sys.exit("--out <dir> is required when executing a workflow")
    fill_gated_placeholders(wf, obj_info, base, token)

    payload = {"prompt": wf, "client_id": uuid.uuid4().hex}
    comfy_org_key = os.environ.get("COMFY_ORG_API_KEY")
    if comfy_org_key:
        payload["extra_data"] = {"api_key_comfy_org": comfy_org_key}
    try:
        res = json.loads(request(f"{base}/prompt", payload, token))
    except urllib.error.HTTPError as e:
        sys.exit(f"submit failed {e.code}: {e.read().decode(errors='replace')[:2000]}")
    pid = res["prompt_id"]
    if res.get("node_errors"):
        # ComfyUI still queues the outputs that passed validation; drop that partial run.
        request(f"{base}/queue", {"delete": [pid]}, token)
        sys.exit(f"validation failed, nothing run: {json.dumps(res['node_errors'])[:2000]}")
    deadline = time.time() + a.timeout
    poll_errors = 0
    while True:
        try:
            hist = json.loads(request(f"{base}/history/{pid}", token=token))
            poll_errors = 0
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as e:
            # The proxy occasionally answers 403/5xx or drops a request during long jobs; the job keeps running.
            transient = not isinstance(e, urllib.error.HTTPError) or e.code in (403, 429) or e.code >= 500
            poll_errors += 1
            if not transient or poll_errors > MAX_POLL_ERRORS:
                raise
            print(f"WARN poll failed ({e}), retry {poll_errors}/{MAX_POLL_ERRORS}", file=sys.stderr)
            time.sleep(max(a.poll, 5))
            continue
        if pid in hist:
            entry = hist[pid]
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                sys.exit(f"job failed: {json.dumps(status.get('messages', []))[:2000]}")
            if entry.get("outputs"):
                break
        if time.time() > deadline:
            sys.exit(f"timeout after {a.timeout}s waiting for {pid}")
        time.sleep(a.poll)

    os.makedirs(a.out, exist_ok=True)
    saved = 0
    for node_out in entry["outputs"].values():
        for item in output_files(node_out):
            subf = item.get("subfolder", "")
            ftype = item.get("type", "output")
            path = os.path.join(a.out, os.path.basename(item["filename"]))
            data = fetch_output(base, item["filename"], subf, ftype, token, timeout=120)
            Path(path).write_bytes(data)
            print("SAVED", path)
            saved += 1
            # UltraTexBake writes sibling <stem>_albedo.png and <stem>_orm.png alongside the .glb
            if item["filename"].lower().endswith(".glb"):
                stem = item["filename"][:-4]
                for suffix in ("_albedo.png", "_orm.png"):
                    sib_name = stem + suffix
                    try:
                        sib_bytes = fetch_output(base, sib_name, subf, ftype, token, timeout=30)
                        sib_path = os.path.join(a.out, os.path.basename(sib_name))
                        with open(sib_path, "wb") as sf:
                            sf.write(sib_bytes)
                        print("SAVED", sib_path)
                        saved += 1
                    except Exception:
                        pass
        # SaveLatent results stay on the server; this is the value LoadLatent takes to continue from them.
        for item in node_out.get("latents", []):
            print("LATENT", "/".join(filter(None, (item.get("subfolder", "").replace("\\", "/"), item["filename"]))) + " [output]")
            saved += 1
        # Also report direct string paths returned by Save3DAdvanced / 3D export nodes
        for r_item in node_out.get("result", []):
            if isinstance(r_item, str) and r_item.lower().endswith((".glb", ".gltf", ".fbx", ".obj", ".png")):
                print("RESULT_PATH", r_item)
                saved += 1
    if not saved:
        sys.exit("job finished but produced no downloadable outputs (no SaveImage / Save3D node?)")


if __name__ == "__main__":
    main()
