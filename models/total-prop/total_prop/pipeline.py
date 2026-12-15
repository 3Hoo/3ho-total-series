"""Unified end-to-end orchestrator for `models/total-prop`."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time

from total_prop.baking_pbr import bake_prop_pbr_maps, unwrap_and_pack_prop_uvs
from total_prop.contracts import PropBuildConfig
from total_prop.retopo import load_source_parts, retopo_prop_parts
from total_prop.rig_and_export import rig_export_and_audit_prop


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_prop_e2e(cfg: PropBuildConfig) -> dict:
    """Runs Stage 2 retopology, auto-UV atlas packing, part-isolated Cycles PBR baking, rigging, export, and audits."""
    cfg.validate()
    if cfg.expected_source_sha256 is not None:
        actual_sha = _sha256_file(Path(cfg.source_path))
        if actual_sha.lower() != cfg.expected_source_sha256.lower():
            raise ValueError(
                f"Source SHA-256 mismatch for {cfg.source_path}: expected {cfg.expected_source_sha256}, got {actual_sha}"
            )
    t0 = time.perf_counter()
    out_dir = Path(cfg.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    source_parts = load_source_parts(cfg.source_path)
    retopo_parts = retopo_prop_parts(
        source_parts,
        profile=cfg.profile,
        target_quads_total=cfg.target_quads_total,
        lod0_tris=cfg.lod0_tris,
        lod1_tris=cfg.lod1_tris,
        shell_backend=cfg.shell_backend,
        allow_meshlib=cfg.allow_meshlib,
    )
    uv_by_part, uv_report = unwrap_and_pack_prop_uvs(retopo_parts, work_dir=out_dir)
    bake_report = bake_prop_pbr_maps(
        cfg.source_path,
        retopo_parts,
        uv_by_part,
        out_dir,
        tex_size=cfg.tex_size,
    )
    export_report = rig_export_and_audit_prop(cfg, retopo_parts, uv_by_part, bake_report)

    elapsed = round(time.perf_counter() - t0, 2)
    report = {
        "status": "pass",
        "case_id": cfg.case_id,
        "profile": cfg.profile,
        "elapsed_s": elapsed,
        "uv": uv_report,
        "bake": bake_report,
        "asset": export_report["asset"],
        "bindings": export_report["bindings"],
        "roundtrip": export_report["roundtrip"],
        "max_socket_drift_mm": export_report["max_socket_drift_mm"],
        "clash": export_report["clash"],
    }
    (out_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
