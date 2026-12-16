# Unreal Canvas Built-in Script Node Template: Stateless Stage Handoff Marker
# Paste into a standard Unreal Canvas Script/Python node (zero custom plugin required).
# @input stage_name: text = "stage2_retopo"
# @input part_name: text = "hero_part"
# @input input_path: text = ""
# @input preview_path: text = ""
# @input notes: text = ""
# @view status: text
# @view preview: image
# @ask agent_handoff: text
# @output output_path: text

import hashlib
import os

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as src:
        for chunk in iter(lambda: src.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


banner = f"[STAGE_READY] {stage_name} | part={part_name} | input={input_path}"
unrealcanvas.log(banner)
if notes:
    unrealcanvas.log(f"[NOTES] {notes}")
unrealcanvas.track("stage_name", stage_name)
unrealcanvas.track("part_name", part_name)
unrealcanvas.show(status=banner)

# Pause in native `waiting` state so the MCP-connected agent (or user) runs the stage
# and replies with the produced primary artifact path (separate from any visual preview).
reply = unrealcanvas.ask(
    "agent_handoff",
    about={
        "stage": stage_name,
        "part": part_name,
        "input": input_path,
        "preview": globals().get("preview_path", ""),
        "notes": notes,
    },
)

output_path = str(reply or "").strip()
output_exists = bool(output_path) and os.path.isfile(output_path)
output_sha256 = _sha256(output_path) if output_exists else ""

card_preview = str(globals().get("preview_path", "") or "").strip()
if not (card_preview and os.path.isfile(card_preview)):
    card_preview = output_path if output_exists and output_path.lower().endswith(IMAGE_EXTS) else ""
if card_preview and card_preview.lower().endswith(IMAGE_EXTS) and os.path.isfile(card_preview):
    unrealcanvas.show(preview=unrealcanvas.file(card_preview))

state_label = "STAGE_DONE" if output_exists else "STAGE_HANDOFF_UNVERIFIED"
hash_suffix = f" (sha256={output_sha256[:12]})" if output_sha256 else ""
unrealcanvas.show(status=f"[{state_label}] {stage_name} -> {output_path}{hash_suffix}")
unrealcanvas.track("output_path", output_path)
unrealcanvas.track("output_exists", output_exists)
unrealcanvas.track("output_sha256", output_sha256)
