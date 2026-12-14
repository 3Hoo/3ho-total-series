"""Train a categorical dental adjustment policy from true Vincent BVH reward tables."""

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
from direct_dental_audit import BASE, OUT, Layout, V, partition, read, reference, tree

from total_head.direct.dentition import action, bind, features

OPTIONS = np.array(
    [
        (f, s, b)
        for s in (0.5, 0.8)
        for f, b in (
            (0.08, 0.6),
            (0.08, 1.0),
            (0.08, 1.4),
            (0.16, 1.0),
            (0.16, 1.4),
            (0.24, 1.4),
        )
    ]
)


def normals(states, faces):
    a, b, c, d = [states[:, i] for i in faces.T]
    n = np.cross(c - a, d - b)
    return n / np.linalg.norm(n, axis=-1, keepdims=True).clip(1.0e-10)


def skin_contacts(layout, coords):
    tri, labels = layout.geo["Skin"]
    g = tree(coords[:2924], tri)
    return len(
        {
            (labels[i], labels[j])
            for i, j in g.overlap(g)
            if labels[i] < labels[j] and set(tri[i]).isdisjoint(tri[j])
        }
    )


def evaluate(layout, poses):
    metrics = []
    for i in (0, 3, 4, 5):
        c = layout.inspect(poses[i])
        missing = c["Upper/missing"] + c["Lower/missing"]
        crown = sum(
            n * int(k[-1]) for k, n in c.items() if "/lining/" in k and int(k[-1]) >= 2
        )
        lip = sum(n for k, n in c.items() if "Lip/" in k or "/tongue/" in k)
        clash = c["Upper/adjacent"] + c["Lower/adjacent"] + c["bite"]
        metrics.append([missing, crown, lip, clash, skin_contacts(layout, poses[i])])
    return np.mean(metrics, 0)


def sample(layout, states, binding, f, ref):
    old = evaluate(layout, states)
    actions = []
    for param in OPTIONS:
        try:
            moved, detail = action(states, binding, param)
        except ValueError:
            actions.append(None)
            continue
        dot = (normals(moved, f) * ref).sum(2)
        if not np.isfinite(dot).all() or dot.min() <= 0.02:
            actions.append(None)
            continue
        now = evaluate(layout, moved)
        missing, crown, lip, clash, skin = now
        if missing or clash:
            actions.append(None)
            continue
        motion = float(np.linalg.norm(moved - states, axis=2).max())
        reward = (
            -(
                crown
                + 3 * lip
                + 2 * max(skin - old[-1], 0)
                + 800 * motion
                + 500 * detail["gum_motion"]
            )
            / 100.0
        )
        actions.append(
            {
                "score": float(reward),
                "counts": now.tolist(),
                "min_dot": float(dot.min()),
                "motion": motion,
            }
        )
    return {"x": features(states).tolist(), "old": old.tolist(), "actions": actions}


def capture():
    m, v, faces, w = reference()
    OUT.mkdir(exist_ok=True)
    layout = Layout(m, faces, w)
    p = partition(faces[:2908], w, m)
    binding = bind(v, faces, p[8], p[7])
    f = faces.copy()
    i = j = 0
    for _, n, count in m["parts"]:
        r = f[j : j + count]
        r[r[:, 3] < 0, 3] = r[r[:, 3] < 0, 0]
        r += i
        i += n
        j += count
    ref = normals(v, f)
    with np.load(BASE / "transfer_shape/train.npz", allow_pickle=False) as train:
        ids = np.unique(train["settings"][train["groups"] == 0]).tolist()
    if (
        ids != read(BASE / "ring_policy/local.json")["train"]
        or min(ids) < 0
        or max(ids) >= 72
    ):
        raise ValueError("Unexpected training fold")
    rows = []
    excluded = []
    for k in ids + list(range(72, 84)):
        with np.load(V / "controls" / f"rig_{k:03d}.npz", allow_pickle=False) as z:
            x = z["vertices"]
        if (normals(x, f) * ref).sum(2).min() <= 0.02:
            if k < 72:
                raise ValueError("Unusable training input")
            excluded.append(k)
            continue
        row = sample(layout, x, binding, f, ref)
        if not any(row["actions"]):
            raise ValueError(f"No admissible action for {k}")
        rows.append({"id": k, "fold": "train" if k < 72 else "dev", **row})
        print("sample", k, flush=True)
    archive = {
        "source": m["source_sha256"],
        "options": OPTIONS.tolist(),
        "excluded_dev": excluded,
        "rows": rows,
    }
    (OUT / "rewards.json").write_text(json.dumps(archive, indent=2), encoding="utf8")
    np.savez(OUT / "binding.npz", **binding)
    return rows


