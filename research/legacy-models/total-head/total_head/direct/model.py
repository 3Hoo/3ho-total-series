"""Parallel image-to-indexed-mesh decoder and on-policy objectives."""

import torch
from torch import nn
from torch.nn import functional as F

from ..lora import LoRALinear


def digits(faces, radix):
    # Local vertex IDs, with zero reserved for a triangle's missing fourth corner.
    x = faces + 1
    return torch.stack([x // radix, x % radix], -1)


def pointers(tokens, radix):
    return tokens[..., 0] * radix + tokens[..., 1] - 1


class DirectHead(nn.Module):
    def __init__(self, parts, poses, width=64, rank=4, lids=0):
        super().__init__()
        self.parts, self.poses = parts, poses
        self.radix = 1 << ((max(n for _, n, f in parts if f).bit_length() + 1) // 2)
        self.lids = nn.Linear(8, parts[0][1] * lids) if lids else None
        if lids:
            nn.init.zeros_(self.lids.weight)
            nn.init.zeros_(self.lids.bias)
        nv, nf = sum(n for _, n, _ in parts), sum(n for _, _, n in parts)
        self.encoder = nn.Sequential(
            nn.Conv2d(3, 24, 5, 3, 2),
            nn.GroupNorm(4, 24),
            nn.SiLU(),
            nn.Conv2d(24, 32, 3, 2, 1),
            nn.GroupNorm(4, 32),
            nn.SiLU(),
            nn.Conv2d(32, 48, 3, 2, 1),
            nn.GroupNorm(4, 48),
            nn.SiLU(),
            nn.Conv2d(48, width, 3, 2, 1),
            nn.GroupNorm(4, width),
            nn.SiLU(),
            nn.Identity(),  # 192px crops already reduce to 8x8.
            nn.Flatten(),
            LoRALinear(nn.Linear(64 * width, width), rank),
            nn.LayerNorm(width),
            nn.SiLU(),
        )
        self.pose = nn.Linear(width, len(poses))
        self.identity = LoRALinear(nn.Linear(width, 8), rank)
        # Absolute coordinate regression. No V0, face table, target mesh or point cloud input.
        self.xyz = nn.Linear(8 + len(poses) - 1, 3 * nv)
        nn.init.zeros_(self.xyz.bias)
        nn.init.zeros_(self.xyz.weight)
        self.face_queries = nn.Parameter(torch.randn(nf, width) * 0.15)
        self.condition = nn.Linear(8, 2 * width)
        self.corners = LoRALinear(nn.Linear(width, 8 * self.radix), rank)

    def encode(self, images):
        h = self.encoder(images)
        return self.pose(h), self.identity(h).tanh()

    def lid_weights(self, code):
        if self.lids is None:
            return None
        return self.lids(code * 0.01).reshape(len(code), self.parts[0][1], -1)

    def coordinates(self, code, pose):
        controls = F.one_hot(pose, len(self.poses))[:, 1:].float()
        return self.xyz(torch.cat([code * 0.01, controls], -1)).reshape(
            len(code), -1, 3
        )

    def topology(self, code, rows=None):
        q = self.face_queries if rows is None else self.face_queries[rows]
        scale, shift = self.condition(code).chunk(2, -1)
        h = q[None] * (1 + 0.1 * scale[:, None]) + 0.05 * shift[:, None]
        return self.corners(h).reshape(len(code), len(q), 4, 2, self.radix)

    def forward(self, images):
        logits, code = self.encode(images)
        pose = logits.argmax(-1)
        faces = pointers(self.topology(code).argmax(-1), self.radix)
        return self.coordinates(code, pose), faces, pose


def leave_one_out(log_prob, rewards):
    """Group axis first, independent samples conditional on each observation."""
    k = rewards.shape[0]
    if k < 2 or log_prob.shape != rewards.shape:
        raise ValueError("Need aligned groups with >= 2 rollouts")
    advantage = (rewards - rewards.mean(0, keepdim=True)) * (k / (k - 1))
    return -(log_prob * advantage.detach()).mean()


def policy_loss(model, scores, code, target, faces, labels, weights, k=8):
    # Sample actual expression actions. Score decoded positions per semantic slot.
    dist = torch.distributions.Categorical(logits=scores / 2)
    actions = dist.sample((k,))
    with torch.no_grad():
        samples = model.coordinates(code.repeat(k, 1), actions.flatten()).view(
            k, len(code), -1, 3
        )
        error = (samples - target[labels]).norm(dim=-1)
        reward = -(error * weights).sum(-1) * 100
    pose_loss = leave_one_out(dist.log_prob(actions), reward)
    # Local contextual bandit: sample an entire face; reward ordered native edges.
    rows = torch.randint(len(faces), (256,), device=faces.device)
    dist = torch.distributions.Categorical(logits=model.topology(code[:1], rows)[0] / 2)
    sampled = dist.sample((k,))
    with torch.no_grad():
        pred = pointers(sampled, model.radix)
        truth = faces[rows]
        correct = pred == truth
        # A triangle's final directed edge closes to vertex 0.
        nxt = correct.roll(-1, -1)
        tri = truth[:, 3] < 0
        nxt[..., 2] = torch.where(tri, correct[..., 0], nxt[..., 2])
        edges = (correct & nxt & (truth >= 0)).float().sum(-1)
        credit = edges / (truth >= 0).sum(-1) + correct.all(-1).float()
    face_loss = leave_one_out(dist.log_prob(sampled).sum((-1, -2)), credit)
    return pose_loss + face_loss, torch.stack(
        [reward.mean(), credit.mean(), reward.std(0).mean(), credit.std(0).mean()]
    )


def training_loss(model, images, labels, target, faces, weights, rl, lids=None):
    h = model.encoder(images)
    # Prevent policy gradients from shifting an already calibrated coordinate system.
    if rl:
        h = h.detach()
    scores, code = model.pose(h), model.identity(h).tanh()
    if rl:
        code = code.detach()
    vertices = model.coordinates(code, labels)
    # Equal part mass, even for a small brow next to a dense lash.
    mse = ((vertices - target[labels]).square().sum(-1) * weights).sum(-1).mean()
    logits = model.topology(code[torch.randint(len(code), (1,), device=code.device)])[0]
    ce = F.cross_entropy(logits.flatten(0, -2), digits(faces, model.radix).flatten())
    pose_ce = F.cross_entropy(scores, labels, label_smoothing=0.02)
    loss = mse * 100 + ce + pose_ce
    if lids is not None:
        loss = loss + 100 * (model.lid_weights(code) - lids).square().mean()
    stats = torch.stack([mse.sqrt(), ce, pose_ce])
    if rl:
        pg, extra = policy_loss(model, scores, code, target, faces, labels, weights)
        loss = loss + 0.1 * pg
        stats = torch.cat([stats, pg[None], extra])
    return loss, stats.detach()
