"""Local RTX 5070 Ti (16 GB) zero-shot evaluation of Hunyuan3D-Part (P3-SAM + X-Part Light)."""

from __future__ import annotations

import copy
import gc
import json
import os
import sys
import time
import types
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
import trimesh


ROOT = Path(__file__).resolve().parents[1]
EVAL_ROOT = ROOT / "runs/c_raw_eval"
HY_REPO = EVAL_ROOT / "repos/Hunyuan3D-Part"
XPART_REPO = HY_REPO / "XPart"
P3SAM_REPO = HY_REPO / "P3-SAM"
WEIGHTS_ROOT = EVAL_ROOT / "weights"
SONATA_CACHE = WEIGHTS_ROOT / "sonata"

PALETTE_RGB: List[Tuple[int, int, int]] = [
    (82, 170, 220),
    (215, 91, 78),
    (45, 136, 117),
    (247, 172, 83),
    (189, 119, 149),
    (127, 171, 209),
    (243, 152, 101),
    (145, 204, 192),
    (150, 59, 121),
    (181, 206, 78),
    (200, 151, 54),
    (236, 110, 102),
    (160, 160, 220),
    (120, 210, 140),
    (238, 182, 212),
    (124, 121, 121),
]


def _pure_torch_fps(
    src: torch.Tensor,
    batch: Optional[torch.Tensor] = None,
    ratio: Optional[float] = 0.5,
    random_start: bool = True,
    batch_size: Optional[int] = None,
    ptr: Optional[Any] = None,
) -> torch.Tensor:
    if batch is None:
        batch = torch.zeros(src.shape[0], dtype=torch.long, device=src.device)
    r = 0.5 if ratio is None else float(ratio)
    out_indices: List[torch.Tensor] = []
    for b in torch.unique(batch, sorted=True):
        mask = torch.nonzero(batch == b, as_tuple=False).view(-1)
        pts = src[mask].float()
        n = pts.shape[0]
        k = max(1, min(n, int(round(n * r))))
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


def _install_shims() -> Dict[str, bool]:
    used = {"torch_cluster": False, "torch_scatter": False, "fpsample": False}

    try:
        import torch_cluster  # noqa: F401
    except ImportError:
        mod = types.ModuleType("torch_cluster")
        mod.fps = _pure_torch_fps  # type: ignore[attr-defined]
        sys.modules["torch_cluster"] = mod
        used["torch_cluster"] = True

    try:
        import torch_scatter  # noqa: F401
    except ImportError:
        mod = types.ModuleType("torch_scatter")

        def segment_csr(
            src: torch.Tensor,
            indptr: torch.Tensor,
            out: Optional[torch.Tensor] = None,
            reduce: str = "sum",
        ) -> torch.Tensor:
            if indptr.dim() != 1:
                raise ValueError(f"Expected 1D indptr, got {tuple(indptr.shape)}")
            m = int(indptr.numel()) - 1
            lengths = (indptr[1:] - indptr[:-1]).to(torch.long)
            out_shape = (m,) + tuple(src.shape[1:])
            if out is None:
                res = torch.zeros(out_shape, dtype=src.dtype, device=src.device)
            else:
                res = out
                res.zero_()

            total_len = int(lengths.sum().item())
            if m == 0 or src.shape[0] == 0 or total_len == 0:
                return res

            seg_ids = torch.repeat_interleave(
                torch.arange(m, device=src.device, dtype=torch.long),
                lengths,
            )
            src_slice = src[:total_len]
            if src_slice.dim() == 1:
                idx = seg_ids
                src_flat = src_slice
                res_flat = res
            else:
                src_flat = src_slice.reshape(total_len, -1)
                res_flat = res.reshape(m, -1)
                idx = seg_ids.unsqueeze(-1).expand(-1, src_flat.shape[1])

            reduce_map = {
                "sum": "sum",
                "add": "sum",
                "mean": "mean",
                "max": "amax",
                "min": "amin",
            }
            if reduce not in reduce_map:
                raise ValueError(f"Unsupported reduce={reduce!r}")
            res_flat.scatter_reduce_(
                0,
                idx,
                src_flat,
                reduce=reduce_map[reduce],
                include_self=False,
            )
            return res

        mod.segment_csr = segment_csr  # type: ignore[attr-defined]
        sys.modules["torch_scatter"] = mod
        used["torch_scatter"] = True

    try:
        import fpsample  # noqa: F401
    except ImportError:
        mod = types.ModuleType("fpsample")

        def fps_sampling(pc: np.ndarray, n_samples: int, start_idx: Optional[int] = None) -> np.ndarray:
            n = pc.shape[0]
            k = min(int(n_samples), n)
            if k <= 0:
                return np.zeros((0,), dtype=np.int64)
            dev = "cuda" if torch.cuda.is_available() else "cpu"
            pts = torch.as_tensor(pc, dtype=torch.float32, device=dev)
            selected = torch.empty(k, dtype=torch.long, device=dev)
            cur = 0 if start_idx is None else int(start_idx) % n
            selected[0] = cur
            dists = torch.sum((pts - pts[cur : cur + 1]) ** 2, dim=-1)
            for i in range(1, k):
                cur = int(torch.argmax(dists).item())
                selected[i] = cur
                d_new = torch.sum((pts - pts[cur : cur + 1]) ** 2, dim=-1)
                dists = torch.minimum(dists, d_new)
            return selected.cpu().numpy().astype(np.int64)

        mod.fps_sampling = fps_sampling  # type: ignore[attr-defined]
        sys.modules["fpsample"] = mod
        used["fpsample"] = True

    return used


