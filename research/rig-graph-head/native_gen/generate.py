import argparse
import math
from pathlib import Path
import sys
import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from codec import BLOCK, RADIX, sha
from model import NativeHead
from prepare import ROOT, load_encoder, encode


def restore(checkpoint, adapter=None):
    ck = torch.load(checkpoint, map_location="cuda", weights_only=True)
    model = NativeHead(pose_count=len(ck["net"]["avail.bias"])).cuda()
    if ck["rank"]:
        model.adapters(ck["rank"])
    model.load_state_dict(ck["net"])
    if adapter is not None:
        ext = torch.load(adapter, map_location="cuda", weights_only=True)
        if ck["rank"] or sha(checkpoint) != ext["base_sha256"]:
            raise ValueError("adapter does not match base checkpoint")
        model.adapters(ext["rank"])
        names = {k for k, p in model.named_parameters() if p.requires_grad}
        if names != set(ext["factors"]):
            raise ValueError("incomplete adapter")
        model.load_state_dict({**model.state_dict(), **ext["factors"]})
    return model.eval()


@torch.inference_mode()
def decode(net, tokens, seed=121, sample=False):
    token = torch.as_tensor(tokens, device="cuda", dtype=torch.float32).reshape(
        1, 64, 1024
    )
    _, logn = net.image(token)
    n = int(round(math.exp(float(logn.clamp(math.log(4), math.log(RADIX**3 - 1))))))
    rng = torch.Generator(device="cuda").manual_seed(seed)
    v = []
    d = []
    m = []
    faces = []
    roles = []
    proposed = 0
    for start in range(0, n, BLOCK * 8):
        st = torch.arange(start, min(n, start + BLOCK * 8), BLOCK, device="cuda")
        o = net.block(
            token.expand(len(st), -1, -1),
            st,
            torch.full_like(st, n),
            sample=sample,
            generator=rng,
        )
        remain = min(len(st) * BLOCK, n - start)
        h = o["h"].flatten(0, 1)[:remain]
        v.append(o["v"].flatten(0, 1)[:remain].cpu().numpy())
        d.append(o["d"].flatten(0, 1)[:remain].cpu().numpy())
        m.append((o["m"].flatten(0, 1)[:remain] > 0).cpu().numpy())
        fan = o["fan"].flatten(0, 1)[:remain].argmax(-1)
        idx = torch.repeat_interleave(torch.arange(remain, device="cuda"), fan)
        slots = torch.arange(len(idx), device="cuda") - torch.repeat_interleave(
            fan.cumsum(0) - fan, fan
        )
        proposed += len(idx)
        for ii in range(0, len(idx), 2048):
            own = idx[ii : ii + 2048]
            r, a, _, digit = net.face_rows(h[own], slots[ii : ii + 2048])
            delta = (
                digit[:, :, 0] * RADIX**2 + digit[:, :, 1] * RADIX + digit[:, :, 2] + 1
            )
            anchor = own[:, None] + start
            f = torch.cat([anchor, anchor + delta], -1)
            f[:, 3] = torch.where(a.argmax(-1).bool(), f[:, 3], -1)
            valid = (f.max(-1).values < n) & (f.sort(-1).values.diff(dim=-1) > 0).all(
                -1
            )
            faces.append(f[valid].cpu().numpy())
            roles.append(r.argmax(-1)[valid].cpu().numpy())
    fs = np.concatenate(faces) if faces else np.empty((0, 4), int)
    role = np.concatenate(roles) if roles else np.empty(0, int)
    ids = np.sort(np.unique(np.sort(fs, axis=1), axis=0, return_index=True)[1])
    return dict(
        vertices=np.concatenate(v),
        delta=np.concatenate(d),
        mask=np.concatenate(m),
        faces=fs[ids],
        role=role[ids],
        proposed_faces=np.array(proposed),
        in_range_distinct_faces=np.array(len(fs)),
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("checkpoint", type=Path)
    p.add_argument("image", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--seed", type=int, default=121)
    p.add_argument("--sample", action="store_true")
    p.add_argument(
        "--dino-src", type=Path, default=ROOT / "facebookresearch_dinov2_main"
    )
    p.add_argument(
        "--weights",
        type=Path,
        default=ROOT / "checkpoints/dinov2_vitl14_reg4_pretrain.pth",
    )
    p.add_argument("--adapter", type=Path)
    a = p.parse_args()
    encoder = load_encoder(a.dino_src, a.weights, "cuda")
    tokens = encode(encoder, [a.image])[0]
    del encoder
    pred = decode(restore(a.checkpoint, a.adapter), tokens, a.seed, a.sample)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open("xb") as f:
        np.savez_compressed(f, **pred)
    print(
        "image-only prediction:",
        len(pred["vertices"]),
        "vertices",
        len(pred["faces"]),
        "surviving polygons;",
        int(pred["proposed_faces"]),
        "proposed",
    )


if __name__ == "__main__":
    main()
