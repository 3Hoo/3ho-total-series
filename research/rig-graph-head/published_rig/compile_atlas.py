"""Compile learned radial position charts into a welded carrier and independently driven eye surfaces."""

import argparse
import json
from pathlib import Path
import sys
import numpy as np
from scipy.ndimage import label
from skimage.measure import find_contours
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas import Atlas, uvgrid, H, W

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "native_gen"))
from prepare import load_encoder, encode, ROOT as DINO_ROOT
from codec import sha


def contour(a, side=None):
    work = a.copy()
    if side is not None:
        xx = np.arange(W) - W / 2
        work[:, (xx * side <= 0) | (np.abs(xx) > W * 0.28)] = -2
    cc, n = label(work > 0)
    counts = np.bincount(cc.ravel())
    counts[0] = 0
    if not n or counts.max() < 4:
        return None
    take = cc == counts.argmax()
    work[(~take) & (work > 0)] = -2
    polys = find_contours(np.pad(work, 1, constant_values=-2), 0)
    poly = max(polys, key=len)[:, ::-1] - 1.0
    return poly


def bounds(poly, n=25):
    if poly is None:
        return None
    lo, hi = poly[:, 0].min(), poly[:, 0].max()
    ts = (1 - np.cos(np.linspace(0, np.pi, n))) / 2
    x = lo + (hi - lo) * ts
    ymin = []
    ymax = []
    a = poly[:-1]
    b = poly[1:]
    for i, t in enumerate(x):
        if i in (0, n - 1):
            y = poly[np.abs(poly[:, 0] - t) < 1e-6, 1]
            mn = mx = float(np.mean(y))
        else:
            sel = (
                (np.minimum(a[:, 0], b[:, 0]) <= t)
                & (np.maximum(a[:, 0], b[:, 0]) >= t)
                & (np.abs(b[:, 0] - a[:, 0]) > 1e-9)
            )
            z = a[sel, 1] + (t - a[sel, 0]) / (b[sel, 0] - a[sel, 0]) * (
                b[sel, 1] - a[sel, 1]
            )
            mn, mx = float(z.min()), float(z.max())
        ymin.append(mn)
        ymax.append(mx)
    return x, np.asarray(ymin), np.asarray(ymax)


