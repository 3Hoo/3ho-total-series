import argparse
import json

from .audit import audit


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Inspect base-color settings in a GLB."
    )
    parser.add_argument("glb")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--slot", action="append", help="Material name (repeatable)")
    selection.add_argument(
        "--index", type=int, action="append", help="Material index (repeatable)"
    )
    parser.add_argument("--nearest", action="store_true")
    parser.add_argument("--mask-cutoff", type=float)
    args = parser.parse_args(argv)
    try:
        report = audit(
            args.glb,
            slots=args.slot or args.index,
            nearest=args.nearest,
            mask_cutoff=args.mask_cutoff,
        )
        print(json.dumps(report, indent=2, allow_nan=False))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return int(any(row["errors"] for row in report["surfaces"]))


if __name__ == "__main__":
    raise SystemExit(main())
