"""Local RTX 5070 Ti (16 GB) zero-shot evaluation of PartCrafter on Tatsumaki inputs."""

from __future__ import annotations

import gc
import json
import sys
import time
import types
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
import trimesh
from accelerate.utils import set_seed
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
EVAL_ROOT = ROOT / "runs/c_raw_eval"
PARTCRAFTER_REPO = EVAL_ROOT / "repos/PartCrafter"
PARTCRAFTER_WEIGHTS = EVAL_ROOT / "weights/PartCrafter"
RMBG_WEIGHTS = EVAL_ROOT / "weights/RMBG-1.4"


def _ensure_torch_cluster_shim() -> bool:
    """Register a pure-PyTorch `torch_cluster.fps` shim if the native wheel is absent."""
    try:
        import torch_cluster  # noqa: F401
        return False
    except ImportError:
        pass

    mod = types.ModuleType("torch_cluster")

    def fps(
        src: torch.Tensor,
        batch: Optional[torch.Tensor] = None,
        ratio: float = 0.5,
        random_start: bool = True,
    ) -> torch.Tensor:
        if batch is None:
            batch = torch.zeros(src.shape[0], dtype=torch.long, device=src.device)
        out_indices: List[torch.Tensor] = []
        unique_batches = torch.unique(batch, sorted=True)
        for b in unique_batches:
            mask = torch.nonzero(batch == b, as_tuple=False).view(-1)
            pts = src[mask].float()
            n = pts.shape[0]
            k = max(1, min(n, int(round(n * float(ratio)))))
            start = int(torch.randint(0, n, (1,), device=src.device).item()) if random_start else 0
            selected = torch.empty(k, dtype=torch.long, device=src.device)
            selected[0] = start
            dists = torch.sum((pts - pts[start : start + 1]) ** 2, dim=-1)
            for i in range(1, k):
                idx = int(torch.argmax(dists).item())
                selected[i] = idx
                d_new = torch.sum((pts - pts[idx : idx + 1]) ** 2, dim=-1)
                dists = torch.minimum(dists, d_new)
            out_indices.append(mask[selected])
        return torch.cat(out_indices, dim=0)

    mod.fps = fps  # type: ignore[attr-defined]
    sys.modules["torch_cluster"] = mod
    return True


def _is_valid_mesh(mesh: Optional[trimesh.Trimesh]) -> bool:
    if mesh is None or not isinstance(mesh, trimesh.Trimesh):
        return False
    if len(mesh.vertices) == 0 or len(mesh.faces) == 0:
        return False
    if not np.isfinite(mesh.vertices).all():
        return False
    return True


def _mesh_stats(mesh: Optional[trimesh.Trimesh], idx: int) -> Dict[str, Any]:
    if not _is_valid_mesh(mesh):
        return {
            "part_index": idx,
            "valid": False,
            "verts": 0,
            "faces": 0,
            "watertight": False,
            "bbox_min": None,
            "bbox_max": None,
            "extents": None,
        }
    assert mesh is not None
    bmin = mesh.bounds[0].astype(float).round(5).tolist()
    bmax = mesh.bounds[1].astype(float).round(5).tolist()
    ext = (mesh.bounds[1] - mesh.bounds[0]).astype(float).round(5).tolist()
    return {
        "part_index": idx,
        "valid": True,
        "verts": int(len(mesh.vertices)),
        "faces": int(len(mesh.faces)),
        "watertight": bool(mesh.is_watertight),
        "bbox_min": bmin,
        "bbox_max": bmax,
        "extents": ext,
    }


def _load_pipeline_with_compat(weights_dir: Path, device: str, dtype: torch.dtype):
    from diffusers import __version__ as diffusers_ver
    from transformers import __version__ as transformers_ver
    from src.pipelines.pipeline_partcrafter import PartCrafterPipeline

    print(f"[PartCrafter] diffusers={diffusers_ver}, transformers={transformers_ver}, dtype={dtype}", flush=True)
    try:
        pipe = PartCrafterPipeline.from_pretrained(str(weights_dir), torch_dtype=dtype)
    except TypeError:
        pipe = PartCrafterPipeline.from_pretrained(str(weights_dir))
    pipe = pipe.to(device, dtype)
    return pipe


