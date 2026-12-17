"""Read-only NumPy inference for the exact pinned ViT-L and TotalHead portrait checkpoints."""

import argparse
import hashlib
import io
import json
import os
import pickle
import struct
import zipfile
from collections import OrderedDict
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.special import ndtr, softmax

from total_core.paths import resolve_refs_dir
from .transfer import BASE, RUN, apply_transfer, read_model

ENCODER = "36e4deffbaef061a2576705b0c36f93621e2ae20bf6274694821b0b492551b51"
PORTRAIT = "b6237b0fd659b8e40915b74215170aa78ded94ebf147e61b0752c1c1c1adb625"
DINO = (
    Path(
        os.environ.get(
            "TOTALHEAD_DINO_ROOT",
            str(resolve_refs_dir() / "auto-retopo-engines/lato2-models/dinov2"),
        )
    )
    / "checkpoints/dinov2_vitl14_reg4_pretrain.pth"
)
HEAD = BASE / "portrait_v2/best.pt"


def array(storage, start, shape, stride, *unused):
    flat = np.asarray(storage)
    if (
        start < 0
        or any(x < 0 for x in (*shape, *stride))
        or start + sum((n - 1) * d for n, d in zip(shape, stride, strict=True))
        >= len(flat)
    ):
        raise ValueError("Invalid tensor bounds")
    return np.ndarray(
        shape,
        dtype=flat.dtype,
        buffer=flat,
        offset=start * flat.itemsize,
        strides=tuple(i * flat.itemsize for i in stride),
    )


def unwrap(func, cls, args, state):
    if func is not array or cls != "tensor":
        raise ValueError("Unknown wrapper")
    return array(*args)


class PinnedReader(pickle.Unpickler):
    def find_class(self, module, name):
        return {
            ("torch", "FloatStorage"): "<f4",
            ("torch", "LongStorage"): "<i8",
            ("torch", "Tensor"): "tensor",
            ("torch._utils", "_rebuild_tensor_v2"): array,
            ("torch._tensor", "_rebuild_from_type_v2"): unwrap,
            ("collections", "OrderedDict"): OrderedDict,
        }[(module, name)]

    def persistent_load(self, pid):
        token, dtype, key, _, num = pid
        if token != "storage" or dtype not in ("<f4", "<i8"):
            raise ValueError("Unknown storage")
        name = self.prefix + "/data/" + key
        info = self.z.getinfo(name)
        if (
            info.file_size != np.dtype(dtype).itemsize * num
            or info.compress_type != zipfile.ZIP_STORED
        ):
            raise ValueError("Invalid dimensions")
        self.raw.seek(info.header_offset)
        header = self.raw.read(30)
        if header[:4] != b"PK\x03\x04":
            raise ValueError("Not a torch ZIP")
        offset = self.raw.tell() + sum(struct.unpack_from("<HH", header, 26))
        return np.memmap(self.raw, mode="r", offset=offset, dtype=dtype, shape=(num,))


def weights(path, expected):
    if expected not in (ENCODER, PORTRAIT):
        raise ValueError("Only the two locked checkpoints are supported")
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError("Wrong checkpoint checksum")
        with zipfile.ZipFile(f) as z:
            name = z.namelist()[0]
            if not name.endswith("/data.pkl"):
                raise ValueError("Unsupported model archive")
            reader = PinnedReader(io.BytesIO(z.read(name)))
            reader.raw = f
            reader.z = z
            reader.prefix = name.split("/")[0]
            return reader.load()


def positions(n, k):
    # Antialiased bicubic basis, pixel-centre coordinates.
    x = np.abs((np.arange(k)[:, None] + 0.5) - (np.arange(n) + 0.5) * (k / n))
    w = np.where(
        x < 1,
        1 - 2.5 * x**2 + 1.5 * x**3,
        np.where(x < 2, 2 - 4 * x + 2.5 * x**2 - 0.5 * x**3, 0),
    )
    return (w / w.sum(1, keepdims=True)).astype(np.float32)


def norm(x, eps=1.0e-6):
    x = x - x.mean(-1, keepdims=True)
    return x / np.sqrt((x * x).mean(-1, keepdims=True) + eps)


def affine(x, d, k):
    return x @ d[k + ".weight"].T + d[k + ".bias"]


def layer(x, d, k, eps=1.0e-6):
    return norm(x, eps) * d[k + ".weight"] + d[k + ".bias"]


def gelu(x):
    return x * ndtr(x)


def encode(path, d):
    with Image.open(path) as im:
        pixels = (
            np.asarray(
                im.convert("RGB").resize((336, 336), Image.Resampling.LANCZOS),
                dtype=np.float32,
            )
            / 255
        )
    pixels = (pixels - np.float32([0.485, 0.456, 0.406])) / np.float32(
        [0.229, 0.224, 0.225]
    )
    p = pixels.reshape(24, 14, 24, 14, 3).transpose(0, 2, 4, 1, 3).reshape(576, -1)
    x = (
        p @ d["patch_embed.proj.weight"].reshape(1024, -1).T
        + d["patch_embed.proj.bias"]
    )
    a = positions(37, 24)
    grid = d["pos_embed"][0, 1:].reshape(37, 37, 1024)
    pos = (a @ grid.reshape(37, -1)).reshape(24, 37, 1024)
    pos = (a @ pos).reshape(576, 1024)
    x = np.concatenate(
        [d["cls_token"][0] + d["pos_embed"][0, :1], d["register_tokens"][0], x + pos]
    )
    outputs = []
    for b in range(23):
        k = f"blocks.{b}."
        qkv = affine(layer(x, d, k + "norm1"), d, k + "attn.qkv")
        q, keys, values = qkv.reshape(len(x), 3, 16, 64).transpose(1, 2, 0, 3)
        h = np.empty_like(q)
        for head in range(16):
            h[head] = softmax((q[head] @ keys[head].T) * 0.125, axis=-1) @ values[head]
        x += (
            affine(h.transpose(1, 0, 2).reshape(len(x), -1), d, k + "attn.proj")
            * d[k + "ls1.gamma"]
        )
        for start in range(0, len(x), 128):
            part = x[start : start + 128]
            hidden = gelu(affine(layer(part, d, k + "norm2"), d, k + "mlp.fc1"))
            part += affine(hidden, d, k + "mlp.fc2") * d[k + "ls2.gamma"]
        if b in (11, 22):
            out = layer(x[5:], d, "norm")
            outputs.append(out / np.linalg.norm(out, axis=1, keepdims=True))
    return np.concatenate(outputs, 1).T.reshape(2048, 24, 24).astype(np.float16)


