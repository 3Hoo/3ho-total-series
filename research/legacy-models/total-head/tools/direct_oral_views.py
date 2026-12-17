"""Comparison of the connected rigs using the same camera and lights."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_ocular_views import render

VIEWS = {
    "front": (0, {}),
    "laugh": (
        25,
        {
            "JawOpen": 0.85,
            "Smile_L": 1.0,
            "Smile_R": 1.0,
            "Blink_L": 0.42,
            "Blink_R": 0.42,
        },
    ),
    "mouth_rest": (0, {}),
    "mouth_smile": (0, {"Smile_L": 1.0, "Smile_R": 1.0}),
    "mouth_open": (0, {"JawOpen": 1.0}),
    "mouth_speech": (-32, {"JawOpen": 0.44, "Smile_L": 1.0, "Smile_R": 0.25}),
}
for name in sys.argv[sys.argv.index("--") + 1 :]:
    folder = Path(name).resolve()
    render(folder, VIEWS)
    render(folder.parents[1] / "ocular" / folder.name, VIEWS, folder / "before")
