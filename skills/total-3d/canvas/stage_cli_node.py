# Unreal Canvas Built-in Script Node Template: Direct Local CLI Stage Runner
# Runs deterministic headless Total* / Blender / preview CLIs and shows output on the card.
# @input stage_name: text = "stage4_preview"
# @input command_line: text = ""
# @input preview_file: text = ""
# @input work_dir: text = "."
# @view status: text
# @view preview: image
# @output artifact_path: text

import os
import shlex
import subprocess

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

artifact_path = str(preview_file or "").strip()
if artifact_path and os.path.isfile(artifact_path):
    if artifact_path.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
        unrealcanvas.show(preview=unrealcanvas.file(artifact_path))
unrealcanvas.show(status=f"[CLI_DONE] {stage_name}")
unrealcanvas.track("exit_code", proc.returncode)
unrealcanvas.track("artifact_path", artifact_path)