def lora(x, d, k):
    a = d[k + ".lora_a"]
    return affine(x, d, k + ".base") + (x @ a.T @ d[k + ".lora_b"].T) * (16 / len(a))


def conv(x, d, k):
    weight = d[k + ".weight"]
    if weight.shape[2] == 3:
        x = np.lib.stride_tricks.sliding_window_view(
            np.pad(x, ((0, 0), (1, 1), (1, 1))), (3, 3), axis=(1, 2)
        ).transpose(0, 3, 4, 1, 2)
    return (
        weight.reshape(len(weight), -1) @ x.reshape(-1, x.shape[-2] * x.shape[-1])
        + d[k + ".bias"][:, None]
    ).reshape(len(weight), *x.shape[-2:])


def group(x, d, k, groups):
    return gelu(
        norm(x.reshape(groups, -1), 1.0e-5).reshape(x.shape)
        * d[k + ".weight"][:, None, None]
        + d[k + ".bias"][:, None, None]
    )


def avg(x, k):
    return (
        x.reshape(len(x), x.shape[1] // k, k, x.shape[2] // k, k).mean((2, 4)).flatten()
    )


def decode(patch, ck):
    d = ck["model"]
    x = group(conv(patch.astype(np.float32) * 32, d, "feature.0"), d, "feature.1", 8)
    x = group(conv(x, d, "feature.3"), d, "feature.4", 6)
    h = avg(conv(x, d, "global_shape.0"), 3)
    h = gelu(layer(lora(h, d, "global_shape.3"), d, "global_shape.4", 1.0e-5))
    score = avg(conv(x[:, 4:18, 4:20], d, "pose.0"), 2)
    score = gelu(layer(lora(score, d, "pose.4"), d, "pose.5", 1.0e-5))
    pose = int(affine(score, d, "pose.7").argmax())
    values = (d["mean"] + affine(h, d, "shape") @ d["basis"]).reshape(12, -1, 3)
    values -= (values[0].min(0) + values[0].max(0)) * 0.5
    return values / np.max(np.abs(values)), pose


def topology(ck):
    data = ck["topology"]
    d = data["model"]
    logits = lora(d["query"], d, "mlp")
    code = logits.reshape(-1, 4, 2, 64).argmax(-1)
    f = (code[:, :, 0] * 64 + code[:, :, 1] - 1).astype("<i8")
    if hashlib.sha256(f.tobytes()).hexdigest() != data["digest"]:
        raise ValueError("Invalid connectivity")
    return f, d["regions"].clip(0, 1)


def main():
    from .adaptive import decode_export

    p = argparse.ArgumentParser()
    p.add_argument(
        "--rings", type=Path, help="Path to the conditional strip policy JSON"
    )
    p.add_argument("images", nargs="+", type=Path)
    p.add_argument("--anatomy", type=Path, default=RUN / "anatomy.npz")
    p.add_argument("--out", type=Path, default=RUN / "predictions")
    p.add_argument("--pose", help="Explicit activation, e.g. Neutral")
    args = p.parse_args()
    head = weights(HEAD, PORTRAIT)
    base = weights(DINO, ENCODER)
    model = read_model(args.anatomy, HEAD)
    depth_net = None
    if "depth_encoder" in model:
        from .depth_signal import checked
        depth_net = checked(model, "cpu")
    f, lid = topology(head)
    for path in args.images:
        patch = encode(path, base)
        state, action = decode(patch, head)
        meta = head["topology"]["meta"].copy()
        mean = head["model"]["mean"].reshape(state.shape)
        values, report = apply_transfer(
            state,
            mean,
            meta["parts"],
            f,
            head["reference"],
            patch,
            model,
            json.loads(args.rings.read_text()) if args.rings else None,
            depth=depth_net([path])[0] if depth_net is not None else None,
        )
        meta.update(report)
        meta.update(
            globe_step=head["step"],
            center=[0.0, 0.0, 0.0],
            scale=1.0,
            predicted_pose=meta["poses"][action],
            _uv=head["topology"]["uv"],
        )
        meta["changes"] += (
            " Cross-rig anatomical prediction with Vincent connectivity and authored UV. No appearance transfer."
        )
        if args.pose:
            meta["manual_pose"] = args.pose
            action = meta["poses"].index(args.pose)
        decode_export(args.out / path.stem, meta, values, f, lid, action, args.rings)
        print(path, meta["poses"][action], report["min_normal_dot"], flush=True)


if __name__ == "__main__":
    main()
