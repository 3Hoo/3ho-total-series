"""Compare the same camera and eyelid motion on two exported rigs."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_ocular_views import VIEWS, render

shots = {k: VIEWS[k] for k in ("front", "oblique", "closed", "wink")}
shots["corner_open"] = (55, {})
shots["corner_half"] = (50, {"Blink_L": 0.5, "Blink_R": 0.5})
if __name__ == "__main__":
    for arg in sys.argv[sys.argv.index("--") + 1 :]:
        folder = Path(arg).resolve()
        render(folder, shots)
        if folder.parent.name == "orbital":
            continue
        render(folder.parents[1] / "aperture" / folder.name, shots, folder / "before")
