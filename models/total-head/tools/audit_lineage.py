"""Zero-leakage family lineage, license, master, and checkpoint audit for TotalHead M0 (T2)."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head.contracts import atomic_write_json, sha256_file  # noqa: E402

ALLOWED_LICENSES: Set[str] = {
    "CC0",
    "CC0-1.0",
    "CC-BY",
    "CC_BY",
    "CC-BY-4.0",
    "MIT",
    "APACHE-2.0",
    "BSD-2-CLAUSE",
    "BSD-3-CLAUSE",
}

EXCLUDED_WEIGHT_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("hunyuan3d", "Excluded: Tencent Hunyuan3D commercial license excludes South Korea / restricted territories."),
    ("rmbg-1.4", "Excluded: BRIA RMBG-1.4 weights carry non-commercial restriction without commercial agreement."),
)

TAINTED_CHECKPOINT_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("totalhead-lora-western", "Diagnostic only: fine-tuned on data/eval lora_train containing studio-sprite-fright (ellie-v1)."),
    ("uv-seam-gnn", "Diagnostic only: trained on uv_seam_corpus containing studio-sprite-fright calibration lineage."),
    ("part_seg_gnn", "Diagnostic only: Stage1B remesh route superseded by ADR-01 and trained prior to family split freeze."),
    ("feature_loop_gnn", "Diagnostic only: Stage1B remesh route superseded by ADR-01."),
)


def _normalize_id_token(raw: str) -> str:
    return raw.strip().lower().replace("\\", "/")


def _extract_vipe_key(sample_id: str) -> str | None:
    m = re.search(r"(vipe_\d+)", sample_id.lower())
    return m.group(1) if m else None


def build_forbidden_train_sets(snapshot: Dict[str, Any]) -> Tuple[Set[str], Set[str], Set[str]]:
    forbidden_ids: Set[str] = set()
    forbidden_families: Set[str] = {"studio-sprite-fright", "amarillo-blender-chan-original", "studio-rain", "studio-snow"}
    forbidden_shas: Set[str] = set()

    named = snapshot.get("named_no_train", {})
    for fam, members in named.get("calibration", {}).items():
        forbidden_families.add(_normalize_id_token(fam))
        for item in members:
            forbidden_ids.add(_normalize_id_token(item))
            forbidden_ids.add(_normalize_id_token(item.split("-")[0]))

    for item in named.get("external_evaluation", []):
        tok = _normalize_id_token(item)
        forbidden_ids.add(tok)
        if tok.startswith("heldout_"):
            forbidden_ids.add(tok.removeprefix("heldout_"))

    for item in named.get("observed_prompt_only", []):
        forbidden_ids.add(_normalize_id_token(item))
        if "tatsumaki" in item.lower():
            forbidden_ids.add("tatsumaki")
            forbidden_families.add("tatsumaki")

    paired_inv = snapshot.get("paired_native_inventory", {})
    for asset_id, info in paired_inv.items():
        aid = _normalize_id_token(asset_id)
        fam = _normalize_id_token(info.get("family", ""))
        sha = info.get("source_sha256")
        if aid in forbidden_ids or fam in forbidden_families or info.get("listed_split") == "heldout":
            forbidden_ids.add(aid)
            if fam:
                forbidden_families.add(fam)
            if sha:
                forbidden_shas.add(sha.lower())

    for row in snapshot.get("ar_v2_all_nontrain_topology_ids", []):
        forbidden_ids.add(_normalize_id_token(str(row)))

    for row in snapshot.get("declared_nontrain_rows", []):
        rid = _normalize_id_token(str(row.get("id", "")))
        if rid:
            forbidden_ids.add(rid)
            vk = _extract_vipe_key(rid)
            if vk:
                forbidden_ids.add(vk)

    return forbidden_ids, forbidden_families, forbidden_shas


def verify_snapshot_hashes(root: Path, snapshot: Dict[str, Any]) -> Dict[str, Any]:
    expected: Dict[str, str] = snapshot.get("manifest_sha256", {})
    results: Dict[str, Any] = {}
    drifted: List[str] = []
    for rel_path, exp_sha in sorted(expected.items()):
        fpath = root / rel_path
        if not fpath.exists():
            results[rel_path] = {"exists": False, "expected": exp_sha, "actual": None, "matches": False}
            drifted.append(rel_path)
            continue
        actual_sha = sha256_file(fpath)
        matches = actual_sha == exp_sha
        results[rel_path] = {"exists": True, "expected": exp_sha, "actual": actual_sha, "matches": matches}
        if not matches:
            drifted.append(rel_path)
    return {"all_match": len(drifted) == 0, "drifted_manifests": drifted, "manifests": results}


def audit_masters(root: Path, forbidden_ids: Set[str], forbidden_families: Set[str]) -> List[Dict[str, Any]]:
    import numpy as np

    master_meta = {
        "anime_akane.npz": {
            "family_id": "siroino-sotai",
            "aliases": ["cc0_akane_base", "cc0_akane_lod", "akane", "siroino-sotai"],
            "archetype": "anime_sheet",
            "license": "CC0-1.0",
            "upstream_status": "character-topo shortlist (full body inner torso triangulated; face mesh 3257Q + 267 shape keys in PC_akane.blend; head-only ZZZ master promotion pending user/artist confirmation)",
        },
        "vroid_cc0_base.npz": {
            "family_id": "vroid_cc0_base",
            "aliases": ["vroid_cc0_base"],
            "archetype": "anime_sheet",
            "license": "CC0-1.0",
            "upstream_status": "triangulated VRM export (3357 tris) with 6/10 zero expression channels; not an all-quad artist master",
        },
        "ict_globe.npz": {
            "family_id": "ict_facekit_base",
            "aliases": ["ict_facekit_base", "ict_lod_cage"],
            "archetype": "stylized_globe",
            "license": "MIT",
            "upstream_status": "high-density ICT-FaceKit cage (26384 faces); secondary stylized_globe archetype",
        },
    }
    arch_dir = root / "data" / "archetypes"
    records: List[Dict[str, Any]] = []
    for fname, meta in sorted(master_meta.items()):
        p = arch_dir / fname
        if not p.exists():
            records.append({"file": fname, "exists": False, **meta})
            continue
        with np.load(p, allow_pickle=False) as z:
            keys = sorted(z.files)
            verts = z["vertices"] if "vertices" in z else z.get("V0")
            faces = z["faces"] if "faces" in z else None
            uvs = None
            uv_key_found = None
            for cand_key in ("uv0", "uvs", "uv"):
                if cand_key in z:
                    uvs = z[cand_key]
                    uv_key_found = cand_key
                    break
            expr = z["expr_deltas"] if "expr_deltas" in z else z.get("delta0")
            parts = z["face_parts"] if "face_parts" in z else z.get("part_ids")
            uv_kind = "missing"
            if uvs is not None:
                if uvs.ndim == 3 and uvs.shape[1:] == (4, 2):
                    uv_kind = "corner_loop_uv"
                elif uvs.ndim == 2 and uvs.shape[1] == 2:
                    uv_kind = "vertex_uv_needs_blend_corner_upgrade"
                else:
                    uv_kind = f"other_{uvs.shape}"

            nonzero_channels: List[int] = []
            zero_channels: List[int] = []
            if expr is not None:
                for ch_idx in range(int(expr.shape[0])):
                    max_disp = float(np.max(np.abs(expr[ch_idx]))) if expr[ch_idx].size > 0 else 0.0
                    if max_disp > 1e-7:
                        nonzero_channels.append(ch_idx)
                    else:
                        zero_channels.append(ch_idx)

            skin_face_count = int(np.sum(parts == 0)) if (parts is not None and faces is not None and parts.shape[0] == faces.shape[0]) else None
            alias_tokens = {_normalize_id_token(a) for a in meta["aliases"]}
            historical_nontrain_hits = sorted(alias_tokens & forbidden_ids)
            leaked_calib_or_eval = meta["family_id"].lower() in forbidden_families
            blend_companion = p.with_suffix(".blend")
            records.append(
                {
                    "file": f"data/archetypes/{fname}",
                    "blend_source": f"data/archetypes/{blend_companion.name}" if blend_companion.exists() else None,
                    "sha256": sha256_file(p),
                    "family_id": meta["family_id"],
                    "aliases": meta["aliases"],
                    "archetype": meta["archetype"],
                    "license": meta["license"],
                    "license_approved": meta["license"].upper() in ALLOWED_LICENSES,
                    "upstream_status": meta["upstream_status"],
                    "calibration_or_heldout_eval_conflict": leaked_calib_or_eval,
                    "historical_ar_nontrain_overlap": historical_nontrain_hits,
                    "master_isolation_rule": (
                        "If used as deformable catalog master, exclude entire family_id from all generalization eval splits."
                        if historical_nontrain_hits
                        else "Clean"
                    ),
                    "keys": keys,
                    "uv_key": uv_key_found,
                    "num_vertices": int(verts.shape[0]) if verts is not None else None,
                    "num_faces": int(faces.shape[0]) if faces is not None else None,
                    "skin_face_count": skin_face_count,
                    "face_arity": int(faces.shape[1]) if faces is not None and faces.ndim == 2 else None,
                    "uv_representation": uv_kind,
                    "expr_channel_count": int(expr.shape[0]) if expr is not None else 0,
                    "nonzero_expr_channels": len(nonzero_channels),
                    "zero_expr_channel_indices": zero_channels,
                    "distinct_part_ids": sorted(int(x) for x in np.unique(parts)) if parts is not None else [],
                }
            )
    return records


def audit_checkpoints(root: Path) -> List[Dict[str, Any]]:
    runs_dir = root / "runs"
    ckpts: List[Dict[str, Any]] = []
    if not runs_dir.exists():
        return ckpts
    for ext in ("*.pt", "*.safetensors"):
        for p in sorted(runs_dir.rglob(ext)):
            rel = p.relative_to(root).as_posix()
            rel_low = rel.lower()
            if "_hf_dl/" in rel_low or "trainer_state.pt" in rel_low:
                continue
            status = "UNCLASSIFIED_EXPERIMENTAL"
            reason = "Prior experimental checkpoint; require lineage check before production promotion."
            for pat, msg in EXCLUDED_WEIGHT_PATTERNS:
                if pat in rel_low:
                    status = "QUARANTINED_LICENSE_EXCLUDED"
                    reason = msg
                    break
            if status == "UNCLASSIFIED_EXPERIMENTAL":
                for pat, msg in TAINTED_CHECKPOINT_PATTERNS:
                    if pat in rel_low:
                        status = "DIAGNOSTIC_ONLY_LINEAGE_TAINTED"
                        reason = msg
                        break
            if status == "UNCLASSIFIED_EXPERIMENTAL" and "partcrafter/image_encoder_dinov2" in rel_low:
                status = "APPROVED_FROZEN_BACKBONE"
                reason = "Frozen DINOv2 backbone weights (Apache-2.0)."
            elif status == "UNCLASSIFIED_EXPERIMENTAL" and "totalhead-base-v" in rel_low:
                status = "HISTORICAL_BASELINE_VERIFY_SPLIT"
                reason = "Trained on vipe + warped_anime + ict; check declared_nontrain_rows overlap before warm-starting."

            ckpts.append(
                {
                    "path": rel,
                    "size_bytes": p.stat().st_size,
                    "status": status,
                    "reason": reason,
                }
            )
    return ckpts


def build_clean_training_split(
    root: Path,
    forbidden_ids: Set[str],
    forbidden_families: Set[str],
    forbidden_shas: Set[str],
) -> Dict[str, Any]:
    entries: List[Dict[str, Any]] = []
    quarantined: List[Dict[str, Any]] = []

    vipe_manifest = root / "data" / "vipe" / "manifest.json"
    if vipe_manifest.exists():
        vipe_data = json.loads(vipe_manifest.read_text(encoding="utf-8"))
        for row in vipe_data.get("samples", []):
            sid = str(row["id"])
            sid_low = _normalize_id_token(sid)
            sha = str(row.get("sha256", "")).lower()
            lic = str(row.get("license", vipe_data.get("license", ""))).upper()
            family_id = f"vipe__{sid_low}"
            if lic not in ALLOWED_LICENSES:
                quarantined.append({"id": sid, "source": "vipe", "reason": f"disallowed_license:{lic}"})
                continue
            if sha and sha in forbidden_shas:
                quarantined.append({"id": sid, "source": "vipe", "reason": "forbidden_source_sha256"})
                continue
            is_nontrain = sid_low in forbidden_ids or row.get("split") != "train"
            assigned_split = "out_of_family_dev" if is_nontrain else "train"
            entries.append(
                {
                    "id": sid,
                    "family_id": family_id,
                    "source": "vipe",
                    "license": "CC-BY-4.0",
                    "archetype": row.get("archetype", "anime_sheet"),
                    "assigned_split": assigned_split,
                    "npz": row.get("npz"),
                    "renders": row.get("renders", []),
                    "is_synthetic_warp": False,
                }
            )

    warp_manifest = root / "data" / "warped_anime" / "manifest.json"
    if warp_manifest.exists():
        warp_data = json.loads(warp_manifest.read_text(encoding="utf-8"))
        for row in warp_data.get("samples", []):
            sid = str(row["id"])
            sid_low = _normalize_id_token(sid)
            is_nontrain = sid_low in forbidden_ids or row.get("split") != "train"
            # All Akane warps share family 'siroino-sotai': non-train rows are strictly in_family_dev, never out_of_family_dev.
            assigned_split = "in_family_dev" if is_nontrain else "train"
            entries.append(
                {
                    "id": sid,
                    "family_id": "siroino-sotai",
                    "source": "warped_anime",
                    "license": "CC0-1.0",
                    "archetype": "anime_sheet",
                    "assigned_split": assigned_split,
                    "npz": row.get("npz"),
                    "renders": row.get("renders", []),
                    "is_synthetic_warp": True,
                }
            )

    ict_manifest = root / "data" / "ict" / "manifest.json"
    if ict_manifest.exists():
        ict_data = json.loads(ict_manifest.read_text(encoding="utf-8"))
        for row in ict_data.get("samples", []):
            sid = str(row["id"])
            sid_low = _normalize_id_token(sid)
            is_nontrain = sid_low in forbidden_ids or row.get("split") != "train"
            assigned_split = "in_family_dev" if is_nontrain else "train"
            entries.append(
                {
                    "id": sid,
                    "family_id": "ict_facekit_base",
                    "source": "ict",
                    "license": "MIT",
                    "archetype": "stylized_globe",
                    "assigned_split": assigned_split,
                    "npz": row.get("npz"),
                    "renders": row.get("renders", []),
                    "is_synthetic_warp": True,
                }
            )

    pc_curated = root / "runs" / "partcrafter_dataset_v1" / "curated_families.json"
    pc_val_cfg = root / "runs" / "partcrafter_dataset_v1" / "val_configs.json"
    if pc_curated.exists():
        pc_val_keys: Set[str] = set()
        if pc_val_cfg.exists():
            val_items = json.loads(pc_val_cfg.read_text(encoding="utf-8"))
            for item in val_items:
                for field in ("key", "family", "id", "file_path", "surface_path"):
                    val_str = str(item.get(field, ""))
                    if "__" in val_str:
                        token = Path(val_str).stem if ("/" in val_str or "\\" in val_str) else val_str
                        pc_val_keys.add(_normalize_id_token(token.split("_view")[0]))
        curated_data = json.loads(pc_curated.read_text(encoding="utf-8"))
        for fam in curated_data.get("families", []):
            key = str(fam["key"])
            key_low = _normalize_id_token(key)
            uid_low = _normalize_id_token(str(fam.get("uid", "")))
            sha_low = str(fam.get("source_sha256", "")).lower()
            lic = str(fam.get("license", "")).upper()
            if lic not in ALLOWED_LICENSES:
                quarantined.append({"id": key, "source": "partcrafter_curated", "reason": f"disallowed_license:{lic}"})
                continue
            if uid_low in forbidden_ids or key_low in forbidden_ids or (sha_low and sha_low in forbidden_shas):
                quarantined.append({"id": key, "source": "partcrafter_curated", "reason": "forbidden_eval_lineage"})
                continue
            eye_style = fam.get("eye_style", "globe")
            archetype = "anime_sheet" if eye_style == "anime_sheet" else "stylized_globe"
            is_val = key_low in pc_val_keys or any(key_low in vk for vk in pc_val_keys)
            entries.append(
                {
                    "id": key,
                    "family_id": f"curated__{uid_low or key_low}",
                    "source": f"curated_{fam.get('source', 'cc')}",
                    "license": fam.get("license"),
                    "archetype": archetype,
                    "assigned_split": "out_of_family_dev" if is_val else "train",
                    "npz": fam.get("geom_npz"),
                    "slot_count": fam.get("slot_count"),
                    "slots": fam.get("slots", []),
                    "is_synthetic_warp": False,
                }
            )

    train_families = {e["family_id"] for e in entries if e["assigned_split"] == "train"}
    oof_dev_families = {e["family_id"] for e in entries if e["assigned_split"] == "out_of_family_dev"}
    leaked_oof = sorted(train_families & oof_dev_families)
    if leaked_oof:
        raise RuntimeError(f"Family leakage detected between train and out_of_family_dev: {leaked_oof}")

    leaked_forbidden = sorted((train_families | oof_dev_families) & forbidden_families)
    if leaked_forbidden:
        raise RuntimeError(f"Forbidden calibration/eval family leaked into active split: {leaked_forbidden}")

    counts_by_split_arch: Dict[str, Counter[str]] = defaultdict(Counter)
    unique_fams_by_split_arch: Dict[str, Set[str]] = defaultdict(set)
    for e in entries:
        sp = e["assigned_split"]
        ar = e["archetype"]
        counts_by_split_arch[sp][ar] += 1
        unique_fams_by_split_arch[f"{sp}:{ar}"].add(e["family_id"])

    summary = {
        "total_clean_entries": len(entries),
        "quarantined_count": len(quarantined),
        "zero_train_vs_oof_dev_family_overlap": len(leaked_oof) == 0,
        "zero_calibration_eval_family_overlap": len(leaked_forbidden) == 0,
        "sample_counts_by_split_and_archetype": {k: dict(v) for k, v in counts_by_split_arch.items()},
        "unique_family_counts": {k: len(v) for k, v in sorted(unique_fams_by_split_arch.items())},
    }
    return {"summary": summary, "quarantined": quarantined, "entries": entries}


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit TotalHead lineage, licenses, masters, and checkpoints.")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "runs" / "m0_lineage_audit",
        help="Output directory for audit_report.json and clean_training_manifest_v1.json",
    )
    args = parser.parse_args()

    snapshot_path = ROOT / "runs" / "evaluator_alignment_v1" / "split_snapshot.json"
    if not snapshot_path.exists():
        raise FileNotFoundError(f"Missing baseline split snapshot: {snapshot_path}")

    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    hash_check = verify_snapshot_hashes(ROOT, snapshot)
    forbidden_ids, forbidden_families, forbidden_shas = build_forbidden_train_sets(snapshot)
    masters = audit_masters(ROOT, forbidden_ids, forbidden_families)
    checkpoints = audit_checkpoints(ROOT)
    clean_split = build_clean_training_split(ROOT, forbidden_ids, forbidden_families, forbidden_shas)

    ckpt_status_counts = Counter(c["status"] for c in checkpoints)
    report = {
        "schema": "total.head.lineage_audit/1",
        "snapshot_source": snapshot_path.relative_to(ROOT).as_posix(),
        "snapshot_sha256": sha256_file(snapshot_path),
        "manifest_integrity": hash_check,
        "forbidden_counts": {
            "forbidden_ids": len(forbidden_ids),
            "forbidden_families": len(forbidden_families),
            "forbidden_source_sha256": len(forbidden_shas),
        },
        "masters_audit": masters,
        "checkpoint_status_counts": dict(ckpt_status_counts),
        "checkpoints_audit": checkpoints,
        "clean_split_summary": clean_split["summary"],
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    report_path = atomic_write_json(args.out_dir / "audit_report.json", report)
    split_path = atomic_write_json(args.out_dir / "clean_training_manifest_v1.json", clean_split)
    print(f"Wrote {report_path}")
    print(f"Wrote {split_path}")
    print(json.dumps(report["clean_split_summary"], indent=2))
    print("Master UV representations:", [(m["file"], m.get("uv_representation"), m.get("expr_channel_count")) for m in masters])
    print("Checkpoint status summary:", dict(ckpt_status_counts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
