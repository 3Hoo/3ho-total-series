"""Learn whether a closed scalp strip earns its 56 extra faces on native artist contours."""

import json

import numpy as np
from scipy.special import expit

from .transfer import BASE

OUT = BASE / "cranial"


def candidates(p):
    rows = p[:280].reshape(5, 56, 3)
    edges = np.diff(rows, axis=0)
    length = np.linalg.norm(edges, axis=2)
    unit = edges / length[:, :, None].clip(1e-8)
    tangents = (unit[1:] + unit[:-1]) * 0.5
    tangents /= np.linalg.norm(tangents, axis=-1, keepdims=True).clip(1e-8)
    tangents = np.concatenate(
        [2 * unit[:1] - tangents[:1], tangents, 2 * unit[-1:] - tangents[-1:]]
    )
    mid = 0.5 * (rows[1:] + rows[:-1])
    correction = (tangents[:-1] - tangents[1:]) * length[:, :, None] / 8
    new = mid + correction
    width = np.linalg.norm(np.roll(mid, 1, axis=1) - mid, axis=2)
    ratio = np.log(length / width.clip(1e-8))
    error = np.linalg.norm(correction, axis=2)
    stats = np.stack(
        [
            ratio.mean(1),
            ratio.std(1),
            np.quantile(ratio, 0.10, axis=1),
            error.mean(1),
            np.quantile(error, 0.9, axis=1),
            np.quantile(error, 0.95, axis=1),
            length.mean(1),
            length.std(1),
        ],
        axis=-1,
    )
    return rows, new, stats


def split(patch, tex, points, policy, source):
    _, mid, _ = candidates(points)
    _, _, features = candidates(source)
    x = standardize(features, policy["mu"], policy["std"])
    score = expit(x @ policy["theta"])
    chosen = sorted(int(j) for j in np.argsort(-score)[:2] if score[j] > 0.50)
    loc = [points]
    f = patch.copy()
    uv = tex.copy()
    more = []
    corners = []
    for i, r in enumerate(chosen):
        ids = slice(56 * r, 56 * (r + 1))
        t = patch[ids]
        if not np.all(t[:, 2:] == t[:, 1::-1] + 56):
            raise ValueError("Strip split correspondence")
        idx = np.arange(56) + len(points) + 56 * i
        near = np.column_stack([idx, np.roll(idx, -1)])
        more.append(np.column_stack([near[:, ::-1], t[:, 2:]]))
        f[ids, 2:] = near
        cut = (tex[ids, 1::-1] + tex[ids, 2:]) * 0.5
        corners.append(np.concatenate([cut[:, ::-1], tex[ids, 2:]], axis=1))
        uv[ids, 2:] = cut
        loc.append(mid[r])
    return (
        np.vstack(loc),
        np.vstack([f, *more]),
        np.concatenate([uv, *corners]),
        {"probabilities": score.tolist(), "inserted": chosen},
    )


def standardize(x, mu, std):
    z = ((x.reshape(-1, 4, 8) - mu) / std).clip(-3.0, 3.0)
    block = np.concatenate([np.ones((*z.shape[:2], 1)), z], axis=2)
    return (np.eye(4)[None, :, :, None] * block[:, :, None, :]).reshape(len(x), 36)


def reward(p, observed):
    rows, new, stats = candidates(p)

    def distance(a, b):
        e = b - a
        t = np.sum((observed - a) * e, axis=2) / np.sum(e * e, axis=2).clip(1e-12)
        return np.linalg.norm(observed - a - e * t.clip(0, 1)[:, :, None], axis=2)

    prior = distance(rows[:-1], rows[1:])
    after = np.minimum(distance(rows[:-1], new), distance(new, rows[1:]))
    # Resolution cost includes the change in squared log edge aspect.
    change = np.log(2) ** 2 - 2 * np.log(2) * stats[:, 0]
    benefit = (prior - after).mean(1)
    return stats, benefit, change


