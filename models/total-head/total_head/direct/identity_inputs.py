"""Cache DINO observations for the other approved training layouts only."""

import hashlib

import numpy as np
import torch

from .anatomy import profile
from .data import ROOT, read_json, rgb, validate_sources
from .patches import DINO_SHA256, descriptors, load_dinov2, pixels
from .train import lease

PACKS = {"einar-v1": ("einar_groom", "einar"), "komachi": ("komachi", "komachi")}
CACHE = ROOT / "runs/direct/identity_observations"


def fingerprint(folder):
    with (folder / "pack.npz").open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prepare(device):
    CACHE.mkdir(parents=True, exist_ok=True)
    enc = load_dinov2(device)
    for name, (p, r) in PACKS.items():
        folder = ROOT / "runs/direct" / p
        source = read_json(folder / "source.json")
        validate_sources([source])
        paths = [ROOT / "runs/direct" / r / s for s in source["train"]]
        with np.load(folder / "pack.npz", allow_pickle=False) as z:
            if source["id"] != name or not np.array_equal(
                z["images"][: len(paths)], np.stack([rgb(q).numpy() for q in paths])
            ):
                raise ValueError("Unexpected input or mismatched train split")
        x = descriptors(enc, torch.stack([pixels(q) for q in paths]).to(device))
        np.savez(
            CACHE / (p + ".npz"),
            patches=x.cpu().half().numpy(),
            sha=fingerprint(folder),
            encoder=DINO_SHA256,
            names=source["train"],
        )
        print(name, len(x))


def extra_tensors(meta, device):
    xs = []
    ys = []
    for source in meta["sources"]:
        if source["id"] not in PACKS:
            continue
        p, _ = PACKS[source["id"]]
        folder = ROOT / "runs/direct" / p
        with (
            np.load(folder / "pack.npz", allow_pickle=False) as z,
            np.load(CACHE / (p + ".npz"), allow_pickle=False) as cache,
        ):
            if (
                cache["encoder"].item() != DINO_SHA256
                or cache["sha"].item() != fingerprint(folder)
                or cache["names"].tolist() != source["train"]
                or source != read_json(folder / "source.json")
            ):
                raise ValueError("Unexpected cached training fold")
            xs.append(torch.tensor(cache["patches"], device=device))
            n = source["parts"][0][1]
            target = profile(torch.tensor(z["vertices"][:1, :n], device=device))
            ys.append(target.expand(len(xs[-1]), -1, -1))
    return torch.cat(xs), torch.cat(ys)


if __name__ == "__main__":
    with lease("cuda"):
        prepare("cuda")