def _verify_segment_csr_on_cuda() -> None:
    import torch_scatter

    src = torch.tensor(
        [[1.0, 2.0], [3.0, 4.0], [10.0, -2.0], [5.0, 6.0], [7.0, 8.0]],
        device="cuda",
        dtype=torch.float32,
    )
    indptr = torch.tensor([0, 2, 2, 4, 5], device="cuda", dtype=torch.long)
    s_sum = torch_scatter.segment_csr(src, indptr, reduce="sum").cpu()
    s_mean = torch_scatter.segment_csr(src, indptr, reduce="mean").cpu()
    s_max = torch_scatter.segment_csr(src, indptr, reduce="max").cpu()

    exp_sum = torch.tensor([[4.0, 6.0], [0.0, 0.0], [15.0, 4.0], [7.0, 8.0]])
    exp_mean = torch.tensor([[2.0, 3.0], [0.0, 0.0], [7.5, 2.0], [7.0, 8.0]])
    exp_max = torch.tensor([[3.0, 4.0], [0.0, 0.0], [10.0, 6.0], [7.0, 8.0]])
    assert torch.allclose(s_sum, exp_sum, atol=1e-5), f"sum mismatch: {s_sum} vs {exp_sum}"
    assert torch.allclose(s_mean, exp_mean, atol=1e-5), f"mean mismatch: {s_mean} vs {exp_mean}"
    assert torch.allclose(s_max, exp_max, atol=1e-5), f"max mismatch: {s_max} vs {exp_max}"
    print("[SelfTest] torch_scatter.segment_csr CUDA check PASSED", flush=True)


def _patch_sonata_download_root() -> None:
    import partgen.models as partgen_models_pkg
    import partgen.models.sonata as sonata_pkg
    import partgen.models.sonata.model as sonata_model
    import partgen.utils as partgen_utils_pkg
    import partgen.utils.misc as partgen_utils_misc

    # Ensure top-level `from models import sonata` and `from utils.misc import ...` (used by P3-SAM/model.py)
    # resolve to XPart/partgen instead of ComfyUI's top-level `utils` package.
    sys.modules["models"] = partgen_models_pkg
    sys.modules["models.sonata"] = sonata_pkg
    sys.modules["models.sonata.model"] = sonata_model
    sys.modules["utils"] = partgen_utils_pkg
    sys.modules["utils.misc"] = partgen_utils_misc

    sonata_cfg_path = str((XPART_REPO / "partgen/config/sonata.json").resolve())

    def config_only_load(
        name: str = "sonata",
        repo_id: str = "facebook/sonata",
        download_root: Optional[str] = None,
        custom_config: Optional[dict] = None,
        ckpt_only: bool = False,
    ):
        # All 453 Sonata weights live inside p3sam.safetensors, so construct directly from sonata.json
        # without touching /root/sonata or extra RAM/download overhead.
        print(f"[Sonata] Building PointTransformerV3 from {sonata_cfg_path} (weights from p3sam.safetensors)", flush=True)
        return sonata_model.load_by_config(sonata_cfg_path)

    sonata_model.load = config_only_load
    sonata_pkg.load = config_only_load


