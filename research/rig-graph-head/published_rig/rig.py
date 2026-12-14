import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ops import SRC
from diffusion_net.layers import DiffusionNet

UPSTREAM = "b1019b049597711d10259ce28250f7dfc4335a2b"
SWAP = [1, 0, 2, 3, 5, 4, 7, 6, 8, 9]
TEST = {"amarillo-blender-chan", "rain-v4"}


def groups(o, dev):
    buckets = {}
    for i, b in enumerate(o["blocks"]):
        n = len(b["ids"])
        length = 1 << (n - 1).bit_length()
        buckets.setdefault(length, []).append((i, b))
    result = []
    for length, rows in buckets.items():
        ids = torch.zeros(len(rows), length, dtype=torch.long)
        valid = torch.zeros_like(ids, dtype=torch.bool)
        mass = torch.zeros_like(ids, dtype=torch.float)
        k = max(len(b["eig"]) for _, b in rows)
        eig = torch.zeros(len(rows), k)
        basis = torch.zeros(len(rows), length, k)
        for j, (_, b) in enumerate(rows):
            n = len(b["ids"])
            kk = len(b["eig"])
            ids[j, :n] = b["ids"]
            valid[j, :n] = True
            mass[j, :n] = b["mass"]
            eig[j, :kk] = b["eig"]
            basis[j, :n, :kk] = b["basis"]
        result.append(tuple(x.to(dev) for x in [ids, valid, mass, eig, basis]))
    o = {
        k: v.to(dev) if torch.is_tensor(v) else v for k, v in o.items() if k != "blocks"
    }
    o["groups"] = result
    cidx = torch.empty(len(o["v"]), dtype=torch.long, device=dev)
    start = 0
    for ids, valid, *_ in result:
        for row, m in zip(ids, valid):
            cidx[row[m]] = start
            start += 1
    o["component"] = cidx
    o["component_count"] = start
    return o


class RigOperator(nn.Module):
    def __init__(self, width=48):
        super().__init__()
        self.context = nn.Sequential(nn.Linear(40, 32), nn.SiLU(), nn.Linear(32, 32))
        self.relative = nn.TransformerEncoderLayer(
            32, 4, 64, dropout=0, batch_first=True, norm_first=True
        )
        self.mesh = DiffusionNet(
            52,
            width,
            C_width=width,
            N_block=3,
            dropout=False,
            with_gradient_features=False,
        )
        self.semantic = nn.Sequential(
            nn.Linear(width + 3, width), nn.SiLU(), nn.Linear(width, 7)
        )
        self.motion = nn.Sequential(
            nn.Linear(width, width), nn.SiLU(), nn.Linear(width, 30)
        )
        self.activity = nn.Linear(width, 10)
        nn.init.zeros_(self.motion[-1].bias)
        nn.init.normal_(self.motion[-1].weight, std=0.002)

    def forward(self, o, mirror=False):
        f = o["features"]
        c = o["component"]
        n = o["component_count"]
        f = f.clone() if mirror else f
        if mirror:
            f[:, [0, 3, 6, 9]] *= -1
        pool = (
            f.new_zeros(n, 20).index_add_(0, c, f)
            / torch.bincount(c, minlength=n)[:, None]
        )
        mx = f.new_full((n, 20), -float("inf")).scatter_reduce_(
            0, c[:, None].expand_as(f), f, reduce="amax"
        )
        context = self.relative(self.context(torch.cat([pool, mx], -1))[None])[0]
        inputs = torch.cat([f, context[c]], 1)
        h = f.new_empty(len(f), self.motion[0].in_features)
        for ids, valid, mass, eig, basis in o["groups"]:
            y = self.mesh(inputs[ids], mass, evals=eig, evecs=basis)
            h = h.index_copy(0, ids[valid], y[valid])
        o["v"]
        fi = o["face"]
        valid = fi >= 0
        i = o["inv"][fi.clamp_min(0)]
        cent = (f[i, :3] * valid[:, :, None]).sum(1) / valid.sum(1, keepdim=True)
        feature = (h[i] * valid[:, :, None]).sum(1) / valid.sum(1, keepdim=True)
        logits = self.semantic(torch.cat([feature, cent], 1))
        raw = self.motion(h).reshape(-1, 10, 3) * 0.12
        gate = self.activity(h)
        d = raw * torch.sigmoid(gate[:, :, None])
        if mirror:
            d = d[:, SWAP] * d.new_tensor([-1, 1, 1])
            gate = gate[:, SWAP]
        return logits, d[o["inv"]], gate[o["inv"]]


