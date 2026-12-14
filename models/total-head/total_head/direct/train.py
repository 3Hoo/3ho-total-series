"""Single-device trainer. Run from the TotalHead model directory."""

import argparse
import hashlib
import json
import os
import time
from contextlib import nullcontext
from pathlib import Path

import numpy as np
import torch

from ..gpu_lease import acquire_gpu_lease
from .data import ROOT, read_json, validate_sources
from .model import DirectHead, training_loss


def lease(device):
    if os.name == "nt" and device.startswith("cuda"):
        return acquire_gpu_lease(
            "total-head-direct", estimated_vram_gib=5, timeout_s=120
        )
    return nullcontext()


def single(args):
    pack = args.data / "pack.npz"
    meta = read_json(args.data / "source.json")
    validate_sources([meta])
    fingerprint = hashlib.sha256(pack.read_bytes()).hexdigest()
    device = args.device
    with np.load(pack, allow_pickle=False) as z:
        vertices, faces, x, y = [
            torch.as_tensor(z[key], device=device)
            for key in ("vertices", "faces", "images", "labels")
        ]
    n = len(meta["train"])
    parts = meta["parts"]
    weights = torch.cat(
        [torch.full((nv,), 1 / (len(parts) * nv), device=device) for _, nv, _ in parts]
    )
    model = DirectHead(
        parts, meta["poses"], args.width, lids=len(meta.get("lid_groups", []))
    ).to(device)
    lids = None
    if model.lids is not None:
        with np.load(pack, allow_pickle=False) as z:
            lids = torch.as_tensor(z["lid"], device=device)
    return model, meta, fingerprint, (x, y, n, vertices, faces, weights, lids)


