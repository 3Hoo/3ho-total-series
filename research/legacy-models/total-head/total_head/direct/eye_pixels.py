"""Supervise a sub-patch eye coverage map with the actual capture cameras."""

import json
from functools import lru_cache
from pathlib import Path

import numpy as np

from .aperture import OUT
from .eye_targets import native
from .transfer import BASE, pool, read


@lru_cache(maxsize=32)
def original(name, i):
    return native(name, i)


def coverage(name, index, view, *, brows=False):
    from .audit_envelope import raster

    v, t = original(name, index)
    zoom, tilt = 2.56, 0.0
    if name in ("inspector", "sam"):
        yaw = read(BASE / "diverse" / name / "native.json")["angles"][view]
    elif name in ("vincent", "gabby_mid"):
        folder = BASE / ("identity_clean" if name == "gabby_mid" else name)
        with np.load(folder / f"frame_{view:04d}.npz") as z:
            yaw = float(z["yaw"])
            act = int(z["action"])
            if name == "gabby_mid":
                v = z["vertices"][act]
        if name == "vincent":
            with np.load(folder / "controls" / f"rig_{index:03d}.npz") as z:
                v = z["vertices"][act]
            zoom, tilt = 2.43, 0.008
        else:
            zoom, tilt = 2.45, 0.04
    else:
        m = read(BASE / name / "source.json")
        stem = Path(m["train"][view]).stem
        yaw = int(stem.split("_")[-1])
        zoom, tilt = 2.48, 0.01
        if name == "einar_groom":
            with np.load(BASE / name / "pack.npz") as z:
                v = z["vertices"][{"N": 0, "L": 1, "R": 2}[stem[0]]]
            v = v * m["scale"] + m["center"] - [0, -0.054, 1.65]
            tilt = 0.0
    c, s = np.cos(np.deg2rad(yaw)), np.sin(np.deg2rad(yaw))
    x, y, z = v.T
    d = x * s - y * c
    if name == "einar_groom":
        zoom = (0.97 - d) * 36 / 85
    side = 384
    p = (
        np.stack(
            [
                0.5 + (x * c + y * s) / zoom,
                0.5
                - (z - d * tilt - (0.012 / 0.22 if name == "vincent" else 0))
                / (zoom * np.sqrt(1 + tilt**2)),
                d,
            ],
            1,
        ).astype(float)
        * side
    )

    def plane(names):
        return raster(
            p,
            np.vstack([q for k, q in t.items() if k.split(".")[0] in names and len(q)]),
            side,
        )

    if brows:
        if name == "einar_groom":
            from .transfer import slots

            sections = slots(p, m["parts"])
            points = np.vstack([sections["Brow.L"], sections["Brow.R"]])
            i, j = points[:, :2].astype(int).T
            ok = (i >= 0) & (j >= 0) & (i < side) & (j < side)
            depth = np.full((side, side), -np.inf)
            np.maximum.at(depth, (j[ok], i[ok]), points[ok, 2])
        else:
            depth = plane({"Brow"})
        area = depth > plane({"Skin", "Eye", "Iris", "Highlight", "Lash"})
    else:
        area = plane({"Eye", "Iris", "Highlight"}) > plane({"Skin", "Lash"})
    return (
        area.reshape(24, 4, 4, 24, 4, 4)
        .mean((2, 5))
        .transpose(0, 2, 1, 3)
        .reshape(576, 16)
    )


def run(*, brows=False, output=OUT):
    from .aperture import sample
    from .fit_envelope import targets
    from .fit_fiducials import examples

    rows = list(targets())
    with np.load(BASE / "diverse/six/train.npz") as z:
        X, g, settings, credits = (z[k] for k in ("x", "groups", "settings", "credits"))
    sources = json.loads(credits.item())
    if len(rows) != len(X) or len(rows) != 296:
        raise ValueError("Unexpected inputs")
    sums = []
    for group, name in enumerate(
        ["vincent", "gabby_mid", "einar_groom", "komachi", "inspector", "sam"]
    ):
        use = np.flatnonzero(g == group)
        gram = rhs = None
        for j, ((patch, _), idx) in enumerate(zip(examples(name), use, strict=True)):
            k, i, _, digest = rows[idx]
            if (
                k != name
                or settings[idx] != i
                or sources[group]["source_sha256"] != digest
                or not np.allclose(pool(patch), X[idx])
            ):
                raise ValueError((name, j))
            view = 3 * i + j % 3 if name == "vincent" else j
            y = coverage(name, i, view, brows=brows)
            x = sample(patch)
            weight = (0.35 + 0.65 * y.max(1))[:, None]
            if gram is None:
                gram = np.zeros((x.shape[1], x.shape[1]))
                rhs = np.zeros((x.shape[1], 16))
            gram += x.T @ (x * weight)
            rhs += x.T @ (y * weight)
        sums.append((name, gram / len(use) ** 0.68, rhs / len(use) ** 0.68))
        print(name, len(use), flush=True)
    for fold in ["six", "without_inspector"]:
        keep = [row for row in sums if fold != "without_" + row[0]]
        gram = sum(r[1] for r in keep)
        rhs = sum(r[2] for r in keep)
        matrix = np.linalg.solve(gram + np.eye(len(gram)) * 36, rhs)
        (output / fold).mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            output / fold / "local.npz",
            detector=matrix.astype("f"),
            sources=np.array([r[0] for r in keep]),
        )


if __name__ == "__main__":
    run()