def fit(rows):
    X = np.array([r["x"] for r in rows])
    train = np.array([r["fold"] == "train" for r in rows])
    y = np.array([[a["score"] if a else -100.0 for a in r["actions"]] for r in rows])
    mu = X[train].mean(0)
    scale = X[train].std(0).clip(0.001)
    x = np.column_stack([((X - mu) / scale).clip(-3, 3), np.ones(len(X))])
    weights = np.zeros((x.shape[1], len(OPTIONS)))
    rng = np.random.default_rng(98017)

    def distribution(w):
        z = x @ w
        z[y == -100.0] = -1e6
        a = np.exp(z - z.max(1, keepdims=True))
        return a / a.sum(1, keepdims=True)

    best = np.argmax(y, axis=1)
    teacher = np.eye(y.shape[1])[best]
    log = []
    # A fixed training-only reward unit keeps gradients comparable to the
    # supervised updates, without dividing by the sampled advantage itself.
    unit = max(0.001, float(np.mean([np.std(r[r > -100.0]) for r in y[train]])))
    for step in range(521):
        prob = distribution(weights)
        if step in (0, 120, 520):
            scores = y[np.arange(len(X)), prob.argmax(1)]
            log.append(
                {
                    "step": step,
                    "train": float(scores[train].mean()),
                    "dev": float(scores[~train].mean()),
                    "choices": prob.argmax(1).tolist(),
                }
            )
        if step == 520:
            break
        if step < 120:
            delta = teacher - prob
            rate = 0.07
        else:
            # Eight on-policy draws per observation with leave-one-out baselines.
            draws = rng.random((int(train.sum()), 8))
            choices = (
                (draws[:, :, None] > prob[train].cumsum(1)[:, None, :])
                .sum(2)
                .clip(max=y.shape[1] - 1)
            )
            reward = np.take_along_axis(y[train], choices, axis=1)
            adv = (8 * reward - reward.sum(1, keepdims=True)) / (7 * unit)
            delta = np.zeros_like(prob)
            delta[train] = np.mean(
                (np.eye(y.shape[1])[choices] - prob[train, None, :]) * adv[:, :, None],
                axis=1,
            )
            rate = 0.17
        weights += rate * (x[train].T @ delta[train] / train.sum() - 0.002 * weights)
    metrics = {
        "log": log,
        "dev_oracle": float(y[~train].max(1).mean()),
        "constant_train_choice": int(y[train].mean(0).argmax()),
    }
    metrics["constant_dev"] = float(y[~train, metrics["constant_train_choice"]].mean())
    (OUT / "learning.json").write_text(json.dumps(metrics, indent=2), encoding="utf8")
    with np.load(OUT / "binding.npz", allow_pickle=False) as z:
        np.savez(
            OUT / "policy.npz",
            **z,
            arch_transport=True,
            dental_weights=weights,
            dental_mean=mu,
            dental_scale=scale,
            dental_actions=OPTIONS,
        )
    print(metrics, flush=True)


if __name__ == "__main__":
    if "--cached" in sys.argv:
        archive = read(OUT / "rewards.json")
        meta, *_ = reference()
        if (
            archive["source"] != meta["source_sha256"]
            or archive["options"] != OPTIONS.tolist()
        ):
            raise ValueError("Reward mismatch")
        rows = archive["rows"]
        if [r["id"] for r in rows if r["fold"] == "train"] != read(
            BASE / "ring_policy/local.json"
        )["train"] or any(r["id"] >= 84 for r in rows):
            raise ValueError("Unexpected split")
        fit(rows)
    else:
        fit(capture())
