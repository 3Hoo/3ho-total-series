"""Single image to native globe controls, ordered artist corners and welded region weights."""

import argparse
import hashlib
import json
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from ..lora import LoRALinear
from .data import ROOT, read_json, validate_sources
from .identity import normalize
from .model import digits, leave_one_out, pointers
from .orientation import directions, global_faces
from .patches import DINO_SHA256, descriptors, load_dinov2, pixels
from .train import lease

DATA = ROOT / "runs/direct/vincent"
OUT = ROOT / "runs/direct/portrait_v1"
RANK = 20


def checksum(a):
    return hashlib.sha256(np.ascontiguousarray(a, dtype="<i8").tobytes()).hexdigest()


def source():
    meta = read_json(DATA / "source.json")
    validate_sources([meta])
    if meta["family"] != "studio-vincent" or meta["counts"] != [72, 12, 12]:
        raise ValueError("Unexpected source or fold")
    names = [name for k in ("train", "view_dev", "test") for name in meta[k]]
    if names != [f"frame_{i:04d}.png" for i in range(288)]:
        raise ValueError("Capture order changed")
    return meta


class Corners(nn.Module):
    """One learned topology per artist rig, not an image-specific retopology."""

    def __init__(self, meta):
        super().__init__()
        nf = sum(m for _, _, m in meta["parts"])
        self.query = nn.Parameter(torch.randn(nf, 96) * 0.15)
        self.mlp = LoRALinear(nn.Linear(96, 512), rank=4)
        self.regions = nn.Parameter(
            torch.zeros(meta["parts"][0][1], len(meta["lid_groups"]))
        )

    def forward(self, rows=None):
        q = self.query if rows is None else self.query[rows]
        return self.mlp(q).reshape(-1, 4, 2, 64)


def train_topology(args):
    meta = source()
    torch.manual_seed(6117)
    with np.load(DATA / "topology.npz", allow_pickle=False) as t:
        faces = torch.tensor(t["faces"], device=args.device)
        uv = torch.tensor(t["uv"])
        regions = torch.tensor(t["lid"], device=args.device)
    token = digits(faces, 64)
    if token.max() >= 64:
        raise ValueError("Index overflow")
    model = Corners(meta).to(args.device)
    args.out.mkdir(exist_ok=True, parents=True)
    dest = args.out / "corners.pt"
    if dest.exists():
        raise FileExistsError(dest)
    opt = torch.optim.Adam(model.parameters(), lr=0.018)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, args.steps, eta_min=0.001)
    for step in range(1, args.steps + 1):
        logits = model()
        ce = F.cross_entropy(logits.flatten(0, 2), token.flatten())
        loss = ce + 100 * F.mse_loss(model.regions, regions)
        if step > args.steps - args.rl:
            rows = torch.randint(len(faces), (192,), device=args.device)
            dist = torch.distributions.Categorical(logits=logits[rows] / 3)
            choices = dist.sample((6,))
            correct = pointers(choices, 64) == faces[rows]
            reward = correct.float().mean(-1) + correct.all(-1).float()
            pg = leave_one_out(dist.log_prob(choices).sum((-1, -2)), reward)
            loss = loss + 0.01 * pg
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        sched.step()
        if step % 100 == 0 or step in (1, args.steps):
            with torch.no_grad():
                wrong = (pointers(model().argmax(-1), 64) != faces).any(-1).sum()
                err = (model.regions - regions).abs().max()
                row = {"step": step, "wrong": int(wrong), "region_max": float(err)}
                if step > args.steps - args.rl:
                    row.update(
                        policy=float(pg.detach()),
                        reward_std=float(reward.std(0).mean()),
                    )
                print(row, flush=True)
                with (args.out / "corners.jsonl").open("a") as f:
                    print(json.dumps(row), file=f)
    if int(wrong) or float(err) > 1e-4:
        raise ValueError("Topology training did not converge")
    torch.save(
        {
            "model": model.state_dict(),
            "meta": meta,
            "digest": checksum(faces.cpu()),
            "uv": uv,
        },
        dest,
    )


