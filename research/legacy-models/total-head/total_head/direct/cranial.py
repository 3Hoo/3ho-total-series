"""Complete the image-conditioned layered rig with a predicted scalp and its native neck."""

import argparse
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d

from .mesh_io import export, normals, validate_prediction
from .portable import DINO, ENCODER, encode, weights
from .sheet import deform, generate
from .transfer import BASE, pool

OUT = BASE / "cranial"


def normalize(x):
    return x / np.linalg.norm(x, axis=-1, keepdims=True).clip(1e-12)


def seam_indices(faces, hair):
    lookup = {}
    for k, row in enumerate(faces):
        ids = row[row >= 0]
        for a, b in zip(ids, np.roll(ids, -1), strict=True):
            lookup[a, b] = k
    return np.array(
        [lookup[a, b] for a, b in zip(hair, np.roll(hair, -1), strict=True)]
    )


def atlas_uv(cervical, faces):
    # In the original chart left and right halves were mirrored and stacked.
    # Unroll one continuous strip, cut once along the posterior midline.
    start = 25
    x = np.roll(cervical, -start, axis=1)
    along = np.linalg.norm(np.roll(x, -1, axis=1) - x, axis=2).mean(0)
    down = np.linalg.norm(np.diff(x, axis=0), axis=2).mean(1)
    u = np.r_[0.0, np.cumsum(along)]
    v = np.r_[0.0, np.cumsum(down)]
    j = (faces % 32 - start) % 32
    j[(j == 0) & (j.max(1, keepdims=True) == 31)] = 32
    result = np.stack([u[j], v[-1] - v[faces // 32]], axis=-1) * (0.91 / u[-1])
    a, b, c = result[:, :3].transpose(1, 0, 2)
    signed = np.linalg.det(np.stack([b - a, c - a], axis=1))
    if np.all(signed < 0):
        result[:, :, 0] = 0.91 - result[:, :, 0]
    elif not np.all(signed > 0):
        raise ValueError("Mixed neck chart winding")
    if result[:, :, 1].max() > 0.24:
        raise ValueError("Insufficient padding on tile 1002")
    return result + [1.045, 0.027]


def scalp(patch, skin, faces, data):
    ids = data["hair"]
    rim = skin[ids].astype(float)
    B = data["weights"]
    raw = pool(patch) @ data["matrix"] + data["bias"]
    latent = raw.clip(data["low"], data["high"])
    src = data["center"] + (latent @ data["basis"]).reshape(-1, 3)
    # Transport the learned displacement from the discrete harmonic solution
    # to the predicted contour, without overwriting any facial vertex.
    gain = np.ptp(rim, axis=0) / np.ptp(data["rim"], axis=0) * [1.26, 1.25, 1.12]
    fill = B @ rim + (src[56:] - B @ src[:56]) * gain
    sel = seam_indices(faces, ids)
    n = normalize(normals(skin, faces)[sel])
    n = normalize(n + np.roll(n, 1, axis=0))
    collar = fill[:56] - rim
    remove = (n * collar).sum(1, keepdims=True)
    change = -n * remove
    # Do not follow inward-facing ear folds into the head.
    reliability = np.clip(
        ((n * (rim - rim.mean(0))).sum(1, keepdims=True) - 0.1) / 0.31, 0, 1
    )
    change *= reliability * np.minimum(
        1.0,
        0.50 * np.linalg.norm(collar, axis=1, keepdims=True) / abs(remove).clip(0.0001),
    )
    delta = gaussian_filter1d(change, 0.95, axis=0, mode="wrap")
    for i, w in enumerate((0.71, 0.66, 0.39, 0.16)):
        fill[56 * i : 56 * (i + 1)] += delta * w
    points = np.vstack([rim, fill])
    q = data["patch"]
    normal = normalize(normals(points, q))
    outward = (normal * (points[q].mean(1) - rim.mean(0))).sum(1)
    if not np.isfinite(fill).all() or outward.min() <= 0:
        raise ValueError("Folded scalp")
    return (
        fill,
        src,
        {
            "latent": latent.tolist(),
            "clipped": int((latent != raw).sum()),
            "min_outward": float(outward.min()),
        },
    )


def balance_neck(socket, seam):
    """Distribute the three authored rows between the jaw seam and the stationary base."""
    from scipy.interpolate import CubicSpline

    # Keep all native transverse edges registered. Reduce the inherited
    # concentration around the throat after the facial X deformation.
    target = socket.copy()
    for r in range(3):
        points = np.roll(socket[r], -9, axis=0)
        s = np.r_[
            0.0, np.linalg.norm(np.roll(points, -1, axis=0) - points, axis=1).cumsum()
        ]
        spline = CubicSpline(
            s / s[-1], np.vstack([points, points[0]]), bc_type="periodic"
        )
        target[r] = np.roll(spline(np.arange(32) / 32), 9, axis=0)
    rest = socket + (target - socket) * np.array([0.42, 0.75, 0.86])[:, None, None]
    linear = seam[0] + np.array([0.3, 0.65])[:, None, None] * (rest[2] - seam[0])
    rest[:2] += 0.53 * (linear - rest[:2])
    return (
        rest[None]
        + (seam - seam[:1])[:, None] * np.array([0.71, 0.34, 0.0])[None, :, None, None]
    )


def complete(patch, model, data, shape=None):
    m, a, f, l = generate(patch, model, shape=shape)
    name, n, count = m["parts"][0]
    if (name, n, count) != ("Skin", 2358, 2392) or m[
        "source_sha256"
    ] != "99240161060510cbefaa03e19b63ab28c3bd23356316c0edfb493b39a65a6cc1":
        raise ValueError("Invalid facial layout")
    hair = data["hair"]
    ring = data["ring"]
    if not np.array_equal(a[:, hair], np.broadcast_to(a[0, hair], a[:, hair].shape)):
        raise ValueError("Moving scalp contour")
    from .crown_policy import split

    fill, src, detail = scalp(patch, a[0, :n], f[:count], data)
    points, cap, chart, plan = split(
        data["patch"], data["tex"], np.vstack([a[0, hair], fill]), data, src
    )
    detail["topology_policy"] = plan
    fill = points[len(hair) :]
    # Reuse the exact facial coordinate field on the three authored neck rows.
    info = m["sheet_fit"]
    prior = model["controls"][0]
    cervical = data["cervical"]
    native = np.vstack([prior, cervical[1:].reshape(-1, 3)])
    extended = [*m["parts"], ["Cervical", 96, 96]]
    goal = deform(
        native[None],
        extended,
        np.array(info["landmarks"]),
        info["predicted_width"],
        shape,
    )[0]
    neck = (native + info["gain"] * (goal - native))[-96:].reshape(3, 32, 3)
    scale = float(a[0, :n, 2].max())
    neck *= scale
    neck = balance_neck(neck, a[:, ring])
    new = np.concatenate(
        [np.broadcast_to(fill, (len(a), *fill.shape)), neck.reshape(len(a), 96, 3)],
        axis=1,
    )
    controls = np.concatenate([a[:, :n], new, a[:, n:]], axis=1)
    origin = 0.5 * (controls[0].max(0) + controls[0].min(0))
    divisor = float(abs(controls - origin).max())
    controls = ((controls - origin) / divisor).astype(np.float32)
    capids = np.r_[hair, np.arange(n, n + len(fill))]
    cervical_ids = np.r_[ring, np.arange(n + len(fill), n + len(fill) + 96)]
    added = np.vstack([capids[cap], cervical_ids[data["nfaces"]]])
    faces = np.vstack([f[:count], added, f[count:]])
    atlas = np.vstack([chart, atlas_uv(cervical, data["nfaces"])])
    m["_uv"] = np.concatenate([m["_uv"][:count], atlas, m["_uv"][count:]]).astype(
        np.float32
    )
    lid = np.pad(l, ((0, new.shape[1]), (0, 0)))
    m["parts"][0] = ["Skin", n + new.shape[1], count + len(added)]
    m["skin_region"] += [0] * len(added)
    m.pop("scope", None)
    m["archetype"] = "anime_sheet"
    detail.update(
        crown_quads=len(cap),
        neck_quads=len(data["nfaces"]),
        neck_socket=cervical_ids[-32:].tolist(),
        scalp_rim=hair.tolist(),
        neck_rim=ring.tolist(),
        origin=origin.tolist(),
        divisor=divisor,
        uv_tile=1002,
    )
    from .rig_bound import constrain
    from .sheet import triangles

    controls, certificate = constrain(controls, triangles(m["parts"], faces))
    detail.update(certificate)
    m["cranial"] = detail
    m["changes"] += (
        " Joined learned posterior surface from Gabby captures and the native three neck loops. Extra UV charts on UDIM 1002. Neck base open for body attachment."
    )
    if not validate_prediction(m, controls[0], faces, lid, 0, controls)[3]:
        raise ValueError("Triangle budget exceeded")
    return m, controls, faces, lid


def main():
    p = argparse.ArgumentParser()
    p.add_argument("image", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pose", default="Neutral")
    p.add_argument("--ocular", action="store_true")
    p.add_argument("--oral", action="store_true")
    p.add_argument("--contour", action="store_true")
    p.add_argument("--profile", action="store_true")
    p.add_argument("--aperture", action="store_true")
    p.add_argument("--brow", action="store_true")
    p.add_argument("--sagittal", action="store_true")
    p.add_argument("--orbital", action="store_true")
    p.add_argument("--canthus", action="store_true")
    p.add_argument("--anatomy", type=Path, default=BASE / "anime_rig/six/model.npz")
    args = p.parse_args()
    dest = args.out.resolve() / args.image.stem
    if not dest.is_relative_to(BASE.parent.resolve()) or dest.exists():
        raise ValueError("Use an unused directory in runs")
    with np.load(args.anatomy, allow_pickle=False) as z:
        model = dict(z)
    with np.load(OUT / "completion.npz", allow_pickle=False) as z:
        data = dict(z)
    with np.load(OUT / "policy.npz", allow_pickle=False) as z:
        data.update(dict(z))
    x = encode(args.image, weights(DINO, ENCODER))
    if args.aperture or args.canthus or args.orbital or args.sagittal or args.brow:
        extra = []
        if args.orbital or args.sagittal or args.brow:
            from .orbital import build

            with np.load(
                BASE / "orbital" / args.anatomy.parent.name / "model.npz",
                allow_pickle=False,
            ) as orbit:
                extra.append(dict(orbit))
            if args.sagittal or args.brow:
                from .sagittal import build

                with np.load(
                    BASE / "sagittal" / args.anatomy.parent.name / "model.npz",
                    allow_pickle=False,
                ) as depth:
                    extra.append(dict(depth))
                if args.brow:
                    from .brow import build

                    folder = BASE / "brow" / args.anatomy.parent.name
                    with (
                        np.load(folder / "model.npz", allow_pickle=False) as head,
                        np.load(folder / "local.npz", allow_pickle=False) as local,
                        np.load(
                            BASE / "aperture" / args.anatomy.parent.name / "local.npz",
                            allow_pickle=False,
                        ) as eyes,
                    ):
                        if not np.array_equal(local["sources"], eyes["sources"]):
                            raise ValueError("Local fold mismatch")
                        extra.append(
                            {**head, "brow": local["detector"], "eye": eyes["detector"]}
                        )
        elif args.canthus:
            from .canthus import build
        else:
            from .aperture import build

        fold = args.anatomy.parent.name
        with (
            np.load(BASE / "contour" / fold / "model.npz", allow_pickle=False) as net,
            np.load(
                BASE / "profile_fit" / fold / "model.npz", allow_pickle=False
            ) as section,
            np.load(BASE / "aperture" / fold / "model.npz", allow_pickle=False) as eye,
            np.load(
                BASE / "aperture" / fold / "local.npz", allow_pickle=False
            ) as detector,
        ):
            m, b, f, l = build(
                x, model, data, net, section, {**eye, **detector}, *extra
            )
    elif args.profile:
        from .profile_fit import build

        fold = args.anatomy.parent.name
        with (
            np.load(BASE / "contour" / fold / "model.npz", allow_pickle=False) as net,
            np.load(
                BASE / "profile_fit" / fold / "model.npz", allow_pickle=False
            ) as section,
        ):
            m, b, f, l = build(x, model, data, net, section)
    elif args.contour:
        from .contour import build

        with np.load(
            BASE / "contour" / args.anatomy.parent.name / "model.npz",
            allow_pickle=False,
        ) as net:
            m, b, f, l = build(x, model, data, net)
    else:
        m, b, f, l = complete(x, model, data)
        if args.ocular or args.oral:
            from .ocular import seat

            m, b, f, l = seat(m, b, f, l)
        if args.oral:
            from .oral import fit

            m, b, f, l = fit(m, b, f, l)
    pose = m["poses"].index(args.pose)
    export(dest, m, b[pose], f, l, pose, b)
    print(dest)


if __name__ == "__main__":
    main()
