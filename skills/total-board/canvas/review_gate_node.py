# Unreal Canvas Built-in Script Node Template: Dual-Toggle Review Gate
# Supports Auto Review only, Human Review only, or BOTH ON simultaneously.
# Binds review verdicts to SHA-256 content hashes of both review_sheet_path and target_path.
# @input gate_name: text = "review_1_part"
# @input target_path: text = ""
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

import hashlib
import os


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as src:
        for chunk in iter(lambda: src.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


sheet_path = str(review_sheet_path or "").strip()
sheet = unrealcanvas.file(sheet_path) if os.path.isfile(sheet_path) else None
sheet_sha256 = _sha256(sheet_path) if sheet is not None else ""
if sheet is not None:
    unrealcanvas.show(sheet=sheet)

deliverable_path = str(globals().get("target_path", "") or "").strip()
target_sha256 = _sha256(deliverable_path) if deliverable_path and os.path.isfile(deliverable_path) else ""

auto_ok = True
auto_note = "auto_review=OFF"
if bool(auto_review):
    if sheet is None:
        auto_ok = False
        auto_note = "Auto=FAIL (missing review_sheet_path)"
    else:
        verdict = unrealcanvas.judge(sheet, str(criteria))
        auto_ok = bool(verdict)
        reason = getattr(verdict, "reason", str(verdict))
        auto_note = f"Auto={'PASS' if auto_ok else 'FAIL'} ({reason})"
    unrealcanvas.log(f"[{gate_name}] {auto_note}")

unrealcanvas.show(report=f"{gate_name}\n{auto_note}")
unrealcanvas.track("auto_ok", auto_ok)
unrealcanvas.track("sheet_sha256", sheet_sha256)
unrealcanvas.track("target_sha256", target_sha256)

approved = auto_ok
feedback = "" if auto_ok else auto_note

if bool(human_review) and auto_ok:
    if sheet is None:
        raise ValueError("Human review requires a review sheet")
    review = {
        "gate": gate_name,
        "target": deliverable_path,
        "target_sha256": target_sha256,
        "sheet": sheet_path,
        "sheet_sha256": sheet_sha256,
        "criteria": criteria,
        "auto_note": auto_note,
    }
    choice = unrealcanvas.ask(
        "human_verdict",
        about=review,
        options=["Approve", "Feedback"],
    )
    approved = str(choice) == "Approve"
    if not approved:
        note = unrealcanvas.ask("human_feedback", about=review)
        feedback = str(note or "").strip() or "Human requested revision"

status = "APPROVED" if approved else "REVISION"
if not auto_review and not human_review:
    status = "SKIPPED"
hash_line = f"target_sha256={target_sha256[:12]} sheet_sha256={sheet_sha256[:12]}"
unrealcanvas.show(report=f"{gate_name}\n{auto_note}\nFinal={status}\n{hash_line}\n{feedback}")
unrealcanvas.track("approved", approved)
unrealcanvas.track("feedback", feedback)
