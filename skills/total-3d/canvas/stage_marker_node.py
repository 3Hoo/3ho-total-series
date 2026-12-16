# Unreal Canvas Built-in Script Node Template: Stateless Stage Handoff Marker
# Paste into a standard Unreal Canvas Script/Python node (zero custom plugin required).
# @input stage_name: text = "stage2_retopo"
# @input part_name: text = "hero_part"
# @input input_path: text = ""
# @input notes: text = ""
# @view status: text
# @view preview: image
# @ask agent_handoff: text
# @output output_path: text

import os

banner = f"[STAGE_READY] {stage_name} | part={part_name} | input={input_path}"
unrealcanvas.log(banner)
if notes:
    unrealcanvas.log(f"[NOTES] {notes}")
unrealcanvas.track("stage_name", stage_name)
unrealcanvas.track("part_name", part_name)
unrealcanvas.show(status=banner)

# Pause in native `waiting` state so the MCP-connected agent (or user) runs the stage
# and replies with the produced artifact path (or JSON/path summary).
reply = unrealcanvas.ask(
    "agent_handoff",
    about={"stage": stage_name, "part": part_name, "input": input_path, "notes": notes},
)

output_path = str(reply or "").strip()
if output_path.lower().endswith((".png", ".jpg", ".jpeg", ".webp")) and os.path.isfile(output_path):
    unrealcanvas.show(preview=unrealcanvas.file(output_path))
unrealcanvas.show(status=f"[STAGE_DONE] {stage_name} -> {output_path}")
unrealcanvas.track("output_path", output_path)
