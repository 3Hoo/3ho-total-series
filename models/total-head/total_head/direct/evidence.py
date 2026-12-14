"""Image-space part and head coverage supervision from approved native projection pairs."""

import hashlib
from pathlib import Path

import numpy as np

from .transfer import BASE, GROUPS, RUN, read, slots

SIDE = 24
XY = np.stack(np.meshgrid(np.arange(SIDE) + 0.5, np.arange(SIDE) + 0.5), -1).astype(
    np.float32
)
CHANNELS = np.random.default_rng(771).choice(2048, 640, replace=False)


def features(patch):
    a = patch[CHANNELS].astype(np.float32).reshape(len(CHANNELS), -1).T * 32
    return np.column_stack([a, np.ones(len(a), np.float32), XY.reshape(-1, 2) / 12 - 1])


def part_targets(v, meta, faces, lids, yaw):
    import cv2

    name = meta["id"]
    p = slots(v, meta["parts"])
    skin = p["Skin"]
    c, s = np.cos(yaw), np.sin(yaw)

    def project(vertices):
        x, d, z = vertices.T
        u = x * c + d * s
        distance = x * s - d * c
        zoom = 2.45
        tilt = 0.04
        if name == "vincent-v1":
            z = z - 0.012 / 0.22
            zoom = 2.43
            tilt = 0.008
        if name == "komachi":
            tilt = 0.01
            zoom = 2.48
        if name == "einar-v1":
            x, d, z = (vertices * meta["scale"] + meta["center"] - [0, -0.054, 1.65]).T
            u = x * c + d * s
            distance = x * s - d * c
            zoom = (0.97 - distance) * 36 / 85
        return (
            np.stack(
                (u / zoom, -(z - distance * tilt) / (zoom * (1 + tilt**2) ** 0.5)), 1
            )
            * SIDE
            + SIDE / 2
        )

    head = project(skin)
    label = np.zeros((144, 144), np.uint8)
    pts = np.round(head * 6).astype(np.int32)
    for t in faces:
        cv2.fillConvexPoly(label, pts[t[t >= 0]], 255)
    mask = (
        cv2.resize(label, (24, 24), interpolation=cv2.INTER_AREA).astype(np.float32)
        / 255
    )
    key = []
    for i, side in enumerate(("L", "R")):
        if lids is not None:
            points = skin[lids[:, 2 * i : 2 * i + 2].max(1) > 0.35]
            eye = points.mean(0)
        else:
            eye = p["Eye." + side].mean(0)
        key.append(eye)
    for side in ("L", "R"):
        key.append(p["Brow." + side].mean(0))
    if "Mouth" in p:
        key.append(p["Mouth"].mean(0))
    elif name == "vincent-v1":
        lips = skin[lids[:, 4:6].max(1) > 0.35]
        key.append(lips[lips[:, 1] < np.quantile(lips[:, 1], 0.15)].mean(0))
    else:
        teeth = np.concatenate([p["Teeth.Upper"], p["Teeth.Lower"]])
        point = teeth[teeth[:, 1] < np.quantile(teeth[:, 1], 0.1)].mean(0)
        point[1] -= 0.04
        key.append(point)
    marks = project(np.array(key))
    dist = ((XY[:, :, None] - marks) ** 2).sum(-1)
    heat = np.exp(-0.5 * dist / np.array([0.85, 0.85, 0.78, 0.78, 0.91]) ** 2)
    return np.concatenate((mask[:, :, None], heat), axis=2).reshape(576, 6)


