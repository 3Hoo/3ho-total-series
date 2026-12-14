"""Single portrait -> native-coordinate chart prediction. No rig, target mesh or camera file at inference."""

import argparse
import json
from pathlib import Path
import sys
import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas import Atlas, uvgrid, H, W
from compile_atlas import Compiler
from periorbit import apply
from prepare import load_encoder, encode, ROOT as DINO_ROOT
from codec import sha


def main():
    p = argparse.ArgumentParser()
    p.add_argument("checkpoint", type=Path)
    p.add_argument("orbit_model", type=Path)
    p.add_argument("image", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument(
        "--dino-src", type=Path, default=DINO_ROOT / "facebookresearch_dinov2_main"
    )
    p.add_argument(
        "--weights",
        type=Path,
        default=DINO_ROOT / "checkpoints/dinov2_vitl14_reg4_pretrain.pth",
    )
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    enc = load_encoder(a.dino_src, a.weights, "cuda")
    tok = encode(enc, [a.image])[0]
    del enc
    ck = torch.load(a.checkpoint, map_location="cpu", weights_only=True)
    net = Atlas(ck["rank"]).cuda().eval()
    net.load_state_dict(ck["state"])
    with torch.no_grad():
        pr, d, c, m = net(
            torch.as_tensor(tok.astype("f"), device="cuda")[None],
            torch.as_tensor(uvgrid().reshape(1, -1, 2), device="cuda"),
        )
        fields = pr[0].cpu().numpy().reshape(H, W, 15)
        d = d[0].cpu().numpy().reshape(H, W, 6, 10, 3)
        c = c[0].cpu().numpy()
        prob = m.softmax(-1)[0].cpu().numpy()
    sheet = bool(prob.argmax())
    base, report = Compiler(fields, d, c, sheet, True).compile()
    result, small = apply(base, dict(np.load(a.orbit_model)), tok, sheet)
    np.savez_compressed(a.out / "prediction.npz", **result)
    report.update(
        label="research prediction, not a delivery asset",
        image_sha256=sha(a.image),
        checkpoint_sha256=sha(a.checkpoint),
        orbit_sha256=sha(a.orbit_model),
        mode="open_sheet" if sheet else "closed_globe",
        sheet_probability=float(prob[1]),
        vertices=len(result["vertices"]),
        faces=len(result["faces"]),
        quads=int((result["faces"][:, 3] >= 0).sum()),
        small_part_decoder=small,
        train=ck["train"],
    )
    (a.out / "inference.json").write_text(json.dumps(report, indent=2))
    print(report)


if __name__ == "__main__":
    main()
