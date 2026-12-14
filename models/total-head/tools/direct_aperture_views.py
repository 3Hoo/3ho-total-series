"""Compare full heads and the evaluated eyelid keys with the same lens and lighting."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_ocular_views import VIEWS, render

for name in sys.argv[sys.argv.index("--") + 1 :]:
    d = Path(name).resolve()
    render(d, VIEWS)
    render(d.parents[1] / "profile_fit" / d.name, VIEWS, d / "before")
