import argparse
import json
import sys
from pathlib import Path

from .audit import audit
from .clip import validate
from .correspondence import UE5_SOMA30, compile_map
from .handoff import handoff
from .import_glb import import_glb
from .inbetween import inbetween
from .kinematics import fk, ik
from .provenance import fields, local_path, parse
from .retarget import retarget
from .soma import from_soma, restore_soma, to_soma

_SELECTORS = ("scene_index", "skin_index", "animation_index", "rate_hz")


def _import(args):
    settings = {key: getattr(args, key) for key in _SELECTORS if getattr(args, key) is not None}
    mesh = args.mesh
    if args.request:
        if settings:
            raise ValueError("specify motion selectors in the request only")
        settings = parse(args.request.read_bytes())
        if "mesh" not in settings or settings.keys() - {"mesh", *_SELECTORS}:
            raise ValueError("expected mesh and optional motion selectors")
        mesh = local_path(args.request.parent, settings.pop("mesh"))
    return import_glb(mesh, catalog=args.catalog, out=args.out, **settings)


def _inputs(args):
    required = {
        "audit": ("mesh", "rules"), "handoff": ("plan",), "ik": ("targets",), "map": ("profile",),
        "retarget": ("counterpart", "anchor"), "inbetween": ("start", "end"),
        "from-soma": ("counterpart",), "restore-soma": ("residual",),
    }.get(args.command, ())
    keys = ["clip", *required]
    if args.request:
        if any(getattr(args, key) is not None for key in required) or getattr(args, "counterpart", None) is not None:
            raise ValueError("specify all input paths in the request")
        job = parse(args.request.read_bytes())
        if args.command == "map" and "counterpart" in job:
            keys.append("counterpart")
        if args.command == "to-soma":
            if args.preserve:
                raise ValueError("specify preserve in the request only")
            args.preserve = job.pop("preserve", False)
        if args.command == "inbetween":
            if args.plant_feet or args.max_duration_s is not None:
                raise ValueError("specify transition settings in the request only")
            args.max_duration_s = job.pop("max_duration_s", None)
            args.plant_feet = job.pop("plant_feet", False)
        fields(job, *keys)
        for key in keys:
            if key in ("anchor", "start", "end"):
                setattr(args, key, job[key])
            elif key == "profile" and job[key] == "ue5_soma30":
                args.profile = UE5_SOMA30
            else:
                setattr(args, key, local_path(args.request.parent, job[key]))
    else:
        for key in required:
            if getattr(args, key) is None:
                raise ValueError(f"--{key} is required with --clip")
        if args.command == "map":
            args.profile = UE5_SOMA30 if args.profile == "ue5_soma30" else Path(args.profile)


def _run(args):
    if args.command == "import-glb":
        return _import(args)
    _inputs(args)
    if args.command in ("to-soma", "from-soma", "restore-soma"):
        common = {"rig_dir": args.rig_dir, "catalog": args.catalog, "out": args.out}
        if args.command == "to-soma":
            return to_soma(args.clip, preserve=args.preserve, **common)
        if args.command == "from-soma":
            return from_soma(args.clip, counterpart=args.counterpart, **common)
        return restore_soma(args.clip, residual=args.residual, **common)
    if args.command == "audit":
        return audit(args.clip, mesh=args.mesh, rules=args.rules, catalog=args.catalog, out=args.out)
    if args.command == "validate":
        return validate(args.clip, catalog=args.catalog)
    if args.command == "handoff":
        return handoff(args.clip, args.plan, catalog=args.catalog, out=args.out, check=args.check)
    if args.command == "inbetween":
        return inbetween(args.clip, start=args.start, end=args.end, model_dir=args.model_dir, plant_feet=args.plant_feet,
                         max_duration_s=args.max_duration_s, catalog=args.catalog, out=args.out)
    if args.command == "retarget":
        return retarget(args.clip, counterpart=args.counterpart, anchor=args.anchor, catalog=args.catalog, out=args.out)
    if args.command == "ik":
        return ik(args.clip, targets=args.targets, catalog=args.catalog, out=args.out)
    if args.command == "map":
        report = compile_map(args.clip, profile=args.profile, catalog=args.catalog, counterpart=args.counterpart)
    else:
        report = fk(args.clip, catalog=args.catalog)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        with (args.out / f"{args.command}.json").open("x", encoding="utf-8") as stream:
            json.dump(report, stream, sort_keys=True, allow_nan=False)
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="total-motion")
    commands = parser.add_subparsers(dest="command", required=True)
    transfers = ("to-soma", "from-soma", "restore-soma")
    for command in ("validate", "audit", "handoff", "fk", "ik", "map", "retarget", "inbetween", *transfers):
        sub = commands.add_parser(command)
        source = sub.add_mutually_exclusive_group(required=True)
        source.add_argument("--clip", type=Path)
        source.add_argument("--request", type=Path)
        sub.add_argument("--catalog", required=True, type=Path)
        if command == "handoff":
            sub.add_argument("--plan", type=Path)
            result = sub.add_mutually_exclusive_group()
            result.add_argument("--out", type=Path)
            result.add_argument("--check", type=Path)
        elif command != "validate":
            sub.add_argument("--out", type=Path, required=command not in ("fk", "map"))
            if command == "audit":
                sub.add_argument("--mesh", type=Path)
                sub.add_argument("--rules", type=Path)
            if command in transfers:
                sub.add_argument("--rig-dir", required=True, type=Path)
            if command == "to-soma":
                sub.add_argument("--preserve", action="store_true")
            if command == "restore-soma":
                sub.add_argument("--residual", type=Path)
            if command == "inbetween":
                sub.add_argument("--start", type=int)
                sub.add_argument("--end", type=int)
                sub.add_argument("--model-dir", required=True, type=Path)
                sub.add_argument("--plant-feet", action="store_true")
                sub.add_argument("--max-duration-s", type=float)
            if command == "ik":
                sub.add_argument("--targets", type=Path)
            if command == "map":
                sub.add_argument("--profile")
            if command == "retarget":
                sub.add_argument("--anchor")
            if command in ("map", "retarget", "from-soma"):
                sub.add_argument("--counterpart", type=Path)
    importer = commands.add_parser("import-glb")
    source = importer.add_mutually_exclusive_group(required=True)
    source.add_argument("--mesh", type=Path)
    source.add_argument("--request", type=Path)
    importer.add_argument("--catalog", type=Path, required=True)
    importer.add_argument("--out", type=Path, required=True)
    for key in _SELECTORS:
        importer.add_argument("--" + key.replace("_", "-"), type=float if key == "rate_hz" else int)
    args = parser.parse_args(argv)
    try:
        report = _run(args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True))
    return 1 if args.command == "audit" and not report["passed"] else 0


if __name__ == "__main__":
    sys.exit(main())
