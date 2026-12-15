"""Unified CLI for building a single game-ready prop asset with TotalProp."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from total_prop.contracts import PROP_PROFILES, PropBuildConfig
from total_prop.pipeline import build_prop_e2e


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a game-ready prop bundle (.blend/.glb/PBR/bindings).")
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--profile", required=True, choices=PROP_PROFILES)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--license", dest="license_id", required=True)
    parser.add_argument("--expected-sha256", dest="expected_sha256", default=None)
    parser.add_argument("--tex-size", type=int, default=1024)
    parser.add_argument("--target-quads", type=int, default=2400)
    parser.add_argument("--lod0-tris", type=int, default=1800)
    parser.add_argument("--lod1-tris", type=int, default=600)
    parser.add_argument("--shell-backend", choices=("blender_voxel", "meshlib"), default="blender_voxel")
    parser.add_argument("--allow-meshlib", action="store_true", default=False)
    args = parser.parse_args(argv)

    cfg = PropBuildConfig(
        case_id=args.case_id,
        profile=args.profile,
        source_path=args.source,
        out_dir=args.out,
        license_id=args.license_id,
        expected_source_sha256=args.expected_sha256,
        tex_size=args.tex_size,
        target_quads_total=args.target_quads,
        lod0_tris=args.lod0_tris,
        lod1_tris=args.lod1_tris,
        shell_backend=args.shell_backend,
        allow_meshlib=args.allow_meshlib,
    )
    report = build_prop_e2e(cfg)
    print(json.dumps({"status": report["status"], "case_id": report["case_id"], "elapsed_s": report["elapsed_s"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