def _load_partformer_pipeline_low_ram(model_dir: Path):
    """Instantiate & load Hunyuan3D-Part components one-by-one in native BF16/F32 to stay well under 32 GB system RAM."""
    from easydict import EasyDict
    from safetensors.torch import load_file
    from partgen.partformer_pipeline import PartFormerPipeline
    from partgen.utils.misc import instantiate_from_config

    def _read_cfg(rel: str) -> EasyDict:
        return EasyDict(json.loads((model_dir / rel).read_text(encoding="utf-8")))

    model_cfg = _read_cfg("model/config.json")
    cond_cfg = _read_cfg("conditioner/config.json")
    vae_cfg = _read_cfg("shapevae/config.json")
    sched_cfg = _read_cfg("scheduler/config.json")
    p3sam_cfg = _read_cfg("p3sam/config.json")
    p3sam_cfg["params"]["ckpt_path"] = str((model_dir / "p3sam/p3sam.safetensors").resolve())

    # 1. P3-SAM (~430 MB F32)
    print("[Load 1/4] P3-SAM (AutoMask)...", flush=True)
    bbox_predictor = instantiate_from_config(p3sam_cfg)
    bbox_predictor.model.cpu()
    bbox_predictor.model_parallel = None
    gc.collect()

    # 2. ShapeVAE (~625 MB BF16)
    print("[Load 2/4] ShapeVAE (BF16)...", flush=True)
    prev_dtype = torch.get_default_dtype()
    torch.set_default_dtype(torch.bfloat16)
    try:
        vae = instantiate_from_config(vae_cfg)
    finally:
        torch.set_default_dtype(prev_dtype)
    vae_ckpt = load_file(str(model_dir / "shapevae/shapevae.safetensors"), device="cpu")
    vae.load_state_dict(vae_ckpt, assign=True)
    del vae_ckpt
    gc.collect()

    # 3. Conditioner (~1.67 GB BF16 + F32 Sonata)
    print("[Load 3/4] Conditioner (BF16 + F32 Sonata)...", flush=True)
    torch.set_default_dtype(torch.bfloat16)
    try:
        conditioner = instantiate_from_config(cond_cfg)
    finally:
        torch.set_default_dtype(prev_dtype)
    cond_ckpt = load_file(str(model_dir / "conditioner/conditioner.safetensors"), device="cpu")
    conditioner.load_state_dict(cond_ckpt, assign=True)
    del cond_ckpt
    gc.collect()

    # 4. PartFormer DiT (~6.3 GB BF16; instantiate in bfloat16 + assign=True to avoid 12.6 GB F32 peak)
    print("[Load 4/4] PartFormer DiT (BF16, assign=True)...", flush=True)
    torch.set_default_dtype(torch.bfloat16)
    try:
        model = instantiate_from_config(model_cfg)
    finally:
        torch.set_default_dtype(prev_dtype)
    model_ckpt = load_file(str(model_dir / "model/model.safetensors"), device="cpu")
    model.load_state_dict(model_ckpt, assign=True)
    del model_ckpt
    gc.collect()

    scheduler = instantiate_from_config(sched_cfg)
    return PartFormerPipeline(
        vae=vae,
        model=model,
        scheduler=scheduler,
        conditioner=conditioner,
        bbox_predictor=bbox_predictor,
        device="cpu",
        dtype=torch.bfloat16,
        verbose=True,
    )


