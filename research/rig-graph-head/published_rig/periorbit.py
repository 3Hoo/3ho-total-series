"""Image-conditioned, socket-relative small-part charts. Native head coordinates are not inference inputs."""

import argparse
from pathlib import Path
import json
import sys
import numpy as np
import open3d as o3d
from scipy.ndimage import label
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure import read

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "native_gen"))


def ray_scene(v, f):
    f = np.asarray(f)
    tri = (
        np.concatenate([f[:, :3], f[f[:, 3] >= 0][:, [0, 2, 3]]])
        if f.shape[1] == 4
        else f
    )
    s = o3d.t.geometry.RaycastingScene(nthreads=3)
    s.add_triangles(
        o3d.core.Tensor(np.ascontiguousarray(v, "f")),
        o3d.core.Tensor(np.ascontiguousarray(tri, "uint32")),
    )
    return s, tri


def rays(xz):
    ray = np.zeros((len(xz), 6), "f")
    ray[:, [0, 2]] = xz
    ray[:, 1] = -3
    ray[:, 4] = 1
    return o3d.core.Tensor(ray)


def largest(m):
    cc, n = label(m)
    c = np.bincount(cc.ravel())
    c[0] = 0
    return cc == c.argmax() if n else np.zeros_like(m)


def maps(d, res=440):
    v = d["vertices"]
    f = d["faces"]
    r = d["role"]
    axis = np.linspace(-1.1, 1.1, res, dtype="f")
    x, z = np.meshgrid(axis, axis)
    ray = rays(np.c_[x.ravel(), z.ravel()])
    out = []
    for sel in (r == 0, np.isin(r, [1, 2]), r == 2, r == 3, r == 4):
        if sel.any():
            s, _ = ray_scene(v, f[sel])
            out.append(s.cast_rays(ray, nthreads=4)["t_hit"].numpy().reshape(res, res))
        else:
            out.append(np.full((res, res), np.inf, "f"))
    return axis, [
        out[1] < out[0],
        np.isfinite(out[2]),
        np.isfinite(out[3]),
        np.isfinite(out[4]),
    ]


def aperture(axis, m, side):
    ey = largest(m & ((axis * side > 0)[None, :]))
    ys, xs = np.where(ey)
    if len(xs) < 6:
        return None
    xx = axis[xs] * side
    zz = axis[ys]
    return np.array(
        [(xx.min() + xx.max()) / 2, (zz.min() + zz.max()) / 2, xx.max() - xx.min()]
    )


def profile(axis, m, side, ref):
    ys, xs = np.where(largest(m & ((axis * side > 0)[None, :])))
    if len(xs) < 4:
        return None
    xc, zc, w = ref
    x = (axis[xs] * side - xc) / w
    z = (axis[ys] - zc) / w
    gx = np.unique(x)
    gx.sort()
    lo = np.array([z[x == t].min() for t in gx])
    hi = np.array([z[x == t].max() for t in gx])
    ticks = np.linspace(gx.min(), gx.max(), 25)
    return np.r_[gx.min(), gx.max(), np.interp(ticks, gx, lo), np.interp(ticks, gx, hi)]


