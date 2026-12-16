"""Thin backward-compatible wrapper delegating to shared/review_sheet.py.

Usage:
  uv run --no-project --with pillow --with numpy python side_by_side.py \
    --pair front:concept/front.png:review/front.png --out review/compare.png
"""

import sys
from pathlib import Path

SHARED_DIR = Path(__file__).resolve().parents[2] / "shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

import review_sheet  # noqa: E402

build_sheet = review_sheet.build_compare_sheet


def main(argv: list[str] | None = None) -> int:
    return review_sheet.main(argv)


if __name__ == "__main__":
    sys.exit(main())