def _patch_p3sam_chunked_get_mask(chunk_k: int = 8) -> None:
    """Chunk P3-SAM prompt inference along K (independent across prompts) so 100k pts fits comfortably in <2 GB VRAM."""
    import partgen.bbox_estimator.auto_mask_api as ama

    if getattr(ama, "_chunked_get_mask_installed", False):
        return
    orig_get_mask = ama.get_mask

    def chunked_get_mask(model, feats, points, point_prompt, iter=1):
        k = point_prompt.shape[0]
        if k <= chunk_k:
            res = orig_get_mask(model, feats, points, point_prompt, iter=iter)
            torch.cuda.empty_cache()
            return res
        m1s, m2s, m3s, ious = [], [], [], []
        for start in range(0, k, chunk_k):
            r1, r2, r3, ri = orig_get_mask(model, feats, points, point_prompt[start : start + chunk_k], iter=iter)
            m1s.append(r1)
            m2s.append(r2)
            m3s.append(r3)
            ious.append(ri)
            torch.cuda.empty_cache()
        return (
            np.concatenate(m1s, axis=1),
            np.concatenate(m2s, axis=1),
            np.concatenate(m3s, axis=1),
            np.concatenate(ious, axis=0),
        )

    ama.get_mask = chunked_get_mask
    ama._chunked_get_mask_installed = True


def _patch_chunked_nearest_matches(pipeline: Any) -> None:
    """Compute Conditioner features 1 part at a time and evaluate shared object features once to stay well under 16 GB VRAM."""
    cond_mod = pipeline.conditioner

    def memory_safe_forward(part_surface_inbbox: torch.Tensor, object_surface: torch.Tensor) -> Dict[str, torch.Tensor]:
        num_parts = part_surface_inbbox.shape[0]
        obj_single = object_surface[:1]
        context: Dict[str, torch.Tensor] = {}

        obj_cond_single = None
        global_pc_infos = None
        if cond_mod.use_obj:
            with torch.no_grad():
                obj_cond_single, global_pc_infos = cond_mod.obj_encoder.encode_shape(
                    obj_single, return_pc_info=True
                )

        point_feat = None
        if cond_mod.use_seg_feat:
            with torch.autocast(device_type="cuda", dtype=torch.float32):
                with torch.no_grad():
                    point = obj_single[..., :3].float()
                    normal = obj_single[..., 3:6].float()
                    point_feat = cond_mod.seg_feat_encoder(point, normal)  # [1, N, 512]

        if cond_mod.use_obj:
            if cond_mod.use_seg_feat and point_feat is not None:
                nearest_global = torch.argmin(
                    torch.cdist(global_pc_infos[0], obj_single[..., :3]), dim=-1
                )
                global_point_feats = point_feat.gather(
                    1, nearest_global.unsqueeze(-1).expand(-1, -1, point_feat.size(-1))
                )
                obj_cond_single = torch.concat([obj_cond_single, global_point_feats], dim=-1).to(
                    dtype=cond_mod.obj_out_proj.weight.dtype
                )
                if hasattr(cond_mod, "obj_out_proj"):
                    obj_cond_single = cond_mod.obj_out_proj(obj_cond_single)
            context["obj_cond"] = obj_cond_single.expand(num_parts, -1, -1).contiguous()

        if cond_mod.use_geo:
            geo_chunks: List[torch.Tensor] = []
            for idx in range(num_parts):
                p_slice = part_surface_inbbox[idx : idx + 1]
                geo_i, local_pc_infos = cond_mod.geo_encoder(
                    p_slice, obj_single, return_local_pc_info=True
                )
                if cond_mod.use_seg_feat and point_feat is not None:
                    nearest_local = torch.argmin(
                        torch.cdist(local_pc_infos[0], obj_single[..., :3]), dim=-1
                    )
                    local_point_feats = point_feat.gather(
                        1, nearest_local.unsqueeze(-1).expand(-1, -1, point_feat.size(-1))
                    )
                    geo_i = torch.concat([geo_i, local_point_feats], dim=-1).to(
                        dtype=cond_mod.geo_out_proj.weight.dtype
                    )
                    if hasattr(cond_mod, "geo_out_proj"):
                        geo_i = cond_mod.geo_out_proj(geo_i)
                geo_chunks.append(geo_i)
                torch.cuda.empty_cache()
            context["geo_cond"] = torch.cat(geo_chunks, dim=0)

        return context

    cond_mod.forward = memory_safe_forward