def observations(source):
    folder = BASE / source
    m = read(folder / "source.json")
    with np.load(
        folder / ("topology.npz" if source == "vincent" else "pack.npz"),
        allow_pickle=False,
    ) as z:
        f = z["faces"][: m["parts"][0][2]]
        lid = z.get("lid")
        if source in ("komachi", "einar_groom"):
            v = z["vertices"]
    if source in ("komachi", "einar_groom"):
        with np.load(
            BASE / "identity_observations" / (source + ".npz"), allow_pickle=False
        ) as z:
            if z["names"].tolist() != m["train"]:
                raise ValueError("Unexpected static frame")
            for name, patch in zip(m["train"], z["patches"], strict=True):
                yaw = int(Path(name).stem.split("_")[-1])
                if abs(yaw) > 40:
                    continue
                yield patch, part_targets(v[0], m, f, lid, np.deg2rad(yaw))
        return
    if source == "gabby_mid":
        folder = BASE / "identity_clean"
        selected = range(192)
    else:
        with np.load(RUN / "train.npz") as z:
            selected = [
                3 * i + j
                for i in np.unique(z["settings"][z["groups"] == 0])
                for j in range(3)
            ]
            if not all(0 <= i < 216 for i in selected):
                raise ValueError("Train split violation")
    for k in selected:
        stem = f"frame_{k:04d}"
        with np.load(folder / "patches" / (stem + ".npz"), allow_pickle=False) as z:
            if (
                z["sha"].item()
                != hashlib.sha256((folder / (stem + ".png")).read_bytes()).hexdigest()
            ):
                raise ValueError(stem)
            patch = z["patches"]
        with np.load(folder / (stem + ".npz"), allow_pickle=False) as z:
            angle = np.deg2rad(z["yaw"].item())
            act = int(z["action"])
            if source == "vincent":
                with np.load(
                    folder / "controls" / f"rig_{k // 3:03d}.npz", allow_pickle=False
                ) as rig:
                    v = rig["vertices"]
            else:
                v = z["vertices"]
        yield patch, part_targets(v[act], m, f, lid, angle)


def train():
    with np.load(RUN / "train.npz", allow_pickle=False) as z:
        import json

        verified = json.loads(z["credits"].item())
    dim = len(CHANNELS) + 3
    gram = np.zeros((dim, dim), np.float64)
    rhs = np.zeros((dim, 6), np.float64)
    for meta, k, weight in zip(verified, GROUPS, [1.0, 0.55, 2.0, 2.0], strict=True):
        if read(BASE / k / "source.json")["source_sha256"] != meta["source_sha256"]:
            raise ValueError(k)
        count = 0
        for patch, y in observations(k):
            x = features(patch)
            gram += weight * (x.T @ x)
            rhs += weight * (x.T @ y)
            count += 1
        print(k, count, flush=True)
    w = np.linalg.solve(gram + np.eye(dim) * 1200, rhs).astype(np.float32)
    np.savez(RUN / "evidence.npz", w=w, channels=CHANNELS)


def measure(patch, weights):
    p = (features(patch) @ weights).reshape(SIDE, SIDE, 6)
    markers = p[:, :, 1:].reshape(-1, 5)
    peak = markers.argmax(0)
    dx = XY.reshape(-1, 2)[:, None] - XY.reshape(-1, 2)[peak]
    local = (np.sum(dx**2, -1) < 2.75**2) * np.maximum(
        markers - 0.2 * markers.max(0), 0
    ) ** 2
    marks = local.T @ XY.reshape(-1, 2) / local.sum(0).clip(0.0001)[:, None]
    # Coverage estimates are independent of material colour and lighting.
    widths = np.clip((p[:, :, 0] - 0.21) / 0.51, 0, 1).sum(1)
    return marks, markers.max(0), widths


