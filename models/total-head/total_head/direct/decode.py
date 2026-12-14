"""Decode joint image predictions. No access to training images or mesh targets."""

import torch

from .joint import indices
from .model import pointers


@torch.inference_mode()
def decode(model, meta, image, codebook=None):
    scores, code = model.encode(image[None])
    if codebook is not None:
        # Quantize only the topology channel, before count and corner decoding.
        idx = (codebook - code).square().sum(-1).argmin()
        code = codebook[idx][None]
    sizes = (pointers(model.count_logits(code).argmax(-1), 256) + 1)[0].tolist()
    parts = []
    for (name, n, m), (nv, nf) in zip(meta["parts"], sizes, strict=True):
        if nv > n or nf > m or nf > 0 and not nv:
            raise ValueError(f"Invalid count prediction for {name}: {nv}, {nf}")
        if nv:
            parts.append([name, nv, nf])
    # Match only metadata for author credits, control availability and native groom lengths.
    counts = {s: (n, m) for s, n, m in parts}
    if not {"Skin", "Eye.L", "Eye.R", "Brow.L", "Brow.R"}.issubset(counts) or not (
        {"Mouth", "Tongue"} & counts.keys()
    ):
        raise ValueError("Missing mandatory facial parts")
    match = next(
        (
            source
            for source in meta["sources"]
            if {s: (n, m) for s, n, m in source["parts"]} == counts
        ),
        None,
    )
    if match:
        layout = dict(match)
        parts = match["parts"]
    else:
        if any(not m for _, _, m in parts):
            raise ValueError("No strand boundaries for novel groom counts")
        layout = {
            "parts": parts,
            "center": [0, 0, 0],
            "scale": 1.0,
            "poses": ["Neutral"],
            "changes": "Novel predicted layout. Manual control registration required.",
            "credit": " / ".join(s["credit"] for s in meta["sources"]),
            "source_url": " / ".join(s["source_url"] for s in meta["sources"]),
        }
    vi, fi = indices(meta["parts"], parts)
    ids = torch.tensor(
        [model.poses.index(p) for p in layout["poses"]], device=code.device
    )
    pose = int(scores[0, ids].argmax())
    controls = model.coordinates(code.expand(len(ids), -1), ids)[:, vi].cpu().numpy()
    faces = pointers(model.topology(code, fi).argmax(-1), model.radix)[0].cpu().numpy()
    lid = None
    if layout.get("lid_groups"):
        lid = model.lid_weights(code)[0, : parts[0][1]].clamp(0, 1).cpu().numpy()
    if layout.get("corner_uv"):
        layout["_uv"] = model.corner_uv(code, fi)[0].cpu().numpy()
    layout["training_credits"] = [
        {k: s[k] for k in ("credit", "license", "source_url")} for s in meta["sources"]
    ]
    if layout.get("radius_count"):
        layout["_radius"] = (
            model.radius(code * 0.01)[0, : layout["radius_count"]]
            .clamp_min(0)
            .cpu()
            .numpy()
            / 1000
        )
    return layout, (controls[pose], faces, lid, pose, controls)
