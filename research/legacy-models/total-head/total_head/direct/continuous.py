"""Continuous spatial branch and discrete connectivity channel sharing the joint decoder."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from .data import ROOT, rgb
from .decode import decode
from .infer import load
from .joint import indices
from .model import leave_one_out
from .orientation import directions, global_faces, orientation_loss, reference
from .patches import DINO_SHA256, descriptors, load_dinov2, pixels
from .spatial import (
    MID,
    NAMES,
    NATIVE,
    SpatialDecoder,
    centers,
    dataset,
    project,
    slices,
)
from .train import lease


class ControlHead(SpatialDecoder):
    def __init__(self, nv, rank=32, channels=5):
        super().__init__(nv * channels, rank)
        self.channels = channels
        self.action = nn.Sequential(nn.Linear(64, 32), nn.GELU(), nn.Linear(32, 3))
        if channels == 8:
            self.local_action = nn.Sequential(
                nn.Linear(64 + 48 * 9, 96), nn.GELU(), nn.Linear(96, 6)
            )

    def forward(self, patches):
        h = self.proj(patches.float() * 32)
        xy = self.xy.T.view(1, 2, 24, 24).expand(len(h), -1, -1, -1)
        heat = self.heat(torch.cat([h, xy], 1)).flatten(2)
        p = heat.softmax(-1)
        mu = p @ self.xy
        sigma = ((p @ self.xy.square()) - mu.square()).clamp_min(1e-6).sqrt()
        features = self.context(h)
        code = self.coeff(
            torch.cat([features, mu.flatten(1) * 6, sigma.flatten(1) * 6], 1)
        )
        dv = (self.mean + code @ self.basis).reshape(len(h), self.channels, -1, 3)
        if self.channels == 8:
            # Pool a 3x3 neighborhood of DINO features at the estimated mouth center.
            shifts = torch.arange(-1, 2, device=mu.device) / 12
            grid = torch.stack(torch.meshgrid(shifts, shifts, indexing="xy"), -1)
            roi = F.grid_sample(
                h, mu[:, 4, None, None].detach() + grid[None], align_corners=False
            )
            logit = self.local_action(torch.cat([features, roi.flatten(1)], 1))
            scores = torch.cat(
                [logit[:, :3], logit.new_full((len(h), 2), -1e4), logit[:, 3:]], 1
            )
        else:
            scores = self.action(features)
        return dv, heat, mu, scores


@torch.no_grad()
def topology_codes(model, meta, folders):
    # Only eight learned values per source. No copy of a training mesh.
    codes = []
    for src in meta["sources"]:
        folder = folders[src["id"]]
        with np.load(folder / "pack.npz", allow_pickle=False) as z:
            x = torch.tensor(
                z["images"][: len(src["train"])], device=next(model.parameters()).device
            )
            codes.append(model.encode(x)[1].mean(0))
    return torch.stack(codes)


def read_controls(folder, device, facial=False):
    x, v, yaw, _, source = dataset(folder, device)
    closed = []
    mouths = []
    mouth_actions = []
    actions = []
    controls = []
    for i in range(224):
        key = f"frame_{i:04d}"
        d = folder / ("closed" if facial else "controls")
        with (
            np.load(d / (key + ".npz"), allow_pickle=False) as z,
            np.load(d / "patches" / (key + ".npz"), allow_pickle=False) as feat,
        ):
            if (
                feat["encoder"].item() != DINO_SHA256
                or feat["sha"].item()
                != hashlib.sha256((d / (key + ".png")).read_bytes()).hexdigest()
            ):
                raise ValueError("Invalid paired feature")
            closed.append(torch.tensor(feat["patches"], device=device))
            actions.append(z["action"].item())
            if not facial:
                controls.append(torch.tensor(z["vertices"], device=device))
            else:
                with np.load(
                    folder / "facial" / (key + ".npz"), allow_pickle=False
                ) as mouth:
                    if not np.allclose(
                        mouth["vertices"][actions[-1]], z["vertices"], atol=3e-6
                    ):
                        raise ValueError(
                            "Blink geometry does not correspond to the input"
                        )
                    controls.append(torch.tensor(mouth["vertices"], device=device))
                    mouth_actions.append(mouth["action"].item())
                with np.load(
                    folder / "facial/patches" / (key + ".npz"), allow_pickle=False
                ) as cache:
                    if (
                        cache["encoder"].item() != DINO_SHA256
                        or cache["sha"].item()
                        != hashlib.sha256(
                            (folder / "facial" / (key + ".png")).read_bytes()
                        ).hexdigest()
                    ):
                        raise ValueError("Mouth input mismatch")
                    mouths.append(torch.tensor(cache["patches"], device=device))
    states = torch.stack(controls)
    if not torch.equal(v, states[:, 0]):
        raise ValueError("Paired activation has a different native rig setting")
    inputs = [x, torch.stack(closed)]
    labels = [
        torch.zeros_like(yaw, dtype=torch.long),
        torch.tensor(actions, device=device),
    ]
    if facial:
        inputs.append(torch.stack(mouths))
        labels.append(torch.tensor(mouth_actions, device=device))
    return torch.stack(inputs, 1), states, yaw, torch.stack(labels, 1), source


def weighted_mse(pred, target, weight):
    return ((pred - target).square().sum(-1) * weight).sum(-1)


def train(args):
    torch.manual_seed(232)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    if (out / "best.pt").exists():
        raise FileExistsError("Choose a new output directory")
    joint, meta = load(args.joint, args.device)
    folders = {
        "blender-studio-gabby-v3": MID,
        "einar-v1": ROOT / "runs/direct/einar_groom",
        "komachi": ROOT / "runs/direct/komachi",
    }
    ck = torch.load(args.joint, map_location="cpu", weights_only=True)
    for src, digest in zip(meta["sources"], ck["config"][0], strict=True):
        if (
            digest
            != hashlib.sha256(
                (folders[src["id"]] / "pack.npz").read_bytes()
            ).hexdigest()
        ):
            raise ValueError("Training sources changed")
    codebook = topology_codes(joint, meta, folders)
    x, v, yaw, y, source = read_controls(args.data, args.device, args.facial)
    num_views = x.size(1)
    vi, _ = indices(meta["parts"], source["parts"])
    src_idx = next(i for i, s in enumerate(meta["sources"]) if s["id"] == source["id"])
    poses = torch.tensor(
        [meta["poses"].index(p) for p in source["poses"]], device=args.device
    )
    with torch.no_grad():
        coarse = joint.coordinates(codebook[src_idx].expand(len(poses), -1), poses)[
            :, vi
        ]
    if args.facial:
        coarse = torch.cat([coarse, coarse[:1].expand(3, -1, -1)])
    model = ControlHead(v.size(2), channels=v.size(1)).to(args.device)
    model.init_basis(v[:160] - coarse)
    with np.load(MID / "pack.npz", allow_pickle=False) as pack:
        faces = torch.tensor(
            global_faces(source["parts"], pack["faces"]), device=args.device
        )
    ref = reference(v, faces)
    unstable = torch.zeros(len(faces), device=args.device, dtype=torch.bool)
    for batch in v[:160].split(8):
        unstable |= ((directions(batch, faces) * ref).sum(-1) < 0.7).any((0, 1))
    print("Orientation-sensitive faces", int(unstable.sum()))
    selected = faces[unstable]
    expected = ref[:, unstable]
    slots = slices(source["parts"])
    weight = v.new_zeros(v.size(2))
    for name in (*NAMES, "Lash.L", "Lash.R", "Freckles"):
        weight[slots[name]] = 1 / len(weight[slots[name]]) / 8
    if args.facial:
        weight[slots["Mouth"]] *= 2
    index = torch.arange(len(y), device=y.device)[:, None]
    anchors = centers(v[index, y].flatten(0, 1), source["parts"])
    coords = project(anchors, yaw.repeat_interleave(num_views), source).view(
        len(y), num_views, len(NAMES), 2
    )
    targets = (
        -((coords[:, :, :, None] - model.xy) / 0.075).square().sum(-1) / 2
    ).softmax(-1)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001, weight_decay=0.01)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer, args.steps, eta_min=0.00002
    )
    best = float("inf")
    for step in range(1, args.steps + 1):
        idx = torch.randint(160, (12,), device=args.device)
        state = torch.randint(num_views, idx.shape, device=args.device)
        truth = y[idx, state]
        dv, heat, mu, score = model(x[idx, state])
        pred = coarse + dv
        mse = weighted_mse(pred, v[idx], weight).mean()
        landmark = (mu - coords[idx, state]).square().mean()
        kl = F.kl_div(
            heat.log_softmax(-1), targets[idx, state], reduction="batchmean"
        ) / len(NAMES)
        loss = (
            mse * 1200 + landmark * 25 + kl * 0.2 + 0.15 * F.cross_entropy(score, truth)
        )
        if args.orientation and len(selected):
            loss = loss + args.orientation * orientation_loss(pred, selected, expected)
        if step > args.steps - args.rl:
            policy = torch.distributions.Categorical(logits=score / 2)
            choices = policy.sample((8,))
            with torch.no_grad():
                rows = torch.arange(len(idx), device=idx.device)
                candidates = pred[rows, choices]
                reward = -weighted_mse(candidates, v[idx, truth], weight).sqrt() * 20
            loss = loss + 0.02 * leave_one_out(policy.log_prob(choices), reward)
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(), 1.0, error_if_nonfinite=True)
        optimizer.step()
        sched.step()
        if step == 1 or step % 100 == 0 or step == args.steps:
            with torch.no_grad():
                dv, _, mu, score = model(x[160:192].flatten(0, 1))
                val = (
                    weighted_mse(
                        coarse + dv, v[160:192].repeat_interleave(num_views, 0), weight
                    )
                    .mean()
                    .sqrt()
                )
                wrong = (score.argmax(1) != y[160:192].flatten()).float().mean()
                penalty = (
                    orientation_loss(coarse + dv, selected, expected)
                    if args.orientation and len(selected)
                    else 0.0
                )
                metric = float(val + 0.1 * wrong + args.orientation * penalty)
                row = {
                    "step": step,
                    "dev_rmse": float(val),
                    "dev_pose_error": float(wrong),
                    "dev_anchor_px": float(
                        (mu - coords[160:192].flatten(0, 1)).norm(dim=-1).mean() * 168
                    ),
                }
                with (out / "metrics.jsonl").open("a") as f:
                    print(json.dumps(row), file=f)
                print(row, flush=True)
                if metric < best or step in (args.steps - args.rl, args.steps):
                    state_dict = {
                        "model": model.state_dict(),
                        "codebook": codebook,
                        "channels": v.size(1),
                        "orientation": args.orientation,
                        "face_dirs": ref,
                        "step": step,
                        "encoder": DINO_SHA256,
                        "parts": source["parts"],
                        "source": source["source_sha256"],
                        "joint_sha256": hashlib.sha256(
                            args.joint.read_bytes()
                        ).hexdigest(),
                    }
                    if metric < best:
                        best = metric
                        torch.save(state_dict, out / "best.pt")
                    if step == args.steps - args.rl:
                        torch.save(state_dict, out / "sft.pt")
                    if step == args.steps:
                        torch.save(state_dict, out / "last.pt")


def load_controls(path, joint_path, device):
    ck = torch.load(path, map_location="cpu", weights_only=True)
    if (
        ck["encoder"] != DINO_SHA256
        or ck["joint_sha256"] != hashlib.sha256(joint_path.read_bytes()).hexdigest()
    ):
        raise ValueError("Wrong joint checkpoint or DINO weights")
    n = sum(n for _, n, _ in ck["parts"])
    if ck.get("identity"):
        from .identity import IdentityHead

        model = IdentityHead(n, regional=ck.get("regional", False))
    else:
        model = ControlHead(n, channels=ck.get("channels", 5))
    model.load_state_dict(ck["model"])
    return model.eval().to(device), ck["codebook"].to(device), ck


@torch.no_grad()
def apply_controls(model, ck, features, layout, result):
    native = (
        layout["parts"] == ck["parts"] and layout.get("source_sha256") == ck["source"]
    )
    if not native and not ck.get("regional"):
        return result
    dv, _, mu, scores, *field = model(features)
    _, top, lid, pose, controls = result
    if native and ck.get("channels") == 8:
        controls = np.concatenate([controls, np.repeat(controls[:1], 3, axis=0)])
        layout["poses"] = [*layout["poses"], "MouthOpen", "Smile_L", "Smile_R"]
        layout["changes"] += (
            " Native mouth curve and tighter blink targets. MouthOpen is a surface control."
        )
    if ck.get("identity"):
        from .identity import normalize

        points = torch.as_tensor(controls, device=dv.device)[None]
        if native:
            points = points + dv
        if field:
            from .anatomy import compose

            points = compose(points, layout["parts"][0][1], field[0])
            layout["predicted_profile"] = field[0][0].tolist()
        controls = normalize(points)[0].cpu().numpy()
        layout["changes"] += (
            " Image-conditioned head and ear proportions. Canonical scale is unitless."
        )
        layout["identity_step"] = ck["step"]
        layout["shape_updates"] = ck.get("shape_updates", 0)
        layout["rl_weight"] = ck.get("rl_weight")
        layout["center"] = [0.0, 0.0, 0.0]
        layout["scale"] = 1.0
    else:
        controls = controls + dv[0].cpu().numpy()
    if native:
        pose = int(scores[0].argmax())
    if native and "depth_head" in ck:
        from .layers import predict

        head = {
            k: v.numpy() if torch.is_tensor(v) else v
            for k, v in ck["depth_head"].items()
        }
        controls, old_gap, new_gap = predict(controls, top, layout["parts"], head)
        layout["embedded_sheet_vertices_before"] = int((old_gap <= 0).sum())
        layout["minimum_predicted_gap"] = float(new_gap.min())
        if "anchors" in head:
            layout["changes"] += " Learned signed skin attachment for brows."
        layout["changes"] += (
            " Learned face-relative depth for eyes, mouth and freckles."
        )
    layout["spatial_step"] = ck["step"]
    if native and "face_dirs" in ck:
        t = torch.tensor(global_faces(layout["parts"], top))
        outliers = (directions(torch.from_numpy(controls), t) * ck["face_dirs"]).sum(
            -1
        ) <= 0
        layout["orientation_outliers_by_control"] = outliers.sum(-1).tolist()
    if native:
        layout["projected_centers"] = dict(zip(NAMES, mu[0].tolist(), strict=True))
    return controls[pose], top, lid, pose, controls


def infer_controls(args, joint, meta):
    model, codebook, ck = load_controls(args.controls, args.checkpoint, args.device)
    layout, result = decode_routed(
        joint, meta, rgb(args.image).to(args.device), codebook, ck, args.complete
    )
    if layout["parts"] == ck["parts"] or ck.get("regional"):
        encoder = load_dinov2(args.device)
        x = descriptors(encoder, pixels(args.image)[None].to(args.device))
        result = apply_controls(model, ck, x, layout, result)
    return layout, result


def decode_routed(joint, meta, image, codebook, ck, complete):
    """Only full, in-budget layouts can be selected when --complete is requested."""
    if not complete:
        return decode(joint, meta, image, codebook)
    eligible = []
    for i, src in enumerate(meta["sources"]):
        if src.get("scope"):
            continue
        layout, result = decode(joint, meta, image, codebook[i : i + 1])
        faces = result[1]
        skin_count = layout["parts"][0][2]
        nq = faces[:, 3] >= 0
        if (
            layout.get("id") == src["id"]
            and 1700 <= nq[:skin_count].sum() <= 3600
            and 4500 <= len(nq) + nq.sum() <= 13500
        ):
            eligible.append(i)
    if not eligible:
        raise ValueError("No complete layout in mesh budget")
    layout, result = decode(joint, meta, image, codebook[eligible])
    layout["eligible_layouts"] = [meta["sources"][i]["id"] for i in eligible]
    return layout, result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--joint", type=Path, default=ROOT / "runs/direct/mid_v2/latest.pt")
    p.add_argument("--data", type=Path, default=NATIVE)
    p.add_argument("--out", type=Path, default=ROOT / "runs/direct/continuous_v1")
    p.add_argument("--steps", type=int, default=2200)
    p.add_argument("--rl", type=int, default=400)
    p.add_argument("--facial", action="store_true")
    p.add_argument("--orientation", type=float, default=0.0)
    p.add_argument("--device", default="cuda")
    args = p.parse_args()
    with lease(args.device):
        train(args)
