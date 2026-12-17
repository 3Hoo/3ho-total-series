"""Render paired expression controls with the same camera position."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_ocular_views import VIEWS, render

SHOTS = {
    "brow_rest": (0, {}),
    "brow_raise": (25, {"BrowUp_L": 1.0, "BrowUp_R": 1.0}),
    "brow_blink": (
        -31,
        {"BrowUp_L": 0.75, "BrowUp_R": 0.35, "Blink_L": 1.0, "Blink_R": 1.0},
    ),
}

if __name__ == "__main__":
    for key in sys.argv[sys.argv.index("--") + 1 :]:
        folder = Path(key).resolve()
        render(folder, {**SHOTS, **{k: VIEWS[k] for k in ("front", "oblique", "wink")}})
        render(folder.parents[1] / "sagittal" / folder.name, SHOTS, folder / "before")