def decode_topology(ck, device):
    validate_sources([ck["meta"]])
    net = Corners(ck["meta"]).to(device)
    net.load_state_dict(ck["model"])
    with torch.no_grad():
        top = pointers(net().argmax(-1), 64).cpu().numpy()
        region = net.regions.clamp(0, 1).cpu().numpy()
    if checksum(top) != ck["digest"]:
        raise ValueError("Incorrect connectivity, cannot use authored UV")
    return top, region


def read_view(frame, meta, sample, action):
    with (
        np.load(frame.with_suffix(".npz"), allow_pickle=False) as capture,
        np.load(
            frame.parent / "patches" / (frame.name + ".npz"), allow_pickle=False
        ) as cache,
    ):
        if (
            capture["source"].item() != meta["source_sha256"]
            or int(capture["sample"]) != sample
            or int(capture["action"]) != action
            or cache["encoder"].item() != DINO_SHA256
            or cache["sha"].item()
            != hashlib.sha256(frame.with_suffix(".png").read_bytes()).hexdigest()
        ):
            raise ValueError(frame)
        return cache["patches"], float(capture["yaw"])


def read_fold(start, end, meta, device):
    states, labels, yaws, style = [], [], [], []
    for i in range(start, end):
        with np.load(DATA / "controls" / f"rig_{i:03d}.npz", allow_pickle=False) as z:
            states.append(torch.as_tensor(z["vertices"], device=device))
            labels.extend(z["views"][:, 0].astype(int))
            yaws.extend(z["views"][:, 1])
            style.append(z["params"])
    if len(np.unique(style, axis=0)) != len(style) or min(
        np.bincount(labels, minlength=len(meta["poses"]))
    ) != len(labels) // len(meta["poses"]):
        raise ValueError("Unbalanced fold or repeated shape")
    return (
        torch.stack(states),
        np.array(labels),
        np.array(yaws),
        torch.tensor(np.stack(style), device=device, dtype=torch.float32),
    )


def bank(meta, device, indices, labels, yaws, begin=0, balanced=False):
    # Preallocate the compact bank on the training device. Do not stage a second
    # full copy in system RAM. No rejected training images enter the bank.
    records = []
    extra = []
    for i in indices:
        for j in range(3):
            k = i * 3 + j
            path = DATA / f"frame_{3 * begin + k:04d}"
            records.append((path, begin + i, labels[k], yaws[k]))
        if balanced:
            if begin != 0 or i >= 72:
                raise ValueError("Extra actions must be training only")
            for action in range(12):
                if action in labels[i * 3 : i * 3 + 3]:
                    continue
                path = DATA / "actions" / f"frame_{len(extra):04d}"
                extra.append((path, i, action, None))
    records += extra
    x = torch.empty(len(records), 2048, 24, 24, dtype=torch.float16, device=device)
    angles = []
    for i, (file, sample, action, expected) in enumerate(records):
        image, angle = read_view(file, meta, sample, action)
        if expected is not None and angle != expected:
            raise ValueError(file)
        x[i].copy_(torch.from_numpy(image))
        angles.append(angle)
    return (
        x,
        torch.tensor([r[2] for r in records], device=device, dtype=torch.long),
        torch.tensor(angles, device=device).deg2rad(),
        torch.tensor([r[1] for r in records], device=device),
    )


def rig_basis(values, rank):
    x = values.flatten(1)
    mean = x.mean(0)
    x = x - mean
    _, u = torch.linalg.eigh(x @ x.T)
    u = u[:, -rank:]
    scale = (len(x) - 1) ** 0.5
    return mean, (u.T @ x) / scale, u * scale


