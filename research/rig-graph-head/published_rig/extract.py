import argparse
import json
from pathlib import Path
import sys
import numpy as np
from skimage.measure import marching_cubes
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from field import PartField, ROOT

sys.path.insert(0, str(ROOT / "native_gen"))
from prepare import load_encoder, encode, ROOT as DINO_ROOT
from codec import sha


@torch.no_grad()
def infer(net, token, yaw, res):
    dev = next(net.parameters()).device
    t = torch.as_tensor(token, dtype=torch.float32, device=dev).reshape(1, 64, 1024)
    y = torch.tensor([yaw], device=dev)
    axis = np.linspace(-1.1, 1.1, res, dtype="f")
    grid = np.stack(np.meshgrid(axis, axis, axis, indexing="ij"), -1).reshape(-1, 3)
    sdfs = []

    def query(x):
        return net(torch.as_tensor(np.ascontiguousarray(x), device=dev)[None], t, y)

    for start in range(0, len(grid), 8192):
        sdfs.append(query(grid[start : start + 8192])[0][0].cpu().numpy())
    sdf = np.concatenate(sdfs).reshape(res, res, res, 6)
    vs = []
    fs = []
    ds = []
    labels = []
    parts = []
    offset = 0
    for i, role in enumerate([0, 1, 3, 4, 5, 6]):
        data = sdf[:, :, :, i]
        border = np.concatenate(
            [
                data[[0, -1]].ravel(),
                data[:, [0, -1]].ravel(),
                data[:, :, [0, -1]].ravel(),
            ]
        )
        parts.append(
            dict(
                part=i,
                positive_voxels=int((data > 0).sum()),
                boundary_positive=int((border > 0).sum()),
            )
        )
        if data.max() <= 0:
            continue
        h = 2.2 / (res - 1)
        v, faces, _, _ = marching_cubes(
            np.pad(data, 1, constant_values=-0.15),
            0,
            spacing=(h, h, h),
            allow_degenerate=False,
        )
        v = (v - 1.1 - h).astype("f")
        faces = np.ascontiguousarray(faces)
        tri = v[faces]
        signed = np.sum(tri[:, 0] * np.cross(tri[:, 1], tri[:, 2])) / 6
        if signed < 0:
            faces = faces[:, ::-1].copy()
        clas = []
        delta = []
        for j in range(0, len(v), 8192):
            _, r, d = query(v[j : j + 8192])
            clas.append(r[0].cpu().numpy())
            delta.append(d[0].cpu().numpy())
        r = np.concatenate(clas)
        newlabels = np.full(len(faces), role, dtype="i")
        if role == 1:
            newlabels = 1 + r[faces, 1:3].mean(1).argmax(-1)
        fs.append(faces + offset)
        labels.append(newlabels)
        vs.append(v)
        ds.append(np.concatenate(delta))
        offset += len(v)
    if not fs:
        raise ValueError("no extracted surfaces")
    tri = np.concatenate(fs)
    d = np.concatenate(ds)
    return dict(
        vertices=np.concatenate(vs),
        faces=np.c_[tri, np.full(len(tri), -1, dtype="i")],
        role=np.concatenate(labels),
        delta=d,
        mask=np.ones(d.shape[:2], bool),
    ), parts


def main():
    p = argparse.ArgumentParser()
    p.add_argument("checkpoint", type=Path)
    p.add_argument("image", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--yaw", type=float, default=0.0)
    p.add_argument("--resolution", type=int, default=112)
    p.add_argument("--token-file", type=Path)
    p.add_argument("--view", type=int, default=0)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    torch.cuda.set_per_process_memory_fraction(0.35)
    ck = torch.load(a.checkpoint, map_location="cpu", weights_only=True)
    net = PartField().cuda().eval()
    net.load_state_dict(ck["state"])
    if a.token_file:
        tok = np.load(a.token_file)[a.view]
    else:
        enc = load_encoder(
            DINO_ROOT / "facebookresearch_dinov2_main",
            DINO_ROOT / "checkpoints/dinov2_vitl14_reg4_pretrain.pth",
            "cuda",
        )
        tok = encode(enc, [a.image])[0]
        del enc
        torch.cuda.empty_cache()
    pred, parts = infer(net, tok, a.yaw, a.resolution)
    np.savez_compressed(a.out / "prediction.npz", **pred)
    meta = dict(
        input_sha256=sha(a.image),
        checkpoint_sha256=sha(a.checkpoint),
        token_file=str(a.token_file) if a.token_file else None,
        yaw=a.yaw,
        resolution=a.resolution,
        parts=parts,
        train=ck["train"],
        vertices=len(pred["vertices"]),
        faces=len(pred["faces"]),
    )
    (a.out / "inference.json").write_text(json.dumps(meta, indent=2))
    print(meta, flush=True)


if __name__ == "__main__":
    main()
