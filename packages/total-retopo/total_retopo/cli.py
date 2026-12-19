"""CLI entrypoint for `total-retopo`."""

from __future__ import annotations

import argparse
import json
from typing import Sequence

from total_retopo.hygiene import run_hygiene
from total_retopo.openclare_bridge import measure_openclare
from total_retopo.profiles import PROFILE_DEFAULTS, retopo_asset
from total_retopo.socket_collar import adapt_socket_collar


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="total-retopo", description="Stage 2 universal retopology CLI (OpenClare + Blender).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("profiles", help="List available geometry profiles and defaults.")

    p_run = sub.add_parser("run", help="Run full Stage 2 retopology flow on an arbitrary GLB/OBJ/FBX/BLEND asset.")
    p_run.add_argument("input", help="Input highpoly mesh path")
    p_run.add_argument("output", help="Output midpoly mesh path (.glb or .obj)")
    p_run.add_argument("--profile", choices=tuple(PROFILE_DEFAULTS.keys()), default="organic_hybrid")
    p_run.add_argument("--quads", type=int, default=None)
    p_run.add_argument("--preset", default=None)
    p_run.add_argument("--method", default=None)
    p_run.add_argument("--symmetry", choices=("x", "y", "z", "none"), default=None)
    p_run.add_argument("--crease-angle", default=None)
    p_run.add_argument("--curves", default=None)
    p_run.add_argument("--density", default=None)
    p_run.add_argument("--density-contrast", type=float, default=None)
    p_run.add_argument("--groups", default=None)
    p_run.add_argument("--creases-out", default=None)
    p_run.add_argument("--socket-end", choices=("min_z", "max_z"), default=None)
    p_run.add_argument("--socket-spec", default=None)
    p_run.add_argument("--solidify-thickness", type=float, default=0.0)
    p_run.add_argument("--cap-tris", type=int, default=100000)
    p_run.add_argument("--skip-hygiene", action="store_true")
    p_run.add_argument("--no-measure", action="store_true")
    p_run.add_argument("--work-dir", default=None)

    p_hyg = sub.add_parser("hygiene", help="Normalize, weld, prune tiny islands, triangulate, and cap tris.")
    p_hyg.add_argument("input")
    p_hyg.add_argument("output")
    p_hyg.add_argument("--cap-tris", type=int, default=100000)

    p_col = sub.add_parser("collar", help="Adapt open socket boundary ring M -> N even vertices.")
    p_col.add_argument("input")
    p_col.add_argument("output")
    p_col.add_argument("--end", choices=("min_z", "max_z"), required=True)
    p_col.add_argument("--spec", required=True)

    p_meas = sub.add_parser("measure", help="Run `openclare measure --json`.")
    p_meas.add_argument("source")
    p_meas.add_argument("quads")
    p_meas.add_argument("--target", type=int, default=None)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "profiles":
        out = {
            k: {
                "preset": v.preset,
                "method": v.method or "quad-layout",
                "default_target_quads": v.default_target_quads,
                "crease_angle": v.crease_angle,
                "extract_outer": v.extract_outer,
                "description": v.description,
            }
            for k, v in PROFILE_DEFAULTS.items()
        }
        print(json.dumps(out, indent=2))
        return 0

    if args.cmd == "run":
        ca: float | str | None = args.crease_angle
        if ca is not None and ca != "none":
            try:
                ca = float(ca)
            except ValueError:
                pass
        res = retopo_asset(
            args.input,
            args.output,
            profile=args.profile,
            target_quads=args.quads,
            preset=args.preset,
            method=args.method,
            symmetry=args.symmetry,
            crease_angle=ca,
            curves_path=args.curves,
            density_path=args.density,
            density_contrast=args.density_contrast,
            groups_path=args.groups,
            creases_out_path=args.creases_out,
            socket_end=args.socket_end,
            socket_target_spec=args.socket_spec,
            solidify_thickness=args.solidify_thickness,
            cap_tris=args.cap_tris,
            skip_hygiene=args.skip_hygiene,
            run_measure=not args.no_measure,
            work_dir=args.work_dir,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "hygiene":
        print(json.dumps(run_hygiene(args.input, args.output, cap_tris=args.cap_tris), indent=2))
        return 0

    if args.cmd == "collar":
        print(json.dumps(adapt_socket_collar(args.input, args.end, args.spec, args.output), indent=2))
        return 0

    if args.cmd == "measure":
        print(json.dumps(measure_openclare(args.source, args.quads, target_quads=args.target), indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
