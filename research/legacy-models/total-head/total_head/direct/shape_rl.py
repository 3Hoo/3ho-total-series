"""On-policy continuous shape optimization on licensed production rig observations."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F

from .anatomy import BANDS, compose
from .continuous import load_controls
from .data import ROOT, read_json
from .identity import DEV_END, TRAIN_END, normalize, read_views
from .infer import load
from .joint import indices
from .model import leave_one_out
from .orientation import directions, global_faces
from .spatial import MID, slices
from .train import lease


def sample_shape(mu, k=6):
    std = torch.full_like(mu, 0.035)
    std[:, -BANDS * 3 :] = 0.012
    dist = torch.distributions.Normal(mu, std)
    actions = dist.sample((k,))
    return actions, dist.log_prob(actions).sum(-1)


def decode_shape(net, coarse, n, actions):
    code, field = actions[:, : -BANDS * 3], actions[:, -BANDS * 3 :]
    dv = (net.mean + code @ net.basis).view(len(code), 8, -1, 3)
    return normalize(compose(coarse + dv, n, field.view(len(code), BANDS, 3)))


def scores(pred, target, n, points, faces, ref):
    # Group error by anatomical region. Reward the least accurate facial group,
    # and account for extreme face normal failures as discrete events.
    surface = (pred[:, 0, :n] - target[:, 0, :n]).norm(dim=-1)
    skin = surface.kthvalue(int(n * 0.95), dim=1).values
    offsets = pred[:, :, points] - target[:, :, points]
    parts = offsets.norm(dim=-1).mean((1, 3)).amax(-1)
    dot = (directions(pred, faces) * ref).sum(-1)
    worst = dot.flatten(1).amin(1)
    reward = (
        -10 * skin - 5 * parts - 0.4 * (worst <= 0).float() - 0.1 * F.relu(0.2 - worst)
    )
    surrogate = surface.mean(-1) + 0.7 * parts + 0.015 * F.relu(0.25 - worst)
    return reward, surrogate, worst


def run(args):
    torch.manual_seed(1948)
    device = args.device
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    if (out / "best.pt").exists():
        raise FileExistsError("Choose new output")
    joint, meta = load(args.joint, device)
    net, book, ck = load_controls(args.seed_model, args.joint, device)
    if not ck.get("regional") or not ck.get("identity"):
        raise ValueError("Expected a trained regional identity model")
    src = read_json(MID / "source.json")
    n = src["parts"][0][1]
    vi, _ = indices(meta["parts"], src["parts"])
    pose_ids = torch.tensor(
        [meta["poses"].index(p) for p in src["poses"]] + [0, 0, 0], device=device
    )
    with torch.no_grad():
        coarse = joint.coordinates(book[ck["identity_source"]].expand(8, -1), pose_ids)[
            :, vi
        ]
    x, v, _, _, _ = read_views(
        ROOT / "runs/direct" / ck["capture"], device, src, DEV_END
    )
    ref = ck["face_dirs"].to(device)
    with np.load(MID / "pack.npz", allow_pickle=False) as z:
        faces = torch.tensor(global_faces(src["parts"], z["faces"]), device=device)
    fragile = torch.zeros(len(faces), device=device, dtype=torch.bool)
    for batch in v[:TRAIN_END:2].split(8):
        fragile |= ((directions(batch, faces) * ref).sum(-1) < 0.8).any((0, 1))
    faces = faces[fragile]
    ref = ref[:, fragile]
    slots = slices(src["parts"])
    points = torch.stack(
        [
            torch.linspace(sl.start, sl.stop - 1, 48, device=device).round().long()
            for name, sl in slots.items()
            if name != "Skin"
        ]
    )
    # Update the two coordinate heads while preserving pose, landmarks and masks.
    net.requires_grad_(False)
    params = []
    for layer in (net.coeff, net.profile, net.frame):
        layer.requires_grad_(True)
        params.extend(layer.parameters())
    opt = torch.optim.AdamW(params, lr=0.00016, weight_decay=0.001)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, args.steps, eta_min=1e-5)
    with torch.no_grad():
        anchor = []
        for batch in x[:TRAIN_END].split(16):
            coeff, field = net(batch, latent=True)
            anchor.append(torch.cat((coeff, field.flatten(1)), 1))
        anchor = torch.cat(anchor)

    best = -float("inf")
    pg = rollout_reward = None
    for step in range(args.steps + 1):
        if step % 50 == 0 or step == args.steps:
            with torch.no_grad():
                coeff, field = net(x[TRAIN_END:], latent=True)
                pred = decode_shape(
                    net, coarse, n, torch.cat((coeff, field.flatten(1)), 1)
                )
                reward, _, margin = scores(pred, v[TRAIN_END:], n, points, faces, ref)
                metric = float(reward.mean())
                record = {
                    "step": step,
                    "dev_reward": metric,
                    "dev_orientation_reject": int((margin <= 0).sum()),
                    "dev_skin_mae": float(
                        (pred[:, 0, :n] - v[TRAIN_END:, 0, :n]).norm(dim=-1).mean()
                    ),
                }
                if pg is not None and rollout_reward is not None:
                    record.update(
                        train_pg=float(pg.detach()),
                        reward_std=float(rollout_reward.std(0).mean()),
                    )
                print(record, flush=True)
                with (out / "metrics.jsonl").open("a") as f:
                    print(json.dumps(record), file=f)
                state = dict(
                    ck,
                    model=net.state_dict(),
                    shape_updates=step,
                    rl_weight=args.rl_weight,
                )
                if metric > best:
                    best = metric
                    torch.save(state, out / "best.pt")
                if step == args.steps:
                    torch.save(state, out / "last.pt")
                    break
        pair = torch.randint(TRAIN_END // 2, (4,), device=device) * 2
        ids = torch.cat([pair, pair + 1])
        coeff, field = net(x[ids], latent=True)
        mu = torch.cat((coeff, field.flatten(1)), 1)
        actions, log_prob = sample_shape(mu)
        with torch.no_grad():
            pred = decode_shape(net, coarse, n, actions.flatten(0, 1))
            rollout_reward = scores(
                pred, v[ids].repeat(len(actions), 1, 1, 1), n, points, faces, ref
            )[0].reshape_as(log_prob)
        pg = leave_one_out(log_prob, rollout_reward)
        pred = decode_shape(net, coarse, n, mu)
        _, surrogate, _ = scores(pred, v[ids], n, points, faces, ref)
        drift = (pred[:4] - pred[4:]).square().mean()
        loss = (
            surrogate.mean()
            + 0.2 * (mu - anchor[ids]).square().mean()
            + drift
            + args.rl_weight * pg
        )
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(params, 0.5, error_if_nonfinite=True)
        opt.step()
        sched.step()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("joint", type=Path)
    p.add_argument("seed_model", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--steps", type=int, default=400)
    p.add_argument("--rl-weight", type=float, default=0.002)
    p.add_argument("--device", default="cuda")
    args = p.parse_args()
    with lease(args.device):
        run(args)
