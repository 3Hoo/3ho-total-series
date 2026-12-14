import argparse
import json
import math
from pathlib import Path

import numpy as np
import torch

from .data import ENCODER, POSES, UNIT_SCALE, PackedDataset, build_intake, digest, intake, target
from .vertex_model import build_model
from .training import Settings, check_runtime, train


def positive(raw):
    value = int(raw)
    if value < 1:
        raise argparse.ArgumentTypeError("Expected a positive integer")
    return value


def positive_float(raw):
    value = float(raw)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("Expected a finite positive number")
    return value


def runtime_flags(parser, amp=False):
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    if amp:
        parser.add_argument("--amp", choices=("fp32", "bf16"))


def training_flags(parser):
    runtime_flags(parser, amp=True)
    parser.add_argument("--steps", type=positive, required=True)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")


def get_parser():
    parser = argparse.ArgumentParser(description="FaceHead local learning and inference")
    sub = parser.add_subparsers(dest="action", required=True)
    doctor = sub.add_parser("doctor", help="Probe CUDA and optionally the exact frozen encoder")
    runtime_flags(doctor, amp=True)
    doctor.add_argument("--encoder", action="store_true")
    doctor.add_argument("--offline", action="store_true")
    check = sub.add_parser("check-data", help="Validate permissions, provenance, splits and canonical targets")
    check.add_argument("--manifest", type=Path, required=True)
    assemble = sub.add_parser("build-intake", help="Validate and merge approved Blender fragments")
    assemble.add_argument("--out", type=Path, required=True)
    assemble.add_argument("fragments", type=Path, nargs="+")
    prep = sub.add_parser("prepare", help="Cache frozen image patch tokens from approved cases")
    runtime_flags(prep)
    prep.add_argument("--manifest", type=Path, required=True)
    prep.add_argument("--out", type=Path, required=True)
    prep.add_argument("--batch-size", type=positive, default=8)
    prep.add_argument("--offline", action="store_true")
    run = sub.add_parser("train", help="Fit neutral and rig residuals to an approved pack")
    training_flags(run)
    run.add_argument("--decoder", choices=("global", "vertex"), default="global")
    run.add_argument("--pack", type=Path, required=True)
    run.add_argument("--batch-size", type=positive, default=8)
    run.add_argument("--lr", type=positive_float, default=0.001)
    run.add_argument("--save-every", type=positive, default=100)
    run.add_argument("--max-minutes", type=positive_float, default=660)
    infer = sub.add_parser("infer", help="Infer canonical mesh and four absolute pose meshes")
    runtime_flags(infer)
    infer.add_argument("--image", type=Path, required=True)
    infer.add_argument("--template", type=Path, required=True)
    infer.add_argument("--checkpoint", type=Path, required=True)
    infer.add_argument("--out", type=Path, required=True)
    infer.add_argument("--offline", action="store_true")
    smoke = sub.add_parser("smoke", help="Verify the training loop and fresh-process resume with numeric tensors")
    runtime_flags(smoke, amp=True)
    smoke.add_argument("--out", type=Path, required=True)
    profile = sub.add_parser("profile", help="Exercise the full network width on numeric tensors")
    runtime_flags(profile, amp=True)
    profile.add_argument("--out", type=Path, required=True)
    profile.add_argument("--batch-size", type=positive, default=8)
    profile.add_argument("--coordinates", type=positive, default=12288)
    profile.add_argument("--steps", type=positive, default=3)
    training_flags(sub.add_parser("_numeric"))
    return parser