class Compiler:
    def __init__(self, f, d, c, mode, trim=False):
        self.trim = trim
        self.f = f
        self.d = d
        self.c = c
        self.sheet = mode
        self.v = []
        self.ds = []
        self.faces = []
        self.roles = []
        self.parts = []
        self.part = "skin"
        self.holes = []
        self.contact = []

    def sample(self, a, q):
        x, y = q
        x = x % W
        y = np.clip(y, 0, H - 1)
        i = int(x)
        j = int(y)
        u = x - i
        s = y - j
        return (
            (1 - u) * (1 - s) * a[j, i]
            + u * (1 - s) * a[j, (i + 1) % W]
            + (1 - u) * s * a[min(H - 1, j + 1), i]
            + u * s * a[min(H - 1, j + 1), (i + 1) % W]
        )

    def pos(self, q, r):
        t = q[0] * 2 * np.pi / W - np.pi
        p = q[1] * np.pi / (H - 1) - np.pi / 2
        return self.c + max(0.035, float(r)) * np.array(
            [np.sin(t) * np.cos(p), -np.cos(t) * np.cos(p), np.sin(p)]
        )

    def vert(self, q, role, r=None, blink_override=False):
        g = self.sample(self.f, q)
        radius = g[role] if r is None else r
        pos = self.pos(q, radius)
        ds = self.sample(self.d, q)[role].copy()
        side = 0 if pos[0] >= self.c[0] else 1
        ds[1 - side] = 0.0
        ds[5 - side] = 0.0
        if blink_override or (role == 1 and not self.sheet):
            ds[:2] = 0.0
        i = len(self.v)
        self.v.append(pos)
        self.ds.append(ds)
        self.parts.append(self.part)
        return i

    def face(self, ids, role, rev=False):
        ids = list(reversed(ids)) if rev else list(ids)
        uniq = []
        for k in ids:
            if not uniq or uniq[-1] != k:
                uniq.append(k)
        if len(uniq) > 1 and uniq[0] == uniq[-1]:
            uniq.pop()
        if len(uniq) >= 3 and len(set(uniq)) == len(uniq):
            self.faces.append(uniq + [-1] * (4 - len(uniq)))
            self.roles.append(role)

    def skinradius(self, q):
        g = self.sample(self.f, q)
        return max(g[0], g[1] + 0.014) if not self.sheet and g[8] >= -0.025 else g[0]

    def surface(self, poly, part, lab, side, closed=False):
        b = bounds(poly)
        if b is None:
            return
        xx, lo, hi = b
        self.part = part
        ny = 15
        front = {}
        rear = {}
        for i, x in enumerate(xx):
            for j in range(ny):
                q = np.array([x, lo[i] + (hi[i] - lo[i]) * j / (ny - 1)])
                g = self.sample(self.f, q)
                source = {1: 1, 3: 3, 4: 4, 5: 5}[lab]
                r = g[source]
                rim = i in (0, len(xx) - 1) or j in (0, ny - 1)
                if i in (0, len(xx) - 1) and j:
                    front[i, j] = front[i, 0]
                    rear[i, j] = rear[i, 0]
                    continue
                if closed and rim:
                    r = (r + min(g[6], r)) / 2
                if self.sheet and lab == 1:
                    r = max(r, g[0] + 0.006)
                front[i, j] = self.vert(q, source, r)
                rear[i, j] = (
                    front[i, j]
                    if rim or not closed
                    else self.vert(q, source, min(r - 0.001, g[6]))
                )
        for i in range(len(xx) - 1):
            for j in range(ny - 1):
                cells = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
                q = np.array(
                    [
                        (xx[i] + xx[i + 1]) / 2,
                        ((lo[i] + lo[i + 1]) * 0.5)
                        + (hi[i] + hi[i + 1] - lo[i] - lo[i + 1])
                        * 0.5
                        * (j + 0.5)
                        / (ny - 1),
                    ]
                )
                mat = (
                    2
                    if lab == 1 and not self.sheet and self.sample(self.f, q)[9] > 0
                    else lab
                )
                self.face([front[k] for k in cells], mat)
                if closed:
                    self.face([rear[k] for k in cells], lab, True)

    def window(self, b, side, idx):
        x, lo, hi = b
        n = len(x)
        extent = x[-1] - x[0]
        pad = max(2, int(np.ceil(extent * 0.14)))
        x0 = max(1, int(np.floor(x[0])) - pad)
        x1 = min(W - 2, int(np.ceil(x[-1])) + pad)
        y0 = max(1, int(np.floor(lo.min())) - pad)
        y1 = min(H - 2, int(np.ceil(hi.max())) + pad)
        if x0 < W // 2 < x1:
            if side == 1:
                x0 = W // 2
            else:
                x1 = W // 2
        if not (x0 <= x[0] < x[-1] <= x1 and y0 < lo.min() and y1 > hi.max()):
            return None
        ym = int(np.clip(round((lo[0] + hi[0]) / 2), y0 + 1, y1 - 1))
        outer = (
            [(x0, y) for y in range(ym, y0, -1)]
            + [(i, y0) for i in range(x0, x1)]
            + [(x1, y) for y in range(y0, y1)]
            + [(i, y1) for i in range(x1, x0, -1)]
            + [(x0, y) for y in range(y1, ym, -1)]
        )
        o = np.array(outer, "d")
        oq = [idx[j, i] for i, j in outer]
        rim = np.stack([np.r_[x, x[-2:0:-1]], np.r_[lo, hi[-2:0:-1]]], -1)
        close_z = 0.25 * hi + 0.75 * lo
        closed = np.stack([rim[:, 0], np.r_[close_z, close_z[-2:0:-1]]], -1)
        op = np.r_[
            0, np.cumsum(np.linalg.norm(np.diff(np.r_[o, o[:1]], axis=0), axis=1))
        ]
        op /= op[-1]
        ip = np.r_[
            0, np.cumsum(np.linalg.norm(np.diff(np.r_[rim, rim[:1]], axis=0), axis=1))
        ]
        ip /= ip[-1]
        o_at = np.stack(
            [np.interp(ip[:-1], op, np.r_[o[:, k], o[:1, k]]) for k in range(2)], 1
        )
        prev = oq
        prev_t = op
        last = None
        for weight in (0.25, 0.52, 0.78, 1.0):
            row = []
            for k, (origin, ap, cl) in enumerate(zip(o_at, rim, closed)):
                q = origin * (1 - weight) + weight * ap
                qc = origin * (1 - weight) + weight * cl
                rs = self.skinradius(q)
                g = self.sample(self.f, q)
                gc = self.sample(self.f, qc)
                r = max(rs, (g[1] + 0.014)) if g[8] >= -0.04 else rs
                rc = (
                    max(self.skinradius(qc), gc[1] + 0.015)
                    if gc[8] >= -0.04
                    else self.skinradius(qc)
                )
                i = self.vert(q, 0, r, True)
                self.ds[i][0 if side == 1 else 1] = self.pos(qc, rc) - self.v[i]
                row.append(i)
            i = j = 0
            m = len(prev)
            z = len(row)
            while i < m or j < z:
                ta = prev_t[i + 1] if i < m else 2
                tb = ip[j + 1] if j < z else 2
                if abs(ta - tb) < 1e-7:
                    self.face(
                        [prev[i % m], prev[(i + 1) % m], row[(j + 1) % z], row[j % z]],
                        0,
                    )
                    i += 1
                    j += 1
                elif ta < tb:
                    self.face([prev[i % m], prev[(i + 1) % m], row[j % z]], 0)
                    i += 1
                else:
                    self.face([prev[i % m], row[(j + 1) % z], row[j % z]], 0)
                    j += 1
            prev = row
            prev_t = ip
            last = row
        gaps = [
            np.linalg.norm(
                self.v[last[k]]
                + self.ds[last[k]][0 if side == 1 else 1]
                - self.v[last[-k]]
                - self.ds[last[-k]][0 if side == 1 else 1]
            )
            for k in range(1, n - 1)
        ]
        self.contact.append(float(max(gaps)))
        return x0, x1, y0, y1

    def compile(self):
        self.part = "skin"
        idx = np.zeros((H, W), int)
        for j in range(H):
            for i in range(W):
                if j in (0, H - 1) and i:
                    idx[j, i] = idx[j, 0]
                    continue
                q = (i, j)
                idx[j, i] = self.vert(q, 0, self.skinradius(q), True)
        for side in (-1, 1):
            # A sheet blinks by its own hook-like deformation; a globe requires an opening in the carrier.
            if not self.sheet:
                b = bounds(contour(self.f[:, :, 13], side))
                if b is not None:
                    self.part = "skin"
                    rect = self.window(b, side, idx)
                    if rect:
                        self.holes.append(rect)
            self.surface(
                contour(self.f[:, :, 8], side),
                "eye." + str(side),
                1,
                side,
                not self.sheet,
            )
            self.surface(contour(self.f[:, :, 10], side), "brow." + str(side), 3, side)
            self.surface(contour(self.f[:, :, 11], side), "lash." + str(side), 4, side)
        self.surface(contour(self.f[:, :, 12]), "oral", 5, 0)
        for j in range(H - 1):
            for i in range(W):
                if self.trim and j < H // 4 and self.f[j, i, 7] < 0:
                    continue
                if any(x0 <= i < x1 and y0 <= j < y1 for x0, x1, y0, y1 in self.holes):
                    continue
                k = (i + 1) % W
                self.face([idx[j, i], idx[j, k], idx[j + 1, k], idx[j + 1, i]], 0)
        f = np.array(self.faces, "i")
        used = np.unique(f[f >= 0])
        inv = np.full(len(self.v), -1, "i")
        inv[used] = np.arange(len(used))
        f = np.where(f >= 0, inv[f.clip(min=0)], -1)
        d = np.asarray(self.ds, "f")[used]
        return dict(
            vertices=np.asarray(self.v, "f")[used],
            faces=f,
            role=np.asarray(self.roles, "i"),
            delta=d,
            mask=np.ones(d.shape[:2], bool),
            part=np.array(self.parts)[used],
        ), dict(lid_windows=len(self.holes), closed_paired_gap=self.contact)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("checkpoint", type=Path)
    ap.add_argument("image", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--token", type=Path)
    ap.add_argument("--index", type=int, default=0)
    ap.add_argument(
        "--dino-src", type=Path, default=DINO_ROOT / "facebookresearch_dinov2_main"
    )
    ap.add_argument(
        "--weights",
        type=Path,
        default=DINO_ROOT / "checkpoints/dinov2_vitl14_reg4_pretrain.pth",
    )
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    ck = torch.load(a.checkpoint, map_location="cpu", weights_only=True)
    net = Atlas(ck.get("rank", 0)).cuda().eval()
    net.load_state_dict(ck["state"])
    if a.token:
        tok = np.load(a.token)[a.index : a.index + 1]
    else:
        enc = load_encoder(a.dino_src, a.weights, "cuda")
        tok = encode(enc, [a.image])
        del enc
    with torch.no_grad():
        p, d, c, mode = net(
            torch.as_tensor(tok.astype("f"), device="cuda"),
            torch.as_tensor(uvgrid().reshape(1, -1, 2), device="cuda"),
        )
        f = p[0].cpu().numpy().reshape(H, W, 15)
        delta = d[0].cpu().numpy().reshape(H, W, 6, 10, 3)
        center = c[0].cpu().numpy()
        prob = mode.softmax(-1)[0].cpu().numpy()
    result, report = Compiler(
        f, delta, center, bool(prob.argmax()), bool(ck.get("rank", 0))
    ).compile()
    np.savez_compressed(a.out / "prediction.npz", **result)
    report.update(
        image_sha256=sha(a.image),
        checkpoint_sha256=sha(a.checkpoint),
        mode=["closed_globe", "open_sheet"][prob.argmax()],
        sheet_probability=float(prob[1]),
        vertices=len(result["vertices"]),
        faces=len(result["faces"]),
        quads=int((result["faces"][:, 3] >= 0).sum()),
        train=ck["train"],
    )
    (a.out / "inference.json").write_text(json.dumps(report, indent=2))
    print(report, flush=True)


if __name__ == "__main__":
    main()
