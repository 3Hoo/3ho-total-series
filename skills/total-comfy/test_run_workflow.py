"""Self-check for run_workflow.py against a fake ComfyUI server (no GPU, no ComfyUI install).
Run: python test_run_workflow.py   -> prints OK or raises.
Covers: model path separators matched to the server's lists, history polling, /view download,
SetNode/GetNode and bypass compilation, empty UI-format rejection.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
state = {"prompt": None, "polls": 0}


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        state["posts"] = state.get("posts", 0) + 1
        if self.path == "/upload/image":
            body = self.rfile.read(int(self.headers["Content-Length"]))
            state["uploaded"] = body
            return self._json({"name": "clip.mp4", "subfolder": ""})
        if self.path == "/queue":
            state["deleted"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["delete"]
            return self._json({})
        if state.get("node_errors"):
            self.rfile.read(int(self.headers["Content-Length"]))
            return self._json({"prompt_id": "pid2", "node_errors": state["node_errors"]})
        state["prompt"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["prompt"]
        self._json({"prompt_id": "pid1"})

    def do_GET(self):
        if self.path == "/invalid/object_info":
            return self._json({})
        if self.path == "/expired":
            self.send_response(302)
            self.send_header("Location", "/login")
            self.end_headers()
            return
        if self.path == "/login":
            body = b"<html>sign in</html>"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/object_info":  # Linux server: model lists use '/'
            return self._json({
                "UNETLoader": {"input": {"required": {
                    "unet_name": [["FLUX/klein.safetensors", "FLUX/other.safetensors"], {}],
                    "weight_dtype": [["default", "fp8_e4m3fn"], {}]}}},
                "VAELoader": {"input": {"required": {"vae_name": ["COMBO", {"options": ["vae/a.safetensors", "vae\\a.safetensors"]}]}}},
            })
        if self.path.startswith("/history/") and state.get("history_403"):
            state["history_403"] -= 1  # transient proxy refusal during a long job
            self.send_response(403)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.startswith("/history/"):
            state["polls"] += 1
            if state["polls"] < 2:  # first poll: job still running
                return self._json({})
            return self._json({"pid1": {"status": {"status_str": "success"},
                                        "outputs": {"9": {"images": [{"filename": "a_00001_.png", "subfolder": "", "type": "output"}]},
                                                    "8": {"images": [{"filename": "v_00001_.png", "subfolder": "views/d/albedo", "type": "output"}]},
                                                    "2": {"images": [{"filename": "src.mp4", "subfolder": "", "type": "input"}]}}}})
        if self.path.startswith("/view/"):  # comfy_launch.py's path route
            state["path_views"] = state.get("path_views", []) + [self.path]
            if state.get("stock_view"):
                self.send_error(404)
                return
        if self.path.startswith("/view"):
            state["last_view"] = self.path
            self.send_response(200)
            self.send_header("Content-Length", str(len(PNG)))
            self.end_headers()
            self.wfile.write(PNG)


def run(args, env_extra):
    env = dict(os.environ, **env_extra)
    return subprocess.run([sys.executable, os.path.join(HERE, "run_workflow.py"), *args],
                          capture_output=True, text=True, env=env, timeout=60)


def main():
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    tmp = tempfile.mkdtemp()

    hairdeck = run(["3d-hair-hairdeck.json", "--list-vars"], {})
    assert hairdeck.returncode == 0, hairdeck.stderr
    info = json.loads(hairdeck.stdout.removeprefix("VARS_OK "))
    assert [(node["node_id"], node["type"]) for node in info["direct_inputs"]] == [(1, "LoadImage")]
    assert [(node["node_id"], node["type"]) for node in info["output_nodes"]] == [
        (4, "HairDeckSaveGLB"), (5, "HairDeckRiggedGLB")
    ]

    # A workflow saved on Windows ('FLUX\\...') must match the server's '/' model list; unmatched values stay as-is.
    ui_paths = os.path.join(tmp, "ui_paths.json")
    json.dump({
        "nodes": [
            {"id": 1, "type": "UNETLoader", "widgets_values": ["FLUX\\klein.safetensors", "default"],
             "inputs": [{"name": "unet_name", "type": "COMBO", "widget": {"name": "unet_name"}, "link": None},
                        {"name": "weight_dtype", "type": "COMBO", "widget": {"name": "weight_dtype"}, "link": None}],
             "outputs": []},
            {"id": 2, "type": "VAELoader", "widgets_values": ["vae//a.safetensors"],
             "inputs": [{"name": "vae_name", "type": "COMBO", "widget": {"name": "vae_name"}, "link": None}],
             "outputs": []},
        ],
        "links": [],
    }, open(ui_paths, "w"))
    r = run([ui_paths, "--check-nodes", "--url", url], {})
    assert r.returncode == 0 and "NODE_TYPES_OK 2" in r.stdout, (r.stdout, r.stderr)
    api_probe = os.path.join(tmp, "probe.json")
    with open(api_probe, "w") as f:
        json.dump({"1": {"class_type": "UNETLoader", "inputs": {}}}, f)
    r = run([api_probe, "--check-nodes", "--set", "1.class_type=MissingMeshNode", "--url", url], {})
    assert r.returncode and "MISSING_NODES: MissingMeshNode" in r.stderr, r.stderr
    r = run([api_probe, "--check-nodes", "--url", url + "/invalid"], {})
    assert r.returncode and "NODE_CHECK_UNAVAILABLE" in r.stderr, r.stderr
    r = run([api_probe, "--check-nodes", "--out", tmp, "--url", url], {})
    assert r.returncode and "cannot be combined" in r.stderr
    assert state.get("posts", 0) == 0
    state["history_403"] = 1
    r = run([ui_paths, "--out", tmp, "--url", url, "--poll", "0.05"], {})
    assert r.returncode == 0, r.stderr
    assert "WARN poll failed" in r.stderr and state["history_403"] == 0
    assert state["prompt"]["1"]["inputs"] == {"unet_name": "FLUX/klein.safetensors", "weight_dtype": "default"}
    assert state["prompt"]["2"]["inputs"]["vae_name"] == "vae//a.safetensors", "no match -> unchanged"
    assert open(os.path.join(tmp, "a_00001_.png"), "rb").read() == PNG and "SAVED" in r.stdout
    assert not os.path.exists(os.path.join(tmp, "src.mp4")), "input previews are not downloaded"
    # Nested subfolders go through the path route (the proxy breaks '/' in query values).
    assert state["path_views"] == ["/view/output/views/d/albedo/v_00001_.png"]
    assert open(os.path.join(tmp, "v_00001_.png"), "rb").read() == PNG

    from run_workflow import fetch_output
    state["stock_view"] = True
    try:
        assert fetch_output(url, "v_00001_.png", r"views\d\albedo", "output", None, 3) == PNG
        assert state["last_view"] == "/view?filename=v_00001_.png&subfolder=views%2Fd%2Falbedo&type=output"
    finally:
        del state["stock_view"]

    from comfy_launch import resolve_view_path
    root = os.path.join(tmp, "out")
    os.makedirs(os.path.join(root, "a", "b"))
    open(os.path.join(root, "a", "b", "x.png"), "wb").write(PNG)
    open(os.path.join(tmp, "secret.txt"), "w").write("s")
    assert resolve_view_path(root, "a/b/x.png") == os.path.join(os.path.abspath(root), "a", "b", "x.png")
    assert resolve_view_path(root, "../secret.txt") is None, "must not escape the type directory"
    assert resolve_view_path(root, "a/b/missing.png") is None

    ui_valid = os.path.join(tmp, "ui_set_get.json")
    json.dump({
        "nodes": [
            {"id": 10, "type": "PrimitiveStringMultiline", "widgets_values": ["default prompt"],
             "inputs": [], "outputs": [{"name": "STRING", "type": "STRING", "links": [1]}]},
            {"id": 11, "type": "SetNode", "title": "Set_EditPrompt", "widgets_values": ["EditPrompt"],
             "inputs": [{"name": "STRING", "type": "STRING", "link": 1}], "outputs": [{"name": "*", "type": "*", "links": []}]},
            {"id": 12, "type": "GetNode", "title": "Get_EditPrompt", "widgets_values": ["EditPrompt"],
             "inputs": [], "outputs": [{"name": "STRING", "type": "STRING", "links": [2]}]},
            {"id": 14, "type": "LODTailorBakeForger", "mode": 4, "widgets_values": [],
             "inputs": [{"name": "high_poly", "type": "STRING", "link": None}, {"name": "low_poly", "type": "STRING", "link": 2}],
             "outputs": [{"name": "baked_glb", "type": "STRING", "links": [3]}]},
            {"id": 15, "type": "GetNode", "mode": 4, "title": "Get_OrphanBypassed", "widgets_values": ["OrphanBypassed"],
             "inputs": [], "outputs": []},
            {"id": 16, "type": "Load3D", "widgets_values": ["3d/Tower.glb", "upload3dmodel", "uploadExtraResources", "clear", "", 1024, 1024],
             "inputs": [
                 {"name": "model_file", "type": "COMBO", "widget": {"name": "model_file"}, "link": None},
                 {"name": "image", "type": "LOAD_3D", "widget": {"name": "image"}, "link": None},
                 {"name": "width", "type": "INT", "widget": {"name": "width"}, "link": None},
                 {"name": "height", "type": "INT", "widget": {"name": "height"}, "link": None},
             ],
             "outputs": [{"name": "mesh_path", "type": "STRING", "links": []}]},
            {"id": 13, "type": "SaveText3Ho", "widgets_values": [],
             "inputs": [{"name": "text", "type": "STRING", "link": 3}], "outputs": []}
        ],
        "links": [
            [1, 10, 0, 11, 0, "STRING"],
            [2, 12, 0, 14, 1, "STRING"],
            [3, 14, 0, 13, 0, "STRING"]
        ]
    }, open(ui_valid, "w"))
    r_vars = run([ui_valid, "--list-vars"], {})
    assert r_vars.returncode == 0 and '"EditPrompt"' in r_vars.stdout, r_vars.stderr
    assert '"missing_description"' in r_vars.stdout and "WARN_MISSING_DESCRIPTION" in r_vars.stderr
    assert '"OrphanBypassed"' not in r_vars.stdout, "Bypassed mode=4 GetNode must be ignored"

    # Verify sidecar .md description is picked up
    sidecar_md = os.path.join(tmp, "ui_set_get.md")
    with open(sidecar_md, "w", encoding="utf-8") as sf:
        sf.write("# Inputs: EditPrompt, MeshPath\n# Outputs: text")
    r_vars_md = run([ui_valid, "--list-vars"], {})
    assert r_vars_md.returncode == 0 and '"sidecar_md"' in r_vars_md.stdout and "WARN_MISSING_DESCRIPTION" not in r_vars_md.stderr
    dumped = os.path.join(tmp, "dumped_api.json")
    r_dump = run([ui_valid, "--var", "EditPrompt=overridden prompt", "--var", "MeshPath=3d/Custom.glb", "--dump-api", dumped], {})
    assert r_dump.returncode == 0, r_dump.stderr
    api_prompt = json.load(open(dumped))
    assert api_prompt["10"]["inputs"]["value"] == "overridden prompt"
    assert api_prompt["13"]["inputs"]["text"] == ["10", 0], "mode=4 LODTailorBakeForger should pass through low_poly -> baked_glb"
    assert api_prompt["16"]["inputs"] == {"model_file": "3d/Custom.glb", "image": "", "width": 1024, "height": 1024}

    # A local video path given to a LoadVideo variable is uploaded and replaced by the server filename.
    clip = os.path.join(tmp, "clip.mp4")
    open(clip, "wb").write(b"fakevideo")
    ui_video = os.path.join(tmp, "ui_video.json")
    json.dump({
        "nodes": [{"id": 1, "type": "LoadVideo", "title": "input_video", "widgets_values": ["video.mp4", "image"],
                   "inputs": [{"name": "file", "type": "COMBO", "widget": {"name": "file"}, "link": None}],
                   "outputs": [{"name": "VIDEO", "type": "VIDEO", "links": []}]}],
        "links": [],
    }, open(ui_video, "w"))
    before = state["posts"]
    r = run([ui_video, "--check-nodes", "--var", f"input_video={clip}", "--url", url], {})
    assert r.returncode and "MISSING_NODES: LoadVideo" in r.stderr, r.stderr
    assert state["posts"] == before
    r = run([ui_video, "--var", f"input_video={clip}", "--out", tmp, "--url", url, "--poll", "0.05"], {})
    assert r.returncode == 0, r.stderr
    assert b"fakevideo" in state["uploaded"] and b'filename="clip.mp4"' in state["uploaded"]
    assert state["prompt"]["1"]["inputs"] == {"file": "clip.mp4"}

    # Outputs that fail validation: ComfyUI queues the rest, so the partial run is deleted and reported.
    state["node_errors"] = {"63": {"errors": [{"type": "value_not_in_list"}], "class_type": "UNETLoader"}}
    r = run([ui_video, "--out", tmp, "--url", url, "--poll", "0.05"], {})
    state.pop("node_errors")
    assert r.returncode != 0 and "validation failed" in r.stderr and "UNETLoader" in r.stderr, r.stderr
    assert state["deleted"] == ["pid2"]

    # An expired proxy session (redirect to a login page) is reported, not parsed as JSON.
    from run_workflow import request
    try:
        request(f"{url}/expired")
        raise AssertionError("redirect must raise")
    except RuntimeError as e:
        assert "COMFY_COOKIE" in str(e)

    # Only a missing LoadImage that feeds If/Else switches alone is an optional slot that gets a placeholder.
    from run_workflow import gated_missing_inputs
    obj = {"LoadImage": {"input": {"required": {"image": [["ok.png"]]}}}}
    gated = {
        "1": {"class_type": "LoadImage", "inputs": {"image": "example.png"}},
        "2": {"class_type": "LoadImage", "inputs": {"image": "ok.png"}},
        "3": {"class_type": "LoadImage", "inputs": {"image": "missing.png"}},
        "4": {"class_type": "ComfySwitchNode", "inputs": {"switch": False, "on_true": ["1", 0]}},
        "5": {"class_type": "ComfySwitchNode", "inputs": {"switch": True, "on_true": ["2", 0]}},
        "6": {"class_type": "VAEEncode", "inputs": {"pixels": ["3", 0]}},
    }
    assert gated_missing_inputs(gated, obj) == ["1"]
    assert gated_missing_inputs(gated, {}) == [], "no server schema -> leave everything"

    # Optional video and latent slots work the same way; "[output]" files are checked by the server itself.
    slots = {"LoadVideo": {"input": {"required": {"file": ["COMBO", {"options": []}]}}},
             "LoadLatent": {"input": {"required": {"latent": [[]]}}}}
    gated = {
        "1": {"class_type": "LoadVideo", "inputs": {"file": "none.mp4"}},
        "2": {"class_type": "LoadLatent", "inputs": {"latent": "none.latent"}},
        "3": {"class_type": "LoadLatent", "inputs": {"latent": "video/a.latent [output]"}},
        "4": {"class_type": "ComfySwitchNode", "inputs": {"switch": False, "on_true": ["1", 0]}},
        "5": {"class_type": "ComfySwitchNode", "inputs": {"switch": False, "on_true": ["2", 0], "on_false": ["3", 0]}},
    }
    assert gated_missing_inputs(gated, slots) == ["1", "2"]

    # A saved list widget is sent wrapped like the frontend does; a bare list would be read as a link.
    from run_workflow import map_node_widgets
    boxes = {"id": 68, "type": "CreateBoundingBoxes", "widgets_values": [1024, 1024, [], [{"x": 1}]],
             "inputs": [{"name": n, "type": t, "widget": {"name": n}, "link": None} for n, t in
                        [("width", "INT"), ("height", "INT"), ("editor_state", "BOUNDING_BOXES"), ("last_incoming", "BOUNDING_BOXES")]]}
    assert map_node_widgets(boxes, {}) == {"width": 1024, "height": 1024, "editor_state": {"__value__": []}, "last_incoming": {"__value__": [{"x": 1}]}}

    ui = os.path.join(tmp, "ui.json")
    json.dump({"nodes": [], "links": []}, open(ui, "w"))
    r = run([ui, "--out", tmp, "--url", url], {})
    assert r.returncode != 0 and "Export (API)" in r.stderr
    srv.shutdown()
    print("OK")


if __name__ == "__main__":
    main()
