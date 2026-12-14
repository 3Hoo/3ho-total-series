"""Paired silhouette, visible depth, mesh and rig tests on independent production portraits."""

import argparse
import hashlib
import json

import numpy as np
from numba import njit

from .adaptive import refine
from .audit_rings import samples
from .cross_eval import distance, eye_error
from .depth_signal import OUT as CACHE
from .depth_signal import WEIGHTS
from .diverse_fit import SOURCES
from .diverse_fit import samples as artist_samples
from .envelope import support
from .fiducials import anchors
from .fit_envelope import OUT
from .fit_fiducials import examples
from .mesh_io import export, validate_prediction
from .portable import HEAD, PORTRAIT, decode, topology, weights
from .transfer import BASE, apply_transfer, read, read_model


@njit
def raster(vertices, triangles, size=192):
    # Pixel centers, exact triangle planes and nearest skin only. No hair or shader.
    result = np.full((size, size), -np.inf)
    for i, j, k in triangles:
        ax, ay, az = vertices[i]
        bx, by, bz = vertices[j]
        cx, cy, cz = vertices[k]
        dx = bx - ax
        dy = by - ay
        ex = cx - ax
        ey = cy - ay
        det = dx * ey - dy * ex
        if abs(det) < 1e-10:
            continue
        for y in range(
            max(0, int(np.floor(min(ay, by, cy)))),
            min(size, int(np.ceil(max(ay, by, cy)))),
        ):
            for x in range(
                max(0, int(np.floor(min(ax, bx, cx)))),
                min(size, int(np.ceil(max(ax, bx, cx)))),
            ):
                u = ((x + 0.5 - ax) * ey - (y + 0.5 - ay) * ex) / det
                t = ((y + 0.5 - ay) * dx - (x + 0.5 - ax) * dy) / det
                if u >= 0.0 and t >= 0.0 and u + t <= 1.0:
                    result[y, x] = max(result[y, x], az + (bz - az) * u + (cz - az) * t)
    return result


def projection(v, f):
    tri = np.vstack([f[:, :3], f[f[:, 3] >= 0][:, [0, 2, 3]]]) if f.shape[1] == 4 else f
    if tri.min() < 0 or tri.max() >= len(v):
        raise ValueError("Broken triangles")
    x, y, z = v.T
    return [
        raster(
            np.column_stack([(1.0 + axis) * 96, (1.0 - z) * 96, d]).astype(float),
            tri.astype(np.int64),
        )
        for axis, d in ((x, -y), (y, x))
    ]


def scores(pred, parts, f, target, eyes, gt, pixels, land, complete):
    _, n, m = parts[0]
    metrics = {"eye": eye_error(pred, parts, eyes)}
    if land is not None:
        # Remap after strip insertion to compare identical initial samples.
        base = np.concatenate([pred[:2924], pred[n:]])
        a = anchors(base, read(BASE / "vincent/source.json")["parts"])
        metrics["landmark"] = float(np.linalg.norm(a - land, axis=1).mean() / 2)
    if complete:
        metrics["p95"] = distance(pred[:2924], target)
        metrics["support"] = float(np.abs(support(pred[:2924]) - gt).mean() / 2)
    for name, img, truth in zip(
        ("front", "profile"), projection(pred[:n], f[:m]), pixels, strict=True
    ):
        if not complete and name == "profile":
            continue
        a, b = np.isfinite(img), np.isfinite(truth)
        metrics[name + "_iou"] = float((a & b).sum() / (a | b).sum())
        mask = a & b
        metrics[name + "_mae"] = float(np.mean(abs(img[mask] - truth[mask])) / 2)
    return metrics


def inputs(ck):
    for name in SOURCES:
        fold = "without_" + name
        ref = BASE / "diverse" / name
        meta = read(ref / "native.json")
        v = next(examples(name))[1]
        with np.load(ref / "native.npz", allow_pickle=False) as z:
            f = z["f"][: meta["parts"][0][3]]
        for i, (x, _, _, _, skin, eye, info) in enumerate(artist_samples(name)):
            yield (
                f"{name}_{i}",
                name,
                fold,
                x,
                (skin, eye, projection(skin, f), v, info),
                i == 0,
            )
    for key, name, split, x, detail in samples(ck):
        lab = None
        if detail:
            info, skin, eye = detail
            file = (
                BASE.parents[2]
                / "rig-graph-head/data/paired-native-v1"
                / (name + "-v1")
                / "target.npz"
            )
            with np.load(file, allow_pickle=False) as z:
                v = z["vertices"]
                v = (v - (v.max(0) + v.min(0)) / 2) * 2 / np.ptp(v, axis=0).max()
                f = z["faces"][z["role"] == 0]
            lab = (skin, eye, projection(v, f), None, info)
        yield key, name, "six", x, lab, key.endswith("_front")