def fit(a):
    records = json.loads((a.pack / "manifest.json").read_text())["cases"]
    names = [c["id"] for c in records if c["split"] == "train"] + [
        "blender-studio-gabby-v3"
    ]
    xx = []
    vals = []
    presence = []
    subject = []
    raises = []
    for name in names:
        sheet = name == "blender-studio-gabby-v3"
        d = read(a.sheet if sheet else a.corpus / name)
        tokens = (
            np.load(a.sheet_tokens)[[0, 1, 4]]
            if sheet
            else np.load(a.pack / name / "tokens.npy")
        )
        axis, ms = maps(d)
        sides = []
        for side in (1, -1):
            anchor = aperture(axis, ms[0], side)
            sides.append(
                [
                    profile(axis, mask, side, anchor) if anchor is not None else None
                    for mask in ms[1:]
                ]
            )
        moves = []
        br = np.unique(d["faces"][d["role"] == 3])
        br = br[br >= 0]
        for side, j in [(1, 4), (-1, 5)]:
            anchor = aperture(axis, ms[0], side)
            ids = br[(d["vertices"][br, 0] * side > 0) & d["mask"][br, j]]
            z = d["delta"][ids, j]
            z = z[np.linalg.norm(z, axis=1) > 0.001]
            if len(z) and anchor is not None:
                moves.append(z.mean(0) * [side, 1, 1] / anchor[2])
        for tok in tokens:
            raises.append(np.mean(moves, axis=0) if moves else [np.nan] * 3)
            xx.append(tok.astype("f").mean(0))
            valid = np.array([[v is not None for v in s] for s in sides])
            presence.append(valid)
            vals.append(
                np.array([[np.zeros(52) if v is None else v for v in s] for s in sides])
            )
            subject.append(name)
    x = np.array(xx)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    w = np.array([1 / subject.count(n) for n in subject])
    vals = np.stack(vals)
    obs = np.stack(presence)
    len(x)
    k = x @ x.T
    out = dict(x=x, train=np.array(names))
    for j in range(3):
        ok = obs[:, :, j].any(1)
        y = np.array([np.mean(vals[i, obs[i, :, j], j], 0) for i in np.where(ok)[0]])
        center = np.average(y, axis=0, weights=w[ok])
        coef = np.linalg.solve(k[ok][:, ok] + np.diag(0.035 / w[ok]), y - center)
        out[f"v{j}"] = coef
        out[f"mu{j}"] = center
        out[f"idx{j}"] = np.flatnonzero(ok)
        py = obs[:, :, j].mean(1)
        pm = np.average(py, weights=w)
        out[f"p{j}"] = np.linalg.solve(k + np.diag(0.035 / w), py - pm)
        out[f"b{j}"] = pm
    acts = np.asarray(raises)
    known = np.isfinite(acts).all(1)
    mean = np.average(acts[known], axis=0, weights=w[known])
    out["raise_mean"] = mean
    out["raise_idx"] = np.flatnonzero(known)
    out["raise_coef"] = np.linalg.solve(
        k[known][:, known] + np.diag(0.035 / w[known]), acts[known] - mean
    )
    with a.out.open("xb") as file:
        np.savez_compressed(file, **out)


