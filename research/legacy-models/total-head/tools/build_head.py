"""Unified local RTX 5070 Ti E2E entrypoint: single portrait image -> intent -> constrained assembly -> rigged/textured NPR head."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[1]
CORE_ROOT = ROOT.parents[1] / "packages" / "total-core"
for _p in (str(ROOT), str(CORE_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from total_core.paths import resolve_blender_bin, resolve_ue_root  # noqa: E402
from total_head import contracts as c  # noqa: E402
from total_head.assembly import solve as assembly_solve  # noqa: E402
from total_head.intent.predict import predict_intent_bundle  # noqa: E402

DEFAULT_MASTER = ROOT / "runs" / "masters_v1" / "mint_v1"
DEFAULT_CKPT = ROOT / "runs" / "m4_h1_sam3_identity_loss" / "best.pt"
DEFAULT_BLENDER = resolve_blender_bin()


def build_head_e2e(
    image_path: Path,
    out_dir: Path,
    master_dir: Path = DEFAULT_MASTER,
    checkpoint_path: Path = DEFAULT_CKPT,
    stage1_only: bool = False,
    blender_exe: Path = DEFAULT_BLENDER,
) -> Dict[str, Any]:
    image_path = image_path.resolve()
    out_dir = out_dir.resolve()
    master_dir = master_dir.resolve()
    checkpoint_path = checkpoint_path.resolve()

    if not image_path.exists():
        raise FileNotFoundError(f"Input image not found: {image_path}")
    if not master_dir.exists():
        raise FileNotFoundError(f"Master directory not found: {master_dir}")
    if not checkpoint_path.exists():
        raise FileNotFoundError(f"Intent checkpoint not found: {checkpoint_path}")

    out_dir.mkdir(parents=True, exist_ok=True)
    intent_dir = out_dir / "intent"
    assembly_root = out_dir / "assembly"

    intent_json, intent_npz = predict_intent_bundle(
        image_path=image_path,
        master_dir=master_dir,
        checkpoint_path=checkpoint_path,
        out_dir=intent_dir,
        sample_id=image_path.stem,
    )

    assembly_packet = assembly_solve.solve(master_dir, intent_dir, assembly_root)

    result: Dict[str, Any] = {
        "schema": c.INTENT_SCHEMA_V1,
        "image": str(image_path),
        "master_dir": str(master_dir),
        "checkpoint": str(checkpoint_path),
        "intent_json": str(intent_json),
        "intent_npz": str(intent_npz),
        "assembly_dir": str(assembly_packet),
        "stage": "assembly_complete",
        "engine_status": "pending",
    }

    if not stage1_only:
        if blender_exe.exists():
            os.environ["PATH"] = str(blender_exe.parent) + os.pathsep + os.environ.get("PATH", "")
        from tools import eval_rig_texture as m2_builder

        m2_work = out_dir / "m2_build"
        shutil.rmtree(m2_work, ignore_errors=True)
        m2_work.mkdir(parents=True, exist_ok=True)
        m2_builder.blender("ai", m2_work, assembly_packet)
        m2_builder.bake_maps(m2_work, assembly_packet, intent_dir, image_path)
        m2_builder.blender("build", m2_work, assembly_packet)
        audit_report = m2_builder.audit(m2_work, intent_dir)
        c.atomic_write_json(out_dir / "audit_report.json", audit_report)
        result["asset_dir"] = str(m2_work / "asset")
        result["audit_status"] = audit_report["status"]
        result["asset_sha256"] = audit_report["asset_sha256"]
        result["stage"] = "asset_exported"

    c.atomic_write_json(out_dir / "build_manifest.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Unified TotalHead Stage 0-3 CLI: 18-channel zero-template head + 3-mode Hair + UE 5.9 verification."
    )
    src_group = parser.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--image", type=Path, help="Input portrait/concept PNG or JPG (runs Stage 0-1 ComfyUI cascade)")
    src_group.add_argument("--packet-dir", type=Path, help="Pre-extracted Stage-1 packet directory (meta.json + packet.npz)")
    parser.add_argument("--out", "--out-dir", dest="out", type=Path, required=True, help="Output deliverable directory")
    parser.add_argument("--case-id", type=str, default=None, help="Deliverable case identifier")
    parser.add_argument(
        "--hair-mode",
        choices=c.HAIR_MODES,
        default="auto_hairdeck",
        help="Separated Hair slot mode on scalp socket (default: auto_hairdeck)",
    )
    parser.add_argument("--hair-image", type=Path, default=None, help="Portrait image for auto_hairdeck when using --packet-dir")
    parser.add_argument("--hair-file", "--hair-glb", dest="hair_file", type=Path, default=None, help="External hair .glb/.blend for --hair-mode external_glb")
    parser.add_argument("--hair-license", type=str, default=None, help="Required SPDX/commercial license identifier when --hair-mode external_glb")
    parser.add_argument("--hair-seed", type=int, default=0, help="HairDeck generation seed")
    parser.add_argument("--target-quads", type=int, default=1850, help="Target port-quadloom field quads")
    parser.add_argument("--neck-vertices", type=int, default=16, help="Even neck socket vertex count >= 8 (default: 16)")
    parser.add_argument("--verify-ue59", action="store_true", help="Run live Unreal Engine 5.9 D3D12 & MCP verification")
    parser.add_argument("--ue-root", type=Path, default=resolve_ue_root(), help="Unreal Engine 5.9 installation root")
    parser.add_argument("--allow-meshlib", action="store_true", help="Opt-in commercial MeshLib Stage-1 cleanup")
    parser.add_argument("--legacy-m2", action="store_true", help="Run legacy M2 fixed-template baseline instead of M7+")
    parser.add_argument("--master-dir", type=Path, default=DEFAULT_MASTER)
    parser.add_argument("--checkpoint", type=Path, default=DEFAULT_CKPT)
    parser.add_argument("--stage1-only", action="store_true", help="Legacy M2 only: stop after constrained assembly")
    args = parser.parse_args()

    if args.legacy_m2:
        if args.image is None:
            raise SystemExit("--legacy-m2 requires --image")
        summary = build_head_e2e(
            image_path=args.image,
            out_dir=args.out,
            master_dir=args.master_dir,
            checkpoint_path=args.checkpoint,
            stage1_only=args.stage1_only,
        )
        print(json.dumps(summary, indent=2))
        return 0

    if args.hair_mode == "external_glb" and not args.hair_license:
        parser.error("--hair-mode external_glb requires explicit --hair-license")

    from total_head.pipeline_m7 import HeadBuildConfig, build_total_head_m7

    case_id = args.case_id or (args.image.stem if args.image is not None else args.packet_dir.name)
    summary = build_total_head_m7(
        HeadBuildConfig(
            out_dir=args.out,
            case_id=case_id,
            image_path=args.image,
            packet_dir=args.packet_dir,
            hair_mode=args.hair_mode,
            hair_image_path=args.hair_image,
            hair_file_path=args.hair_file,
            hair_license=args.hair_license or "ORIGINAL-COMMERCIAL",
            hair_seed=args.hair_seed,
            target_field_quads=args.target_quads,
            neck_socket_vertices=args.neck_vertices,
            allow_meshlib=args.allow_meshlib,
            verify_ue59=args.verify_ue59,
            ue_root=args.ue_root,
        )
    )
    print(json.dumps(summary, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