def depth_for(key, model):
    if "depth_mean" not in model:
        return None
    if key.startswith("frame_"):
        cache = "native_" + str(int(key[6:]))
        path = BASE / "vincent" / (key + ".png")
    else:
        cache = key
        name, view = key.split("_")
        if name in SOURCES:
            path = BASE / "diverse" / name / f"frame_{int(view):04d}.png"
        else:
            path = (
                BASE.parents[2]
                / "rig-graph-head/data/paired-native-v1"
                / (name + "-v1")
                / ("view-" + view + ".png")
            )
    with np.load(CACHE / (cache + ".npz"), allow_pickle=False) as z:
        if (
            z["encoder"].item() != WEIGHTS
            or z["sha"].item() != hashlib.sha256(path.read_bytes()).hexdigest()
        ):
            raise ValueError("Incorrect depth frame")
        return z["depth"]


def run(root):
    ck = weights(HEAD, PORTRAIT)
    f, lid = topology(ck)
    policy = read(BASE / "ring_policy/local.json")
    models = {
        k: read_model(root / k / "anatomy.npz", HEAD)
        for k in ("six", "without_inspector", "without_sam")
    }
    rows = []
    out = root / "validation"
    out.mkdir(exist_ok=True)
    for key, name, fold, x, labels, save in inputs(ck):
        meta = ck["topology"]["meta"].copy()
        raw, pose = decode(x, ck)
        model = models[fold]
        depth = depth_for(key, model)
        try:
            v, info = apply_transfer(
                raw,
                ck["model"]["mean"].reshape(raw.shape),
                meta["parts"],
                f,
                ck["reference"],
                x,
                model,
                policy,
                depth,
            )
        except ValueError as ex:
            raise ValueError(key) from ex
        meta.update(info)
        meta.update(
            center=[0.0, 0.0, 0.0],
            scale=1.0,
            _uv=ck["topology"]["uv"],
            globe_step=ck["step"],
            predicted_pose=meta["poses"][pose],
        )
        meta["changes"] += (
            " Learned directional surface support transfer with common deformation of all controls, followed by dental correction."
        )
        if labels:
            skin, eyes, pixels, land, credit = labels
            if any(
                c["source_sha256"] == credit["source_sha256"]
                for c in meta["training_credits"]
            ):
                raise ValueError("Source leakage")
            meta.update(
                input_credit=credit["credit"],
                input_source=credit["source_url"],
                input_license=credit["license"],
                manual_pose="Neutral",
            )
            pose = 0
        edited, a, t, w = refine(meta, v, f, lid, policy, pose)
        if not validate_prediction(edited, a[pose], t, w, pose, a)[3]:
            raise ValueError(key)
        with np.load(
            BASE / "dental/validation" / (key + ".npz"), allow_pickle=False
        ) as z:
            prior = json.loads(z["meta"].item())
            old = z["vertices"]
            oldf = z["faces"]
        row = {
            "key": key,
            "identity": name,
            "fold": fold,
            "support_rate": float(info["support_rate"]),
            "loops": edited["ring_policy"].get("digest"),
            "prior_loops": prior["ring_policy"].get("digest"),
        }
        if labels:
            gt = support(skin)
            for stage, p, m, g in (
                ("before", old, prior, oldf),
                ("after", a, edited, t),
            ):
                row[stage] = scores(
                    p[0],
                    m["parts"],
                    g,
                    skin,
                    eyes,
                    gt,
                    pixels,
                    land,
                    name != "inspector",
                )
                row[stage]["donor"] = distance(
                    p[0, :2924], ck["model"]["mean"].reshape(raw.shape)[0, :2924]
                )
        elif not np.array_equal(old, a) or not np.array_equal(t, oldf):
            raise ValueError("Native regression: " + key)
        if save:
            folder = root / fold / (key if fold == "six" else "unseen")
            export(folder, edited, a[pose], t, w, pose, a)
            np.savez_compressed(
                folder / "parent.npz",
                control_vertices=v,
                faces_local=f,
                lid=lid,
                uv=meta["_uv"],
            )
            print(key, row.get("after"), flush=True)
        saved = {
            k: edited[k]
            for k in (
                "parts",
                "poses",
                "ring_policy",
                "separation",
                "training_credits",
                "input_credit",
                "input_source",
            )
            if k in edited
        }
        np.savez(
            out / (key + ".npz"), meta=json.dumps(saved), vertices=a, faces=t, lid=w
        )
        rows.append(row)
    if len(rows) != 65:
        raise ValueError("Incomplete evaluation")
    (root / "audit.json").write_text(json.dumps(rows, indent=2), encoding="utf8")
    for name in ("sam", "inspector", "six"):
        subset = [
            r
            for r in rows
            if "before" in r and (name == r["identity"] or name == r["fold"])
        ]
        for stage in ("before", "after"):
            print(
                name,
                stage,
                {
                    k: round(float(np.mean([r[stage][k] for r in subset])), 5)
                    for k in subset[0][stage]
                },
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--depth", action="store_true")
    parser.add_argument("--preserve-globes", action="store_true")
    args = parser.parse_args()
    if args.preserve_globes:
        for fold in ("without_sam", "without_inspector", "six"):
            model = read_model(OUT / "relief" / fold / "anatomy.npz", HEAD)
            d = OUT / "preserved" / fold
            d.mkdir(exist_ok=True, parents=True)
            np.savez(d / "anatomy.npz", **model, preserve_globes=True)
        run(OUT / "preserved")
    else:
        run(OUT / "relief" if args.depth else OUT)
