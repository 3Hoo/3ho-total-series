import argparse
import json
from pathlib import Path
import numpy as np
from scipy.spatial import cKDTree
from numba import njit


@njit(cache=True)
def raster(uv, z, tri, label, side, res):
    depth = np.full((res, res), -1e20)
    occup = np.full((res, res), -1, np.int32)
    for i in range(len(tri)):
        p, q, r = tri[i]
        ax, ay = uv[p]
        bx, by = uv[q]
        cx, cy = uv[r]
        den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(den) < 1e-10:
            continue
        for y in range(
            max(0, int(np.floor(min(ay, by, cy)))),
            min(res - 1, int(np.ceil(max(ay, by, cy)))) + 1,
        ):
            for x in range(
                max(0, int(np.floor(min(ax, bx, cx)))),
                min(res - 1, int(np.ceil(max(ax, bx, cx)))) + 1,
            ):
                s = ((by - cy) * (x + 0.5 - cx) + (cx - bx) * (y + 0.5 - cy)) / den
                t = ((cy - ay) * (x + 0.5 - cx) + (ax - cx) * (y + 0.5 - cy)) / den
                u = 1 - s - t
                if min(s, t, u) < 0:
                    continue
                zz = s * z[p] + t * z[q] + u * z[r]
                if zz > depth[y, x]:
                    depth[y, x] = zz
                    occup[y, x] = side[i] if label[i] in (1, 2) else 0
    return np.array([np.sum(occup == 1), np.sum(occup == 2)])


def read(folder):
    d = dict(np.load(folder / "target.npz"))
    extra = folder / "target_extra.npz"
    n = len(d["vertices"])
    ex = (
        dict(np.load(extra))
        if extra.is_file()
        else dict(delta=np.zeros((n, 6, 3), "f"), mask=np.zeros((n, 6), bool))
    )
    d["delta"] = np.concatenate([d["delta"], ex["delta"]], 1)
    d["mask"] = np.concatenate([d["mask"], ex["mask"]], 1)
    v = d["vertices"]
    scale = np.ptp(v, axis=0).max() / 2
    d["vertices"] = (v - (v.min(0) + v.max(0)) / 2) / scale
    d["delta"] /= scale
    f = d["faces"]
    d["tri"] = np.concatenate([f[:, :3], f[f[:, 3] >= 0][:, [0, 2, 3]]])
    d["face_idx"] = np.r_[np.arange(len(f)), np.flatnonzero(f[:, 3] >= 0)]
    d["scale"] = scale
    return d


def optical(d, delta, roles, deg, alpha, j):
    tri = d["tri"]
    v = d["vertices"]
    side = np.where(v[tri, 0].mean(1) > 0, 1, 2)
    x, y, z = (v + alpha * delta[:, j]).T
    th = np.deg2rad(deg)
    u = x * np.cos(th) + y * np.sin(th)
    depth = x * np.sin(th) - y * np.cos(th)
    res = 448
    uv = np.stack([res * (0.5 + 0.44 * u), res * (0.5 - 0.44 * z)], 1)
    return raster(uv, depth, tri, roles[d["face_idx"]], side, res)


def f1(truth, pred):
    scores = {}
    for k in np.union1d(truth, pred):
        scores[int(k)] = float(
            2
            * np.sum((truth == k) & (pred == k))
            / (np.sum(truth == k) + np.sum(pred == k))
        )
    return float(np.mean(list(scores.values()))), scores


def evaluate(cases, name, predrole, pd, base_names):
    d = cases[name]
    cent = lambda a: (
        (a["vertices"][a["faces"].clip(min=0)] * (a["faces"] >= 0)[:, :, None]).sum(1)
        / (a["faces"] >= 0).sum(1)[:, None]
    )
    centt = cent(d)
    best = None
    for b in base_names:
        q = cases[b]
        tree = cKDTree(q["vertices"])
        dist, ids = tree.query(d["vertices"])
        rev = cKDTree(d["vertices"]).query(q["vertices"])[0]
        score = (dist.mean() + rev.mean()) / 2
        if best is None or score < best[0]:
            best = (score, b, ids)
    _, bn, idx = best
    base = cases[bn]
    br = base["role"][cKDTree(cent(base)).query(centt)[1]]
    bd = base["delta"][idx] * base["mask"][idx, :, None]
    truth = d["delta"]
    motions = []
    for j in range(10):
        known = d["mask"][:, j]
        active = known & (np.linalg.norm(truth[:, j], axis=1) > 0.001)
        if not active.any():
            motions.append(None)
            continue
        row = {}
        for k, z in [("neural", pd), ("nearest", bd), ("zero", np.zeros_like(pd))]:
            err = np.linalg.norm(z[:, j] - truth[:, j], axis=1)
            row[k] = {
                "active_mean_l2": float(err[active].mean()),
                "known_mean_l2": float(err[known].mean()),
            }
        motions.append(row)
    obs = []
    for yaw in [0, -35, 35]:
        for j in [0, 1]:
            if motions[j] is None:
                continue
            openarea = optical(d, truth, d["role"], yaw, 0, j)
            assert openarea[j] > 0
            for b in (0.5, 1.0):
                row = dict(yaw=yaw, channel=j, blink=b, open_pixels=openarea.tolist())
                for k, v in [("authored_linear", truth), ("pred", pd), ("nearest", bd)]:
                    px = optical(d, v, d["role"], yaw, b, j)
                    row[k + "_pixels"] = px.tolist()
                    row[k + "_target_eye_fraction"] = float(px[j] / openarea[j])
                    row[k + "_other_eye_fraction"] = float(
                        px[1 - j] / max(1, openarea[1 - j])
                    )
                obs.append(row)
    return dict(
        semantic_macro_f1=f1(d["role"], predrole)[0],
        role_f1=f1(d["role"], predrole)[1],
        nearest_case=bn,
        nearest_macro_f1=f1(d["role"], br)[0],
        motion=motions,
        occlusion=obs,
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("corpus", type=Path)
    p.add_argument("run", type=Path)
    a = p.parse_args()
    info = json.loads((a.run / "run.json").read_text())
    cases = {f.parent.name: read(f.parent) for f in a.corpus.glob("*/target.npz")}
    out = {}
    for name in info["test"]:
        z = np.load(a.run / (name + ".npz"))
        out[name] = evaluate(
            cases, name, z["role"], z["delta"] / cases[name]["scale"], info["train"]
        )
        q = out[name]
        print(
            name, "macro-F1", q["semantic_macro_f1"], "nearest", q["nearest_macro_f1"]
        )
        print(
            "front-L-closed",
            next(
                x
                for x in q["occlusion"]
                if x["yaw"] == 0 and x["channel"] == 0 and x["blink"] == 1
            ),
        )
    (a.run / "evaluation.json").write_text(
        json.dumps(
            {
                "scope": "Neutral native head geometry supplied. Not image-to-mesh. Fractions use ground-truth optical face IDs, pure geometry Z-buffer, no alpha shaders; authored intermediate is linear between supervised endpoints. NN baseline selected by symmetric vertex distance from training heads.",
                "cases": out,
            },
            indent=2,
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