class Globe(nn.Module):
    def __init__(self, meta):
        super().__init__()
        self.npose = len(meta["poses"])
        size = sum(n for _, n, _ in meta["parts"]) * 3 * self.npose
        self.register_buffer("mean", torch.zeros(size))
        self.register_buffer("basis", torch.zeros(RANK, size))
        self.feature = nn.Sequential(
            nn.Conv2d(2048, 80, 1),
            nn.GroupNorm(8, 80),
            nn.GELU(),
            nn.Conv2d(80, 48, 3, padding=1),
            nn.GroupNorm(6, 48),
            nn.GELU(),
        )
        self.global_shape = nn.Sequential(
            nn.Conv2d(48, 16, 1),
            nn.AvgPool2d(3),
            nn.Flatten(),
            LoRALinear(nn.Linear(1024, 128), rank=6),
            nn.LayerNorm(128),
            nn.GELU(),
        )
        self.pose = nn.Sequential(
            nn.Conv2d(48, 24, 1),
            nn.AvgPool2d(2),
            nn.Flatten(),
            nn.Dropout(0.2),
            LoRALinear(nn.Linear(24 * 7 * 8, 128), rank=6),
            nn.LayerNorm(128),
            nn.GELU(),
            nn.Linear(128, self.npose),
        )
        self.shape = nn.Linear(128, RANK)
        self.aux = nn.Linear(128, 11)

    def forward(self, x):
        h = self.feature(x.float() * 32)
        g = self.global_shape(h)
        return self.shape(g), self.pose(h[:, :, 4:18, 4:20]), self.aux(g)

    def decode(self, z):
        return normalize(
            (self.mean + z @ self.basis).reshape(len(z), self.npose, -1, 3)
        )


def accepted(states, ref, faces):
    return torch.cat(
        [
            ((directions(batch, faces) * ref).sum(-1) > 0.05).all((1, 2))
            for batch in states.split(4)
        ]
    )


def reward_pose(logits, pred, target, labels):
    policy = torch.distributions.Categorical(logits=logits / 2)
    sample = policy.sample((8,))
    with torch.no_grad():
        idx = torch.arange(len(labels), device=labels.device)
        # Maximal displacement rewards small structures such as a single eyelid.
        err = (pred - target[idx, labels][:, None]).norm(dim=-1)
        value = -err.mean(-1) * 10 - err.amax(-1) * 4
        score = value[idx, sample] + (sample == labels).float() * 0.5
    return leave_one_out(policy.log_prob(sample), score), score.std(0).mean()


def offsets(pred):
    return pred[:, 1:] - pred[:, :1]


