"""Image-only inference. Export native faces and curves in separate objects."""

import argparse
from pathlib import Path

import torch

from .data import rgb
from .mesh_io import (
    export,
    normals,
    partition,
    topology_stats,
    validate_prediction,
)
from .model import DirectHead
from .train import lease

__all__ = [
    "export",
    "load",
    "normals",
    "partition",
    "predict",
    "topology_stats",
    "validate_prediction",
]


def load(path, device):
    ck = torch.load(path, map_location="cpu", weights_only=True)
    _, meta, width, _, _ = ck["config"]
    if "sources" in meta:
        from .joint import JointHead

        net = JointHead(meta, width)
    else:
        net = DirectHead(
            meta["parts"], meta["poses"], width, lids=len(meta.get("lid_groups", []))
        )
    net.load_state_dict(ck["model"])
    return net.eval().to(device), meta


@torch.inference_mode()
def predict(model, image):
    scores, code = model.encode(image[None])
    pose = int(scores.argmax(-1).item())
    controls = model.coordinates(
        code.expand(len(model.poses), -1),
        torch.arange(len(model.poses), device=code.device),
    )
    from .model import pointers

    faces = pointers(model.topology(code).argmax(-1), model.radix)[0]
    lid = model.lid_weights(code)
    controls = controls.cpu().numpy()
    return (
        controls[pose],
        faces.cpu().numpy(),
        None if lid is None else lid[0].clamp(0, 1).cpu().numpy(),
        pose,
        controls,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("checkpoint", type=Path)
    p.add_argument("image", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--device", default="cpu")
    optional = p.add_mutually_exclusive_group()
    optional.add_argument("--spatial", type=Path)
    optional.add_argument("--controls", type=Path)
    p.add_argument(
        "--complete",
        action="store_true",
        help="Restrict to full in-budget control layouts",
    )
    args = p.parse_args()
    if args.complete and not args.controls:
        p.error("--complete requires --controls")
    with lease(args.device):
        model, meta = load(args.checkpoint, args.device)
        image = rgb(args.image).to(args.device)
        if args.controls:
            from .continuous import infer_controls

            meta, result = infer_controls(args, model, meta)
        elif "sources" in meta:
            from .decode import decode

            meta, result = decode(model, meta, image)
        else:
            result = predict(model, image)
        if args.spatial:
            from .spatial import condition

            result = condition(args.spatial, args.image, meta, result, args.device)
        export(args.out, meta, *result)
