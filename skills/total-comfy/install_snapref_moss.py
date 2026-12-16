from pathlib import Path
import sys


def install(checkout: Path) -> None:
    package = checkout / "comfyui_nodes" / "snapref_moss"
    if checkout.name != "_upstream" or not (package / "__init__.py").is_file() or not (package / "web").is_dir():
        raise SystemExit(f"Unexpected SnapRef Moss package layout: {checkout}")
    (checkout.parent / "__init__.py").write_text(
        """from pathlib import Path

__path__.append(str(Path(__file__).parent / "_upstream" / "comfyui_nodes"))
from . import snapref_moss

NODE_CLASS_MAPPINGS = snapref_moss.NODE_CLASS_MAPPINGS
NODE_DISPLAY_NAME_MAPPINGS = snapref_moss.NODE_DISPLAY_NAME_MAPPINGS
WEB_DIRECTORY = "./_upstream/comfyui_nodes/snapref_moss/web" if snapref_moss.WEB_DIRECTORY else None
""",
        encoding="utf-8",
    )


if __name__ == "__main__":
    install(Path(sys.argv[1]).resolve())
