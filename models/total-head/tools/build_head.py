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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head import contracts as c  # noqa: E402
from total_head.assembly import solve as assembly_solve  # noqa: E402
from total_head.intent.predict import predict_intent_bundle  # noqa: E402

DEFAULT_MASTER = ROOT / "runs" / "masters_v1" / "mint_v1"
DEFAULT_CKPT = ROOT / "runs" / "m4_h1_sam3_identity_loss" / "best.pt"
DEFAULT_BLENDER = Path(r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe")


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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True, help="Input portrait/concept PNG or JPG")
    parser.add_argument("--out", type=Path, required=True, help="Output directory for intent, assembly, and exported asset")
    parser.add_argument("--master-dir", type=Path, default=DEFAULT_MASTER)
    parser.add_argument("--checkpoint", type=Path, default=DEFAULT_CKPT)
    parser.add_argument("--stage1-only", action="store_true", help="Stop after constrained assembly (sculpt.npz + cage.npz)")
    args = parser.parse_args()

    summary = build_head_e2e(
        image_path=args.image,
        out_dir=args.out,
        master_dir=args.master_dir,
        checkpoint_path=args.checkpoint,
        stage1_only=args.stage1_only,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
