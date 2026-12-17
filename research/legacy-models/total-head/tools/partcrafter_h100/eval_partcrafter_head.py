"""Fixed 5-slot Stage-1 inference & craw.stage1.v1 contract emitter for TotalHead PartCrafter.

Exports present semantic slot meshes (part_00.glb .. part_04.glb) in shared glTF Y-up meters
without Hungarian permutation or per-part re-centering (policy=fixed_no_fit), and validates the
generated stage1_result.json strictly against runs/evaluator_alignment_v1/stage1_result.schema.json.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from slot_patch import install_torch_cluster_fps_shim, patch_partcrafter_slot_embedding

install_torch_cluster_fps_shim()

import jsonschema
import numpy as np
import torch
import trimesh
from peft import PeftModel
from PIL import Image
from transformers import AutoModelForImageSegmentation

SLOT_SPECS: List[Tuple[int, str, str]] = [
    (0, "Skin", "part_00.glb"),
    (1, "Eye_L", "part_01.glb"),
    (2, "Eye_R", "part_02.glb"),
    (3, "Eyebrow_Eyelash", "part_03.glb"),
    (4, "Oral", "part_04.glb"),
]

# Color coding purely for human-inspection merged object.glb
SLOT_COLORS = [
    (222, 194, 176),  # 0 Skin
    (52, 128, 235),   # 1 Eye_L
    (38, 199, 224),   # 2 Eye_R
    (217, 148, 38),   # 3 Eyebrow_Eyelash
    (209, 61, 61),    # 4 Oral
]


def _is_valid_mesh(mesh: Any) -> bool:
    if mesh is None or not isinstance(mesh, trimesh.Trimesh):
        return False
    if len(mesh.vertices) < 4 or len(mesh.faces) < 4:
        return False
    ext = mesh.bounds[1] - mesh.bounds[0]
    return bool(np.all(np.isfinite(mesh.vertices)) and np.max(ext) > 1e-6)


def _mesh_hygiene(mesh: trimesh.Trimesh) -> Tuple[int, int, int]:
    """Return (triangles, nonmanifold_edges, degenerate_faces)."""
    tris = int(len(mesh.faces))
    edges = np.sort(mesh.edges_sorted, axis=1)
    _, counts = np.unique(edges, axis=0, return_counts=True)
    nm_edges = int(np.sum(counts > 2))
    v = mesh.vertices
    f = mesh.faces
    cross = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    areas = 0.5 * np.linalg.norm(cross, axis=1)
    degen = int(np.sum((~np.isfinite(areas)) | (areas <= 0.0)))
    return tris, nm_edges, degen


def _load_pipeline(
    pretrained_dir: Path,
    partcrafter_repo: Path,
    lora_dir: Optional[Path],
    transformer_dir: Optional[Path],
    dtype: torch.dtype,
    device: str,
):
    repo_str = str(partcrafter_repo.resolve())
    if repo_str not in sys.path:
        sys.path.insert(0, repo_str)

    from src.models.transformers import PartCrafterDiTModel
    from src.pipelines.pipeline_partcrafter import PartCrafterPipeline

    pipe = PartCrafterPipeline.from_pretrained(str(pretrained_dir), torch_dtype=dtype)
    if transformer_dir is not None:
        pipe.transformer = PartCrafterDiTModel.from_pretrained(
            str(transformer_dir), torch_dtype=dtype
        )
    elif lora_dir is not None:
        pipe.transformer = PeftModel.from_pretrained(pipe.transformer, str(lora_dir))

    patch_partcrafter_slot_embedding(pipe.transformer)
    pipe = pipe.to(device, dtype)
    pipe.transformer.eval()
    return pipe


def run_eval_case(
    pipe: Any,
    partcrafter_repo: Path,
    image_path: Path,
    out_dir: Path,
    schema_path: Path,
    sample_id: str,
    family_id: str,
    split: str,
    checkpoint_id: str,
    reference_id: Optional[str] = None,
    source_sha256: Optional[str] = None,
    center_m: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    scale_m: float = 0.125,
    d_m: Optional[float] = None,
    expected_slots: Optional[List[int]] = None,
    rmbg_net: Any = None,
    seed: int = 42,
    num_tokens: int = 1024,
    num_inference_steps: int = 50,
    guidance_scale: float = 7.0,
    device: str = "cuda",
) -> Dict[str, Any]:
    repo_str = str(partcrafter_repo.resolve())
    if repo_str not in sys.path:
        sys.path.insert(0, repo_str)

    from src.utils.data_utils import get_colored_mesh_composition
    from src.utils.image_utils import prepare_image

    out_dir.mkdir(parents=True, exist_ok=True)
    if rmbg_net is not None:
        img_pil = prepare_image(str(image_path), bg_color=np.array([1.0, 1.0, 1.0]), rmbg_net=rmbg_net, device=device)
    else:
        img_pil = Image.open(image_path).convert("RGB").resize((512, 512), Image.BICUBIC)
    img_pil.save(out_dir / "input_512.png")

    slot_ids = torch.tensor([0, 1, 2, 3, 4], dtype=torch.long, device=device)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)

    with torch.no_grad():
        outputs = pipe(
            image=[img_pil] * 5,
            attention_kwargs={"num_parts": 5, "slot_ids": slot_ids},
            num_tokens=num_tokens,
            generator=torch.Generator(device=device).manual_seed(seed),
            num_inference_steps=num_inference_steps,
            guidance_scale=guidance_scale,
            max_num_expanded_coords=int(1e9),
            use_flash_decoder=False,
        ).meshes

    c_vec = np.asarray(center_m, dtype=np.float64)
    req_slots = set(int(s) for s in expected_slots) if expected_slots is not None else {0, 1, 2}
    parts_json: List[Dict[str, Any]] = []
    valid_meshes: List[trimesh.Trimesh] = []
    valid_colors: List[Tuple[int, int, int]] = []

    for slot, slot_name, rel_glb in SLOT_SPECS:
        mesh = outputs[slot] if slot < len(outputs) else None
        glb_path = out_dir / rel_glb
        if _is_valid_mesh(mesh):
            # Shared glTF Y-up meters mapping (fixed_no_fit: no per-part re-centering)
            m_m = mesh.copy()
            m_m.vertices = (m_m.vertices.astype(np.float64) * float(scale_m) + c_vec[None, :])
            m_m.export(glb_path)
            tris, nm_e, degen_f = _mesh_hygiene(m_m)
            if nm_e > 0 or degen_f > 0:
                status = "fail"
                reasons = []
                if nm_e > 0:
                    reasons.append(f"nonmanifold_edges:{nm_e}")
                if degen_f > 0:
                    reasons.append(f"degenerate_faces:{degen_f}")
                reasons.append("unmeasured_gt_checks_null")
            else:
                status = "unscored"
                reasons = ["export_only_diagnostic_awaiting_gt_eval"]
            parts_json.append({
                "slot": slot,
                "name": slot_name,
                "path": rel_glb,
                "present": True,
                "triangles": tris,
                "surface_p95_over_D": None,
                "nonmanifold_edges": nm_e,
                "unexpected_boundary_loops": None,
                "degenerate_faces": degen_f,
                "status": status,
                "reasons": reasons,
            })
            valid_meshes.append(m_m)
            valid_colors.append(SLOT_COLORS[slot])
        else:
            if glb_path.exists():
                glb_path.unlink()
            is_req = slot in req_slots
            status = "fail" if is_req else "unscored"
            reason = "missing_expected_reference_slot_mesh" if is_req else "optional_slot_empty"
            parts_json.append({
                "slot": slot,
                "name": slot_name,
                "path": rel_glb,
                "present": False,
                "triangles": 0,
                "surface_p95_over_D": None,
                "nonmanifold_edges": None,
                "unexpected_boundary_loops": None,
                "degenerate_faces": None,
                "status": status,
                "reasons": [reason],
            })

    if valid_meshes:
        merged = get_colored_mesh_composition(valid_meshes, is_random=False, RGB=valid_colors)
        merged.export(out_dir / "object.glb")

    # fail > unscored > pass across part statuses and unmeasured case-level gates (views=[], rear_cranium, hair_contamination)
    all_statuses = [p["status"] for p in parts_json] + ["unscored", "unscored", "unscored"]
    if any(s == "fail" for s in all_statuses):
        case_status = "fail"
    elif any(s == "unscored" for s in all_statuses):
        case_status = "unscored"
    else:
        case_status = "pass"

    case_reasons: List[str] = []
    for p in parts_json:
        if p["status"] == "fail":
            case_reasons.append(f"part_fail:{p['name']}")
    if not case_reasons:
        case_reasons.append("stage1_exported_awaiting_evaluator_t1_scoring")
    case_reasons.append("export_only_diagnostic_views_unscored")
    if d_m is None:
        case_reasons.append("nominal_scale_uncalibrated_D_m_null")

    result: Dict[str, Any] = {
        "schema_version": "craw.stage1.v1",
        "sample_id": sample_id,
        "family_id": family_id,
        "split": split,
        "reference_id": reference_id,
        "source_sha256": source_sha256 if source_sha256 else None,
        "seed": int(seed),
        "checkpoint_id": checkpoint_id,
        "alignment_policy": "fixed_no_fit",
        "glb_frame": "gltf_y_up_m",
        "eval_frame": "blender_m_Zup_minusYfront_plusXleft",
        "center_m": [float(x) for x in c_vec],
        "scale_m": float(scale_m),
        "D_m": float(d_m) if d_m is not None else None,
        "parts": parts_json,
        "views": [],
        "unexpected_intersections": None,
        "rear_cranium": "unscored",
        "hair_contamination": "unscored",
        "case_status": case_status,
        "reasons": case_reasons,
    }

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    jsonschema.validate(instance=result, schema=schema)
    (out_dir / "stage1_result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", type=Path, required=True)
    ap.add_argument("--out_dir", type=Path, required=True)
    ap.add_argument("--pretrained_dir", type=Path, required=True)
    ap.add_argument("--partcrafter_repo", type=Path, required=True)
    ap.add_argument("--schema_path", type=Path, default=Path(__file__).resolve().parents[2] / "runs/evaluator_alignment_v1/stage1_result.schema.json")
    ap.add_argument("--lora_dir", type=Path, default=None)
    ap.add_argument("--transformer_dir", type=Path, default=None)
    ap.add_argument("--rmbg_dir", type=Path, default=None)
    ap.add_argument("--skip_rmbg", action="store_true")
    ap.add_argument("--sample_id", type=str, required=True)
    ap.add_argument("--family_id", type=str, required=True)
    ap.add_argument("--split", type=str, default="dev", choices=["calibration", "dev", "test", "diagnostic"])
    ap.add_argument("--checkpoint_id", type=str, default="base")
    ap.add_argument("--reference_id", type=str, default=None)
    ap.add_argument("--source_sha256", type=str, default=None)
    ap.add_argument("--center_m", type=str, default="0.0,0.0,0.0")
    ap.add_argument("--scale_m", type=float, default=0.125)
    ap.add_argument("--d_m", type=float, default=None)
    ap.add_argument("--expected_slots", type=str, default=None)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--num_tokens", type=int, default=1024)
    ap.add_argument("--num_inference_steps", type=int, default=50)
    ap.add_argument("--guidance_scale", type=float, default=7.0)
    ap.add_argument("--dtype", type=str, default="fp16", choices=["fp16", "bf16"])
    args = ap.parse_args()

    dtype = torch.bfloat16 if args.dtype == "bf16" else torch.float16
    center_vals = tuple(float(x) for x in args.center_m.split(","))
    if len(center_vals) != 3:
        raise ValueError("--center_m must be 3 comma-separated floats")

    rmbg_net = None
    if not args.skip_rmbg and args.rmbg_dir is not None and args.rmbg_dir.exists():
        rmbg_net = AutoModelForImageSegmentation.from_pretrained(str(args.rmbg_dir), trust_remote_code=True)
        rmbg_net.to("cuda").eval()

    pipe = _load_pipeline(
        pretrained_dir=args.pretrained_dir,
        partcrafter_repo=args.partcrafter_repo,
        lora_dir=args.lora_dir,
        transformer_dir=args.transformer_dir,
        dtype=dtype,
        device="cuda",
    )

    expected_slots = (
        [int(s.strip()) for s in args.expected_slots.split(",") if s.strip()]
        if args.expected_slots
        else None
    )

    res = run_eval_case(
        pipe=pipe,
        partcrafter_repo=args.partcrafter_repo,
        image_path=args.image,
        out_dir=args.out_dir,
        schema_path=args.schema_path,
        sample_id=args.sample_id,
        family_id=args.family_id,
        split=args.split,
        checkpoint_id=args.checkpoint_id,
        reference_id=args.reference_id,
        source_sha256=args.source_sha256,
        center_m=(center_vals[0], center_vals[1], center_vals[2]),
        scale_m=args.scale_m,
        d_m=args.d_m,
        expected_slots=expected_slots,
        rmbg_net=rmbg_net,
        seed=args.seed,
        num_tokens=args.num_tokens,
        num_inference_steps=args.num_inference_steps,
        guidance_scale=args.guidance_scale,
    )
    present_slots = [p["slot"] for p in res["parts"] if p["present"]]
    print(f"Exported & schema-validated {args.out_dir / 'stage1_result.json'} | present_slots={present_slots}")


if __name__ == "__main__":
    main()