def train(args):
    out = args.out
    if (out / "best.pt").exists():
        raise FileExistsError(out)
    seed = 927
    device = args.device
    torch.manual_seed(seed)
    start = time.monotonic()
    out.mkdir(exist_ok=True, parents=True)
    ck = torch.load(
        (out if (out / "corners.pt").exists() else OUT) / "corners.pt",
        map_location="cpu",
        weights_only=True,
    )
    meta = source()
    if ck["meta"] != meta:
        raise ValueError("Source metadata changed")
    f, w = decode_topology(ck, device)
    net = Globe(meta).to(device)
    n = meta["parts"][0][1]
    faces = torch.tensor(global_faces(meta["parts"], f), device=device)
    v, labels, angles, params = read_fold(0, 84, meta, device)
    ref = directions(v[0], faces)
    keep = accepted(v[:72], ref, faces)
    ids = keep.nonzero().flatten()
    print(
        "training settings",
        len(ids),
        "excluded",
        (~keep).nonzero().flatten().tolist(),
        flush=True,
    )
    if len(ids) <= RANK:
        raise ValueError("Insufficient stable native captures")
    x, y, yaw, owners = bank(
        meta, device, ids.tolist(), labels, angles, balanced=args.balanced
    )
    xdev, ydev, _, _ = bank(meta, device, range(72, 84), labels, angles)
    choices = torch.stack([torch.where(owners == i)[0] for i in ids])
    with torch.no_grad():
        mean, basis, z = rig_basis(v[ids], RANK)
        net.mean.copy_(mean)
        net.basis.copy_(basis)
        # Hold out entire shape configurations, including every view of a setting.
        scale = params[ids].std(0).clamp_min(1e-5)
        target = torch.zeros((len(v), RANK), device=device)
        target[ids] = z
        fragile = torch.zeros(len(faces), dtype=torch.bool, device=device)
        for batch in v[ids].split(3):
            fragile |= ((directions(batch, faces) * ref).sum(-1) < 0.85).any((0, 1))
        weight = torch.ones(v.size(2), device=device)
        weight[:n] += torch.tensor(w, device=device).amax(-1) * 2
        weight[n : n + 72] = 5
        weight /= weight.mean()
    opt = torch.optim.AdamW(net.parameters(), lr=0.00085, weight_decay=0.01)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(
        opt, args.steps, eta_min=0.00002
    )
    best = float("inf")
    for step in range(1, args.steps + 1):
        net.train()
        rows = choices[torch.randint(len(ids), (3,), device=device)]
        cols = torch.rand(rows.shape, device=device).argsort(dim=1)[:, :3]
        idx = rows.gather(1, cols).flatten()
        style = owners[idx]
        patches = x[idx].float()
        code, logits, aux = net(F.dropout2d(patches, 0.10, training=True))
        pred = net.decode(code)
        gold = v[style]
        location = ((pred - gold).square().sum(-1) * weight).mean()
        motion = ((offsets(pred) - offsets(gold)).square().sum(-1) * weight).mean()
        consistent = code.view(-1, 3, RANK)[:, :, -8:].var(1).mean()
        paired = pred[:, 0].reshape(-1, 3, v.size(2), 3).var(1).mean()
        # Repeat only measured controls and derive latent supervision in the training fold.
        aux_target = torch.cat(
            (params[style] / scale, torch.stack((yaw[idx].sin(), yaw[idx].cos()), -1)),
            1,
        )
        loss = (
            F.cross_entropy(logits, y[idx], label_smoothing=0.025)
            + 400 * location
            + 2500 * motion
            + 200 * paired
            + 0.01 * consistent
            + 0.07 * F.mse_loss(code, target[style])
            + 0.08 * F.mse_loss(aux, aux_target)
        )
        if fragile.any():
            margins = (directions(pred, faces[fragile]) * ref[:, fragile]).sum(-1)
            loss = loss + 0.05 * F.relu(0.25 - margins.flatten(1).amin(1)).mean()
        policy = variance = None
        if step > args.steps - args.rl:
            policy, variance = reward_pose(logits, pred, gold, y[idx])
            loss = loss + 0.025 * policy
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0, error_if_nonfinite=True)
        opt.step()
        schedule.step()
        if step % 50 == 0 or step in (1, args.steps, args.steps - args.rl):
            net.eval()
            with torch.no_grad():
                codes, logits = [
                    torch.cat(a)
                    for a in zip(
                        *(net(part)[:2] for part in xdev.split(6)), strict=True
                    )
                ]
                estimate = net.decode(codes)
                truth = v[72:].repeat_interleave(3, 0)
                error = float(
                    (estimate[:, 0, :n] - truth[:, 0, :n]).norm(dim=-1).mean()
                )
                motion_error = float(
                    (offsets(estimate) - offsets(truth)).norm(dim=-1).mean()
                )
                ce = float(F.cross_entropy(logits, ydev))
                acc = int((logits.argmax(-1) == ydev).sum())
                rejects = int((~accepted(estimate, ref, faces)).sum())
                score = error + motion_error * 10 + 0.015 * ce + 0.002 * rejects
                row = {
                    "step": step,
                    "seconds": round(time.monotonic() - start, 1),
                    "dev_skin": error,
                    "dev_motion": motion_error,
                    "dev_pose": acc,
                    "dev_reject": rejects,
                    "score": score,
                    "peak_mib": torch.cuda.max_memory_allocated() // 2**20
                    if device.startswith("cuda")
                    else 0,
                }
                if policy is not None:
                    row.update(policy=float(policy), reward_std=float(variance))
                print(row, flush=True)
                with (out / "metrics.jsonl").open("a") as log:
                    print(json.dumps(row), file=log)
                state = {
                    "step": step,
                    "encoder": DINO_SHA256,
                    "seed": seed,
                    "model": net.state_dict(),
                    "topology": ck,
                    "reference": ref.cpu(),
                    "training_ids": ids.cpu(),
                    "sft": args.steps - args.rl,
                    "balanced": args.balanced,
                }
                if score < best:
                    torch.save(state, out / "best.pt")
                    best = score
                if step == args.steps - args.rl:
                    torch.save(state, out / "sft.pt")
                if step == args.steps:
                    torch.save(state, out / "last.pt")