def _run_single_case(
    case_name: str,
    image_path: Path,
    num_parts: int,
    out_dir: Path,
    rmbg_net: Any,
    seed: int = 42,
    num_tokens: int = 1024,
    num_inference_steps: int = 50,
    guidance_scale: float = 7.0,
) -> Dict[str, Any]:
    from src.utils.data_utils import RGB, get_colored_mesh_composition
    from src.utils.image_utils import prepare_image

    out_dir.mkdir(parents=True, exist_ok=True)
    img_pil = prepare_image(str(image_path), bg_color=np.array([1.0, 1.0, 1.0]), rmbg_net=rmbg_net, device="cuda")
    rmbg_out_path = out_dir / "rmbg_input.png"
    img_pil.save(rmbg_out_path)

    last_err: Optional[str] = None
    for dtype_name, dtype in [("float16", torch.float16), ("bfloat16", torch.bfloat16)]:
        pipe = None
        try:
            torch.cuda.empty_cache()
            torch.cuda.reset_peak_memory_stats()
            pipe = _load_pipeline_with_compat(PARTCRAFTER_WEIGHTS, device="cuda", dtype=dtype)
            set_seed(seed)
            t0 = time.perf_counter()
            with torch.no_grad():
                outputs = pipe(
                    image=[img_pil] * num_parts,
                    attention_kwargs={"num_parts": num_parts},
                    num_tokens=num_tokens,
                    generator=torch.Generator(device="cuda").manual_seed(seed),
                    num_inference_steps=num_inference_steps,
                    guidance_scale=guidance_scale,
                    max_num_expanded_coords=int(1e9),
                    use_flash_decoder=False,
                ).meshes
            torch.cuda.synchronize()
            elapsed = time.perf_counter() - t0
            peak_vram_gb = torch.cuda.max_memory_allocated() / (1024 ** 3)

            valid_count = sum(1 for m in outputs if _is_valid_mesh(m))
            print(
                f"[{case_name}] dtype={dtype_name} elapsed={elapsed:.2f}s peak_vram={peak_vram_gb:.2f}GB valid={valid_count}/{num_parts}",
                flush=True,
            )
            if valid_count == 0 and dtype_name == "float16":
                print(f"[{case_name}] float16 produced 0 valid parts; retrying in bfloat16...", flush=True)
                continue

            part_stats: List[Dict[str, Any]] = []
            valid_meshes: List[trimesh.Trimesh] = []
            for i, mesh in enumerate(outputs):
                stats = _mesh_stats(mesh, i)
                part_stats.append(stats)
                part_path = out_dir / f"part_{i:02d}.glb"
                if _is_valid_mesh(mesh):
                    assert mesh is not None
                    mesh.export(part_path)
                    valid_meshes.append(mesh)
                else:
                    # Export an explicit empty/placeholder note only via stats; skip degenerate geometry export
                    print(f"  [WARN] part {i} invalid/empty", flush=True)

            if valid_meshes:
                merged = get_colored_mesh_composition(valid_meshes, is_random=False, RGB=RGB)
                merged.export(out_dir / "object.glb")

            metrics = {
                "case": case_name,
                "model": "PartCrafter",
                "image_path": str(image_path),
                "rmbg_input_path": str(rmbg_out_path),
                "dtype": dtype_name,
                "seed": seed,
                "num_tokens": num_tokens,
                "num_inference_steps": num_inference_steps,
                "guidance_scale": guidance_scale,
                "num_requested_parts": num_parts,
                "num_nonempty_parts": valid_count,
                "elapsed_sec": round(elapsed, 2),
                "peak_vram_gb": round(peak_vram_gb, 3),
                "parts": part_stats,
            }
            (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
            return metrics
        except Exception as exc:
            last_err = repr(exc)
            print(f"[{case_name}] dtype={dtype_name} failed: {exc}", flush=True)
        finally:
            if pipe is not None:
                del pipe
            gc.collect()
            torch.cuda.empty_cache()

    raise RuntimeError(f"PartCrafter failed on {case_name}: {last_err}")


def main() -> None:
    if not PARTCRAFTER_REPO.exists():
        raise FileNotFoundError(f"Missing PartCrafter repo: {PARTCRAFTER_REPO}")
    if not (PARTCRAFTER_WEIGHTS / "transformer/diffusion_pytorch_model.safetensors").exists():
        raise FileNotFoundError(f"Missing PartCrafter weights in: {PARTCRAFTER_WEIGHTS}")
    if not (RMBG_WEIGHTS / "model.safetensors").exists():
        raise FileNotFoundError(f"Missing RMBG-1.4 weights in: {RMBG_WEIGHTS}")

    used_shim = _ensure_torch_cluster_shim()
    print(f"[PartCrafter] torch_cluster shim active: {used_shim}", flush=True)

    sys.path.insert(0, str(PARTCRAFTER_REPO))
    from src.models.briarmbg import BriaRMBG

    rmbg_net = BriaRMBG.from_pretrained(str(RMBG_WEIGHTS)).to("cuda")
    rmbg_net.eval()

    cases: List[Tuple[str, Path, int, Path]] = [
        (
            "partcrafter_bald",
            ROOT / "runs/tatsumaki_e2e/input/tatsumaki_bald_head_front.png",
            5,
            EVAL_ROOT / "outputs/partcrafter_bald",
        ),
        (
            "partcrafter_concept",
            ROOT / "runs/tatsumaki_e2e/input/tatsumaki_concept_front.png",
            6,
            EVAL_ROOT / "outputs/partcrafter_concept",
        ),
    ]

    all_metrics = []
    try:
        for case_name, img_p, n_parts, out_dir in cases:
            if not img_p.exists():
                raise FileNotFoundError(f"Missing input image: {img_p}")
            res = _run_single_case(case_name, img_p, n_parts, out_dir, rmbg_net)
            all_metrics.append(res)
    finally:
        del rmbg_net
        gc.collect()
        torch.cuda.empty_cache()

    print(json.dumps({"partcrafter_summary": all_metrics}, indent=2), flush=True)


if __name__ == "__main__":
    main()
