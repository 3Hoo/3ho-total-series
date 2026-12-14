"""Fixed framing for comparing the actual nose, lip and chin profiles."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_ocular_views import VIEWS, render

ANGLES = {
    "profile": (90, {}),
    "three_quarter": (60, {}),
    "smile_side": (78, {"JawOpen": 0.55, "Smile_L": 0.65, "Smile_R": 0.65}),
}

if __name__ == "__main__":
    before = "--baseline" in sys.argv
    for arg in sys.argv[sys.argv.index("--") + 1 :]:
        if arg == "--baseline":
            continue
        folder = Path(arg).resolve()
        if before:
            output = folder.parents[1] / "sagittal" / folder.name / "before"
            output.mkdir(exist_ok=True, parents=True)
            render(folder, ANGLES, output)
        else:
            render(
                folder,
                {**ANGLES, **{k: VIEWS[k] for k in ("front", "wink", "oblique")}},
            )
