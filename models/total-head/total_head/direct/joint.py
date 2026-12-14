"""Shared decoder with image-predicted slot lengths and local connectivity."""

import hashlib

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from .data import read_json, validate_sources
from .model import DirectHead, digits, leave_one_out, pointers


def capacity(sources):
    caps = {}
    for meta in sources:
        for name, v, f in meta["parts"]:
            a, b = caps.get(name, (0, 0))
            caps[name] = (max(a, v), max(b, f))
    if next(iter(caps)) != "Skin" or any(max(c) >= 65536 for c in caps.values()):
        raise ValueError("Skin first, at most 65535 elements per part")
    return [(s, *pair) for s, pair in caps.items()]


def indices(caps, parts):
    counts = {s: (v, f) for s, v, f in parts}
    sv = sf = 0
    offsets = {}
    for s, v, f in caps:
        n, m = counts.get(s, (0, 0))
        if n > v or m > f:
            raise ValueError(f"Capacity exceeded for {s}")
        offsets[s] = (sv, sf)
        sv += v
        sf += f
    return tuple(
        np.concatenate(
            [np.arange(offsets[s][j], offsets[s][j] + (v, f)[j]) for s, v, f in parts]
        )
        for j in (0, 1)
    )


class PackReader:
    """Load only the current subject on the selected device in streaming mode."""

    def __init__(self, folders, device, meta):
        self.folders = folders
        self.device = device
        self.meta = meta

    def __len__(self):
        return len(self.folders)

    def __getitem__(self, index):
        folder = self.folders[index]
        m = self.meta["sources"][index]
        caps = self.meta["parts"]
        poses = self.meta["poses"]
        groups = self.meta["lid_groups"]

        def tensor(x):
            return torch.as_tensor(x, device=self.device)

        vi, fi = indices(caps, m["parts"])
        sizes = {s: (v, f) for s, v, f in m["parts"]}
        counts = tensor([[*sizes.get(s, (0, 0))] for s, _, _ in caps])
        weights = tensor(
            np.concatenate(
                [np.full(n, 1 / (n * len(sizes)), np.float32) for _, n, _ in m["parts"]]
            )
        )
        with np.load(folder / "pack.npz", allow_pickle=False) as z:
            n = len(m["train"])
            lut = np.array([poses.index(p) for p in m["poses"]], np.int64)
            if "lid" in z and m["lid_groups"] != groups:
                raise ValueError("Inconsistent lid mapping")
            return {
                "vi": tensor(vi),
                "fi": tensor(fi),
                "counts": counts,
                "images": tensor(z["images"][:n]),
                "labels": tensor(lut[z["labels"][:n]]),
                "targets": tensor(z["vertices"]),
                "pose_ids": tensor(lut),
                "weights": weights,
                "faces": tensor(z["faces"]),
                "lids": tensor(z["lid"]) if "lid" in z else None,
                "radius": tensor(z["radius"]) if "radius" in z else None,
                "uv": tensor(z["uv"]) if "uv" in z else None,
            }


def batches(folders, device, stream=False):
    sources = [read_json(d / "source.json") for d in folders]
    validate_sources(sources)
    caps = capacity(sources)
    poses = list(dict.fromkeys(p for m in sources for p in m["poses"]))
    groups = next((m["lid_groups"] for m in sources if "lid_groups" in m), [])
    meta = {"parts": caps, "poses": poses, "lid_groups": groups, "sources": sources}
    meta["radius_count"] = max(s.get("radius_count", 0) for s in sources)
    if any(m.get("corner_uv") for m in sources):
        meta["corner_uv"] = True
    reader = PackReader(folders, device, meta)
    batches = reader if stream else list(reader)
    hashes = [
        hashlib.sha256((d / "pack.npz").read_bytes()).hexdigest() for d in folders
    ]
    return meta, batches, hashes


