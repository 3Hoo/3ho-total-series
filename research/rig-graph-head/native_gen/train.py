import argparse
import json
from pathlib import Path
import random
import sys
import time

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from codec import BLOCK, sha
from model import NativeHead, objective


class Corpus:
    def __init__(self, pack, split):
        self.cases = []
        self.rows = []
        for c in json.loads((pack / "manifest.json").read_text("utf8"))["cases"]:
            if c["split"] != split:
                continue
            sub = pack / c["id"]
            assert (
                sha(sub / "native.npz") == c["native_sha256"]
                and sha(sub / "tokens.npy") == c["tokens_sha256"]
            )
            asset = dict(np.load(sub / "native.npz", allow_pickle=False))
            tokens = np.load(sub / "tokens.npy", allow_pickle=False)
            index = len(self.cases)
            self.cases.append((c, asset, tokens))
            self.rows.extend(
                (index, i, j)
                for i in range(len(tokens))
                for j in range(0, len(asset["v"]), BLOCK)
            )

    def batch(self, ids, device):
        cols = [[] for _ in range(12)]
        for slot, i in enumerate(ids):
            ci, vi, st = self.rows[i]
            c, a, token = self.cases[ci]
            n = len(a["v"])
            ix = st + np.arange(BLOCK)
            valid = ix < n
            ix = ix.clip(max=n - 1)
            start = a["start"]
            f0, f1 = start[st], start[min(st + BLOCK, n)]
            fan = np.where(valid, start[ix + 1] - start[ix], 0)
            owner = np.repeat(np.arange(BLOCK), fan)
            roles = a["role"][f0:f1]
            rel = a["rel"][f0:f1]
            kf = np.arange(len(owner)) - np.repeat(np.cumsum(fan) - fan, fan)
            fields = [
                token[vi].astype("f"),
                st,
                n,
                a["v"][ix],
                a["d"][ix],
                a["m"][ix],
                fan.astype("int64"),
                valid,
                owner + slot * BLOCK,
                kf,
                roles.astype("int64"),
                rel.astype("int64"),
            ]
            for l, x in zip(cols, fields):
                l.append(x)
        return [
            torch.as_tensor(np.stack(l) if i < 8 else np.concatenate(l), device=device)
            for i, l in enumerate(cols)
        ]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("pack", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--epochs", type=int, default=12)
    p.add_argument("--batch", type=int, default=12)
    p.add_argument("--seed", type=int, default=7143)
    p.add_argument("--resume", type=Path)
    p.add_argument("--adapter-base", type=Path)
    p.add_argument("--lr", type=float, default=0.0008)
    a = p.parse_args()
    assert a.epochs >= 1 and a.batch > 0 and not (a.resume and a.adapter_base)
    random.seed(a.seed)
    np.random.seed(a.seed)
    torch.manual_seed(a.seed)
    dev = "cuda"
    torch.set_float32_matmul_precision("high")
    a.out.mkdir(parents=True, exist_ok=False)
    manifest = sha(a.pack / "manifest.json")
    data = Corpus(a.pack, "train")
    assert data.rows
    channels = {a["d"].shape[1] for _, a, _ in data.cases}
    assert len(channels) == 1
    net = NativeHead(pose_count=channels.pop()).to(dev)
    start = 0
    rank = 0
    ck = None
    if a.resume or a.adapter_base:
        ck = torch.load(a.resume or a.adapter_base, map_location=dev, weights_only=True)
        assert not a.resume or ck["manifest"] == manifest
        rank = ck["rank"]
        assert len(ck["net"]["avail.bias"]) == net.pose_count, (
            "adapter/resume requires the same channel schema"
        )
        if rank:
            net.adapters(rank)
        net.load_state_dict(ck["net"])
        if a.adapter_base:
            assert not rank
            rank = 8
            net.adapters(rank)
        else:
            start = ck["epoch"]
    params = [p for p in net.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=a.lr, weight_decay=0.01)
    info = {
        "manifest": manifest,
        "seed": a.seed,
        "device": torch.cuda.get_device_name(),
        "torch": str(torch.__version__),
        "blocks_per_epoch": len(data.rows),
        "training_views": sum(len(t) for _, _, t in data.cases),
        "characters": len(data.cases),
        "parameters": sum(p.numel() for p in net.parameters()),
        "trainable": sum(p.numel() for p in params),
        "adapter_rank": rank,
        "lr": a.lr,
        "batch": a.batch,
        "epochs": a.epochs,
        "adapter_base_sha256": sha(a.adapter_base) if a.adapter_base else None,
    }
    (a.out / "config.json").write_text(json.dumps(info, indent=2))
    print(info, flush=True)
    if a.resume:
        opt.load_state_dict(ck["optim"])
        torch.cuda.set_rng_state(ck["cuda_rng"].cpu())
        torch.set_rng_state(ck["cpu_rng"].cpu())
    for ep in range(start + 1, a.epochs + 1):
        net.train()
        t = time.perf_counter()
        order = np.random.default_rng(a.seed + ep).permutation(len(data.rows))
        sums = {}
        counts = {}
        w = 0
        steps = 0
        for j in range(0, len(order), a.batch):
            ix = order[j : j + a.batch]
            b = data.batch(ix, dev)
            opt.zero_grad(set_to_none=True)
            loss, comps, acc = objective(net, b)
            assert torch.isfinite(loss)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(params, 1.0, error_if_nonfinite=True)
            opt.step()
            w += len(ix)
            steps += 1
            for k, v in {"total": loss.item(), **comps}.items():
                sums[k] = sums.get(k, 0) + v * len(ix)
            for k, v in acc.items():
                counts[k] = counts.get(k, 0) + v
        assert w == len(data.rows)
        torch.cuda.synchronize()
        row = {
            "epoch": ep,
            "steps": steps,
            "seconds": time.perf_counter() - t,
            "coverage_blocks": w,
            **{k: v / w for k, v in sums.items()},
            **counts,
            "peak_allocated_bytes": torch.cuda.max_memory_allocated(),
        }
        print(json.dumps(row), flush=True)
        with (a.out / "history.jsonl").open("a") as f:
            f.write(json.dumps(row) + "\n")
        state = {
            "epoch": ep,
            "manifest": manifest,
            "rank": rank,
            "net": net.state_dict(),
            "optim": opt.state_dict(),
            "cuda_rng": torch.cuda.get_rng_state(),
            "cpu_rng": torch.get_rng_state(),
        }
        tmp = a.out / "checkpoint.tmp"
        torch.save(state, tmp)
        tmp.replace(a.out / "last.pt")
        if a.adapter_base:
            base = ck["net"]
            live = net.state_dict()
            assert all(torch.equal(live[name], weight) for name, weight in base.items())
            factors = {
                name: p.detach().cpu()
                for name, p in net.named_parameters()
                if p.requires_grad
            }
            torch.save(
                {
                    "rank": rank,
                    "base_sha256": info["adapter_base_sha256"],
                    "factors": factors,
                },
                a.out / "adapter.pt",
            )
        if ep == 1:
            import shutil

            shutil.copyfile(a.out / "last.pt", a.out / "epoch-001.pt")


if __name__ == "__main__":
    main()