def restore(checkpoint, device):
    ck = torch.load(checkpoint, map_location="cpu", weights_only=True)
    if ck["encoder"] != DINO_SHA256:
        raise ValueError("Encoder mismatch")
    top = ck["topology"]
    meta = top["meta"]
    faces, regions = decode_topology(top, device)
    net = Globe(meta).to(device)
    net.load_state_dict(ck["model"])
    return net.eval(), ck, faces, regions


def layout(ck, faces, controls):
    meta = ck["topology"]["meta"].copy()
    f = torch.tensor(global_faces(meta["parts"], faces), device=controls.device)
    dots = (directions(controls, f) * ck["reference"].to(controls.device)).sum(-1)
    meta.update(
        orientation_outliers_by_control=(dots <= 0).sum(-1).tolist(),
        min_normal_dot=float(dots.min()),
        globe_step=ck["step"],
        center=[0.0, 0.0, 0.0],
        scale=1.0,
        _uv=ck["topology"]["uv"].numpy(),
    )
    meta["changes"] += (
        " Learned coordinates, native control states, ordered face indices and region weights. Authored corner UV where available. No hair, glasses or texture prediction."
    )
    return meta


@torch.inference_mode()
def predict(args):
    from .adaptive import decode_export

    net, ck, faces, regions = restore(args.checkpoint, args.device)
    enc = load_dinov2(args.device).requires_grad_(False)
    if args.anatomy:
        from .transfer import apply_transfer, read_model

        transfer = read_model(args.anatomy, args.checkpoint)
        depth_net = None
        if "depth_encoder" in transfer:
            from .depth_signal import checked
            depth_net = checked(transfer, args.device)
    policy = json.loads(args.rings.read_text()) if args.rings else None
    for path in args.images:
        feat = descriptors(enc, pixels(path)[None].to(args.device)).half()
        code, logits, _ = net(feat)
        controls = net.decode(code)[0]
        detail = {}
        if args.anatomy:
            values, detail = apply_transfer(
                controls.cpu().numpy(),
                net.mean.view_as(controls).cpu().numpy(),
                ck["topology"]["meta"]["parts"],
                faces,
                ck["reference"].cpu().numpy(),
                feat[0].cpu().numpy(),
                transfer,
                policy,
                depth=depth_net([path])[0] if depth_net is not None else None,
            )
            controls = torch.as_tensor(values, device=args.device)
        elif policy is not None and policy.get("clearance"):
            from .clearance import separate

            value, detail = separate(
                controls.cpu().numpy(),
                ck["parts"] if "parts" in ck else ck["topology"]["meta"]["parts"],
                faces,
                ck["reference"].numpy(),
                policy.get("bite", "rigid"),
            )
            controls = torch.as_tensor(value, device=args.device)
        meta = layout(ck, faces, controls)
        if detail:
            meta.update(detail)
            if args.anatomy:
                meta["changes"] += (
                    " Learned cross-rig anatomical transfer. Vincent connectivity, region weights and source UV."
                )
        pose = int(logits[0].argmax())
        meta["predicted_pose"] = meta["poses"][pose]
        if args.pose:
            pose = meta["poses"].index(args.pose)
            meta["manual_pose"] = args.pose
        v = controls.cpu().numpy()
        dest = args.out / path.stem
        decode_export(dest, meta, v, faces, regions, pose, args.rings)
        print(dest, meta["poses"][pose], meta["min_normal_dot"])


