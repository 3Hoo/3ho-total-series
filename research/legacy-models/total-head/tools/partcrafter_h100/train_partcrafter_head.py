"""Train TotalHead Stage-1 fixed-slot PartCrafter (LoRA or Full DiT fine-tuning) on H100 / local RTX."""

from __future__ import annotations

import argparse
import gc
import json
import math
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from slot_patch import install_torch_cluster_fps_shim, patch_partcrafter_slot_embedding

install_torch_cluster_fps_shim()

import numpy as np
import torch
import torch.nn.functional as tF
from diffusers.optimization import get_cosine_schedule_with_warmup
from diffusers.training_utils import (
    compute_density_for_timestep_sampling,
    compute_loss_weighting_for_sd3,
)
from omegaconf import OmegaConf
from peft import LoraConfig, PeftModel, get_peft_model
from PIL import Image, ImageOps
from torch.utils.data import DataLoader
from transformers import BitImageProcessor, Dinov2Model

from head_dataset import TotalHeadPartDataset, collate_totalhead_parts


def _get_sigmas(noise_scheduler: Any, timesteps: torch.Tensor, n_dim: int, device: torch.device, dtype: torch.dtype):
    sigmas = noise_scheduler.sigmas.to(device=device, dtype=dtype)
    schedule_timesteps = noise_scheduler.timesteps.to(device)
    step_indices = [(schedule_timesteps == t).nonzero()[0].item() for t in timesteps]
    sigma = sigmas[step_indices].flatten()
    while len(sigma.shape) < n_dim:
        sigma = sigma.unsqueeze(-1)
    return sigma


def _latest_checkpoint(out_dir: Path) -> Path | None:
    ckpts = sorted(out_dir.glob("ckpt_*"))
    return ckpts[-1] if ckpts else None


def _select_diverse_val_items(val_items: List[Dict[str, Any]], max_cases: int) -> List[Dict[str, Any]]:
    front_items = [it for it in val_items if it.get("view_id") == "v00_front"] or list(val_items)
    picked: List[Dict[str, Any]] = []
    seen: set[str] = set()

    for pred in (
        lambda it: it.get("eye_style") == "anime_sheet",
        lambda it: it.get("num_parts") == 5 and it.get("eye_style") == "globe",
        lambda it: True,
    ):
        for it in front_items:
            if len(picked) >= max_cases:
                return picked
            fam = str(it["family_id"])
            if fam in seen or not pred(it):
                continue
            seen.add(fam)
            picked.append(it)
    return picked


def _precompute_dino_cache(
    train_items: List[Dict[str, Any]],
    val_items: List[Dict[str, Any]],
    data_root: Path,
    image_size: int,
    include_hflip: bool,
    feature_extractor_dinov2: Any,
    image_encoder_dinov2: Any,
    device: torch.device,
    weight_dtype: torch.dtype,
    batch_size: int = 32,
) -> Dict[tuple[str, str, bool], torch.Tensor]:
    t0 = time.perf_counter()
    jobs: List[tuple[str, str, bool, Path]] = []
    seen: set[tuple[str, str, bool]] = set()

    def _add_records(items: List[Dict[str, Any]], with_flip: bool) -> None:
        for rec in items:
            if not rec.get("valid", True):
                continue
            fam = str(rec["family_id"])
            view_id = str(rec.get("view_id", "v00"))
            p = Path(rec["image_path"])
            if not p.is_absolute():
                p = (data_root / p).resolve()
            for fl in ([False, True] if with_flip else [False]):
                k = (fam, view_id, fl)
                if k not in seen:
                    seen.add(k)
                    jobs.append((fam, view_id, fl, p))

    _add_records(train_items, with_flip=include_hflip)
    _add_records(val_items, with_flip=False)

    cache: Dict[tuple[str, str, bool], torch.Tensor] = {}
    with torch.no_grad():
        for start in range(0, len(jobs), batch_size):
            chunk = jobs[start : start + batch_size]
            imgs = []
            for _, _, fl, img_p in chunk:
                im = Image.open(img_p).convert("RGB").resize((image_size, image_size), Image.BICUBIC)
                if fl:
                    im = ImageOps.mirror(im)
                imgs.append(np.array(im, dtype=np.uint8, copy=True))
            px = feature_extractor_dinov2(images=imgs, return_tensors="pt").pixel_values.to(
                device=device, dtype=weight_dtype
            )
            emb = image_encoder_dinov2(px).last_hidden_state.to(torch.float16).cpu()
            for idx, (fam, view_id, fl, _) in enumerate(chunk):
                cache[(fam, view_id, fl)] = emb[idx].contiguous()

    print(
        f"[DINOv2 Cache] Precomputed {len(cache)} embeddings in {time.perf_counter() - t0:.2f}s",
        flush=True,
    )
    return cache