def train(args):
    if args.deterministic:
        os.environ["CUBLAS_WORKSPACE_CONFIG"] = ":4096:8"
        torch.use_deterministic_algorithms(True)
    torch.manual_seed(73)
    device = args.device
    if args.joint:
        from .joint import JointHead, batches, loss_joint

        meta, items, fingerprint = batches(args.joint, device, args.stream)
        model = JointHead(meta, args.width).to(device)
    else:
        model, meta, fingerprint, item = single(args)
        x, y, n, vertices, faces, weights, lids = item
    opt = torch.optim.Adam(
        [
            {
                "params": [
                    *model.xyz.parameters(),
                    *(
                        model.uv.parameters()
                        if args.joint and model.uv is not None
                        else []
                    ),
                    *(model.lids.parameters() if model.lids is not None else []),
                ],
                "lr": 0.025,
            },
            {
                "params": [
                    model.face_queries,
                    *model.corners.parameters(),
                    *model.condition.parameters(),
                ],
                "lr": 0.02,
            },
            {
                "params": [
                    *model.encoder.parameters(),
                    *model.pose.parameters(),
                    *model.identity.parameters(),
                ],
                "lr": 0.001,
            },
            *(
                [{"params": model.lengths.parameters(), "lr": 0.02}]
                if args.joint
                else []
            ),
            *(
                [{"params": model.radius.parameters(), "lr": 0.02}]
                if args.joint and model.radius is not None
                else []
            ),
        ],
        fused=device.startswith("cuda"),
    )
    total = args.sft + args.rl
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(opt, total, eta_min=1e-5)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    path = out / "latest.pt"
    start = 0
    config = [fingerprint, meta, args.width, args.sft, args.rl]
    if args.resume:
        ck = torch.load(path, map_location=device, weights_only=True)
        if ck["config"] != config:
            raise ValueError("Resume requires matching data, architecture and schedule")
        start = ck["step"]
        model.load_state_dict(ck["model"])
        opt.load_state_dict(ck["optimizer"])
        scheduler.load_state_dict(ck["schedule"])
        torch.set_rng_state(ck["rng"].cpu())
        if device.startswith("cuda") and ck["cuda_rng"] is not None:
            torch.cuda.set_rng_state(ck["cuda_rng"].cpu())
    elif path.exists():
        raise FileExistsError("Choose new --out or --resume")
    print("parameters", sum(p.numel() for p in model.parameters()), flush=True)
    clock = time.monotonic()
    for i in range(start, total):
        opt.zero_grad(set_to_none=True)
        if args.joint:
            b = items[i % len(items)]
            loss, stats = loss_joint(model, b, i >= args.sft)
        else:
            loss, stats = training_loss(
                model, x[:n], y[:n], vertices, faces, weights, i >= args.sft, lids
            )
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0, error_if_nonfinite=True)
        opt.step()
        scheduler.step()
        step = i + 1
        stop = time.monotonic() - clock >= args.minutes * 60
        if step % 50 == 0 or step in (1, total, args.sft, args.sft + 1) or stop:
            with torch.no_grad():
                if args.joint:
                    pred, top, poses, sizes = model(b["images"][:1])
                    top, faces = top[:, b["fi"]], b["faces"]
                    expected = (b["pose_ids"] == b["labels"][0]).long().argmax()
                    err = (pred[:, b["vi"]] - b["targets"][expected]).norm(dim=-1)
                else:
                    pred, top, poses = model(x)
                    err = (pred - vertices[y]).norm(dim=-1)
                record = {
                    "step": step,
                    "seconds": round(time.monotonic() - clock, 2),
                    "wrong_faces": (top != faces).any(-1).sum(-1).tolist(),
                    "pose": poses.tolist(),
                    "vertex_max": err.amax(1).tolist(),
                    "peak_MiB": torch.cuda.max_memory_allocated() // 2**20
                    if device.startswith("cuda")
                    else 0,
                }
                if args.joint:
                    record.update(
                        source=i % len(items),
                        wrong_sizes=int((sizes != b["counts"]).sum()),
                    )
                    keys = (
                        "slot_rmse",
                        "face_ce",
                        "pose_ce",
                        "size_ce",
                        "policy",
                        "pose_reward",
                        "edge_reward",
                        "size_reward",
                    )
                else:
                    keys = (
                        "slot_rmse",
                        "face_ce",
                        "pose_ce",
                        "policy",
                        "pose_reward",
                        "edge_reward",
                        "pose_std",
                        "edge_std",
                    )
                record.update(zip(keys, stats.tolist()))
                print(json.dumps(record), flush=True)
                with (out / "metrics.jsonl").open("a") as log:
                    print(json.dumps(record), file=log)
        if step % 250 == 0 or step in (total, args.sft) or stop:
            state = {
                "step": step,
                "model": model.state_dict(),
                "optimizer": opt.state_dict(),
                "schedule": scheduler.state_dict(),
                "config": config,
                "rng": torch.get_rng_state(),
                "cuda_rng": torch.cuda.get_rng_state()
                if device.startswith("cuda")
                else None,
            }
            torch.save(state, out / "writing.tmp")
            os.replace(out / "writing.tmp", path)
            if step == args.sft:
                torch.save(
                    {"step": step, "config": config, "model": model.state_dict()},
                    out / "sft.pt",
                )
        if stop:
            break


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--data", type=Path, default=ROOT / "runs/direct/gabby")
    p.add_argument("--joint", nargs="+", type=Path)
    p.add_argument("--out", type=Path, default=ROOT / "runs/direct/pilot")
    p.add_argument("--device", default="cuda")
    p.add_argument("--width", type=int, default=64)
    p.add_argument("--sft", type=int, default=800)
    p.add_argument("--rl", type=int, default=200)
    p.add_argument("--minutes", type=float, default=660)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--deterministic", action="store_true")
    p.add_argument(
        "--stream", action="store_true", help="Load one joint pack per update"
    )
    args = p.parse_args()
    if not (0 < args.minutes <= 690 and args.sft > 0 and args.rl >= 0):
        p.error("Invalid duration or step count")
    with lease(args.device):
        train(args)
