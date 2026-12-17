"""CPU policy training on native high-resolution rig controls. No torch or addon required."""

import argparse
import json
import math
import random
import sys
from pathlib import Path
from statistics import fmean

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_inventory import ROOT, read_array

from total_head.direct.ring_policy import (
    SOURCE,
    fingerprint,
    measure,
    pair_rings,
    probability,
    valid_uv,
)
from total_head.direct.strips import chart

BASE = ROOT / "runs/direct"
V = BASE / "vincent"
OUT = BASE / "ring_policy"


def data():
    info = json.loads((V / "source.json").read_text(encoding="utf8"))
    split_path=BASE/"transfer_shape/train.npz"
    if not split_path.exists():split_path=OUT/"partition.npz"
    ids,_=read_array(split_path,"settings")
    families,_=read_array(split_path,"groups")
    train = sorted({i for i, g in zip(ids, families, strict=True) if g == 0})
    if (
        info["source_sha256"] != SOURCE
        or info["license"] != "CC-BY-4.0"
        or len(train) != 26
        or min(train) != 0
        or max(train) >= 72
    ):
        raise ValueError("Expected approved train-only Vincent fold")
    faces, _ = read_array(V / "topology.npz", "faces")
    uv, _ = read_array(V / "topology.npz", "uv")
    states, _ = read_array(V / "controls/rig_000.npz", "vertices")
    vertices, count = info["parts"][0][1:]
    points, rings, owners, charts = chart(states, vertices, faces, count)
    pairs = pair_rings(rings, points)
    del points, states
    pairs = [
        ids for ids in pairs if valid_uv(uv, [item for i in ids for item in owners[i]])
    ]
    print("eligible", len(rings), len(pairs), len(train), flush=True)
    header = {
        "source": SOURCE,
        "faces": fingerprint(faces),
        "count": len(rings),
        "pairs": pairs,
        "train": train,
        "capacity": 3600 - 2888,
        "max_deviation": 0.006,
        "license": info["license"],
        "credit": info["credit"],
        "source_url": info["source_url"],
    }
    for index in train + list(range(72, 84)):
        path = OUT / f"rig_{index:03d}.json"
        if path.exists():
            cached = json.loads(path.read_text())
            if cached["header"] == header:
                continue
            raise ValueError("Incompatible cached training rows")
        states, shape = read_array(V / "controls" / f"rig_{index:03d}.npz", "vertices")
        if shape != (12, 5596, 3):
            raise ValueError(shape)
        rows = measure(states, shape[1], vertices, charts, pairs)
        del states
        path.write_text(json.dumps({"header": header, "rows": rows}, ensure_ascii=True))
        print("captured", index, flush=True)


def fold(ids, header):
    records = []
    for i in ids:
        state = json.loads((OUT / f"rig_{i:03d}.json").read_text())
        if state["header"] != header:
            raise ValueError("Asset or partition mismatch")
        for r in state["rows"]:
            if r["valid"] and r["deviation"] <= header["max_deviation"]:
                records.append((r["x"], r["reward"]))
    return records


def evaluate(weights, observations):
    got = best = tp = fp = fn = 0
    for x, reward in observations:
        if probability(weights, x) > 0.5:
            got += reward
            if reward > 0:
                tp += 1
            else:
                fp += 1
        elif reward > 0:
            fn += 1
        best += max(0.0, reward)
    return {
        "gain": got,
        "oracle_gain": best,
        "correct_edits": tp,
        "unhelpful": fp,
        "missed": fn,
        "count": len(observations),
    }


def train():
    header = json.loads((OUT / "rig_000.json").read_text())["header"]
    records = fold(header["train"], header)
    dev = fold(list(range(72, 84)), header)
    generator = random.Random(9173)
    w = [0.0] * 8
    first = [0.0] * 8
    second = [0.0] * 8
    best = -float("inf")
    with (OUT / "metrics.jsonl").open("w", encoding="utf8") as log:
        for step in range(1, 901):
            reinforcement = step > 400
            g = [0.0] * len(w)
            draws = 0
            for x, reward in generator.choices(records, k=64):
                p = probability(w, x)
                if reinforcement:
                    # Eight independent Bernoulli actions. Sample i is excluded
                    # from its reward baseline. Update via ascent on reward.
                    choices = [float(generator.random() < p) for _ in range(8)]
                    avg = fmean(choices)
                    draws += int(0 < avg < 1)
                    change = (
                        reward * sum((act - avg) * (act - p) for act in choices) / 7
                    )
                else:
                    change = float(reward > 0) - p
                for j, value in enumerate(x):
                    g[j] += change * value / 64
            for j, v in enumerate(g):
                first[j] = 0.9 * first[j] + 0.1 * v
                second[j] = 0.999 * second[j] + 0.001 * v * v
                w[j] += (
                    (0.026 if reinforcement else 0.045)
                    * (first[j] / (1 - 0.9**step))
                    / (math.sqrt(second[j] / (1 - 0.999**step)) + 0.000001)
                )
            if step % 25 == 0:
                result = evaluate(w, dev)
                result.update(step=step, mixed_rollouts=draws)
                print(json.dumps(result), file=log)
                if step in (400, 900):
                    print(result)
                if result["gain"] > best:
                    best = result["gain"]
                    state = {**header, "weights": w.copy(), "dev": result, "step": step}
                    (OUT / "best.json").write_text(json.dumps(state, indent=2))
                if step in (400, 900):
                    state = {**header, "weights": w.copy(), "dev": result, "step": step}
                    (OUT / ("last.json" if reinforcement else "sft.json")).write_text(
                        json.dumps(state, indent=2)
                    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--reuse", action="store_true")
    args = p.parse_args()
    OUT.mkdir(exist_ok=True, parents=True)
    if not args.reuse:
        data()
    train()