def _evaluate_val_loss(
    val_loader: DataLoader,
    transformer: Any,
    noise_scheduler: Any,
    feature_extractor_dinov2: Any,
    image_encoder_dinov2: Any,
    cfg: Any,
    device: torch.device,
    weight_dtype: torch.dtype,
    dino_cache: Dict[tuple[str, str, bool], torch.Tensor] | None = None,
) -> tuple[float, Dict[str, float]]:
    cpu_rng = torch.get_rng_state()
    cuda_rng = torch.cuda.get_rng_state(device)
    torch.manual_seed(1234)
    torch.cuda.manual_seed_all(1234)

    transformer.eval()
    total_losses: List[float] = []
    slot_losses: Dict[int, List[float]] = defaultdict(list)

    try:
        with torch.no_grad():
            for batch in val_loader:
                num_parts = batch["num_parts"].to(device)
                slot_ids = batch["slot_ids"].to(device)
                num_objects = int(num_parts.shape[0])
                if dino_cache is not None:
                    head_embeds = torch.stack(
                        [
                            dino_cache[(f, v, fl)]
                            for f, v, fl in zip(batch["family_ids"], batch["view_ids"], batch["is_flipped"])
                        ],
                        dim=0,
                    ).to(device=device, dtype=weight_dtype)
                else:
                    images_list = [arr for arr in batch["head_images"].numpy()]
                    pixel_values = feature_extractor_dinov2(images=images_list, return_tensors="pt").pixel_values
                    pixel_values = pixel_values.to(device=device, dtype=weight_dtype)
                    head_embeds = image_encoder_dinov2(pixel_values).last_hidden_state

                image_embeds = head_embeds.repeat_interleave(num_parts, dim=0)

                mean = batch["latent_mean"].to(device=device, dtype=weight_dtype)
                std = batch["latent_std"].to(device=device, dtype=weight_dtype)
                latents = mean + std * torch.randn_like(std)

                noise = torch.randn_like(latents)
                u = compute_density_for_timestep_sampling(
                    weighting_scheme=str(cfg.train.weighting_scheme),
                    batch_size=num_objects,
                    logit_mean=float(cfg.train.logit_mean),
                    logit_std=float(cfg.train.logit_std),
                    mode_scale=float(cfg.train.mode_scale),
                )
                indices = (u * noise_scheduler.config.num_train_timesteps).long()
                timesteps = noise_scheduler.timesteps[indices].to(device).repeat_interleave(num_parts)
                sigmas = _get_sigmas(noise_scheduler, timesteps, len(latents.shape), device, weight_dtype)
                noisy_latents = (1.0 - sigmas) * latents + sigmas * noise

                with torch.autocast(device_type="cuda", dtype=weight_dtype):
                    model_pred = transformer(
                        hidden_states=noisy_latents.to(transformer.dtype),
                        timestep=timesteps,
                        encoder_hidden_states=image_embeds.to(transformer.dtype),
                        attention_kwargs={"num_parts": num_parts, "slot_ids": slot_ids},
                    ).sample

                target = latents - noise
                weighting = compute_loss_weighting_for_sd3(str(cfg.train.weighting_scheme), sigmas)
                per_part_mse = (weighting.float() * tF.mse_loss(model_pred.float(), target.float(), reduction="none")).mean(dim=(1, 2))
                total_losses.append(float(per_part_mse.mean().item()))
                for s_val, l_val in zip(slot_ids.detach().tolist(), per_part_mse.detach().tolist()):
                    slot_losses[int(s_val)].append(float(l_val))
    finally:
        torch.set_rng_state(cpu_rng)
        torch.cuda.set_rng_state(cuda_rng, device)

    mean_loss = sum(total_losses) / max(1, len(total_losses))
    slot_mean = {f"slot_{k}": round(sum(v) / len(v), 5) for k, v in sorted(slot_losses.items()) if v}
    return mean_loss, slot_mean


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--pretrained_dir", type=Path, required=True)
    ap.add_argument("--partcrafter_repo", type=Path, required=True)
    ap.add_argument("--output_dir", type=Path, required=True)
    ap.add_argument("--data_root", type=Path, default=None, help="Overrides dataset.data_root if provided")
    ap.add_argument("--latent_cache_dir", type=Path, default=None, help="Optional precomputed VAE latent dir")
    ap.add_argument("--max_steps_override", type=int, default=None)
    ap.add_argument("--mode", type=str, default="lora", choices=["lora", "full"])
    ap.add_argument("--smoke_test", action="store_true", help="2-step RTX 5070 Ti verification run")
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()

    repo_str = str(args.partcrafter_repo.resolve())
    if repo_str not in sys.path:
        sys.path.insert(0, repo_str)

    from src.models.autoencoders import TripoSGVAEModel
    from src.models.transformers import PartCrafterDiTModel
    from src.pipelines.pipeline_partcrafter import PartCrafterPipeline
    from src.schedulers import RectifiedFlowScheduler
    from eval_partcrafter_head import run_eval_case

    cfg = OmegaConf.load(str(args.config))
    if args.data_root is not None:
        data_root = args.data_root.resolve()
        train_cfg_path = data_root / "train_configs.json"
        val_cfg_path = data_root / "val_configs.json"
    else:
        data_root = (THIS_DIR.parent.parent / "runs" / cfg.dataset.data_root).resolve()
        train_cfg_path = (THIS_DIR.parent.parent / "runs" / cfg.dataset.train_config).resolve()
        val_cfg_path = (THIS_DIR.parent.parent / "runs" / cfg.dataset.val_config).resolve()

    seed = int(cfg.train.seed)
    torch.manual_seed(seed)
    np.random.seed(seed)

    batch_size_heads = int(cfg.train.batch_size_heads)
    grad_accum = int(cfg.train.gradient_accumulation_steps)
    num_tokens = int(cfg.model.vae.num_tokens)
    num_pc = int(cfg.dataset.num_pc)
    max_steps = int(args.max_steps_override) if args.max_steps_override is not None else int(cfg.train.max_steps)
    save_every = int(cfg.train.save_every)
    eval_every = int(cfg.train.eval_every)
    val_loss_every = int(cfg.train.get("val_loss_every", 0))
    log_every = 1 if (args.max_steps_override is not None and int(args.max_steps_override) <= 20) else int(cfg.train.log_every)
    num_workers = int(cfg.train.num_workers)
    mixed_prec = str(cfg.train.mixed_precision)

    if args.smoke_test:
        batch_size_heads = 1
        grad_accum = 1
        num_tokens = 512
        num_pc = 4096
        max_steps = 2
        save_every = 2
        eval_every = 0
        val_loss_every = 0
        log_every = 1
        num_workers = 0
        if not torch.cuda.is_bf16_supported():
            mixed_prec = "fp16"

    device = torch.device("cuda")
    weight_dtype = torch.bfloat16 if mixed_prec == "bf16" else torch.float16
    torch.backends.cuda.matmul.allow_tf32 = True

    args.output_dir.mkdir(parents=True, exist_ok=True)
    OmegaConf.save(cfg, str(args.output_dir / "resolved_config.yaml"))

    use_cached_latents = args.latent_cache_dir is not None
    train_ds = TotalHeadPartDataset(
        config_json=train_cfg_path,
        data_root=data_root,
        num_pc=num_pc,
        image_size=int(cfg.dataset.image_size),
        training=True,
        enable_hflip=bool(cfg.dataset.enable_hflip),
        hflip_prob=float(cfg.dataset.hflip_prob),
        seed=seed,
        latent_cache_dir=args.latent_cache_dir,
        skip_image_load=use_cached_latents,
    )
    train_loader = DataLoader(
        train_ds,
        batch_size=batch_size_heads,
        shuffle=True,
        num_workers=num_workers,
        pin_memory=(num_workers > 0),
        collate_fn=collate_totalhead_parts,
    )
    val_items = json.loads(val_cfg_path.read_text(encoding="utf-8"))
    val_loader = None
    if use_cached_latents and val_loss_every > 0:
        val_ds = TotalHeadPartDataset(
            config_json=val_cfg_path,
            data_root=data_root,
            num_pc=num_pc,
            image_size=int(cfg.dataset.image_size),
            training=False,
            enable_hflip=False,
            seed=seed,
            latent_cache_dir=args.latent_cache_dir,
            skip_image_load=True,
        )
        val_loader = DataLoader(
            val_ds,
            batch_size=1,
            shuffle=False,
            num_workers=0,
            collate_fn=collate_totalhead_parts,
        )

    print(
        f"[PartCrafter-H100] mode={args.mode} dtype={mixed_prec} cached_vae={args.latent_cache_dir is not None} "
        f"train_views={len(train_ds)} val_views={len(val_items)} batch_heads={batch_size_heads}x{grad_accum} "
        f"num_tokens={num_tokens} num_pc={num_pc} max_steps={max_steps}",
        flush=True,
    )

    vae = None
    if args.latent_cache_dir is None:
        vae = TripoSGVAEModel.from_pretrained(str(args.pretrained_dir), subfolder="vae")
    feature_extractor_dinov2 = BitImageProcessor.from_pretrained(
        str(args.pretrained_dir), subfolder="feature_extractor_dinov2"
    )
    image_encoder_dinov2 = Dinov2Model.from_pretrained(
        str(args.pretrained_dir), subfolder="image_encoder_dinov2"
    )
    noise_scheduler = RectifiedFlowScheduler.from_pretrained(
        str(args.pretrained_dir), subfolder="scheduler"
    )

    transformer = PartCrafterDiTModel.from_pretrained(
        str(args.pretrained_dir),
        subfolder="transformer",
        low_cpu_mem_usage=False,
        enable_part_embedding=bool(cfg.model.transformer.enable_part_embedding),
        enable_local_cross_attn=bool(cfg.model.transformer.enable_local_cross_attn),
        enable_global_cross_attn=bool(cfg.model.transformer.enable_global_cross_attn),
        global_attn_block_ids=list(cfg.model.transformer.global_attn_block_ids),
    )

    if vae is not None:
        vae.requires_grad_(False).eval().to(device, dtype=weight_dtype)
    image_encoder_dinov2.requires_grad_(False).eval().to(device, dtype=weight_dtype)

    dino_cache = None
    if use_cached_latents:
        dino_cache = _precompute_dino_cache(
            train_items=train_ds.items,
            val_items=val_items if val_loader is not None else [],
            data_root=data_root,
            image_size=int(cfg.dataset.image_size),
            include_hflip=bool(cfg.dataset.enable_hflip),
            feature_extractor_dinov2=feature_extractor_dinov2,
            image_encoder_dinov2=image_encoder_dinov2,
            device=device,
            weight_dtype=weight_dtype,
        )
        image_encoder_dinov2.to("cpu")
        torch.cuda.empty_cache()

    start_step = 0
    ckpt_dir = _latest_checkpoint(args.output_dir) if args.resume else None
    resume_state = None
    if ckpt_dir is not None:
        print(f"[Resume] Loading state from {ckpt_dir}", flush=True)
        resume_state = torch.load(ckpt_dir / "trainer_state.pt", map_location="cpu", weights_only=False)
        start_step = int(resume_state["global_step"])
        if args.mode == "lora":
            transformer = PeftModel.from_pretrained(transformer, str(ckpt_dir / "lora_adapter"), is_trainable=True)
            transformer.print_trainable_parameters()
        else:
            loaded = PartCrafterDiTModel.from_pretrained(str(ckpt_dir / "transformer"))
            transformer.load_state_dict(loaded.state_dict())
    elif args.mode == "lora":
        lora_cfg = LoraConfig(
            r=int(cfg.lora.r),
            lora_alpha=int(cfg.lora.lora_alpha),
            lora_dropout=float(cfg.lora.lora_dropout),
            target_modules=list(cfg.lora.target_modules),
            modules_to_save=list(cfg.lora.modules_to_save),
        )
        transformer = get_peft_model(transformer, lora_cfg)
        transformer.print_trainable_parameters()

    patch_partcrafter_slot_embedding(transformer)
    transformer.to(device, dtype=weight_dtype if args.mode == "lora" else torch.float32)

    if bool(cfg.train.grad_checkpoint):
        base_t = transformer.base_model.model if isinstance(transformer, PeftModel) else transformer
        base_t.enable_gradient_checkpointing()

    # Parameter groups (elevate part_embedding lr in full mode if requested)
    lr = float(cfg.train.lr)
    part_mult = float(cfg.train.get("part_emb_lr_mult", 1.0))
    base_params, emb_params = [], []
    for name, param in transformer.named_parameters():
        if not param.requires_grad:
            continue
        if "part_embedding" in name:
            emb_params.append(param)
        else:
            base_params.append(param)
    param_groups = [{"params": base_params, "lr": lr}]
    if emb_params:
        param_groups.append({"params": emb_params, "lr": lr * part_mult})

    optimizer = torch.optim.AdamW(
        param_groups,
        betas=tuple(float(b) for b in cfg.train.betas),
        weight_decay=float(cfg.train.weight_decay),
    )
    scheduler = get_cosine_schedule_with_warmup(
        optimizer,
        num_warmup_steps=min(int(cfg.train.warmup_steps), max_steps // 2),
        num_training_steps=max_steps,
    )
    if resume_state is not None:
        optimizer.load_state_dict(resume_state["optimizer"])
        scheduler.load_state_dict(resume_state["scheduler"])

    metrics_path = args.output_dir / "metrics.jsonl"
    schema_path = THIS_DIR.parent.parent / "runs/evaluator_alignment_v1/stage1_result.schema.json"

    def _save_ckpt(step: int):
        cdir = args.output_dir / f"ckpt_{step:06d}"
        cdir.mkdir(parents=True, exist_ok=True)
        if args.mode == "lora":
            transformer.save_pretrained(str(cdir / "lora_adapter"))
        else:
            transformer.save_pretrained(str(cdir / "transformer"))
        torch.save(
            {
                "global_step": step,
                "optimizer": optimizer.state_dict(),
                "scheduler": scheduler.state_dict(),
            },
            cdir / "trainer_state.pt",
        )
        print(f"[Checkpoint] Saved {cdir}", flush=True)

    torch.cuda.reset_peak_memory_stats()
    global_step = start_step
    micro_step = 0
    loss_acc = 0.0
    slot_losses: Dict[int, List[float]] = defaultdict(list)
    optimizer.zero_grad(set_to_none=True)
    t_start = time.perf_counter()

    def _infinite_loader():
        while True:
            for b in train_loader:
                yield b

    for batch in _infinite_loader():
        if global_step >= max_steps:
            break

        transformer.train()
        num_parts = batch["num_parts"].to(device)
        slot_ids = batch["slot_ids"].to(device)
        num_objects = int(num_parts.shape[0])

        with torch.no_grad():
            if dino_cache is not None:
                head_embeds = torch.stack(
                    [
                        dino_cache[(f, v, fl)]
                        for f, v, fl in zip(batch["family_ids"], batch["view_ids"], batch["is_flipped"])
                    ],
                    dim=0,
                ).to(device=device, dtype=weight_dtype)
                image_embeds = head_embeds.repeat_interleave(num_parts, dim=0)
                negative_image_embeds = torch.zeros_like(image_embeds)

                mean = batch["latent_mean"].to(device=device, dtype=weight_dtype)
                std = batch["latent_std"].to(device=device, dtype=weight_dtype)
                latents = mean + std * torch.randn_like(std)
            elif "head_images" in batch:
                images_list = [arr for arr in batch["head_images"].numpy()]
                pixel_values = feature_extractor_dinov2(images=images_list, return_tensors="pt").pixel_values
                pixel_values = pixel_values.to(device=device, dtype=weight_dtype)
                head_embeds = image_encoder_dinov2(pixel_values).last_hidden_state
                image_embeds = head_embeds.repeat_interleave(num_parts, dim=0)
                negative_image_embeds = torch.zeros_like(image_embeds)

                mean = batch["latent_mean"].to(device=device, dtype=weight_dtype)
                std = batch["latent_std"].to(device=device, dtype=weight_dtype)
                latents = mean + std * torch.randn_like(std)
            else:
                images_list = [arr for arr in batch["images"].numpy()]
                pixel_values = feature_extractor_dinov2(images=images_list, return_tensors="pt").pixel_values
                pixel_values = pixel_values.to(device=device, dtype=weight_dtype)
                image_embeds = image_encoder_dinov2(pixel_values).last_hidden_state
                negative_image_embeds = torch.zeros_like(image_embeds)

                part_surfaces = batch["part_surfaces"].to(device=device, dtype=weight_dtype)
                latents = vae.encode(part_surfaces, num_tokens=num_tokens).latent_dist.sample()

        noise = torch.randn_like(latents)
        u = compute_density_for_timestep_sampling(
            weighting_scheme=str(cfg.train.weighting_scheme),
            batch_size=num_objects,
            logit_mean=float(cfg.train.logit_mean),
            logit_std=float(cfg.train.logit_std),
            mode_scale=float(cfg.train.mode_scale),
        )
        indices = (u * len(noise_scheduler.timesteps)).long().clamp(0, len(noise_scheduler.timesteps) - 1)
        timesteps = noise_scheduler.timesteps[indices].to(device).repeat_interleave(num_parts)
        sigmas = _get_sigmas(noise_scheduler, timesteps, len(latents.shape), device, weight_dtype)
        noisy_latents = (1.0 - sigmas) * latents + sigmas * noise

        cfg_drop = float(cfg.train.cfg_dropout_prob)
        if cfg_drop > 0:
            drop_mask = (torch.rand(num_objects, device=device) < cfg_drop).repeat_interleave(num_parts)
            if drop_mask.any():
                image_embeds[drop_mask] = negative_image_embeds[drop_mask]

        with torch.autocast(device_type="cuda", dtype=weight_dtype):
            model_pred = transformer(
                hidden_states=noisy_latents.to(transformer.dtype),
                timestep=timesteps,
                encoder_hidden_states=image_embeds.to(transformer.dtype),
                attention_kwargs={"num_parts": num_parts, "slot_ids": slot_ids},
            ).sample

        target = latents - noise  # "-v" objective matching TripoSG/PartCrafter
        weighting = compute_loss_weighting_for_sd3(str(cfg.train.weighting_scheme), sigmas)
        per_part_mse = (weighting.float() * tF.mse_loss(model_pred.float(), target.float(), reduction="none")).mean(dim=(1, 2))
        loss = per_part_mse.mean()

        (loss / grad_accum).backward()
        loss_acc += float(loss.detach().item())
        for s_val, l_val in zip(slot_ids.detach().tolist(), per_part_mse.detach().tolist()):
            slot_losses[int(s_val)].append(float(l_val))
        micro_step += 1

        if micro_step % grad_accum != 0:
            continue

        lora_grad_norm = 0.0
        emb_grad_norm = 0.0
        if args.smoke_test:
            for nm, p in transformer.named_parameters():
                if p.grad is not None:
                    gn = float(p.grad.detach().float().norm().item())
                    if "part_embedding" in nm:
                        emb_grad_norm += gn
                    elif "lora_" in nm:
                        lora_grad_norm += gn

        grad_norm = float(torch.nn.utils.clip_grad_norm_(
            [p for p in transformer.parameters() if p.requires_grad],
            float(cfg.train.max_grad_norm),
        ).item())

        optimizer.step()
        scheduler.step()
        optimizer.zero_grad(set_to_none=True)
        global_step += 1

        if global_step % log_every == 0 or global_step == 1:
            mean_loss = loss_acc / grad_accum
            peak_gb = torch.cuda.max_memory_allocated() / (1024 ** 3)
            slot_mean = {f"slot_{k}": round(sum(v) / len(v), 5) for k, v in sorted(slot_losses.items()) if v}
            rec = {
                "step": global_step,
                "loss": round(mean_loss, 6),
                "lr": scheduler.get_last_lr()[0],
                "grad_norm": round(grad_norm, 4),
                "peak_vram_gb": round(peak_gb, 3),
                "elapsed_sec": round(time.perf_counter() - t_start, 2),
                "slot_loss": slot_mean,
            }
            if args.smoke_test:
                rec["lora_grad_sum"] = round(lora_grad_norm, 5)
                rec["part_emb_grad_sum"] = round(emb_grad_norm, 5)
            with metrics_path.open("a", encoding="utf-8") as mf:
                mf.write(json.dumps(rec) + "\n")
            print(
                f"[{global_step:06d}/{max_steps:06d}] loss={rec['loss']:.5f} grad={rec['grad_norm']:.3f} "
                f"vram={rec['peak_vram_gb']:.2f}GB slots={slot_mean}"
                + (f" lora_g={lora_grad_norm:.4f} emb_g={emb_grad_norm:.4f}" if args.smoke_test else ""),
                flush=True,
            )

        loss_acc = 0.0
        slot_losses.clear()

        if save_every > 0 and (global_step % save_every == 0 or (args.max_steps_override is None and global_step == max_steps)):
            _save_ckpt(global_step)

        if val_loader is not None and val_loss_every > 0 and (global_step % val_loss_every == 0 or (args.max_steps_override is None and global_step == max_steps)):
            val_loss, val_slots = _evaluate_val_loss(
                val_loader=val_loader,
                transformer=transformer,
                noise_scheduler=noise_scheduler,
                feature_extractor_dinov2=feature_extractor_dinov2,
                image_encoder_dinov2=image_encoder_dinov2,
                cfg=cfg,
                device=device,
                weight_dtype=weight_dtype,
                dino_cache=dino_cache,
            )
            vrec = {
                "step": global_step,
                "val_loss": round(val_loss, 6),
                "val_slot_loss": val_slots,
                "elapsed_sec": round(time.perf_counter() - t_start, 2),
            }
            with metrics_path.open("a", encoding="utf-8") as mf:
                mf.write(json.dumps(vrec) + "\n")
            print(f"[VAL {global_step:06d}] val_loss={val_loss:.5f} slots={val_slots}", flush=True)

        if eval_every > 0 and (global_step % eval_every == 0 or (args.max_steps_override is None and global_step == max_steps)):
            # Use fp16 for octree marching-cubes decoding (bf16 lacks integer mantissa precision at depth=9, grid=512).
            eval_dtype = torch.float16
            transformer.eval().to(device, dtype=eval_dtype)
            image_encoder_dinov2.to(device, dtype=eval_dtype)
            vae_eval = (
                vae.to(device, dtype=eval_dtype)
                if vae is not None
                else TripoSGVAEModel.from_pretrained(str(args.pretrained_dir), subfolder="vae")
                .requires_grad_(False)
                .eval()
                .to(device, dtype=eval_dtype)
            )
            eval_scheduler = RectifiedFlowScheduler.from_config(noise_scheduler.config)
            pipe = PartCrafterPipeline(
                vae=vae_eval,
                transformer=transformer,
                scheduler=eval_scheduler,
                image_encoder_dinov2=image_encoder_dinov2,
                feature_extractor_dinov2=feature_extractor_dinov2,
            )
            val_eval_dir = args.output_dir / f"val_eval_{global_step:06d}"
            picked_items = _select_diverse_val_items(val_items, int(cfg.eval.num_val_cases))
            for item in picked_items:
                fam = item["family_id"]
                img_p = Path(item["image_path"])
                if not img_p.is_absolute():
                    img_p = (data_root / img_p).resolve()
                surf_p = Path(item["surface_path"])
                if not surf_p.is_absolute():
                    surf_p = (data_root / surf_p).resolve()
                surf_d = np.load(surf_p, allow_pickle=False)
                run_eval_case(
                    pipe=pipe,
                    partcrafter_repo=args.partcrafter_repo,
                    image_path=img_p,
                    out_dir=val_eval_dir / fam,
                    schema_path=schema_path,
                    sample_id=f"{fam}_{item.get('view_id', 'v00')}",
                    family_id=fam,
                    split="dev",
                    checkpoint_id=f"{args.mode}_step_{global_step:06d}",
                    reference_id=item.get("uid"),
                    source_sha256=item.get("source_sha256"),
                    center_m=tuple(float(x) for x in surf_d["center_m"]),
                    scale_m=float(surf_d["scale_m"]),
                    d_m=float(item["measured_D_m"]) if item.get("measured_D_m") is not None else None,
                    expected_slots=[int(s) for s in item["slot_ids"]] if item.get("slot_ids") else None,
                    rmbg_net=None,
                    seed=int(cfg.eval.seed),
                    num_tokens=num_tokens,
                    num_inference_steps=int(cfg.eval.num_inference_steps),
                    guidance_scale=float(cfg.eval.guidance_scale),
                )
            del pipe
            if vae is None:
                del vae_eval
            else:
                vae.to(device, dtype=weight_dtype)
            transformer.to(device, dtype=weight_dtype if args.mode == "lora" else torch.float32)
            if dino_cache is not None:
                image_encoder_dinov2.to("cpu")
            else:
                image_encoder_dinov2.to(device, dtype=weight_dtype)
            gc.collect()
            torch.cuda.empty_cache()

    print(f"Training completed: {global_step} steps in {time.perf_counter() - t_start:.1f}s -> {args.output_dir}")


if __name__ == "__main__":
    main()
