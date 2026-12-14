"""Continuous cross-rig anatomy prediction on production imagery, without vertex correspondence."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.interpolate import CubicHermiteSpline, CubicSpline, PchipInterpolator
from scipy.ndimage import gaussian_filter1d

BASE = Path(__file__).resolve().parents[2] / "runs/direct"
RUN = BASE / "transfer_shape"
# Intrinsic coordinates from neck cut to mouth, eyes and crown. The same
# anatomical section can occur at a different height on each production rig.
GRID = np.linspace(0.0, 3.0, 17)
VINCENT = "vincent"
GROUPS = ("vincent", "gabby_mid", "einar_groom", "komachi")


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def slots(v, parts):
    i = 0
    out = {}
    for k, n, _ in parts:
        out[k] = v[i : i + n]
        i += n
    if len(v) != i:
        raise ValueError("Incomplete layout")
    return out


def anchors(p):
    eye = (p["Eye.L"].mean(0) + p["Eye.R"].mean(0)) * 0.5
    gap = (p["Eye.L"][:, 0].mean() - p["Eye.R"][:, 0].mean()) * 0.5
    if "Mouth" in p:
        mouth = p["Mouth"][:, 2].mean()
    else:
        front = []
        for part in ("Teeth.Upper", "Teeth.Lower"):
            q = p[part]
            front.append(q[q[:, 1] <= np.quantile(q[:, 1], 0.2), 2].mean())
        mouth = np.mean(front)
    return float(mouth), float(eye[2]), float(gap)


def section(v, parts):
    p = slots(v, parts)
    skin = p["Skin"].astype(np.float64)
    lo, hi = skin[:, 2].min(), skin[:, 2].max()
    center = (hi + lo) * 0.5
    scale = (hi - lo) * 0.5
    skin[:, 2] -= center
    skin /= scale
    mouth, eye, gap = anchors(p)
    mouth, eye = (mouth - center) / scale, (eye - center) / scale
    if not -1 < mouth < eye < 1 or gap <= 0:
        raise ValueError("Invalid face markers")
    z = np.interp(GRID, [0, 1, 2, 3], [-1, mouth, eye, 1])
    # Local smooth support in the lateral, anterior and posterior directions.
    values = np.stack([np.abs(skin[:, 0]), -skin[:, 1], skin[:, 1]], 1)
    logits = (
        values[None] * 27
        - 0.5 * ((z[:, None, None] - skin[None, :, 2, None]) / 0.088) ** 2
    )
    w = np.exp(logits - logits.max(1, keepdims=True))
    w /= w.sum(1, keepdims=True)
    lateral, anterior, posterior = (w * values).sum(1).T
    depth = (anterior + posterior) / 2
    mid = (posterior - anterior) / 2
    return np.r_[
        mouth,
        eye,
        np.log(gap / scale),
        np.log(lateral.clip(0.05)),
        np.log(depth.clip(0.05)),
        mid,
    ]


def pool(patch):
    # Keep spatial evidence from both stages, with a weaker global style term.
    a = np.asarray(patch, dtype=np.float32).reshape(2, 1024, 4, 6, 4, 6).mean((3, 5))
    centered = a - a.mean((2, 3), keepdims=True) * 0.75
    centered /= np.linalg.norm(centered, axis=1, keepdims=True).clip(0.001)
    centered[1] *= 0.72
    return centered.flatten()


def fit(x, y, weights, ridge):
    weight = weights / weights.sum()
    mx = weight @ x
    my = weight @ y
    a = x - mx
    gram = a @ a.T
    reg = np.diag(ridge * weights.mean() / weights)
    dual = np.linalg.solve(gram.astype(np.float64) + reg, y - my)
    mat = (a.T @ dual).astype(np.float32)
    return mat, (my - mx @ mat).astype(np.float32)


def training_rows():
    from .data import validate_sources
    from .patches import DINO_SHA256

    pre = BASE / "portrait_v2" / "best.pt"
    import torch

    ck = torch.load(pre, weights_only=True, map_location="cpu")
    ids = ck["training_ids"].tolist()
    if len(set(ids)) != len(ids) or not all(0 <= i < 72 for i in ids):
        raise ValueError("Invalid Vincent split")
    meta = {k: read(BASE / k / "source.json") for k in GROUPS}
    validate_sources(list(meta.values()))
    if ck["topology"]["meta"] != meta["vincent"]:
        raise ValueError("Character mismatch")
    data = BASE / "identity_clean"
    info = read(data / "capture.json")
    if (
        info["source"] != meta["gabby_mid"]["source_sha256"]
        or info["parts"] != meta["gabby_mid"]["parts"]
    ):
        raise ValueError("Invalid sheet source")
    del ck

    def frame(folder, k):
        name = f"frame_{k:04d}"
        with np.load(folder / "patches" / (name + ".npz"), allow_pickle=False) as z:
            if (
                z["encoder"].item() != DINO_SHA256
                or z["sha"].item()
                != hashlib.sha256((folder / (name + ".png")).read_bytes()).hexdigest()
            ):
                raise ValueError("Image descriptor mismatch")
            return pool(z["patches"])

    for i in ids:
        with np.load(
            BASE / "vincent/controls" / f"rig_{i:03d}.npz", allow_pickle=False
        ) as z:
            y = section(z["vertices"][0], meta["vincent"]["parts"])
        for j in range(3):
            yield 0, i, frame(BASE / "vincent", 3 * i + j), y
    for k in range(192):
        with np.load(data / f"frame_{k:04d}.npz", allow_pickle=False) as z:
            y = section(z["vertices"][0], meta["gabby_mid"]["parts"])
        yield 1, k // 2, frame(data, k), y
    for index, name in enumerate(GROUPS[2:], 2):
        path = BASE / name / "pack.npz"
        with np.load(path, allow_pickle=False) as z:
            y = section(z["vertices"][0], meta[name]["parts"])
        with (
            np.load(
                BASE / "identity_observations" / (name + ".npz"), allow_pickle=False
            ) as z,
            path.open("rb") as f,
        ):
            if (
                z["encoder"].item() != DINO_SHA256
                or z["names"].tolist() != meta[name]["train"]
                or z["sha"].item() != hashlib.file_digest(f, "sha256").hexdigest()
            ):
                raise ValueError("Extra images are not matched to training source")
            for x in z["patches"]:
                yield index, 0, pool(x), y


def train(args):
    out = args.out
    out.mkdir(exist_ok=True, parents=True)
    rows = list(training_rows())
    groups, settings, x, y = [np.stack(a) for a in zip(*rows, strict=True)]
    del rows
    weights = np.bincount(groups)[groups].astype(np.float64) ** (-0.7)
    print("training images", np.bincount(groups), flush=True)
    # Preserve the original hair boundary in the Komachi labels. An open scalp does
    # not supervise the rear of a complete head.
    keys = ["credit", "source_url", "source_sha256", "family", "license", "changes"]
    credits = [{j: read(BASE / k / "source.json")[j] for j in keys} for k in GROUPS]
    np.savez(
        out / "train.npz",
        x=x,
        y=y,
        groups=groups,
        settings=settings,
        credits=json.dumps(credits),
    )
    base, bias = fit(x, y, weights, args.ridge)
    mask = groups != 3
    split = 3 + len(GRID)
    base[:, split:], bias[split:] = fit(
        x[mask], y[mask, split:], weights[mask], args.ridge
    )
    np.savez(
        out / "shape.npz",
        matrix=base,
        bias=bias,
        credits=json.dumps(credits),
        ridge=args.ridge,
    )
    for i, k in enumerate(GROUPS):
        p = x[groups == i] @ base + bias
        print(
            k,
            "train markers",
            y[groups == i, :3].mean(0),
            "error",
            np.abs(y[groups == i] - p).mean(),
        )
    print(out, flush=True)


def synthesize(states, parts, target, amount=1.0):
    # The same coordinate map acts on all registered parts and all twelve states.
    # Incremental positive scale and a monotone height curve preserve orientation
    # of the smooth field. Discrete polygons are checked separately at export.
    prior = section(states[0], parts)
    delta = amount * (target - prior)
    dest = prior + delta
    m, e = dest[:2]
    m = np.clip(m, -0.72, 0.025)
    e = np.clip(e, m + 0.22, 0.66)
    knots = [-1.0, *prior[:2], 1.0]
    new = [-1.0, m, e, 1.0]
    tangent = PchipInterpolator(knots, new).derivative()(knots)
    # Keep the curvature near both poles instead of concentrating elongation
    # at the crown or at the neck cut. The harmonic interior slopes stay positive.
    tangent[[0, 3]] = np.sqrt(np.diff(new)[[0, 2]] / np.diff(knots)[[0, 2]]).clip(
        0.6, 1.3
    )
    zmap = CubicHermiteSpline(knots, new, tangent)
    n = parts[0][1]
    low, high = states[0, :n, 2].min(), states[0, :n, 2].max()
    scale = (high - low) * 0.5
    x, y, z = states.astype(np.float64).transpose(2, 0, 1)
    x, y, z = x / scale, y / scale, (z - (low + high) * 0.5) / scale
    atlas = np.interp(GRID, [0, 1, 2, 3], knots)

    def smooth(d, sigma=2.15):
        profile = gaussian_filter1d(d, sigma, mode="nearest")
        return CubicSpline(atlas, profile, bc_type="clamped")(z.clip(-1, 1))

    dx, dy, mid = delta[3:].reshape(3, -1)
    # Top and neck visibility vary a great deal. Use head width below the hair
    # to anchor the upper skull and prevent a pointed tip from mask truncation.
    dx = dx.copy()
    dx[-4:] = np.mean(dx[-7:-4])
    sx = smooth(dx).clip(-0.74, 0.78)
    sy = smooth(dy).clip(-0.5, 0.68)
    cy = smooth(prior[-len(GRID) :])
    # Preserve the outer head and ears when matching eye separation.
    ex = float(np.interp(prior[1], atlas, gaussian_filter1d(dx, 2.15)))
    correction = np.clip(dest[2] - prior[2] - ex, -0.73, 0.39)
    local = np.exp(-0.5 * ((z - prior[1]) / 0.35) ** 2)
    radius = np.exp(prior[2]) * 1.65
    local_x = np.exp(-0.5 * (x / radius) ** 2)
    xx = x * (1 + (np.exp(correction) - 1) * local * local_x) * np.exp(sx)
    yy = (y - cy) * np.exp(sy) + cy + smooth(mid).clip(-0.28, 0.28)
    zz = zmap(z.clip(-1.0, 1.0)) + np.minimum(0.0, z + 1.0) + np.maximum(0.0, z - 1.0)
    # Keep a shared local similarity near the globe, its lids and cornea.
    # The learned lateral/depth scales may otherwise flatten a blink.
    eye = np.exp(prior[2])
    fy = np.mean(slots(states[0], parts)["Eye.L"][:, 1]) / scale
    anchor_y = np.interp(prior[1], atlas, gaussian_filter1d(prior[-len(GRID) :], 2.15))
    dy_eye = np.interp(prior[1], atlas, gaussian_filter1d(dy, 2.15))
    my = np.interp(prior[1], atlas, gaussian_filter1d(mid, 2.15))
    mapped_y = (fy - anchor_y) * np.exp(dy_eye) + anchor_y + my
    local_radius = max(eye, 0.13)
    shift = (
        eye
        * np.exp(ex)
        * (1 + (np.exp(correction) - 1) * np.exp(-0.5 * (eye / radius) ** 2))
    )
    ratio = np.exp((ex + dy_eye + np.log(tangent[2])) / 3).clip(0.8, 1.5)
    for sign in (-1, 1):
        # Gaussian influence extends across the orbital rim into the brow.
        dist = (
            ((x - sign * eye) / local_radius) ** 2
            + ((y - fy) / 0.245) ** 2
            + ((z - prior[1]) / 0.185) ** 2
        )
        influence = 0.68 * np.exp(-0.58 * dist)
        xx += influence * (sign * shift + (x - sign * eye) * ratio - xx)
        yy += influence * (mapped_y + (y - fy) * ratio - yy)
        zz += influence * (e + (z - prior[1]) * ratio - zz)
    out = np.stack((xx, yy, zz), -1)
    out -= (out[0].min(0) + out[0].max(0)) * 0.5
    return (out / np.max(np.abs(out))).astype(np.float32)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=RUN)
    parser.add_argument("--ridge", type=float, default=0.18)
    train(parser.parse_args())


def pack_weights(folder=RUN):
    with (
        np.load(folder / "shape.npz", allow_pickle=False) as z,
        np.load(folder / "evidence.npz", allow_pickle=False) as obs,
        np.load(folder / "train.npz", allow_pickle=False) as rows,
    ):
        x = rows["x"]
        same = rows["groups"] == 0
        center = x[same].mean(0)
        center /= np.linalg.norm(center)
        confidence = x @ center / np.linalg.norm(x, axis=1)
        lower = confidence[~same].max()
        upper = confidence[same].min()
        if lower >= upper:
            raise ValueError("Unseparated domains")
        np.savez(
            folder / "anatomy.npz",
            **dict(z),
            **dict(obs),
            center=center,
            lower=lower,
            upper=upper,
            portrait=hashlib.sha256(
                (BASE / "portrait_v2/best.pt").read_bytes()
            ).hexdigest(),
        )


def read_model(path, checkpoint):
    with np.load(path, allow_pickle=False) as z:
        model = dict(z)
    if model["portrait"].item() != hashlib.sha256(checkpoint.read_bytes()).hexdigest():
        raise ValueError("Incompatible native portrait network")
    return model


def adaptation(patch, model):
    from .evidence import anatomy

    feature = pool(patch)
    score = (feature @ model["center"]) / np.linalg.norm(feature)
    alpha = float(
        np.clip((model["upper"] - score) / (model["upper"] - model["lower"]), 0, 1)
    )
    target, marks, confidence = anatomy(patch, model)
    return (
        target,
        alpha,
        {
            "transfer_strength": alpha,
            "domain_score": float(score),
            "screen_anchors_24": marks.tolist(),
            "peak": confidence.tolist(),
        },
    )


def margins(v, idx, ref):
    a, b, c, d = [v[:, i] for i in idx.T]
    area = np.cross(c - a, d - b)
    return (area * ref).sum(-1) / np.linalg.norm(area, axis=-1).clip(1e-12)


def constrained(states, mean, parts, faces, ref, target, alpha):
    from .mesh_io import global_faces

    idx = global_faces(parts, faces)
    # Restrict native PCA extrapolation separately from cross-rig transport.
    # No fallback to an unconditional shape. Fail closed if no candidate passes.
    for strength in (1.0, 0.85, 0.65, 0.4):
        for amount in (1.0, 0.9, 0.75, 0.55):
            raw = mean + strength * (states - mean) if strength != 1.0 else states
            output = (
                synthesize(raw, parts, target, alpha * amount) if alpha > 0 else raw
            )
            dot = margins(output, idx, ref)
            if np.isfinite(output).all() and dot.min() > 0.02:
                return output, {
                    "native_residual": strength,
                    "transport_fraction": amount,
                    "min_normal_dot": float(dot.min()),
                    "orientation_outliers_by_control": (dot <= 0).sum(1).tolist(),
                }
            if not alpha:
                break
    raise ValueError("No orientation-safe conditional prediction")


def apply_transfer(
    states, mean, parts, faces, ref, patch, model, policy=None, depth=None
):
    target, alpha, info = adaptation(patch, model)
    v, decision = constrained(states, mean, parts, faces, ref, target, alpha)
    info.update(decision)
    if "land_matrix" in model:
        from .fiducials import deform

        v, updates = deform(v, parts, faces, ref, patch, model, alpha, info)
        info.update(updates)
    if "support_matrix" in model:
        from .envelope import apply as adjust_surface

        v, updates = adjust_surface(
            v, parts, faces, ref, patch, model, alpha, info, depth
        )
        info.update(updates)
        if "depth_encoder" in model:
            info["depth_model"] = {
                "id": "depth-anything/Depth-Anything-V2-Small-hf",
                "license": "Apache-2.0",
                "revision": model["depth_revision"].item(),
                "weights_sha256": model["depth_encoder"].item(),
            }
    if "framing_matrix" in model:
        from .framing import adjust

        v, updates = adjust(v, parts, faces, ref, model, alpha, info)
        info.update(updates)
    if policy is not None and "iris_indices" in policy:
        from .orbits import constrain

        v, updates = constrain(v, parts, faces, ref, policy, alpha)
        info.update(updates)
        if policy.get("clearance"):
            from .clearance import separate

            mode = (
                "pairwise" if "dental_weights" in model else policy.get("bite", "rigid")
            )
            if mode == "pairwise" and "dental_weights" not in model:
                raise ValueError("Missing dental policy")
            v, updates = separate(v, parts, faces, ref, mode)
            info.update(updates)
    if "lip_upper" in model:
        from .lip_contact import correct

        v, updates = correct(v, parts, faces, ref, model)
        info.update(updates)
    if "dental_weights" in model:
        from .dentition import assemble

        v, bite, minimum = assemble(v, parts, faces, ref, model)
        info.setdefault("separation", {})["bite"] = bite
        info["min_normal_dot"] = minimum
    if "skin_candidate" in model:
        from .tissue import correct as separate_tissue

        v, updates = separate_tissue(v, parts, faces, ref, model)
        info.update(updates)
    info["training_credits"] = json.loads(model["credits"].item())
    return v, info
