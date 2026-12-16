"""Single-command CLI to build a zero-master all-quad TotalBody deliverable."""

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

from total_body.contracts import MATERIAL_TRACKS, SKINNING_BACKENDS, BodyBuildConfig, RingCountsSpec
from total_body.pipeline import build_total_body
from total_core.paths import resolve_ue_root


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a zero-master all-quad TotalBody deliverable.")
    parser.add_argument("--source-blend", "--source-mesh", dest="source_path", type=Path, required=True)
    parser.add_argument("--object-name", type=str, default=None, help="Target mesh object name inside .blend")
    parser.add_argument("--source-license", type=str, required=True, help="Commercial SPDX license identifier")
    parser.add_argument("--out", "--out-dir", dest="out_dir", type=Path, required=True)
    parser.add_argument("--case-id", type=str, default=None)
    parser.add_argument("--track", choices=MATERIAL_TRACKS, default="npr_anime")
    parser.add_argument("--skinning-backend", choices=SKINNING_BACKENDS, default="anatomical_loop")
    parser.add_argument("--neck-vertices", type=int, default=16)
    parser.add_argument("--shoulder-vertices", type=int, default=20)
    parser.add_argument("--elbow-vertices", type=int, default=16)
    parser.add_argument("--wrist-vertices", type=int, default=16)
    parser.add_argument("--finger-vertices", type=int, default=8)
    parser.add_argument("--hip-vertices", type=int, default=20)
    parser.add_argument("--knee-vertices", type=int, default=16)
    parser.add_argument("--ankle-vertices", type=int, default=16)
    parser.add_argument("--toe-vertices", type=int, default=8)
    parser.add_argument("--mate-head", type=Path, default=None, help="Optional TotalHead showcase directory to mate")
    parser.add_argument("--mate-head-license", type=str, default=None, help="Explicit head source SPDX license")
    parser.add_argument("--strict-production-license", action="store_true")
    parser.add_argument("--tex-res", type=int, default=2048)
    parser.add_argument("--verify-ue59", action="store_true")
    parser.add_argument("--ue-root", type=Path, default=resolve_ue_root())
    parser.add_argument("--allow-meshlib", action="store_true")
    args = parser.parse_args(argv)

    rings = RingCountsSpec(
        neck=args.neck_vertices,
        shoulder=args.shoulder_vertices,
        elbow=args.elbow_vertices,
        wrist=args.wrist_vertices,
        finger=args.finger_vertices,
        hip=args.hip_vertices,
        knee=args.knee_vertices,
        ankle=args.ankle_vertices,
        toe=args.toe_vertices,
    )
    cfg = BodyBuildConfig(
        source_path=args.source_path,
        source_license=args.source_license,
        out_dir=args.out_dir,
        case_id=args.case_id or args.out_dir.name,
        object_name=args.object_name,
        material_track=args.track,
        skinning_backend=args.skinning_backend,
        ring_counts=rings,
        mate_head_dir=args.mate_head,
        mate_head_license=args.mate_head_license,
        strict_production_license=args.strict_production_license,
        allow_meshlib=args.allow_meshlib,
        verify_ue59=args.verify_ue59,
        ue_root=args.ue_root,
        tex_res=args.tex_res,
    )
    report = build_total_body(cfg)
    print(json.dumps({"case_id": report["case_id"], "passed": report["passed"], "gates": report["gates"]}, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
