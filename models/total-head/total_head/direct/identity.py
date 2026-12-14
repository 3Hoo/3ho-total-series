"""Pixel-conditioned, shared skin and moving-part coordinate decoder."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from .anatomy import BANDS, compose, profile
from .continuous import ControlHead, read_controls, weighted_mse
from .data import ROOT, read_json
from .infer import load
from .joint import indices
from .model import leave_one_out
from .orientation import directions, global_faces, orientation_loss, reference
from .patches import DINO_SHA256
from .spatial import MID, NAMES, NATIVE, centers, project, slices
from .train import lease

VIEWS = ROOT / "runs/direct/identity_clean"
TRAIN_END = 192
DEV_END = 224
COUNT = 256


def spans(v):
    return v.amax(-2) - v.amin(-2)


def normalize(v):
    """One frame for every pose, preserving inter-part and pose registration."""
    center = (v[:, 0].amax(-2) + v[:, 0].amin(-2)) * 0.5
    x = v - center[:, None, None, :]
    return x / x.abs().amax(dim=(1, 2, 3), keepdim=True).clamp_min(1e-6)


class IdentityHead(ControlHead):
    """Use shape and motion together, without quantizing the skin coordinates."""

    def __init__(self, nv, rank=48, regional=False):
        super().__init__(nv, rank=rank, channels=8)
        self.regional = regional
        if regional:
            self.frame = nn.Sequential(
                nn.Linear(64 + 48 + 2, 96), nn.GELU(), nn.Linear(96, BANDS * 3)
            )
        self.mask = nn.Sequential(
            nn.Conv2d(48, 32, 3, padding=1), nn.GELU(), nn.Conv2d(32, 1, 1)
        )
        self.profile = nn.Sequential(
            nn.Linear(48 + 5, 64), nn.GELU(), nn.Linear(64, rank)
        )
        self.view = nn.Linear(64, 2)

    def forward(self, patches, aux=False, latent=False):
        h = self.proj(patches.float() * 32)
        xy = self.xy.T.view(1, 2, 24, 24).expand(len(h), -1, -1, -1)
        heat = self.heat(torch.cat([h, xy], 1)).flatten(2)
        p = heat.softmax(-1)
        mu = p @ self.xy
        sigma = ((p @ self.xy.square()) - mu.square()).clamp_min(1e-6).sqrt()
        features = self.context(h)
        mask = self.mask(h)[:, 0]
        occ = mask.sigmoid()
        # Row and column marginals retain local widths and height; translation is a nuisance.
        width = occ.mean(-1)
        height = occ.mean(-2)
        view = self.view(features).tanh()
        shape = self.profile(
            torch.cat(
                (
                    width,
                    height,
                    view,
                    occ.mean((1, 2))[:, None],
                    width.square().mean(-1, keepdim=True),
                    height.square().mean(-1, keepdim=True),
                ),
                1,
            )
        )
        code = shape + self.coeff(
            torch.cat([features, mu.flatten(1) * 6, sigma.flatten(1) * 6], 1)
        )
        dv = (self.mean + code @ self.basis).reshape(len(h), 8, -1, 3)
        shifts = torch.arange(-1, 2, device=mu.device) / 12
        grid = torch.stack(torch.meshgrid(shifts, shifts, indexing="xy"), -1)
        roi = F.grid_sample(
            h, mu[:, 4, None, None].detach() + grid[None], align_corners=False
        )
        logit = self.local_action(torch.cat([features, roi.flatten(1)], 1))
        scores = torch.cat(
            [logit[:, :3], logit.new_full((len(h), 2), -1e4), logit[:, 3:]], 1
        )
        output = (dv, heat, mu, scores)
        if self.regional:
            field = self.frame(torch.cat((features, width, height, view), 1)).view(
                len(h), BANDS, 3
            )
            if latent:
                return code, field
            if aux:
                return (*output, mask, view, field)
            return (*output, field)
        return (*output, mask, view) if aux else output


def silhouette(screen, faces, device):
    """Area coverage in each 14px patch using the actual projected facial skin."""
    import cv2

    quad = faces[:, 3] >= 0
    tri = np.concatenate((faces[:, :3], faces[quad][:, [0, 2, 3]]))
    masks = []
    for frame in screen.detach().cpu().numpy():
        pts = np.rint((frame + 1) * 96).astype(np.int32)
        image = np.zeros((192, 192), np.uint8)
        for t in pts[tri]:
            cv2.fillConvexPoly(image, t, 255)
        masks.append(cv2.resize(image, (24, 24), interpolation=cv2.INTER_AREA))
    return torch.tensor(np.stack(masks), device=device).float() / 255


def read_views(folder, device, meta, limit=COUNT):
    info = read_json(folder / "capture.json")
    if (
        info["source"] != meta["source_sha256"]
        or info["parts"] != meta["parts"]
        or info["count"] < limit
    ):
        raise ValueError("Unrecognized native capture")
    features, states, yaws, actions, hair, params = [], [], [], [], [], []
    for i in range(limit):
        key = f"frame_{i:04d}"
        with (
            np.load(folder / "patches" / (key + ".npz"), allow_pickle=False) as feat,
            np.load(folder / (key + ".npz"), allow_pickle=False) as z,
        ):
            if (
                feat["encoder"].item() != DINO_SHA256
                or feat["sha"].item()
                != hashlib.sha256((folder / (key + ".png")).read_bytes()).hexdigest()
            ):
                raise ValueError("Unmatched native features")
            features.append(torch.tensor(feat["patches"], device=device))
            states.append(torch.tensor(z["vertices"], device=device))
            yaws.append(float(z["yaw"]))
            actions.append(int(z["action"]))
            hair.append(bool(z["hair"]) if "hair" in z else False)
            params.append(np.r_[z["shape"], z["settings"]])
    if (
        not np.array_equal(params[::2], params[1::2])
        or len(np.unique(params, axis=0)) != limit // 2
    ):
        raise ValueError("Pairs must share control settings and split by setting")
    return (
        torch.stack(features),
        torch.stack(states),
        torch.tensor(yaws, device=device).deg2rad(),
        torch.tensor(actions, device=device),
        hair,
    )


def target_maps(v, yaw, y, meta, faces, old=False):
    n = meta["parts"][0][1]
    anchor = centers(v[torch.arange(len(y)), y], meta["parts"])
    points = torch.cat((v[:, 0, :n], anchor), 1)
    if old:
        screen = project(points, yaw, meta)
    else:
        x, d, z = points.unbind(-1)
        c, s = yaw[:, None].cos(), yaw[:, None].sin()
        screen = (
            torch.stack(
                (x * c + d * s, -(z - 0.04 * (x * s - d * c)) / (1 + 0.04**2) ** 0.5),
                -1,
            )
            / 1.225
        )
    return screen[:, n:], silhouette(screen[:, :n], faces, v.device)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def train(args):
    torch.manual_seed(127)
    device = args.device
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    if (out / "best.pt").exists():
        raise FileExistsError("Use a new identity run")
    base, meta = load(args.joint, device)
    teacher = torch.load(args.controls, map_location="cpu", weights_only=True)
    if (
        teacher["joint_sha256"] != sha(args.joint)
        or teacher["encoder"] != DINO_SHA256
        or teacher["channels"] != 8
    ):
        raise ValueError("Wrong previous training stage")
    book = teacher["codebook"].to(device)
    src = read_json(MID / "source.json")
    si = next(
        i
        for i, s in enumerate(meta["sources"])
        if s["source_sha256"] == src["source_sha256"]
    )
    vi, _ = indices(meta["parts"], src["parts"])
    pose_ids = torch.tensor(
        [meta["poses"].index(p) for p in src["poses"]], device=device
    )
    with torch.no_grad():
        coarse = base.coordinates(book[si].expand(len(pose_ids), -1), pose_ids)[:, vi]
        coarse = torch.cat((coarse, coarse[:1].expand(3, -1, -1)))
    x, v, angles, y, _ = read_views(args.data, device, src, DEV_END)
    if not torch.equal(v[::2], v[1::2]):
        raise ValueError("Target geometry must be view-independent")
    with np.load(MID / "pack.npz", allow_pickle=False) as z:
        faces = torch.tensor(global_faces(src["parts"], z["faces"]), device=device)
        skin_faces = z["faces"][: src["parts"][0][2]]
    xy, masks = target_maps(v, angles, y, src, skin_faces)
    # Replay only previous training rows. Never fit bases or losses to either dev fold.
    old, states, yaw, labels, _ = read_controls(NATIVE, device, True)
    idx = torch.arange(160, device=device)
    # The native labels cycle every 2 or 3 rows. Rotate streams in blocks
    # spanning both cycles so all sides and mouth actions appear in replay.
    obs = (idx // 6) % 3
    if set(labels[idx, obs].tolist()) != {0, 1, 2, 5, 6, 7}:
        raise ValueError("Unbalanced control replay")
    other_xy, other_mask = target_maps(
        states[:160], yaw[:160], labels[idx, obs], src, skin_faces, True
    )
    x = torch.cat((x, old[idx, obs]))
    v = torch.cat((v, states[:160]))
    y = torch.cat((y, labels[idx, obs]))
    angles = torch.cat((angles, yaw[:160]))
    masks = torch.cat((masks, other_mask))
    xy = torch.cat((xy, other_xy))
    del old, states
    model = IdentityHead(v.size(2), regional=args.regional).to(device)
    shared = {
        k: t
        for k, t in teacher["model"].items()
        if k.startswith(("proj.", "heat.", "context.", "local_action."))
    }
    model.load_state_dict(shared, strict=False)
    train_idx = torch.cat(
        [torch.arange(0, TRAIN_END, 2, device=device), idx[:64] + DEV_END]
    )
    model.init_basis(v[train_idx] - coarse)
    ref = reference(v[train_idx], faces)
    sensitive = torch.zeros(len(faces), device=device, dtype=torch.bool)
    for batch in v[train_idx].split(8):
        sensitive |= ((directions(batch, faces) * ref).sum(-1) < 0.75).any((0, 1))
    selected = faces[sensitive]
    normal_ref = ref[:, sensitive]
    targets = (-((xy[:, :, None] - model.xy) / 0.075).square().sum(-1) / 2).softmax(-1)
    weight = v.new_zeros(v.size(2))
    for name, sl in slices(src["parts"]).items():
        mass = {"Skin": 0.4, "Nose": 0.05, "Mouth": 0.13}.get(name, 0.06)
        weight[sl] = mass / (sl.stop - sl.start)
    weight /= weight.sum()
    n = src["parts"][0][1]
    if args.regional:
        frame_target = profile(v[:, 0, :n])
        from .identity_inputs import extra_tensors

        more_x, more_y = extra_tensors(meta, device)
        print("Additional licensed observations", len(more_x))
    opt = torch.optim.AdamW(model.parameters(), lr=0.0007, weight_decay=0.01)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(
        opt, args.steps, eta_min=0.000015
    )
    dev = slice(TRAIN_END, DEV_END)
    best = float("inf")
    print(
        "train shape pairs",
        TRAIN_END // 2,
        "sensitive faces",
        len(selected),
        flush=True,
    )
    for step in range(1, args.steps + 1):
        pair = 2 * torch.randint(TRAIN_END // 2, (5,), device=device)
        ids = torch.cat(
            (pair, pair + 1, DEV_END + torch.randint(160, (4,), device=device))
        )
        dv, heat, mu, scores, mask, view, *extra = model(x[ids], aux=True)
        pred = coarse + dv
        if args.regional:
            field = extra[0]
            pred = compose(pred, n, field)
        pred = normalize(pred)
        gold = v[ids]
        mse = weighted_mse(pred, gold, weight).mean()
        # Cross-view consistency covers the whole rig, not just the active motion.
        paired = weighted_mse(pred[:5], pred[5:10], weight).mean()
        ext = F.mse_loss(spans(pred[:, 0, :n]), spans(gold[:, 0, :n]))
        landmarks = F.mse_loss(mu, xy[ids])
        kl = F.kl_div(heat.log_softmax(-1), targets[ids], reduction="batchmean") / len(
            NAMES
        )
        view_loss = F.mse_loss(
            view, torch.stack((angles[ids].sin(), angles[ids].cos()), 1)
        )
        loss = (
            300 * mse
            + 100 * paired
            + 12 * ext
            + 20 * landmarks
            + 0.2 * kl
            + 0.2 * view_loss
            + 0.3 * F.binary_cross_entropy_with_logits(mask, masks[ids])
            + 0.13 * F.cross_entropy(scores, y[ids])
        )
        if args.regional:
            loss = loss + 6 * F.smooth_l1_loss(field, frame_target[ids], beta=0.075)
            if step % 2 == 0:
                more = torch.randint(len(more_x), (4,), device=device)
                loss = loss + 1.5 * F.smooth_l1_loss(
                    model(more_x[more])[-1], more_y[more], beta=0.075
                )
        if len(selected):
            loss = loss + args.orientation * orientation_loss(
                pred, selected, normal_ref
            )
        if step > args.steps - args.rl:
            policy = torch.distributions.Categorical(logits=scores / 2)
            act = policy.sample((8,))
            with torch.no_grad():
                samples = pred[torch.arange(len(ids), device=device), act]
                reward = (
                    -20
                    * weighted_mse(
                        samples, gold[torch.arange(len(ids)), y[ids]], weight
                    ).sqrt()
                )
            loss = loss + 0.02 * leave_one_out(policy.log_prob(act), reward)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0, error_if_nonfinite=True)
        opt.step()
        schedule.step()
        if step == 1 or step % 100 == 0 or step in (args.steps - args.rl, args.steps):
            with torch.no_grad():
                dv, _, mu, scores, *field = model(x[dev])
                p = coarse + dv
                if args.regional:
                    p = compose(p, n, field[0])
                p = normalize(p)
                val = float(weighted_mse(p, v[dev], weight).mean().sqrt())
                skin = float((p[:, 0, :n] - v[dev, 0, :n]).norm(dim=-1).mean())
                wrong = float((scores.argmax(-1) != y[dev]).float().mean())
                penalty = (
                    float(orientation_loss(p, selected, normal_ref))
                    if len(selected)
                    else 0.0
                )
                metric = val + skin + 0.1 * wrong + penalty
                report = {
                    "step": step,
                    "dev_weighted_rmse": val,
                    "dev_skin_mean": skin,
                    "dev_action_error": wrong,
                    "score": metric,
                    "allocated_peak_MiB": torch.cuda.max_memory_allocated() // 2**20
                    if device.startswith("cuda")
                    else 0,
                }
                with (out / "metrics.jsonl").open("a") as f:
                    print(json.dumps(report), file=f)
                print(report, flush=True)
                state = {
                    "model": model.state_dict(),
                    "codebook": book,
                    "face_dirs": ref,
                    "step": step,
                    "source": src["source_sha256"],
                    "channels": 8,
                    "parts": src["parts"],
                    "identity": 1,
                    "encoder": DINO_SHA256,
                    "joint_sha256": teacher["joint_sha256"],
                    "identity_source": si,
                    "regional": args.regional,
                    "capture": args.data.name,
                }
                if metric < best:
                    best = metric
                    torch.save(state, out / "best.pt")
                if step == args.steps - args.rl:
                    torch.save(state, out / "sft.pt")
                if step == args.steps:
                    torch.save(state, out / "last.pt")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument(
        "--joint", type=Path, default=ROOT / "runs/direct/artist_v1/latest.pt"
    )
    p.add_argument(
        "--controls", type=Path, default=ROOT / "runs/direct/artist_controls_v1/best.pt"
    )
    p.add_argument("--data", type=Path, default=VIEWS)
    p.add_argument("--out", type=Path, default=ROOT / "runs/direct/identity_v1")
    p.add_argument("--steps", type=int, default=2600)
    p.add_argument("--rl", type=int, default=400)
    p.add_argument("--orientation", type=float, default=1.0)
    p.add_argument("--regional", action="store_true")
    p.add_argument("--device", default="cuda")
    args = p.parse_args()
    with lease(args.device):
        train(args)