def train():
    from .cranial_fit import locations, measured, samples

    with np.load(OUT / "completion.npz", allow_pickle=False) as z:
        B = np.vstack([np.eye(56), z["weights"]])[:280]
        xy = z["chart"][:280]
        rim = z["rim"]
    with np.load(OUT / "correspondence.npz", allow_pickle=False) as z:
        ids, bary = z["ids"], z["bary"]
        # Extra held-out surface observations lie between the primary sample lines.
        q, w = locations(
            z["donor"],
            z["tri"],
            rim,
            (B[:-56] + B[56:]) * 0.5,
            (xy[:-56] + xy[56:]) * 0.5,
        )
    images, data = samples()
    result = [
        reward(measured(a, ids, bary), measured(a, q, w).reshape(4, 56, 3))
        for a in data[::2]
    ]
    feat, benefit, change = map(np.stack, zip(*result, strict=True))
    # Charge the training median cost per strip; 0.001 canonical units per aspect penalty.
    value = benefit - 0.001 * change
    cost = float(np.median(value[:96]))
    gain = (value - cost) * 1000
    mu = feat[:96].mean(0)
    std = feat[:96].std(0).clip(1e-7)
    np.savez(OUT / "band_scores.npz", feat=feat, benefit=benefit, change=change)
    x = standardize(feat.reshape(-1, 8), mu, std)
    target = gain[:96].ravel()
    t = np.zeros(x.shape[1])
    for i in range(300):
        grad = x[:384].T @ (expit(target * 5) - expit(x[:384] @ t)) / 384
        t += 0.44 * (grad - 0.001 * t)
    sft = t.copy()
    rng = np.random.default_rng(2441)
    for i in range(500):
        batch = rng.integers(384, size=96)
        a = x[batch]
        prob = expit(a @ t)
        action = (rng.random((len(a), 8)) < prob[:, None]).astype(float)
        payoff = action * target[batch, None]
        adv = payoff - (payoff.sum(1, keepdims=True) - payoff) / 7
        t += 0.16 * (
            a.T @ ((action - prob[:, None]) * adv).mean(1) / len(a) - 0.003 * (t - sft)
        )

    def mask(s):
        out = np.zeros_like(s, dtype=bool)
        for i, row in enumerate(s):
            j = np.argsort(-row)[:2]
            out[i, j] = row[j] > 0.0
        return out

    summary = {}
    for label, s in [
        ("none", np.zeros_like(gain)),
        ("fixed", np.tile(gain[:96].mean(0), (128, 1))),
        ("sft", (x @ sft).reshape(-1, 4)),
        ("rl", (x @ t).reshape(-1, 4)),
        ("oracle", gain),
    ]:
        flags = mask(s)
        summary[label] = {}
        for phase, idx in [
            ("train", slice(0, 96)),
            ("dev", slice(96, 112)),
            ("test", slice(112, 128)),
        ]:
            summary[label][phase] = {
                "reward": float((flags * gain)[idx].sum(1).mean()),
                "mean_strips": float(flags[idx].sum(1).mean()),
                "distance_gain": float((flags * benefit)[idx].mean()),
                "distinct": len(np.unique(flags[idx], axis=0)),
            }
    # Select using inferred validation geometry and rewards measured on its original surface.
    with np.load(OUT / "completion.npz", allow_pickle=False) as z:
        codes = (images @ z["matrix"] + z["bias"]).clip(z["low"], z["high"])
        reconstructed = z["center"] + (codes @ z["basis"]).reshape(len(codes), -1, 3)
    feats = np.stack([candidates(a)[2] for a in reconstructed])
    desc = standardize(feats.reshape(-1, 8), mu, std)
    inferred = {}
    for label, param in (("sft", sft), ("rl", t)):
        flags = mask((desc @ param).reshape(-1, 4))
        inferred[label] = {}
        for phase, idx in (("dev", slice(192, 224)), ("test", slice(224, 256))):
            f = flags[idx]
            inferred[label][phase] = {
                "reward": float((np.repeat(gain, 2, axis=0)[idx] * f).sum(1).mean()),
                "mean_strips": float(f.sum(1).mean()),
                "distinct": len(np.unique(f, axis=0)),
                "view_change": int(np.any(f[::2] != f[1::2], axis=1).sum()),
            }
    choice = max(("rl", "sft"), key=lambda k: inferred[k]["dev"]["reward"])
    np.savez(OUT / "policy.npz", mu=mu, std=std, theta=t if choice == "rl" else sft)
    print(inferred)
    print(choice, cost, summary)
    (OUT / "policy.json").write_text(
        json.dumps(
            {
                "selected": choice,
                "cost": cost,
                "summary": summary,
                "inferred": inferred,
            },
            indent=2,
        ),
        encoding="utf8",
    )


if __name__ == "__main__":
    train()
