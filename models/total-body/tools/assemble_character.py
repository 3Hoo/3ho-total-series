"""Single-command CLI to assemble a separated 7-part TotalHead + TotalBody unified UE5 character."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parents[1]
for p in (str(REPO_ROOT / "packages/total-core"), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from total_body.assemble_character import assemble_total_character
from total_body.contracts import CharacterAssemblyConfig
from total_core.paths import resolve_ue_root


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Assemble TotalBody + TotalHead into a unified UE5 character.")
    parser.add_argument("--body-dir", type=Path, required=True)
    parser.add_argument("--head-dir", type=Path, required=True)
    parser.add_argument("--out", "--out-dir", dest="out_dir", type=Path, required=True)
    parser.add_argument("--case-id", type=str, default=None)
    parser.add_argument("--head-license", type=str, default=None, help="Explicit head source SPDX license")
    parser.add_argument("--strict-production-license", action="store_true")
    parser.add_argument("--verify-ue59", action="store_true")
    parser.add_argument("--ue-root", type=Path, default=resolve_ue_root())
    args = parser.parse_args(argv)

    cfg = CharacterAssemblyConfig(
        body_dir=args.body_dir,
        head_dir=args.head_dir,
        out_dir=args.out_dir,
        case_id=args.case_id or args.out_dir.name,
        head_license=args.head_license,
        strict_production_license=args.strict_production_license,
        verify_ue59=args.verify_ue59,
        ue_root=args.ue_root,
    )
    report = assemble_total_character(cfg)
    print(json.dumps({"case_id": report["case_id"], "passed": report["passed"], "gates": report["gates"]}, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