@torch.inference_mode()
def calibrate(args):
    from .audit_identity import attributes, calibration_inputs, summary

    net, ck, faces, regions = restore(args.checkpoint, args.device)
    meta = ck["topology"]["meta"]
    inputs, tokens = calibration_inputs([meta], args.device, batch_size=1)
    controls = net.decode(net(tokens.half())[0])
    donor = (
        net.mean.view(len(meta["poses"]), -1, 3)[0, : meta["parts"][0][1]].cpu().numpy()
    )
    rows = []
    for i, (name, view, _, skin, credit, url) in enumerate(inputs):
        local = layout(ck, faces, controls[i])
        raw = controls[i].cpu().numpy()
        other = controls[(i + 3) % len(inputs), 0].cpu().numpy()
        row = attributes(local, (raw[0], faces, regions, 0, raw), (other,), skin, donor)
        row.update(case=name, view=view, credit=credit, source=url)
        rows.append(row)
    info = summary(rows)
    print(info)
    args.checkpoint.with_suffix(".calibration.json").write_text(
        json.dumps(
            {
                "summary": info,
                "rows": rows,
                "prior": "mean of admitted Vincent training settings",
                "step": ck["step"],
            },
            indent=2,
        ),
        encoding="utf8",
    )


@torch.inference_mode()
def audit(args):
    from .infer import validate_prediction

    net, ck, faces, regions = restore(args.checkpoint, args.device)
    dev = args.fold == "dev"
    begin, end = (72, 84) if dev else (84, 96)
    meta = source()
    if meta != ck["topology"]["meta"]:
        raise ValueError("Source metadata drift")
    v, labels, angles, _ = read_fold(begin, end, meta, args.device)
    x, y, _, _ = bank(
        meta, args.device, range(end - begin), labels, angles, begin=begin
    )
    original = []
    for i in range(96):
        with np.load(DATA / "controls" / f"rig_{i:03d}.npz", allow_pickle=False) as z:
            original.append(z["params"])
    if len(np.unique(original, axis=0)) != 96:
        raise ValueError("Rig overlap")
    with np.load(DATA / "topology.npz", allow_pickle=False) as z:
        if not np.array_equal(faces, z["faces"]) or not np.array_equal(
            ck["topology"]["uv"].numpy(), z["uv"]
        ):
            raise ValueError("Connectivity or UV mismatch")
        region_error = float(np.abs(regions - z["lid"]).max())
    t = torch.tensor(global_faces(meta["parts"], faces), device=args.device)
    n = meta["parts"][0][1]
    template = net.mean.view(1, len(meta["poses"]), -1, 3)
    code, logits, _ = net(x)
    controls = net.decode(code)
    truth = v.repeat_interleave(3, 0)
    active = logits.argmax(-1)
    # Compare the correct image against another shape configuration of identical pose.
    idx = torch.arange(len(y), device=args.device)
    shuffled = idx.clone()
    for action in range(len(meta["poses"])):
        subset = idx[y == action]
        shuffled[subset] = subset.roll(1)
    if (shuffled // 3 == idx // 3).any():
        raise ValueError("Non-independent control")

    def skin_p95(p):
        return (p[:, 0, :n] - truth[:, 0, :n]).norm(dim=-1).quantile(0.95, dim=-1) / 2

    prior = skin_p95(template)
    matched = skin_p95(controls)
    swapped = skin_p95(controls[shuffled])
    active_error = (controls[idx, active] - truth[idx, y]).norm(dim=-1).quantile(
        0.95, dim=-1
    ) / 2
    gesture_err = (offsets(controls) - offsets(truth)).norm(dim=-1)
    groups_error = {}
    for j, label in enumerate(meta["lid_groups"]):
        mask = torch.tensor(regions[:, j] > 0.35, device=args.device)
        groups_error[label] = float(gesture_err[:, :, :n][:, :, mask].mean())
    cases = []
    for i in range(len(y)):
        a = controls[i]
        b = truth[i]
        local = layout(ck, faces, a)
        predicted = a.cpu().numpy()
        pose = int(active[i])
        diff = (directions(a, t) * directions(b, t)).sum(-1)
        reference = (directions(b, t) * ck["reference"].to(a.device)).sum(-1)
        row = {
            "frame": 3 * begin + i,
            "target": meta["poses"][int(y[i])],
            "pose": meta["poses"][pose],
            "pose_correct": bool(active[i] == y[i]),
            "skin": float(matched[i]),
            "active": float(active_error[i]),
            "mean_prior": float(prior[i]),
            "swapped": float(swapped[i]),
            "swapped_frame": int(shuffled[i]) + 3 * begin,
            "normal_opposed": int((diff <= 0).sum()),
            "native_outliers": int((reference <= 0).sum()),
            "predicted_outliers": sum(local["orientation_outliers_by_control"]),
        }
        try:
            row["export"] = bool(
                validate_prediction(
                    local, predicted[pose], faces, regions, pose, predicted
                )[3]
            )
        except ValueError as exc:
            row.update(export=False, error=str(exc))
        cases.append(row)
    report = {
        "fold": args.fold,
        "step": ck["step"],
        "train_count": len(ck["training_ids"]),
        "views": len(y),
        "exact_connectivity": True,
        "region_max": region_error,
        "mean_skin": float(matched.mean()),
        "static_mean": float(prior.mean()),
        "shuffled": float(swapped.mean()),
        "beats_prior": int((matched < prior).sum()),
        "beats_shuffle": int((matched < swapped).sum()),
        "mean_active": float(active_error.mean()),
        "motion_mean": float(gesture_err.mean()),
        "group_motion": groups_error,
        "pose_correct": int((active == y).sum()),
        "export": sum(r["export"] for r in cases),
        "opposed": sum(r["normal_opposed"] for r in cases),
        "reference_outliers": sum(r["native_outliers"] for r in cases),
        "cases": cases,
    }
    print({k: v for k, v in report.items() if k != "cases"})
    args.checkpoint.with_suffix(f".{args.fold}.json").write_text(
        json.dumps(report, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument(
        "--rings", type=Path, help="Path to the conditional strip policy JSON"
    )
    p.add_argument(
        "mode", choices=("topology", "train", "audit", "predict", "calibrate")
    )
    p.add_argument("images", type=Path, nargs="*")
    p.add_argument("--checkpoint", type=Path, default=OUT / "best.pt")
    p.add_argument("--fold", choices=["dev", "test"], default="dev")
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--pose")
    p.add_argument("--anatomy", type=Path)
    p.add_argument("--balanced", action="store_true")
    p.add_argument("--steps", type=int)
    p.add_argument("--rl", type=int)
    p.add_argument("--device", default="cuda")
    args = p.parse_args()
    if args.steps is None:
        args.steps = 850 if args.mode == "topology" else 1300
    if args.rl is None:
        args.rl = 130 if args.mode == "topology" else 250
    if not 0 <= args.rl < args.steps:
        p.error("Expected 0 <= rl < steps")
    if args.mode == "predict" and not args.images:
        p.error("Image path required")
    with lease(args.device):
        {
            "topology": train_topology,
            "train": train,
            "audit": audit,
            "calibrate": calibrate,
            "predict": predict,
        }[args.mode](args)