def apply(d, det, tok, sheet):
    v = d["vertices"]
    f = d["faces"]
    role = d["role"]
    parts = d["part"]
    delta = d["delta"]
    keep = ~np.isin(role, [3, 4])
    f = f[keep].copy()
    role = role[keep].copy()
    role[role == 2] = 1
    axis, ms = maps(d)
    x = tok.astype("f").mean(0)
    x /= np.linalg.norm(x)
    k = det["x"] @ x
    presence = [float(np.clip(det[f"b{j}"] + k @ det[f"p{j}"], 0, 1)) for j in range(3)]
    params = [det[f"mu{j}"] + k[det[f"idx{j}"]] @ det[f"v{j}"] for j in range(3)]
    skin, st = ray_scene(v, f[role == 0])
    eye, et = ray_scene(v, f[role == 1])
    report = []
    vs = list(v)
    ds = list(delta)
    ps = list(parts)
    out = list(f)
    rs = list(role)
    iris_phi = np.full(len(v), -1.0)
    for side in (1, -1):
        anchor = aperture(axis, ms[0], side)
        if anchor is None:
            continue
        xc, zc, width = anchor
        for j, (prob, q) in enumerate(zip(presence, params)):
            if prob < 0.5 or (sheet and j == 0):
                continue
            xmin, xmax, lo, hi = q[0], q[1], q[2:27], q[27:]
            xp = np.linspace(xmin, xmax, 25)
            lo = np.minimum(lo, hi - 0.008)
            xx = (xc + width * xp) * side
            bottom = zc + lo * width
            top = zc + hi * width
            if j == 0:
                ids = np.where(parts == ("eye." + str(side)))[0]
                xv = (v[ids, 0] * side - xc) / width
                zv = (v[ids, 2] - zc) / width
                front = (
                    eye.cast_rays(rays(v[ids][:, [0, 2]]), nthreads=3)["t_hit"].numpy()
                    - 3
                )
                front = np.where(np.isfinite(front), front, -4.0)
                score = np.minimum.reduce(
                    [
                        xv - xmin,
                        xmax - xv,
                        zv - np.interp(xv, xp, lo),
                        np.interp(xv, xp, hi) - zv,
                        (front + 0.025 - v[ids, 1]) / width,
                    ]
                )
                iris_phi[ids] = score
                continue
            nrow = 5
            yy = np.linspace(0, 1, nrow)
            q2 = np.stack(
                [
                    np.repeat(xx, nrow),
                    ((1 - yy) * bottom[:, None] + yy * top[:, None]).ravel(),
                ],
                1,
            )
            zr = skin.cast_rays(rays(q2), nthreads=3)
            y = zr["t_hit"].numpy() - 3
            valid = np.isfinite(y)
            frac = float(valid.mean())
            if frac < 0.90:
                report.append([side, j, frac, "abstained"])
                continue
            stidx = np.minimum(zr["primitive_ids"].numpy().astype("int64"), len(st) - 1)
            uv = zr["primitive_uvs"].numpy()
            bc = np.c_[1 - uv.sum(1), uv]
            dp = np.einsum("nk,nkcj->ncj", bc, delta[st[stidx]])
            nearest = cKDTree(q2[valid]).query(q2)[1]
            y = y[valid][nearest]
            dp = dp[valid][nearest]
            y -= 0.006
            # The upper eye-line follows the generated eyelid; missing substrate is not a new eyelash proof.
            if j == 2:
                ey = eye.cast_rays(rays(q2))["t_hit"].numpy() - 3
                y = np.minimum(y, np.where(np.isfinite(ey), ey - 0.007, y))
            if j == 1 and "raise_coef" in det:
                dp[:, 4:6] = 0
                dp[:, 4 if side > 0 else 5] = (
                    (det["raise_mean"] + k[det["raise_idx"]] @ det["raise_coef"])
                    * np.array([side, 1, 1])
                    * width
                )
            if j == 2 and "raise_coef" in det:
                host = "eye." + str(side) if sheet else "skin"
                hostf = f[parts[f[:, 0]] == host]
                segs = []
                for n in (3, 4):
                    h = (
                        hostf[hostf[:, 3] < 0, :3]
                        if n == 3
                        else hostf[hostf[:, 3] >= 0]
                    )
                    segs.extend(np.stack([h, np.roll(h, -1, 1)], -1).reshape(-1, 2))
                edges, counts = np.unique(
                    np.sort(segs, axis=1), axis=0, return_counts=True
                )
                edge = edges[counts == 1]
                va = v[edge[:, 0]]
                vb = v[edge[:, 1]]
                mid = (va + vb) / 2
                use = (abs(mid[:, 0] * side - xc) < 0.95 * width) & (
                    abs(mid[:, 2] - zc) < 0.85 * width
                )
                edge = edge[use]
                va = va[use]
                vb = vb[use]
                if not len(edge):
                    report.append([side, j, 0, "no host edge"])
                    continue
                ey = largest(ms[0] & ((axis * side > 0)[None, :]))
                yi, xi = np.where(ey)
                cols = np.unique(xi)
                zup = np.array([axis[yi[xi == t]].max() for t in cols])
                uv = va[:, [0, 2]]
                seg = (vb - va)[:, [0, 2]]
                np.sum(seg * seg, axis=1).clip(1e-16)
                maxgap = 0.0
                left = max(xx.min(), axis[cols].min(), v[edge, 0].min()) + 0.0001
                right = min(xx.max(), axis[cols].max(), v[edge, 0].max()) - 0.0001
                if right <= left:
                    report.append([side, j, 0, "empty root span"])
                    continue
                span = np.linspace(left, right, len(xx))
                span = span if side > 0 else span[::-1]
                for u, sx in enumerate(span):
                    query = np.array([sx, np.interp(sx, axis[cols], zup)])
                    cross = ((va[:, 0] - sx) * (vb[:, 0] - sx) <= 0) & (
                        np.abs(seg[:, 0]) > 1e-10
                    )
                    assert cross.any(), "disconnected predicted margin"
                    candidate = np.flatnonzero(cross)
                    alpha = (sx - uv[candidate, 0]) / seg[candidate, 0]
                    best0 = np.abs(
                        uv[candidate, 1] + alpha * seg[candidate, 1] - query[1]
                    ).argmin()
                    best = candidate[best0]
                    aa = alpha[best0]
                    i0, i1 = edge[best]
                    base = (1 - aa) * v[i0] + aa * v[i1]
                    block = slice(u * nrow, (u + 1) * nrow)
                    q2[block, 0] = base[0]
                    q2[block, 1] = base[2] + yy * (top[u] - bottom[u])
                    y[block] = base[1] - 0.0015
                    dp[block] = (1 - aa) * delta[i0] + aa * delta[i1]
                    maxgap = max(
                        maxgap,
                        float(
                            np.linalg.norm(
                                [
                                    q2[block][0, 0] - base[0],
                                    y[block][0] - base[1],
                                    q2[block][0, 1] - base[2],
                                ]
                            )
                        ),
                    )
                report.append(
                    [side, j, maxgap, "root-to-generated-margin offset, canonical"]
                )
            offset = len(vs)
            vs.extend(np.stack([q2[:, 0], y, q2[:, 1]], 1))
            ds.extend(dp)
            ps.extend([("brow." if j == 1 else "upperline.") + str(side)] * len(q2))
            for u in range(24):
                for z in range(nrow - 1):
                    ix = offset + u * nrow + z
                    face = [ix, ix + nrow, ix + nrow + 1, ix + 1]
                    out.append(face if side > 0 else face[::-1])
                    rs.append(j + 2)
            report.append([side, j, frac, "projected"])
    edge = {}
    newf = []
    newr = []

    def cut(a, b):
        key = tuple(sorted((int(a), int(b))))
        if key not in edge:
            t = iris_phi[a] / (iris_phi[a] - iris_phi[b])
            edge[key] = len(vs)
            vs.append((1 - t) * v[a] + t * v[b])
            ds.append((1 - t) * delta[a] + t * delta[b])
            ps.append(parts[a])
        return edge[key]

    for row, lab in zip(out, rs):
        row = [int(i) for i in row if i >= 0]
        if lab != 1 or all(iris_phi[i] <= 0 for i in row):
            newf.append(row)
            newr.append(lab)
            continue
        if all(iris_phi[i] > 0 for i in row):
            newf.append(row)
            newr.append(2)
            continue
        for pos in (False, True):
            poly = []
            for a, b in zip(row, row[1:] + row[:1]):
                ia = iris_phi[a] > 0
                ib = iris_phi[b] > 0
                if ia == pos:
                    poly.append(a)
                if ia != ib:
                    poly.append(cut(a, b))
            if len(poly) < 3:
                continue
            polys = (
                [poly]
                if len(poly) <= 4
                else [[poly[0], poly[h], poly[h + 1]] for h in range(1, len(poly) - 1)]
            )
            newf.extend(polys)
            newr.extend([2 if pos else 1] * len(polys))
    f = np.array([rr + [-1] * (4 - len(rr)) for rr in newf], dtype="i")
    used = np.unique(f[f >= 0])
    inv = np.full(len(vs), -1, "i")
    inv[used] = np.arange(len(used))
    d = np.asarray(ds, "f")[used]
    return dict(
        vertices=np.asarray(vs, "f")[used],
        faces=np.where(f >= 0, inv[f.clip(min=0)], -1),
        role=np.array(newr, "i"),
        delta=d,
        mask=np.ones(d.shape[:2], bool),
        part=np.array(ps)[used],
    ), dict(
        presence_scores=presence, projection=report, iris_shared_edge_splits=len(edge)
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("fit")
    q.add_argument("corpus", type=Path)
    q.add_argument("sheet", type=Path)
    q.add_argument("sheet_tokens", type=Path)
    q.add_argument("pack", type=Path)
    q.add_argument("out", type=Path)
    q = sub.add_parser("apply")
    q.add_argument("model", type=Path)
    q.add_argument("base", type=Path)
    q.add_argument("tokens", type=Path)
    q.add_argument("out", type=Path)
    q.add_argument("--index", type=int, default=0)
    a = p.parse_args()
    if a.cmd == "fit":
        fit(a)
    else:
        a.out.mkdir(parents=True, exist_ok=False)
        meta = json.loads((a.base / "inference.json").read_text())
        pred, rep = apply(
            dict(np.load(a.base / "prediction.npz")),
            dict(np.load(a.model)),
            np.load(a.tokens)[a.index],
            meta["mode"] == "open_sheet",
        )
        np.savez_compressed(a.out / "prediction.npz", **pred)
        (a.out / "inference.json").write_text(
            json.dumps(
                {
                    **meta,
                    "vertices": len(pred["vertices"]),
                    "faces": len(pred["faces"]),
                    "quads": int((pred["faces"][:, 3] >= 0).sum()),
                    "socket_relative_decoder": rep,
                },
                indent=2,
            )
        )
        print(rep, flush=True)
