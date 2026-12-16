import argparse
import json
import os
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from codec import read_case, sha

DINO = "36e4deffbaef061a2576705b0c36f93621e2ae20bf6274694821b0b492551b51"
ROOT = Path(__import__("os").environ.get("TOTAL_REFS_DIR", "data/raw/refs")) / "auto-retopo-engines/lato2-models/dinov2"


def load_encoder(src, weights, device):
    os.environ["XFORMERS_DISABLED"] = "1"
    if sha(weights) != DINO:
        raise ValueError("unexpected encoder weights")
    net = torch.hub.load(
        str(src.resolve()), "dinov2_vitl14_reg", source="local", pretrained=False
    )
    net.load_state_dict(
        torch.load(weights, map_location="cpu", mmap=True, weights_only=True)
    )
    return net.eval().to(device)


@torch.inference_mode()
def encode(net, paths):
    inputs = []
    for p in paths:
        with Image.open(p) as im:
            im = ImageOps.pad(
                im.convert("RGB"),
                (224, 224),
                method=Image.Resampling.LANCZOS,
                color=(96, 96, 96),
            )
            inputs.append(np.asarray(im, dtype=np.float32) / 255)
    x = (
        torch.from_numpy(np.stack(inputs))
        .permute(0, 3, 1, 2)
        .to(next(net.parameters()).device)
    )
    x = (x - x.new_tensor([0.485, 0.456, 0.406])[None, :, None, None]) / x.new_tensor(
        [0.229, 0.224, 0.225]
    )[None, :, None, None]
    y = net.forward_features(x)["x_norm_patchtokens"]
    y = y.reshape(-1, 8, 2, 8, 2, 1024).mean((2, 4)).reshape(-1, 64, 1024)
    return y.cpu().half().numpy()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--train", nargs="+", type=Path, required=True)
    p.add_argument("--test", nargs="*", type=Path, default=[])
    p.add_argument("--out", type=Path, required=True)
    p.add_argument(
        "--dino-src", type=Path, default=ROOT / "facebookresearch_dinov2_main"
    )
    p.add_argument(
        "--weights",
        type=Path,
        default=ROOT / "checkpoints/dinov2_vitl14_reg4_pretrain.pth",
    )
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    net = load_encoder(a.dino_src, a.weights, "cuda")
    cases = []
    seen = {}
    sources = set()
    ids = set()
    viewsigs = {}
    for split, folders in [("train", a.train), ("test", a.test)]:
        for folder in folders:
            m, d, views = read_case(folder)
            review_only = [v for v in views if v.stem.endswith("-rear")]
            m["review_only_views"] = [v.name for v in review_only]
            views = [v for v in views if v not in review_only]
            assert views, "no face-visible inputs"
            family = m["family"]
            cid = m["id"]
            tag = (cid + " " + family).lower()
            assert all(
                w not in tag
                for w in ("snow", "akane", "crimson-witch", "crimson_witch")
            )
            assert split != "train" or "rain" not in tag
            assert m.get("split") != "private-eval"
            assert split != "train" or m.get("split") not in (
                "eval-only",
                "test",
                "held-out",
            )
            license_tag = m["license"].upper().replace(" ", "-")
            assert license_tag in {
                "CC0",
                "CC0-1.0",
                "CC-BY-4.0",
                "CC0-1.0-UNIVERSAL",
            }, ("unreviewed license", m["license"])
            assert Path(cid).name == cid and cid not in ids
            ids.add(cid)
            assert m["source_sha256"] not in sources
            sources.add(m["source_sha256"])
            assert seen.setdefault(family, split) == split, "cross-split asset family"
            sub = a.out / cid
            sub.mkdir()
            tokens = np.concatenate(
                [encode(net, views[i : i + 4]) for i in range(0, len(views), 4)]
            )
            np.save(sub / "tokens.npy", tokens)
            np.savez_compressed(sub / "native.npz", **d)
            pics = [{"path": str(v.resolve()), "sha256": sha(v)} for v in views]
            assert all(viewsigs.setdefault(i["sha256"], split) == split for i in pics)
            cases.append(
                {
                    **m,
                    "split": split,
                    "target_sha256": sha(folder / "target.npz"),
                    "native_sha256": sha(sub / "native.npz"),
                    "tokens_sha256": sha(sub / "tokens.npy"),
                    "views": pics,
                    "V": len(d["v"]),
                    "F": len(d["rel"]),
                    "n_quads": int((d["rel"][:, 2] > 0).sum()),
                    "roles": np.bincount(d["role"], minlength=7).tolist(),
                    "known_pose_vertices": d["m"].sum(0).tolist(),
                    "max_fan": int(np.diff(d["start"]).max()),
                }
            )
            print(cid, len(views), len(d["v"]), len(d["rel"]), flush=True)
    (a.out / "manifest.json").write_text(
        json.dumps({"encoder_sha256": DINO, "cases": cases}, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    main()
