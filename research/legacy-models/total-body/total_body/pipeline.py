"""Unified zero-master TotalBody E2E pipeline: ingest -> retopo -> UV -> bake -> 54-bone UE5 rig -> audit -> UE 5.9."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from total_body.baking_body import bake_body_maps
from total_body.contracts import (
    SCHEMA_BODY_ASSET,
    SCHEMA_BODY_BINDINGS,
    SCHEMA_BODY_REPORT,
    BodyBuildConfig,
    atomic_write_json,
    extract_glb_world_aabb_m,
    validate_body_asset_manifest,
)
from total_body.retopo_body import retopologize_body_all_quad
from total_body.rig_skin import author_and_audit_body_rig
from total_body.sculpt_ingest import ingest_cleanroom_body_sculpt
from total_body.uv_body import unwrap_body_lscm_uv
from total_core.sockets import (
    canonical_frame_dict,
    compute_canonical_normalization,
    validate_license_gate,
)


def build_total_body(cfg: BodyBuildConfig) -> dict[str, Any]:
    """Executes full single-CLI TotalBody build and writes verified `.blend`, `.glb`, textures, and manifests."""
    scope = "production_core" if cfg.strict_production_license else "asset_source"
    validate_license_gate(cfg.source_license, scope=scope)
    out_dir = Path(cfg.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = out_dir / "_build_work"
    work_dir.mkdir(parents=True, exist_ok=True)

    sculpt = ingest_cleanroom_body_sculpt(
        cfg.source_path,
        cfg.source_license,
        work_dir / "ingest",
        object_name=cfg.object_name,
        neck_vertices=cfg.ring_counts.neck,
        mate_head_dir=cfg.mate_head_dir,
        mate_head_license=cfg.mate_head_license,
        strict_production_license=cfg.strict_production_license,
        mirror_x=cfg.mirror_x,
        blender_bin=cfg.blender_bin,
    )

    retopo = retopologize_body_all_quad(sculpt, cfg.ring_counts, mirror_x=cfg.mirror_x)
    uv_corners, uv_stats = unwrap_body_lscm_uv(retopo, tex_res=cfg.tex_res, blender_bin=cfg.blender_bin)
    bake_rep = bake_body_maps(
        out_dir,
        sculpt,
        retopo,
        uv_corners,
        material_track=cfg.material_track,
        tex_res=cfg.tex_res,
        blender_bin=cfg.blender_bin,
    )
    rig_rep = author_and_audit_body_rig(
        out_dir,
        retopo,
        uv_corners,
        material_track=cfg.material_track,
        skinning_backend=cfg.skinning_backend,
        blender_bin=cfg.blender_bin,
    )

    topo = retopo.topology_report
    surf = retopo.surface_metrics
    dig = retopo.digit_separation
    b_aud = rig_rep["blend"]
    g_aud = rig_rep["glb"]

    gates = {
        "zero_master_reuse": True,
        "all_quad": topo["quad_fraction"] == 1.0,
        "manifold": topo["nonmanifold_edges"] == 0 and topo["winding_conflicts"] == 0 and topo["degenerate_faces"] == 0,
        "single_neck_boundary": topo["boundary_edges"] == cfg.ring_counts.neck,
        "surface_p95": surf["p95_over_D"] <= 0.015,
        "digit_unwebbed": all(
            dig[k]["digit_count"] == 5
            and dig[k]["webbing_violations"] == 0
            and 0.05 <= float(dig[k]["min_inter_digit_gap_mm"]) < 500.0
            for k in ("hand_l", "hand_r", "foot_l", "foot_r")
        ),
        "uv_valid": uv_stats["uv_flips"] == 0 and uv_stats["overlaps"] == 0,
        "bake_review_sheet": bool(bake_rep["review_sheet_pass"]),
        "gltf_occlusion": (True if cfg.material_track == "npr_anime" else bool(rig_rep["gltf_has_occlusion_texture"])),
        "blend_roundtrip": (
            b_aud["scale_is_one"]
            and b_aud["root_at_origin"]
            and b_aud["root_weighted_verts"] == 0
            and b_aud["bone_count"] == 54
            and b_aud["nonmanifold"] == 0
            and b_aud["rest_neck_drift_mm"] < 0.1
            and b_aud["max_posed_neck_drift_mm"] < 0.1
            and b_aud["max_socket_drift_mm"] < 0.1
            and b_aud["max_posed_vertex_displacement_mm"] >= 150.0
            and b_aud["min_nonzero_weight"] >= 1.0e-3 - 1.0e-6
            and b_aud["total_self_clash_frames"] == 0
        ),
        "glb_roundtrip": (
            g_aud["scale_is_one"]
            and g_aud["root_at_origin"]
            and g_aud["root_weighted_verts"] == 0
            and g_aud["bone_count"] == 54
            and g_aud["nonmanifold"] == 0
            and g_aud["rest_neck_drift_mm"] < 0.1
            and g_aud["max_posed_neck_drift_mm"] < 0.1
            and g_aud["max_socket_drift_mm"] < 0.1
            and g_aud["max_posed_vertex_displacement_mm"] >= 150.0
            and g_aud["min_nonzero_weight"] >= 1.0e-3 - 1.0e-6
            and g_aud["total_self_clash_frames"] == 0
        ),
    }

    neck_key = "neck_16v" if cfg.ring_counts.neck == 16 else f"neck_{cfg.ring_counts.neck}v"
    sockets_manifest: dict[str, Any] = {
        neck_key: {
            "owner": "TotalBody",
            "mate": "TotalHead.Skin",
            "kind": "ring",
            "vertex_count": int(cfg.ring_counts.neck),
            "vertex_indices": retopo.neck_socket_ids.tolist(),
            "coords_world_xyz": [[round(float(c), 6) for c in pt] for pt in retopo.neck_socket_coords],
        }
    }
    for sname, scfg in rig_rep["sockets_world"].items():
        sockets_manifest[sname] = {
            "kind": "point",
            "owner": "TotalBody",
            "parent_bone": scfg["bone"],
            "coords_world_xyz": [round(float(c), 6) for c in scfg["pos"]],
        }

    glb_sha = hashlib.sha256((out_dir / "body.glb").read_bytes()).hexdigest()
    blend_sha = hashlib.sha256((out_dir / "body.blend").read_bytes()).hexdigest()
    norm_meta = compute_canonical_normalization(retopo.v)
    asset_manifest = {
        "schema": SCHEMA_BODY_ASSET,
        "case_id": cfg.case_id,
        "zero_master_reuse": True,
        "source_license": cfg.source_license,
        "source_object": sculpt.source_meta.get("object_name"),
        "material_track": cfg.material_track,
        "skinning_backend": cfg.skinning_backend,
        "ring_counts": cfg.ring_counts.to_dict(),
        "body_height_m": round(float(sculpt.body_height_m), 4),
        "canonical_frame": canonical_frame_dict(
            scale_m_per_unit=1.0, normalized_bounds=False, normalization=norm_meta
        ),
        "parts": ["Body"],
        "sockets": sockets_manifest,
        "textures": bake_rep["textures"],
        "engine_status": "pending",
        "verified_engine": None,
        "blend_sha256": blend_sha,
        "glb_sha256": glb_sha,
    }
    validate_body_asset_manifest(
        asset_manifest,
        strict_production_license=cfg.strict_production_license,
        geometry_aabb_m=extract_glb_world_aabb_m(out_dir / "body.glb"),
    )

    bindings_manifest = {
        "schema": SCHEMA_BODY_BINDINGS,
        "armature": "RIG_TotalBody",
        "bone_count": rig_rep["bone_count"],
        "neck_socket_bone": "neck_01",
        "material_track": cfg.material_track,
        "skinning": rig_rep["skinning"],
        "action": "ROM_StressTest",
        "frames": 65,
        "textures": bake_rep["textures"],
        "engine_status": "pending",
        "verified_engine": None,
    }

    report = {
        "schema": SCHEMA_BODY_REPORT,
        "case_id": cfg.case_id,
        "passed": all(gates.values()),
        "engine_status": "pending",
        "verified_engine": None,
        "gates": gates,
        "topology": topo,
        "surface": surf,
        "digits": dig,
        "uv": uv_stats,
        "bake": bake_rep,
        "rig": rig_rep,
        "source": sculpt.source_meta,
    }

    atomic_write_json(out_dir / "asset.json", asset_manifest)
    atomic_write_json(out_dir / "bindings.json", bindings_manifest)
    atomic_write_json(out_dir / "report.json", report)

    if cfg.verify_ue59 and report["passed"]:
        from total_body.ue59_verify_body import verify_body_or_character_in_ue59

        ue_rep = verify_body_or_character_in_ue59(
            out_dir,
            glb_name="body.glb",
            case_id=cfg.case_id,
            is_character=False,
            ue_root=cfg.ue_root,
        )
        report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
        report["ue59_verify"] = ue_rep
        report["passed"] = bool(report["passed"] and ue_rep.get("passed"))
        atomic_write_json(out_dir / "report.json", report)

    return report
