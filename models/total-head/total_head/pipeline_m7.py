"""Unified zero-template TotalHead pipeline (Stage 0-3): 18ch expressions + 3-mode Hair + UE 5.9 verification."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Literal

from total_core.paths import resolve_ue_root
from total_core.sockets import MIN_RING_SOCKET_VERTICES, _require_strict_int

from total_head import contracts as c
from total_head.retopo_m7.assemble_m7 import DEFAULT_PACKET, assemble_m7
from total_head.retopo_m7.uv_auto import BLENDER


def _validate_neck_socket_vertices(value: int | None) -> int | None:
    if value is None:
        return None
    n = _require_strict_int(value, "neck_socket_vertices")
    if n < MIN_RING_SOCKET_VERTICES or (n % 2) != 0:
        raise ValueError(
            f"neck_socket_vertices must be an even integer >= {MIN_RING_SOCKET_VERTICES}, got {value!r}"
        )
    return n


@dataclass(frozen=True)
class HeadBuildConfig:
    out_dir: Path
    case_id: str = "total_head_out"
    image_path: Path | None = None
    packet_dir: Path | None = None
    hair_mode: Literal["auto_hairdeck", "external_glb", "none"] = "auto_hairdeck"
    hair_image_path: Path | None = None
    hair_file_path: Path | None = None
    hair_license: str = "ORIGINAL-COMMERCIAL"
    hair_seed: int = 0
    target_field_quads: int = 1850
    mirror_x: bool = True
    extended_channels: bool = True
    allow_meshlib: bool = False
    verify_ue59: bool = False
    ue_root: Path = field(default_factory=resolve_ue_root)
    blender_bin: Path = Path(BLENDER)
    comfy_url: str = "http://127.0.0.1:8188"
    neck_socket_vertices: int = 16

    def __post_init__(self) -> None:
        if self.neck_socket_vertices is None:
            raise ValueError("neck_socket_vertices must be an even integer >= 8, got None")
        _validate_neck_socket_vertices(self.neck_socket_vertices)
        _require_strict_int(self.target_field_quads, "target_field_quads")
        _require_strict_int(self.hair_seed, "hair_seed")


def build_total_head_m7(cfg: HeadBuildConfig) -> dict[str, Any]:
    """Executes single-CLI TotalHead build from either `--image` or `--packet-dir`."""
    _validate_neck_socket_vertices(cfg.neck_socket_vertices)
    if cfg.hair_mode not in c.HAIR_MODES:
        raise ValueError(f"Unsupported hair_mode {cfg.hair_mode!r}; expected one of {c.HAIR_MODES}")
    if cfg.image_path is not None and cfg.packet_dir is not None:
        raise ValueError("Specify either image_path or packet_dir, not both (use hair_image_path with packet_dir)")

    out_dir = Path(cfg.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    packet_dir = cfg.packet_dir
    if cfg.image_path is not None:
        from total_head.comfy_stage1 import run_stage0_1_comfy_to_packet

        packet_dir = run_stage0_1_comfy_to_packet(
            Path(cfg.image_path),
            out_dir / "stage1_packet",
            sample_id=cfg.case_id,
            allow_meshlib=cfg.allow_meshlib,
            comfy_url=cfg.comfy_url,
        )
    elif packet_dir is None:
        packet_dir = DEFAULT_PACKET

    hair_img = cfg.hair_image_path if cfg.hair_image_path is not None else cfg.image_path
    report = assemble_m7(
        out_dir,
        packet_dir=Path(packet_dir),
        target_field_quads=cfg.target_field_quads,
        mirror_x=cfg.mirror_x,
        blender_bin=cfg.blender_bin,
        extended_channels=cfg.extended_channels,
        hair_mode=cfg.hair_mode,
        hair_image_path=Path(hair_img) if hair_img is not None else None,
        hair_file_path=Path(cfg.hair_file_path) if cfg.hair_file_path is not None else None,
        hair_license=cfg.hair_license,
        hair_seed=cfg.hair_seed,
        neck_socket_vertices=cfg.neck_socket_vertices,
    )

    from tools.eval_m7_procedural_retopo import write_deliverable_manifests

    asset_manifest, bindings = write_deliverable_manifests(
        out_dir,
        cfg.case_id,
        engine_status="pending",
        verified_engine=None,
    )

    ue_report: dict[str, Any] | None = None
    if cfg.verify_ue59:
        from total_head.ue59_verify import verify_head_in_ue59

        ue_report = verify_head_in_ue59(
            out_dir,
            case_id=cfg.case_id,
            ue_root=cfg.ue_root,
        )
        report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
        asset_manifest = json.loads((out_dir / "asset.json").read_text(encoding="utf-8"))
        bindings = json.loads((out_dir / "bindings.json").read_text(encoding="utf-8"))

    overall_passed = bool(report["passed"]) and (True if ue_report is None else bool(ue_report["passed"]))
    summary = {
        "case_id": cfg.case_id,
        "out_dir": str(out_dir),
        "packet_dir": str(Path(packet_dir).resolve()),
        "hair_mode": cfg.hair_mode,
        "passed": overall_passed,
        "engine_status": asset_manifest["engine_status"],
        "verified_engine": asset_manifest.get("verified_engine"),
        "channels": len(bindings["controls"]),
        "parts": asset_manifest["parts"],
        "report_path": str(out_dir / "report.json"),
        "asset_path": str(out_dir / "asset.json"),
        "bindings_path": str(out_dir / "bindings.json"),
        "ue59_report": ue_report,
    }
    c.atomic_write_json(out_dir / "build_manifest.json", summary)
    return summary