class JointHead(DirectHead):
    def __init__(self, meta, width):
        super().__init__(
            meta["parts"], meta["poses"], width, lids=len(meta["lid_groups"])
        )
        # Vertex and face lengths each have two base-256 digits. Absent slots learn (0,0).
        self.lengths = nn.Linear(8, 4 * 256 * len(self.parts))
        self.xyz = nn.Linear(8 * len(self.poses), self.xyz.out_features)
        nn.init.zeros_(self.xyz.weight)
        nn.init.zeros_(self.xyz.bias)
        self.radius = None
        self.uv = None
        if meta.get("corner_uv"):
            self.uv = nn.Linear(8, len(self.face_queries) * 8)
            nn.init.zeros_(self.uv.weight)
            nn.init.zeros_(self.uv.bias)
        if meta.get("radius_count"):
            self.radius = nn.Linear(8, meta["radius_count"])
            nn.init.zeros_(self.radius.weight)
            nn.init.zeros_(self.radius.bias)

    def encode(self, images):
        h = self.encoder(images)
        return self.pose(h), torch.tanh(3 * self.identity(h))

    def lid_weights(self, code):
        if self.uv is None:
            return super().lid_weights(code)
        return self.lids(code * 0.25).reshape(len(code), self.parts[0][1], -1)

    def corner_uv(self, code, rows):
        return self.uv(code * 0.25).view(len(code), -1, 4, 2)[:, rows]

    def coordinates(self, code, pose):
        # Bilinear image x control interactions to allow different motions per anatomy.
        control = F.one_hot(pose, len(self.poses)).float()
        factors = control[:, :, None] * code[:, None, :]
        return self.xyz(factors.flatten(1) * 0.25).reshape(len(code), -1, 3)

    def topology(self, code, rows=None):
        q = self.face_queries if rows is None else self.face_queries[rows]
        scale, shift = self.condition(code).chunk(2, -1)
        h = q[None] * (1 + scale[:, None]) + 0.05 * shift[:, None]
        return self.corners(h).reshape(len(code), len(q), 4, 2, self.radix)

    def count_logits(self, code):
        return self.lengths(code).reshape(len(code), len(self.parts), 2, 2, 256)

    def forward(self, images):
        scores, code = self.encode(images)
        pose = scores.argmax(-1)
        sizes = pointers(self.count_logits(code).argmax(-1), 256) + 1
        return (
            self.coordinates(code, pose),
            pointers(self.topology(code).argmax(-1), self.radix),
            pose,
            sizes,
        )


def loss_joint(net, b, rl):
    h = net.encoder(b["images"])
    if rl:
        h = h.detach()
    scores = net.pose(h)
    code = torch.tanh(3 * net.identity(h))
    if rl:
        code = code.detach()
    labels = b["labels"]
    xyz = net.coordinates(code, labels)[:, b["vi"]]
    match = (labels[:, None] == b["pose_ids"]).long().argmax(1)
    ref = b["targets"][match]
    mse = ((xyz - ref).square().sum(-1) * b["weights"]).sum(1).mean()
    rows = b["fi"]
    sample = code[torch.randint(len(code), (1,), device=code.device)]
    logits = net.topology(sample, rows)[0]
    ce = F.cross_entropy(logits.flatten(0, -2), digits(b["faces"], net.radix).flatten())
    pose_ce = F.cross_entropy(scores, labels, label_smoothing=0.01)
    sizes = net.count_logits(code)
    size_ce = F.cross_entropy(
        sizes.flatten(0, -2),
        digits(b["counts"] - 1, 256).expand(len(code), -1, -1, -1).flatten(),
    )
    loss = 100 * mse + ce + pose_ce + size_ce + 0.2 * code.var(0, unbiased=False).mean()
    if b["lids"] is not None:
        loss = (
            loss
            + 100
            * (net.lid_weights(code)[:, : len(b["lids"])] - b["lids"]).square().mean()
        )
    if b["radius"] is not None:
        r = b["radius"] * 1000
        loss = loss + (net.radius(code * 0.01)[:, : len(r)] - r).square().mean()
    if b["uv"] is not None:
        loss = loss + 20 * (net.corner_uv(sample, rows) - b["uv"]).square().mean()
    stats = torch.stack([mse.sqrt(), ce, pose_ce, size_ce])
    if rl:
        # Condition each rollout on the same input and the same sampled face row.
        k = 8
        dist = torch.distributions.Categorical(logits=scores / 2)
        actions = dist.sample((k,))
        with torch.no_grad():
            verts = net.coordinates(code.repeat(k, 1), actions.flatten())[
                :, b["vi"]
            ].view(k, *xyz.shape)
            valid = (actions[..., None] == b["pose_ids"]).any(-1)
            reward = (
                -((verts - ref).norm(dim=-1) * b["weights"]).sum(-1).clamp_max(0.1)
                * 100
                - valid.logical_not().float()
            )
        pg = leave_one_out(dist.log_prob(actions), reward)
        pick = torch.randint(len(rows), (512,), device=code.device)
        dist = torch.distributions.Categorical(logits=logits[pick] / 2)
        tokens = dist.sample((k,))
        pred = pointers(tokens, net.radix)
        truth = b["faces"][pick]
        same = pred == truth
        nxt = same.roll(-1, -1)
        nxt[..., 2] = torch.where(truth[:, 3] < 0, same[..., 0], nxt[..., 2])
        edge = (same & nxt & (truth >= 0)).float().sum(-1) / (truth >= 0).sum(-1)
        credit = edge + same.all(-1).float()
        pg = pg + leave_one_out(dist.log_prob(tokens).sum((-1, -2)), credit)
        dist = torch.distributions.Categorical(logits=sizes / 2)
        tokens = dist.sample((k,))
        correct = (pointers(tokens, 256) + 1 == b["counts"]).all(-1).float()
        pg = pg + leave_one_out(dist.log_prob(tokens).sum((-1, -2)), correct)
        stats = torch.cat(
            [stats, torch.stack([pg, reward.mean(), credit.mean(), correct.mean()])]
        )
        loss = loss + 0.05 * pg
    return loss, stats.detach()