def predict(args):
    from .encoder import ImageEncoder

    if args.out.suffix.lower() != ".npz" or args.out.exists():
        raise ValueError("Inference output must be a new .npz file")
    ckpt = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
    identity = ckpt["identity"]
    if identity["kind"] != "approved" or digest(args.template) != identity["template_sha256"]:
        raise ValueError("Inference requires a trained approved checkpoint and its exact template")
    (_, offsets, indices), base, mask = target(args.template)
    arch = identity["arch"]
    if not mask.all() or arch["output_dim"] != base.shape[1]:
        raise ValueError("Template is incompatible with the checkpoint")
    model = build_model(arch, template=args.template).to(args.device).eval()
    model.load_state_dict(ckpt["model"])
    encoder = ImageEncoder(args.device, args.offline)
    with torch.inference_mode():
        x = encoder([args.image]).to(args.device)
        delta = model(x)[0].cpu().numpy() / UNIT_SCALE
    absolute = (base + delta).reshape(len(POSES) + 1, -1, 3)
    if not np.isfinite(absolute).all():
        raise ValueError("Non-finite predicted mesh")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("xb") as handle:
        np.savez(handle, vertices=absolute[0], offsets=offsets, indices=indices,
                 **{pose: absolute[0] + absolute[i] for i, pose in enumerate(POSES, 1)})
    print(f"FACE_HEAD_INFERENCE_OK {args.out}")


def main():
    parser = get_parser()
    args = parser.parse_args()
    try:
        if args.action == "build-intake":
            count = build_intake(args.out, args.fragments)
            print(f"FACE_HEAD_INTAKE_OK cases={count} out={args.out}")
            return
        if args.action == "check-data":
            _, cases = intake(args.manifest)
            print(json.dumps({"event": "face_head_data_ok", "cases": len(cases),
                              "labels": {p: sum(bool(row[2][i]) for row in cases)
                                         for i, p in enumerate(("neutral", *POSES))}}, indent=2))
            return
        amp = getattr(args, "amp", None) or ("bf16" if args.device == "cuda" else "fp32")
        check_runtime(args.device, amp if args.action in {"doctor", "train", "smoke", "profile", "_numeric"} else "fp32")
        if args.action == "doctor":
            info = {"python": __import__("sys").version.split()[0], "torch": str(torch.__version__),
                    "cuda_build": torch.version.cuda, "device": args.device}
            if args.device == "cuda":
                device = torch.cuda.get_device_properties(0)
                info |= {"gpu": device.name, "compute_capability": [device.major, device.minor],
                         "vram_bytes": device.total_memory, "bf16": torch.cuda.is_bf16_supported()}
            x = torch.ones((32, 32), device=args.device, dtype=torch.bfloat16 if amp == "bf16" else torch.float32)
            info["matmul_ok"] = (x @ x).sum().item() == 32768.0
            if not info["matmul_ok"]:
                raise ValueError("Runtime matrix multiplication failed")
            if args.encoder:
                from .encoder import ImageEncoder

                size = ENCODER["resolution"]
                y = ImageEncoder(args.device, args.offline).encode_pixels(torch.zeros(1, 3, size, size))
                info["encoder_probe"] = list(y.shape)
            print(json.dumps(info, indent=2))
        elif args.action == "prepare":
            from .encoder import prepare

            count = prepare(args.manifest, args.out, args.device, args.batch_size, args.offline)
            print(f"FACE_HEAD_PREPARE_OK renders={count} out={args.out}")
        elif args.action == "train":
            options = Settings(batch_size=args.batch_size, lr=args.lr, seed=args.seed, amp=amp, save_every=args.save_every)
            sets = [PackedDataset(args.pack, split) for split in ("train", "val")]
            train(*sets, args.out, options, args.steps, args.device, args.resume, args.max_minutes, kind="approved", decoder=args.decoder)
        elif args.action == "infer":
            predict(args)
        else:
            from . import smoke

            if args.action == "smoke":
                smoke.run(args.out, args.device, amp)
            elif args.action == "profile":
                smoke.profile(args.out, args.device, amp, args.batch_size, args.coordinates, args.steps)
            else:
                smoke.worker(args.out, args.device, amp, args.steps, args.resume, args.seed)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
        parser.exit(2, f"face-head: {exc}\n")


if __name__ == "__main__":
    main()
