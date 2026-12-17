# Unreal Canvas Built-in Script Node Template: Direct Local CLI Stage Runner
# Runs deterministic headless Total* / Blender / Aseprite / Pixel Composer CLIs
# while keeping primary artifact (output_file) distinct from visual preview (preview_file).
# @setting stage_name: text = "stage4_material"
# @setting command_line: text = ""
# @setting output_file: text = ""
# @setting preview_file: text = ""
# @setting work_dir: text = "."
# @view status: text
# @view preview: image
# @output artifact_path: text

import hashlib
import os
import shlex
import subprocess

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as src:
        for chunk in iter(lambda: src.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


if not str(command_line or "").strip():
    raise ValueError("command_line is required (or use stage_marker_node.py for agent handoff)")

args = shlex.split(str(command_line), posix=(os.name != "nt"))
unrealcanvas.log(f"[CLI_START] {stage_name}: {args}")
unrealcanvas.show(status=f"Running {stage_name}...")

proc = subprocess.run(
    args,
    cwd=str(work_dir or "."),
    capture_output=True,
    text=True,
    check=False,
)
if proc.stdout:
    for line in proc.stdout.splitlines()[-20:]:
        unrealcanvas.log(line)
if proc.returncode != 0:
    if proc.stderr:
        for line in proc.stderr.splitlines()[-20:]:
            unrealcanvas.log(line)
    raise RuntimeError(f"{stage_name} failed with exit code {proc.returncode}")

primary_path = str(globals().get("output_file", "") or "").strip()
if primary_path and not os.path.isfile(primary_path):
    raise RuntimeError(f"{stage_name} exited 0 but expected output_file is missing: {primary_path}")

preview_path = str(preview_file or "").strip()
artifact_path = primary_path or preview_path
output_sha256 = _sha256(artifact_path) if artifact_path and os.path.isfile(artifact_path) else ""

card_preview = preview_path if (preview_path and os.path.isfile(preview_path)) else primary_path
if card_preview and os.path.isfile(card_preview) and card_preview.lower().endswith(IMAGE_EXTS):
    unrealcanvas.show(preview=unrealcanvas.file(card_preview))

hash_suffix = f" (sha256={output_sha256[:12]})" if output_sha256 else ""
unrealcanvas.show(status=f"[CLI_DONE] {stage_name}{hash_suffix}")
unrealcanvas.track("exit_code", proc.returncode)
unrealcanvas.track("artifact_path", artifact_path)
unrealcanvas.track("output_sha256", output_sha256)