def _build_colored_p3sam_scene(mesh: trimesh.Trimesh, face_ids: np.ndarray, center: np.ndarray, scale: float) -> Tuple[trimesh.Scene, int]:
    scene = trimesh.Scene()
    unique_ids = sorted(int(x) for x in np.unique(face_ids))
    world_v = mesh.vertices * scale + center
    for i, uid in enumerate(unique_ids):
        mask = face_ids == uid
        f_sub = mesh.faces[mask]
        if len(f_sub) == 0:
            continue
        sub = trimesh.Trimesh(vertices=world_v.copy(), faces=f_sub.copy(), process=True)
        rgb = PALETTE_RGB[i % len(PALETTE_RGB)]
        rgba = np.array([rgb[0], rgb[1], rgb[2], 255], dtype=np.uint8)
        sub.visual = trimesh.visual.ColorVisuals(mesh=sub, face_colors=np.tile(rgba, (len(sub.faces), 1)))
        scene.add_geometry(sub, geom_name=f"p3sam_part_{uid}")
    return scene, len(unique_ids)


def _part_stats(mesh: trimesh.Trimesh, idx: int) -> Dict[str, Any]:
    bmin = mesh.bounds[0].astype(float).round(5).tolist()
    bmax = mesh.bounds[1].astype(float).round(5).tolist()
    ext = (mesh.bounds[1] - mesh.bounds[0]).astype(float).round(5).tolist()
    return {
        "part_index": idx,
        "verts": int(len(mesh.vertices)),
        "faces": int(len(mesh.faces)),
        "watertight": bool(mesh.is_watertight),
        "bbox_min": bmin,
        "bbox_max": bmax,
        "extents": ext,
    }


def _move_conditioner(cond: Any, device: str) -> None:
    if hasattr(cond, "geo_encoder"):
        cond.geo_encoder.to(device=device, dtype=torch.bfloat16)
    if hasattr(cond, "geo_out_proj"):
        cond.geo_out_proj.to(device=device, dtype=torch.bfloat16)
    if hasattr(cond, "obj_encoder"):
        cond.obj_encoder.to(device=device, dtype=torch.bfloat16)
    if hasattr(cond, "obj_out_proj"):
        cond.obj_out_proj.to(device=device, dtype=torch.bfloat16)
    if hasattr(cond, "seg_feat_encoder"):
        # Sonata uses spconv; keep float32 cleanly on device
        cond.seg_feat_encoder.to(device=device, dtype=torch.float32)
    if hasattr(cond, "seg_feat_outproj"):
        cond.seg_feat_outproj.to(device=device, dtype=torch.bfloat16)


