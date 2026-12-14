"""Compare matched full-head views with the same materials and rig settings."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_ocular_views import render

VIEWS = {
    "front": (0, {}),
    "quarter": (-38, {}),
    "profile": (86, {}),
    "laugh": (
        21,
        {
            "Smile_L": 1.0,
            "Smile_R": 1.0,
            "JawOpen": 0.55,
            "Blink_R": 0.72,
            "Blink_L": 0.72,
        },
    ),
}
for name in sys.argv[sys.argv.index("--") + 1 :]:
    folder = Path(name).resolve()
    render(folder, VIEWS)
    previous = "contour" if folder.parent.name == "profile_fit" else "oral"
    render(folder.parents[1] / previous / folder.name, VIEWS, folder / "before")