def reconcile(pred, marks, confidence, widths, *, framed=False):
    from scipy.ndimage import gaussian_filter1d

    from .transfer import GRID

    result = pred.copy()
    if confidence[4] < 0.16 or min(confidence[:2]) < 0.10:
        return result
    eye = marks[:2].mean(0)
    mouth = marks[4]
    if mouth[1] - eye[1] < 1.5:
        return result
    smooth = gaussian_filter1d(widths, 0.85)
    # Estimate missing crown or neck margins when the camera crops the head.
    support = np.flatnonzero(smooth > 0.21 * smooth.max())
    if len(support) < 6:
        return result
    top, bottom = support[[0, -1]] + np.array([-0.7, 1.35])
    lower = smooth[-3:].mean() / smooth.max()
    bottom += np.clip((lower - 0.45) * 8, 0, 4)
    if framed:
        # Training views have full head framing. A shoulder touching the bottom
        # is weak evidence of a longer neck. Shrink noisy crop estimates.
        top = 0.5 * (max(top, 0.0) + 2.0)
        bottom = 0.5 * (min(bottom, SIDE) + SIDE - 2.0)
    center = 0.5 * (top + bottom)
    half = 0.5 * (bottom - top)
    # Off-axis projections change the apparent left/right separation.
    strength = np.clip(confidence[:2].mean() / 0.28, 0.25, 0.92)
    observed = np.array([(center - mouth[1]) / half, (center - eye[1]) / half])
    result[:2] = (1 - strength) * pred[:2] + strength * observed
    result[0] = result[0].clip(-0.7, 0.015)
    result[1] = result[1].clip(result[0] + 0.24, 0.65)
    gap = max(1.65, marks[0, 0] - marks[1, 0]) * 0.5 / half
    result[2] = 0.25 * pred[2] + 0.75 * np.log(gap)
    # Width observations at matched anatomical levels constrain lateral scale.
    v = np.interp(GRID, [0, 1, 2, 3], [bottom, mouth[1], eye[1], top])
    envelope = np.interp(v, np.arange(SIDE) + 0.5, smooth) / (2 * half)
    visible = (v > 0.5) & (v < SIDE - 0.5)
    t = 3 + len(GRID)
    mask = np.where(visible, 0.8, 0.32)
    result[3:t] += mask * (np.log(envelope.clip(0.12, 1.3)) - pred[3:t]).clip(
        -0.95, 0.6
    )
    if framed:
        # Let the regression dominate near both ends of the skin, where
        # projections are confused with hair, collars and the shoulders.
        trust = np.interp(
            GRID, [0.0, 0.5, 1.0, 2.0, 2.7, 3.0], [0.0, 0.25, 0.85, 1.0, 0.55, 0.1]
        )
        result[3:t] = pred[3:t] + trust * (result[3:t] - pred[3:t])
        # Carry the observed change in cheek radius to the anteroposterior
        # axis, retaining the image-conditioned aspect ratio as a prior.
        radial = np.median(result[9:16] - pred[9:16])
        result[t : t + len(GRID)] += 0.7 * np.clip(radial, -0.45, 0.45)
    return result


def source_mix(feature, centers, scale):
    """Cosine advantage over the original four families, bounded for interpolation."""
    if not np.isfinite(scale) or scale <= 0 or len(centers) <= 4:
        raise ValueError("Missing or unseparated source domains")
    score = feature @ centers.T / np.linalg.norm(feature).clip(1.0e-8)
    margin = score[4:].max() - score[:4].max()
    return np.clip(margin / scale, 0.0, 1.0)


def anatomy(patch, model):
    from .transfer import pool

    feature = pool(patch)
    pred = feature @ model["matrix"] + model["bias"]
    if not np.array_equal(model["channels"], CHANNELS):
        raise ValueError("Incompatible patch projection")
    dense = model["w"]
    if "source_centers" in model:
        mix = source_mix(feature, model["source_centers"], model["source_margin"].item())
        if mix < 1.0:
            prior = feature @ model["old_matrix"] + model["old_bias"]
            pred = prior + mix * (pred - prior)
            dense = model["old_w"] + mix * (dense - model["old_w"])
    marks, confidence, widths = measure(patch, dense)
    framed = bool(model.get("framed", False))
    return reconcile(pred, marks, confidence, widths, framed=framed), marks, confidence


if __name__ == "__main__":
    train()
    from .transfer import pack_weights

    pack_weights()