def read_assets(corpus, opdir, dev):
    cases = {}
    for f in sorted(corpus.glob("*/target.npz")):
        name = f.parent.name
        data = dict(np.load(f))
        extra = f.with_name("target_extra.npz")
        n = len(data["vertices"])
        ex = (
            dict(np.load(extra))
            if extra.exists()
            else {"delta": np.zeros((n, 6, 3), "f"), "mask": np.zeros((n, 6), bool)}
        )
        op = torch.load(opdir / (name + ".pt"), map_location="cpu", weights_only=True)
        assert op["native_sha256"] == hashlib.sha256(f.read_bytes()).hexdigest()
        o = groups(op, dev)
        o["d"] = (
            torch.as_tensor(np.concatenate([data["delta"], ex["delta"]], 1), device=dev)
            / o["size"]
        )
        o["m"] = torch.as_tensor(
            np.concatenate([data["mask"], ex["mask"]], 1), device=dev
        )
        o["role"] = torch.as_tensor(data["role"], dtype=torch.long, device=dev)
        cases[name] = o
    return cases


def loss_for(o, logits, pred, gate):
    label = o["role"]
    freq = torch.bincount(label, minlength=7).float()
    cw = (freq.sum() / freq.clamp_min(1)).sqrt().clamp(max=9)
    sem = F.cross_entropy(logits, label, weight=cw)
    truth = o["d"]
    known = o["m"]
    moving = (truth.norm(dim=2) > 0.001) & known
    stable = ~moving & known
    err = F.smooth_l1_loss(pred, truth, reduction="none", beta=0.008).mean(-1)
    terms = []
    for j in range(10):
        pos = moving[:, j]
        neg = stable[:, j]
        if pos.any():
            terms.append(
                err[pos, j].mean() + (0.35 * err[neg, j].mean() if neg.any() else 0)
            )
    geo = torch.stack(terms).mean()
    bce = F.binary_cross_entropy_with_logits(
        gate[known], moving[known].float(), pos_weight=gate.new_tensor(2.0)
    )
    return sem + 32 * geo + 0.10 * bce


def run(a):
    rev = subprocess.check_output(
        ["git", "-C", str(SRC), "rev-parse", "HEAD"], text=True
    ).strip()
    assert rev == UPSTREAM
    torch.manual_seed(8021)
    torch.set_num_threads(4)
    dev = a.device
    if dev == "cuda":
        torch.cuda.set_per_process_memory_fraction(0.17)
        torch.set_float32_matmul_precision("high")
    cases = read_assets(a.corpus, a.ops, dev)
    train = sorted(set(cases) - TEST)
    assert len(train) == 7 and TEST.issubset(cases)
    net = RigOperator().to(dev)
    optimizer = torch.optim.AdamW(net.parameters(), lr=0.0015, weight_decay=0.005)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=a.epochs, eta_min=0.00015
    )
    a.out.mkdir(parents=True, exist_ok=False)
    rng = np.random.default_rng(8021)
    start = time.perf_counter()
    for ep in range(1, a.epochs + 1):
        net.train()
        vals = []
        for name in rng.permutation(train):
            o = cases[name]
            optimizer.zero_grad(set_to_none=True)
            out = net(o, mirror=bool(rng.integers(2)))
            loss = loss_for(o, *out)
            assert torch.isfinite(loss)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 2, error_if_nonfinite=True)
            optimizer.step()
            vals.append(float(loss.detach()))
        sched.step()
        row = {"epoch": ep, "mean_training_loss": float(np.mean(vals))}
        with (a.out / "history.jsonl").open("a") as f:
            f.write(json.dumps(row) + "\n")
        if ep == 1 or ep % 20 == 0:
            print(row, flush=True)
        if ep in (1, a.epochs):
            torch.save(net.state_dict(), a.out / f"epoch-{ep:03}.pt")
    elapsed = time.perf_counter() - start
    net.eval()
    with torch.no_grad():
        for name in sorted(cases):
            o = cases[name]
            l, d, _ = net(o)
            lm, dm, _ = net(o, mirror=True)
            np.savez_compressed(
                a.out / (name + ".npz"),
                role=((l + lm) / 2).argmax(-1).cpu().numpy(),
                delta=(((d + dm) / 2) * o["size"]).cpu().numpy(),
                scale=np.float64(o["size"]),
            )
    report = {
        "upstream": "https://github.com/nmwsharp/diffusion-net",
        "revision": rev,
        "architecture": "unmodified upstream DiffusionNet: 3 spectral diffusion blocks, no tangent gradient branch; added cross-component context, semantic and masked displacement heads",
        "weights": "rig weights trained here; not official RigAnyFace weights",
        "train": train,
        "test": sorted(TEST),
        "epochs": a.epochs,
        "seconds": elapsed,
        "steps": len(train) * a.epochs,
        "parameters": sum(p.numel() for p in net.parameters()),
        "device": dev,
        "peak_torch_allocated": torch.cuda.max_memory_allocated()
        if dev == "cuda"
        else None,
    }
    (a.out / "run.json").write_text(json.dumps(report, indent=2))
    print(report, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("corpus", type=Path)
    p.add_argument("ops", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--device", default="cuda")
    p.add_argument("--epochs", type=int, default=100)
    run(p.parse_args())
