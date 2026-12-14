"""Train a shared facial regressor and a contextual RLOO correction policy."""

import json
from itertools import product

import numpy as np
from scipy.special import softmax

from .framing import scales
from .portable import HEAD
from .sheet import OUT, candidates, descriptor
from .transfer import BASE, fit, read_model

ACTIONS = np.array(
    list(product((0.0, 0.55, 1.0), (0.0, 0.65, 1.0), (0.0, 0.65))), dtype=np.float64
)


def train_policy(features, reward, group, seed=5167):
    # A minibatch samples identities uniformly to avoid fitting the most common rig.
    rng = np.random.default_rng(seed)
    theta = np.zeros((features.shape[1], reward.shape[1]))
    w = 1.0 / np.bincount(group)[group]
    w /= w.sum()
    target = softmax(reward * 3.0, axis=1)
    trace = []
    for step in range(160):
        probs = softmax(features @ theta, axis=1)
        theta += 0.85 * features.T @ ((target - probs) * w[:, None]) - 0.0006 * theta
    sft = theta.copy()
    for step in range(601):
        if step % 50 == 0:
            pi = softmax(features @ theta, axis=1)
            trace.append(
                {
                    "step": step,
                    "expected": float(w @ (pi * reward).sum(1)),
                    "greedy": float(w @ reward[np.arange(len(pi)), pi.argmax(1)]),
                }
            )
        if step == 600:
            break
        i = rng.choice(len(w), size=64, p=w)
        x = features[i]
        pi = softmax(x @ theta, axis=1)
        choices = (rng.random((len(i), 8, 1)) > np.cumsum(pi, axis=1)[:, None]).sum(-1)
        score = reward[i[:, None], choices]
        advantage = score - (score.sum(1, keepdims=True) - score) / 7
        grad = np.zeros_like(pi)
        np.add.at(grad, (np.arange(len(i))[:, None], choices), advantage)
        grad -= pi * advantage.sum(1, keepdims=True)
        theta += 0.16 * x.T @ grad / advantage.size - 0.0008 * (theta - sft)
    return sft, theta, trace


def train(fold):
    from .fit_envelope import targets

    src = read_model(BASE / "framing" / fold / "anatomy.npz", HEAD)
    with np.load(OUT / "rig.npz", allow_pickle=False) as z:
        model = dict(z)
    for k in (
        "framing_matrix",
        "source_centers",
        "source_margin",
        "old_w",
        "w",
        "land_mean",
        "land_scale",
        "credits",
    ):
        model[k] = src[k]
    with np.load(BASE / "landmarks" / fold / "fit.npz", allow_pickle=False) as z:
        screen = z["screen"]
        y = z["target"]
        group = z["groups"]
        names = z["ids"]
    with np.load(BASE / "diverse" / fold / "train.npz", allow_pickle=False) as z:
        if z["credits"].item() != model["credits"].item() or not np.array_equal(
            z["groups"], group
        ):
            raise ValueError("Training partition mismatch")
        settings = z["settings"]
        x = np.column_stack(
            [z["x"], ((screen - model["land_mean"]) / model["land_scale"]).clip(-3, 3)]
        )
    credits = json.loads(model["credits"].item())
    source = [r for r in targets() if fold != "without_" + r[0]]
    if len(y) != (296 if fold == "six" else 289):
        raise ValueError("Invalid inventory")
    for j, (name, setting, _, sha) in enumerate(source):
        if (
            names[j] != name
            or settings[j] != setting
            or credits[group[j]]["source_sha256"] != sha
        ):
            raise ValueError("Label mismatch")
    y = np.column_stack([y, [s[:, 4].max() for _, _, s, _ in source]])

    def regress(ii):
        return fit(
            x[ii],
            y[ii],
            np.bincount(group[ii])[group[ii]].astype(float) ** (-0.85),
            1.0,
        )

    model["matrix"], model["bias"] = regress(np.ones(len(x), bool))
    # Hold one family out of the regression at a time when building the policy
    # training observations. The screen detector is shared within the training fold.
    predicted = np.zeros_like(y)
    for k in np.unique(group):
        train = group != k
        matrix, bias = regress(train)
        predicted[~train] = x[~train] @ matrix + bias
    good = (screen[:, 0] > 0.55) & (screen[:, 1] > 1.5) & (screen[:, 5] < 4.0)
    screen = screen[good]
    p = predicted[good, :24].reshape(-1, 8, 3)
    truth = y[good, :24].reshape(-1, 8, 3)
    metric = scales(screen, model)
    model["actions"] = ACTIONS
    actions = candidates(p, screen, metric, ACTIONS)
    features = descriptor(p, screen, metric)
    err = np.linalg.norm(actions - truth[:, None], axis=-1)
    distance = np.average(err, axis=-1, weights=[4, 4, 1, 1, 1, 3, 1, 1])
    reward = -12.0 * distance - 0.08 * np.square(ACTIONS).sum(1)
    model["supervised"], model["policy"], trace = train_policy(
        features, reward, group[good]
    )
    folder = OUT / fold
    folder.mkdir(exist_ok=True, parents=True)
    np.savez_compressed(folder / "model.npz", **model)
    log = {
        "training_rows": len(x),
        "policy_rows": int(good.sum()),
        "training_credits": credits,
        "actions": ACTIONS.tolist(),
        "trace": trace,
        "seed": 5167,
        "sft_steps": 160,
        "rl_steps": 600,
    }
    (folder / "training.json").write_text(json.dumps(log, indent=2), encoding="utf8")
    print(fold, len(x), good.sum(), trace[0], trace[-1], flush=True)


if __name__ == "__main__":
    for k in ("without_inspector", "six"):
        train(k)