def _run_case(
    case_name: str,
    mesh_path: Path,
    out_dir: Path,
    pipeline: Any,
    seed: int = 42,
    num_inference_steps: int = 50,
    num_chunks: int = 100000,
) -> Dict[str, Any]:
    from partgen.partformer_pipeline import retrieve_timesteps
    from partgen.utils.mesh_utils import SampleMesh, explode_mesh, load_surface_points, sample_bbox_points_from_trimesh

    out_dir.mkdir(parents=True, exist_ok=True)
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    t_total0 = time.perf_counter()

    raw_mesh = trimesh.load(str(mesh_path), force="mesh")
    norm_mesh, center, scale = pipeline.normalize_mesh(copy.deepcopy(raw_mesh))
    print(f"[{case_name}] normalized mesh center={center.round(4)} scale={scale:.4f} verts={len(norm_mesh.vertices)} faces={len(norm_mesh.faces)}", flush=True)

    # --- Stage A: P3-SAM ---
    t_a0 = time.perf_counter()
    print(f"[{case_name}] Starting P3-SAM (CUDA allocated={torch.cuda.memory_allocated()/1e9:.2f}GB)...", flush=True)
    pipeline.bbox_predictor.model.cuda()
    if pipeline.bbox_predictor.model_parallel is None:
        pipeline.bbox_predictor.model_parallel = torch.nn.DataParallel(pipeline.bbox_predictor.model)
    pipeline.bbox_predictor.model_parallel.cuda()
    clean_flag = True
    with torch.no_grad():
        aabb_np, face_ids, seg_mesh = pipeline.bbox_predictor.predict_aabb(
            copy.deepcopy(norm_mesh),
            post_process=True,
            show_info=True,
            clean_mesh_flag=clean_flag,
            seed=seed,
        )
    pipeline.bbox_predictor.model.cpu()
    pipeline.bbox_predictor.model_parallel = None
    gc.collect()
    torch.cuda.empty_cache()
    t_p3sam = time.perf_counter() - t_a0

    p3sam_scene, p3sam_num_parts = _build_colored_p3sam_scene(seg_mesh, face_ids, center, scale)
    p3sam_scene.export(out_dir / "p3sam_seg.glb")
    print(f"[{case_name}] P3-SAM done in {t_p3sam:.2f}s -> {p3sam_num_parts} regions, aabb={aabb_np.shape}", flush=True)

    # Prepare point clouds on CPU
    aabb = torch.from_numpy(aabb_np).float()
    obj_surface_raw = SampleMesh(norm_mesh.vertices, norm_mesh.faces, -1, seed=seed)
    rng = np.random.default_rng(seed=seed)
    obj_surface, _ = load_surface_points(
        rng,
        obj_surface_raw["random_surface"],
        obj_surface_raw["sharp_surface"],
        pc_size=81920,
        pc_sharpedge_size=0,
        return_sharpedge_label=True,
        return_normal=True,
    )
    obj_surface = obj_surface.unsqueeze(0)
    part_surface_inbbox, valid_parts_mask = sample_bbox_points_from_trimesh(
        norm_mesh, aabb, num_points=81920, seed=seed
    )
    aabb = aabb[valid_parts_mask].unsqueeze(0)
    part_surface_inbbox = part_surface_inbbox.unsqueeze(0)

    # Save world-space bbox visualization
    bbox_scene = trimesh.Scene()
    world_norm_mesh = copy.deepcopy(norm_mesh)
    world_norm_mesh.vertices = world_norm_mesh.vertices * scale + center
    bbox_scene.add_geometry(world_norm_mesh, geom_name="input_mesh")
    for b_idx, bbox in enumerate(aabb[0]):
        box = trimesh.path.creation.box_outline()
        box.vertices *= (bbox[1] - bbox[0]).float().cpu().numpy()
        box.vertices += (bbox[0] + bbox[1]).float().cpu().numpy() / 2.0
        box.vertices = box.vertices * scale + center
        bbox_scene.add_geometry(box, geom_name=f"bbox_{b_idx:02d}")
    bbox_scene.export(out_dir / "xpart_bbox.glb")

    # --- Stage B: Conditioner ---
    t_b0 = time.perf_counter()
    _move_conditioner(pipeline.conditioner, "cuda")
    pipeline.device = torch.device("cuda")
    pipeline.dtype = torch.bfloat16
    batch_size, num_parts, n_pts, dim = part_surface_inbbox.shape
    assert batch_size == 1
    obj_surface_gpu = obj_surface.to(device="cuda", dtype=torch.bfloat16)
    aabb_gpu = aabb.to(device="cuda", dtype=torch.bfloat16)
    part_surface_gpu = part_surface_inbbox.to(device="cuda", dtype=torch.bfloat16)

    with torch.no_grad():
        with torch.autocast("cuda", dtype=torch.bfloat16):
            cond = pipeline.encode_cond(
                part_surface_gpu.reshape(num_parts, n_pts, dim),
                obj_surface_gpu.expand(num_parts, -1, -1),
                do_classifier_free_guidance=False,
            )
    cond = {k: v.detach().to("cuda") for k, v in cond.items()}
    del obj_surface_gpu, part_surface_gpu
    _move_conditioner(pipeline.conditioner, "cpu")
    gc.collect()
    torch.cuda.empty_cache()
    t_cond = time.perf_counter() - t_b0
    print(f"[{case_name}] Conditioner done in {t_cond:.2f}s (num_parts={num_parts})", flush=True)

    # --- Stage C: PartFormerDiT Denoising ---
    t_c0 = time.perf_counter()
    pipeline.model.to(device="cuda", dtype=torch.bfloat16)
    generator = torch.Generator(device="cuda").manual_seed(seed)
    latent_shape = pipeline.vae.latent_shape
    num_tokens = torch.tensor(
        [pipeline.allocate_tokens(x, latent_shape[0]) for x in aabb_gpu],
        device="cuda",
    )
    latents = pipeline.prepare_latents(num_parts, latent_shape, torch.bfloat16, torch.device("cuda"), generator)
    sigmas = np.linspace(0.0, 1.0, num_inference_steps)
    timesteps, _ = retrieve_timesteps(pipeline.scheduler, num_inference_steps, torch.device("cuda"), sigmas=sigmas)

    with torch.no_grad():
        with torch.autocast("cuda", dtype=torch.bfloat16):
            for t in timesteps:
                timestep = t.expand(latents.shape[0]).to(latents.dtype) / pipeline.scheduler.config.num_train_timesteps
                noise_pred = pipeline.model(
                    latents,
                    timestep,
                    cond,
                    aabb=aabb_gpu,
                    num_tokens=num_tokens,
                    guidance_cond=None,
                )
                latents = pipeline.scheduler.step(noise_pred, t, latents).prev_sample

    pipeline.model.cpu()
    del cond, aabb_gpu, num_tokens
    gc.collect()
    torch.cuda.empty_cache()
    t_dit = time.perf_counter() - t_c0
    print(f"[{case_name}] DiT denoising done in {t_dit:.2f}s", flush=True)

    # --- Stage D: VAE Decoding (512 with 384 fallback if OOM) ---
    t_d0 = time.perf_counter()
    pipeline.vae.to(device="cuda", dtype=torch.bfloat16)
    used_resolution = 512
    exported_parts: List[trimesh.Trimesh] = []

    for oct_res in (512, 384):
        try:
            used_resolution = oct_res
            mc_level = -1.0 / oct_res
            exported_parts = []
            for i in range(num_parts):
                with torch.no_grad():
                    with torch.autocast("cuda", dtype=torch.bfloat16):
                        part_mesh = pipeline._export(
                            latents=latents[i : i + 1],
                            output_type="trimesh",
                            box_v=1.01,
                            mc_level=mc_level,
                            num_chunks=num_chunks,
                            octree_resolution=oct_res,
                            mc_algo="mc",
                            enable_pbar=False,
                        )[0]
                if part_mesh is not None and len(part_mesh.vertices) > 0 and len(part_mesh.faces) > 0:
                    part_mesh.vertices = part_mesh.vertices * scale + center
                    rgb = PALETTE_RGB[i % len(PALETTE_RGB)]
                    rgba = np.array([rgb[0], rgb[1], rgb[2], 255], dtype=np.uint8)
                    part_mesh.visual = trimesh.visual.ColorVisuals(
                        mesh=part_mesh, face_colors=np.tile(rgba, (len(part_mesh.faces), 1))
                    )
                    exported_parts.append(part_mesh)
            break
        except torch.cuda.OutOfMemoryError:
            print(f"[{case_name}] OOM at octree_resolution={oct_res}, retrying lower resolution...", flush=True)
            gc.collect()
            torch.cuda.empty_cache()
            if oct_res == 384:
                raise

    pipeline.vae.cpu()
    del latents
    gc.collect()
    torch.cuda.empty_cache()
    t_vae = time.perf_counter() - t_d0
    elapsed = time.perf_counter() - t_total0
    peak_vram_gb = torch.cuda.max_memory_allocated() / (1024 ** 3)

    xpart_scene = trimesh.Scene()
    part_stats_list: List[Dict[str, Any]] = []
    for i, pm in enumerate(exported_parts):
        pm.export(out_dir / f"part_{i:02d}.glb")
        xpart_scene.add_geometry(pm, geom_name=f"xpart_{i:02d}")
        part_stats_list.append(_part_stats(pm, i))

    xpart_scene.export(out_dir / "xpart_object.glb")
    if len(exported_parts) > 1:
        exploded = explode_mesh(copy.deepcopy(xpart_scene), explosion_scale=0.18 * scale)
        exploded.export(out_dir / "xpart_explode.glb")
    else:
        xpart_scene.export(out_dir / "xpart_explode.glb")

    metrics = {
        "case": case_name,
        "model": "Hunyuan3D-Part (P3-SAM + X-Part Light)",
        "mesh_path": str(mesh_path),
        "dtype": "bfloat16 (+sonata float32)",
        "seed": seed,
        "num_inference_steps": num_inference_steps,
        "octree_resolution": used_resolution,
        "p3sam_num_parts": int(p3sam_num_parts),
        "xpart_num_parts": len(exported_parts),
        "elapsed_sec": round(elapsed, 2),
        "stage_sec": {
            "p3sam": round(t_p3sam, 2),
            "conditioner": round(t_cond, 2),
            "dit": round(t_dit, 2),
            "vae": round(t_vae, 2),
        },
        "peak_vram_gb": round(peak_vram_gb, 3),
        "parts": part_stats_list,
    }
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(
        f"[{case_name}] DONE total={elapsed:.2f}s peak_vram={peak_vram_gb:.2f}GB p3sam={p3sam_num_parts} xpart={len(exported_parts)} res={used_resolution}",
        flush=True,
    )
    return metrics


