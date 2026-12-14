import argparse
from pathlib import Path
import json
import sys
import torch
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fusion import Fusion, gridbook
from extract import infer, load_encoder, encode, DINO_ROOT, sha


class Bound(torch.nn.Module):
    def __init__(self, model, context):
        super().__init__()
        self.model = model
        self.context = context

    def forward(self, xyz, tokens, yaw):
        return self.model.query(xyz, self.context)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("checkpoint", type=Path)
    p.add_argument("image", type=Path)
    p.add_argument("prior", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--resolution", type=int, default=144)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    torch.cuda.set_per_process_memory_fraction(0.4)
    ck = torch.load(a.checkpoint, weights_only=True, map_location="cpu")
    m = Fusion().cuda().eval()
    m.load_state_dict(ck["state"])
    enc = load_encoder(
        DINO_ROOT / "facebookresearch_dinov2_main",
        DINO_ROOT / "checkpoints/dinov2_vitl14_reg4_pretrain.pth",
        "cuda",
    )
    token = encode(enc, [a.image])[0]
    del enc
    torch.cuda.empty_cache()
    grid = gridbook(a.prior, "cuda")
    with torch.no_grad():
        cx = m.encode(grid, torch.as_tensor(token.astype("f"), device="cuda")[None])
        pred, parts = infer(Bound(m, cx), token, 0, a.resolution)
    np.savez_compressed(a.out / "prediction.npz", **pred)
    out = dict(
        image_sha256=sha(a.image),
        prior_sha256=sha(a.prior),
        checkpoint_sha256=sha(a.checkpoint),
        resolution=a.resolution,
        parts=parts,
        vertices=len(pred["vertices"]),
        faces=len(pred["faces"]),
        train=ck["train"],
    )
    (a.out / "inference.json").write_text(json.dumps(out, indent=2))
    print(out)


if __name__ == "__main__":
    main()
