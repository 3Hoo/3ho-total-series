# Unreal Canvas Built-in Script Node Template: Dual-Toggle Review Gate (Review 1-5)
# Supports Auto Review only, Human Review only, or BOTH ON simultaneously.
# @input gate_name: text = "review_1_part"
# @input review_sheet_path: text = ""
# @input criteria: text = "Check silhouette, clean topology, material fidelity, and zero clipping"
# @input auto_review: bool = True
# @input human_review: bool = True
# @view sheet: image
# @view report: text
# @ask human_verdict: action(Approve|Feedback)
# @ask human_feedback: text
# @output approved: bool
# @output feedback: text

import os

sheet_path = str(review_sheet_path or "").strip()
if sheet_path and os.path.isfile(sheet_path):
    unrealcanvas.show(sheet=unrealcanvas.file(sheet_path))

auto_ok = True
auto_note = "auto_review=OFF"
if bool(auto_review):
    if sheet_path and os.path.isfile(sheet_path):
        verdict = unrealcanvas.judge(unrealcanvas.file(sheet_path), str(criteria))
        auto_ok = bool(verdict)
        auto_note = f"Auto={'PASS' if auto_ok else 'FAIL'} ({verdict.reason})"
    else:
        auto_ok = False
        auto_note = "Auto=FAIL (missing review_sheet_path)"
    unrealcanvas.log(f"[{gate_name}] {auto_note}")

unrealcanvas.show(report=f"{gate_name}\n{auto_note}")
unrealcanvas.track("auto_ok", auto_ok)

approved = auto_ok
feedback = "" if auto_ok else auto_note

if bool(human_review):
    choice = unrealcanvas.ask(
        "human_verdict",
        about={"gate": gate_name, "sheet": sheet_path, "auto_note": auto_note},
        options=["Approve", "Feedback"],
    )
    if str(choice) == "Approve":
        approved = True
        feedback = ""
    else:
        approved = False
        note = unrealcanvas.ask(
            "human_feedback",
            about={"gate": gate_name, "sheet": sheet_path, "choice": choice},
        )
        feedback = str(note or "").strip() or "Human requested revision"

unrealcanvas.show(report=f"{gate_name}\n{auto_note}\nFinal={'APPROVED' if approved else 'REVISION'}\n{feedback}")
unrealcanvas.track("approved", approved)
unrealcanvas.track("feedback", feedback)