def main() -> None:
    if not (WEIGHTS_ROOT / "Hunyuan3D-Part/model/model.safetensors").exists():
        raise FileNotFoundError(f"Missing Hunyuan3D-Part weights in {WEIGHTS_ROOT / 'Hunyuan3D-Part'}")
    if not XPART_REPO.exists() or not P3SAM_REPO.exists():
        raise FileNotFoundError("Missing Hunyuan3D-Part cloned repo")

    used_shims = _install_shims()
    print(f"[Hunyuan3D-Part] shims active: {used_shims}", flush=True)
    if used_shims["torch_scatter"]:
        _verify_segment_csr_on_cuda()

    # XPart and XPart/partgen MUST precede P3-SAM so `utils.misc` resolves to XPart/partgen/utils/misc.py
    sys.path.insert(0, str(XPART_REPO / "partgen"))
    sys.path.insert(0, str(XPART_REPO))
    sys.path.append(str(P3SAM_REPO))
    os.environ["HY3DGEN_MODELS"] = str(WEIGHTS_ROOT)

    _patch_sonata_download_root()
    print("[Hunyuan3D-Part] Loading PartFormerPipeline (low-RAM sequential loader)...", flush=True)
    pipeline = _load_partformer_pipeline_low_ram(WEIGHTS_ROOT / "Hunyuan3D-Part")
    _patch_p3sam_chunked_get_mask(chunk_k=2)
    _patch_chunked_nearest_matches(pipeline)
    torch.cuda.empty_cache()

    cases = [
        (
            "hunyuan_hi3d",
            ROOT / "runs/tatsumaki_e2e/stage1_hi3d/tatsumaki_hi3d_00001_.glb",
            EVAL_ROOT / "outputs/hunyuan_hi3d",
        ),
        (
            "hunyuan_trellis",
            EVAL_ROOT / "outputs/hunyuan_trellis/input_trellis_yup.glb",
            EVAL_ROOT / "outputs/hunyuan_trellis",
        ),
    ]

    all_metrics = []
    for case_name, mesh_p, out_dir in cases:
        if not mesh_p.exists():
            raise FileNotFoundError(f"Missing input mesh: {mesh_p}")
        metrics_file = out_dir / "metrics.json"
        if metrics_file.exists():
            print(f"[{case_name}] Reusing completed result in {metrics_file}", flush=True)
            all_metrics.append(json.loads(metrics_file.read_text(encoding="utf-8")))
            continue
        all_metrics.append(_run_case(case_name, mesh_p, out_dir, pipeline))

    print(json.dumps({"hunyuan_part_summary": all_metrics}, indent=2), flush=True)


if __name__ == "__main__":
    main()
