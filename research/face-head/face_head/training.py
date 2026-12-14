import json
import math
import os
import signal
import time
from dataclasses import asdict, dataclass

import torch
from torch.utils.data import default_collate

from .data import digest
from .model import masked_loss
from .vertex_model import build_model


@dataclass(frozen=True)
class Settings:
    batch_size: int = 8
    lr: float = 0.001
    seed: int = 2026
    amp: str = "bf16"
    save_every: int = 100
    width: int = 192
    queries: int = 8


def check_runtime(device, amp):
    if device == "cuda":
        if not torch.cuda.is_available():
            raise ValueError("CUDA is unavailable; check nvidia-smi and the locked cu128 environment")
        if amp == "bf16" and not torch.cuda.is_bf16_supported():
            raise ValueError("This CUDA device does not support BF16; rerun with --amp fp32")
    elif amp != "fp32":
        raise ValueError("CPU runs require --amp fp32")


def order_for(dataset, batch_size, step, seed):
    count = math.ceil(len(dataset) / batch_size)
    epoch, batch = divmod(step, count)
    order = torch.randperm(len(dataset), generator=torch.Generator().manual_seed(seed + epoch))
    return order[batch * batch_size:(batch + 1) * batch_size].tolist()


def batch_to(dataset, indices, device):
    features, target, mask = default_collate([dataset[index] for index in indices])
    if not mask.any().item():
        raise ValueError("Batch has no supervised channels")
    return features.to(device), target.to(device), mask.to(device)


def validation(model, dataset, batch_size, device):
    model.eval()
    total = active = 0
    with torch.inference_mode():
        for start in range(0, len(dataset), batch_size):
            end = min(start + batch_size, len(dataset))
            x, y, m = batch_to(dataset, range(start, end), device)
            count = int(m.sum().item())
            total += masked_loss(model(x), y, m).item() * count
            active += count
    model.train()
    result = total / active
    if not math.isfinite(result):
        raise ValueError("Non-finite validation loss")
    return result


def write_checkpoint(path, payload):
    temp = path.with_suffix(".tmp")
    with temp.open("wb") as handle:
        torch.save(payload, handle)
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(path)


class Stop:
    def __init__(self):
        self.requested = False

    def __call__(self, *_):
        self.requested = True

    def __enter__(self):
        self.handlers = {sig: signal.signal(sig, self) for sig in (signal.SIGINT, signal.SIGTERM)}
        return self

    def __exit__(self, *_):
        for sig, handler in self.handlers.items():
            signal.signal(sig, handler)


def train(train_set, val_set, output, settings, steps, device, resume=False, max_minutes=None, *, kind, decoder="global"):
    start = time.monotonic()
    check_runtime(device, settings.amp)
    if not len(train_set) or not len(val_set) or train_set.spec != val_set.spec:
        raise ValueError("Empty or incompatible datasets")
    latest = output / "latest.pt"
    if resume and not latest.is_file():
        raise ValueError("Resume requested but latest.pt does not exist")
    if not resume:
        output.mkdir(parents=True, exist_ok=False)
    torch.manual_seed(settings.seed)
    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()
    arch = train_set.spec | {"width": settings.width, "queries": settings.queries}
    if decoder != "global":
        arch.pop("queries")
        arch["decoder"] = decoder
    identity = {
        "schema": 1, "kind": kind, "arch": arch, "settings": asdict(settings),
        "dataset": {"train": train_set.signature, "val": val_set.signature},
        "template_sha256": digest(train_set.template) if kind == "approved" else None,
    }
    model = build_model(arch, template=getattr(train_set, "template", None)).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=settings.lr, fused=False, foreach=False)
    step = 0
    resumed_step = 0
    if resume:
        checkpoint = torch.load(latest, map_location="cpu", weights_only=True)
        if checkpoint["identity"] != identity:
            raise ValueError("Checkpoint differs from the dataset, architecture, or training settings")
        model.load_state_dict(checkpoint["model"])
        optimizer.load_state_dict(checkpoint["optimizer"])
        step = resumed_step = checkpoint["step"]
        if step >= steps:
            raise ValueError("--steps is the total target and must exceed the saved step")
    initial_val = validation(model, val_set, settings.batch_size, device)
    val = initial_val
    last = None
    reason = "target_steps"
    print(json.dumps({"event": "start", "resumed_step": resumed_step, "initial_val": initial_val,
                      "device": str(device), "torch": str(torch.__version__)}), flush=True)

    def save():
        write_checkpoint(latest, {
            "identity": identity, "step": step, "model": model.state_dict(),
            "optimizer": optimizer.state_dict(), "val_loss": val,
        })
        print(json.dumps({"event": "checkpoint", "step": step, "train_loss": last, "val_loss": val}), flush=True)

    with Stop() as stop:
        while step < steps:
            if stop.requested or (max_minutes is not None and time.monotonic() - start >= max_minutes * 60):
                reason = "signal" if stop.requested else "walltime_limit"
                break
            ids = order_for(train_set, settings.batch_size, step, settings.seed)
            x, y, m = batch_to(train_set, ids, device)
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast(device_type=device, dtype=torch.bfloat16, enabled=settings.amp == "bf16"):
                loss = masked_loss(model(x), y, m)
            last = loss.item()
            if not math.isfinite(last):
                raise ValueError(f"Non-finite loss at step {step + 1}; last good checkpoint is retained")
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0, error_if_nonfinite=True)
            optimizer.step()
            step += 1
            if step % settings.save_every == 0 or step == steps:
                val = validation(model, val_set, settings.batch_size, device)
                save()
        if step != steps and (step % settings.save_every != 0 or not latest.is_file()):
            val = validation(model, val_set, settings.batch_size, device)
            save()
    summary = {
        "event": "finish", "reason": reason, "step": step, "resumed_step": resumed_step,
        "initial_val": initial_val, "val_loss": val, "elapsed_seconds": round(time.monotonic() - start, 3),
        "device": device, "gpu": torch.cuda.get_device_name() if device == "cuda" else None,
        "peak_cuda_bytes": torch.cuda.max_memory_allocated() if device == "cuda" else None,
    }
    print(json.dumps(summary), flush=True)
    return summary
