"""Oriented, robust cranial distance fit and structured surface coordinates."""

from dataclasses import dataclass, field

import numpy as np


def unit(p):
    return p / np.maximum(1.0e-12, np.linalg.norm(p, axis=-1, keepdims=True))


class CraniumSDF:
    """Directional RBF zero set with first-order signed-distance normalization."""

    def __init__(self, d):
        p = d["cranium_pts_3d"].astype(float)
        w = d["cranium_weights"].astype(float)
        n = d["cranium_normals_3d"].astype(float)
        self.neck = d["neck_ring_3d"].astype(float)
        self.origin = np.array([self.neck[:, 0].mean(), 0.0, 0.035])
        dirs = unit(p - self.origin)
        r = np.linalg.norm(p - self.origin, axis=1)
        # Exclude inward folds and distant depth returns. The neck is a hard boundary.
        keep = (r > 0.45) & (r < 1.16) & (dirs[:, 2] > -0.951) & (p[:, 2] < 1.01)
        if np.sum(keep) < 64 or not np.isfinite(n).all() or np.any(w < 0):
            raise ValueError("Insufficient valid cranial support")
        self.centers = np.unique(np.rint(dirs[keep] * 3.4), axis=0)
        self.centers = unit(self.centers)
        self.band = 9.0
        w = w * np.maximum(0.08, (dirs * n).sum(1)) ** 2
        w *= np.where((p[:, 2] > 0.45) & (r > 1), 0.08, 1)
        w[~keep] = 0
        key = np.rint(dirs * 8)
        _, rev, freq = np.unique(key, axis=0, return_counts=True, return_inverse=True)
        w /= np.sqrt(freq[rev])
        self.base = np.median(r[keep])
        a = np.exp(self.band * (dirs @ self.centers.T - 1))
        support = np.isclose(d["cranium_weights"], 0.90) | np.isclose(d["cranium_weights"], 0.35)
        confidence = w * support
        for step in range(6):
            aw = a.T * confidence
            self.coef = np.linalg.solve(aw @ a + 0.034 * np.eye(len(aw)), aw @ (r - self.base))
            err = a @ self.coef + self.base - r
            if step == 1:
                w *= np.where(support, 1, 1 / (1 + (err / 0.055) ** 4))
            confidence = w * np.where(support | (step >= 1), 1, 0) / np.sqrt(1 + (err / 0.047) ** 2)
        crest = support & (abs(p[:, 0]) < 0.07) & (p[:, 1] < -0.68) & (p[:, 2] < -0.27) & (p[:, 2] > -0.54)
        self.tip, self.relief = np.zeros(3), 0.0
        if crest.any():
            tip = p[crest][p[crest, 1].argmin()].copy()
            tip[0] = self.neck[:, 0].mean()
            direction = unit(tip - self.origin)
            self.tip = direction
            self.relief = np.clip(np.linalg.norm(tip - self.origin) - self.radius(direction), 0, 0.095)

        self.neck_dirs = unit(self.neck - self.origin)
        self.neck_offset = np.linalg.norm(self.neck - self.origin, axis=1) - self.radius(self.neck_dirs)
        h = np.exp(210 * (self.neck_dirs @ self.neck_dirs.T - 1))
        self.neck_offset = np.linalg.solve(h, self.neck_offset)
        self.residual = np.linalg.norm(p[keep] - self.project(dirs[keep]), axis=-1)

    def radius(self, u):
        value = self.base + np.exp(self.band * (u @ self.centers.T - 1)) @ self.coef
        return value + self.relief * np.exp(91 * (u @ self.tip - 1))

    def sample(self, xyz):
        p = xyz - self.origin
        r = np.linalg.norm(p, axis=-1)
        u = unit(p)
        k = np.exp(self.band * (u @ self.centers.T - 1)) * self.coef
        b = np.exp(210 * (u @ self.neck_dirs.T - 1)) * self.neck_offset
        nose = self.relief * np.exp(91 * (u @ self.tip - 1))
        f = r - self.base - k.sum(-1) - b.sum(-1) - nose
        der = self.band * (k @ self.centers) + 210 * (b @ self.neck_dirs) + 91 * nose[..., None] * self.tip
        g = u - (der - u * (der * u).sum(-1, keepdims=True)) / r[..., None]
        return f / np.linalg.norm(g, axis=-1), unit(g)

    def project(self, u):
        u = unit(u)
        r = self.radius(u) + np.exp(210 * (u @ self.neck_dirs.T - 1)) @ self.neck_offset
        return self.origin + u * r[..., None]


class Chart:
    def __init__(self, meta, d, sdf):
        self.sdf = sdf
        cam = meta["camera"]
        view = np.array(cam["camera_to_canonical_4x4"])[:3, 2]
        self.scale = abs(cam["projection_gl_4x4"][0][0]) * 0.5
        self.offset = np.array([0.5, 0.5])
        yaw = np.arctan2(view[0], -view[1])
        if len(d["eye_rot_rad"]):
            obs = (d["eye_aperture_upper_2d"] + d["eye_aperture_lower_2d"]).mean(1) / 2
            primary = obs[obs[:, 1] > obs[:, 1].max() - 0.085]
            mid = primary.mean(0)
            if len(primary) >= 2:
                yaw = np.sign(yaw) * min(abs(yaw), abs(0.5 - mid[0]) * 4.1)
                self.scale = max(self.scale, np.ptp(primary[:, 0]) / (0.555 * np.cos(yaw)))
                self.offset[0] = mid[0] + 0.63 * np.sin(yaw) * self.scale
            else:
                yaw = 0.0
            self.offset[1] = mid[1] - 0.14 * self.scale
        self.yaw = yaw
        self.right = np.array([np.cos(yaw), np.sin(yaw), 0.0])
        self.front = np.array([np.sin(yaw), -np.cos(yaw), 0.0])
        self.up = np.array([0.0, 0.0, 1.0])

    def xy(self, uv):
        return (uv - self.offset) * [1, -1] / self.scale

    def uv(self, v):
        return np.stack([v @ self.right, -v[..., 2]], axis=-1) * self.scale + self.offset

    def lift(self, xy, h):
        return (
            xy[..., 0, None] * self.right + xy[..., 1, None] * self.up + np.asarray(h)[..., None] * self.front
        )

    def depth(self, xy):
        h = np.full(xy.shape[:-1], 0.77)
        for _ in range(8):
            dist, n = self.sdf.sample(self.lift(xy, h))
            h -= np.clip(dist / np.maximum(0.32, n @ self.front), -0.16, 0.16)
        return h

    def surface(self, xy, offset=0):
        return self.lift(xy, self.depth(xy) + offset)

    def angles(self, v):
        p = v - self.sdf.origin
        return np.stack([np.arctan2(p @ self.right, p @ self.front), np.arcsin(unit(p)[..., 2])], axis=-1)

    def point(self, angles):
        t, z = angles[..., 0, None], angles[..., 1, None]
        return self.sdf.project(
            (np.cos(t) * self.front + np.sin(t) * self.right) * np.cos(z) + np.sin(z) * self.up
        )


def grid(rows, wrap=False):
    a, b = rows[:-1], rows[1:]
    s = slice(None) if wrap else slice(-1)
    return np.stack([a[:, s], np.roll(a, -1, 1)[:, s], np.roll(b, -1, 1)[:, s], b[:, s]], -1).reshape(-1, 4)


def perimeter(a):
    return np.r_[a[0, :-1], a[:-1, -1], a[-1, :0:-1], a[:0:-1, 0]]


@dataclass
class Part:
    name: str
    color: np.ndarray
    v: np.ndarray
    f: np.ndarray
    moves: dict = field(default_factory=dict)
    normals: np.ndarray | None = None
    uv: np.ndarray | None = None
    atlas: np.ndarray | None = None


class Shell:
    def __init__(self, chart):
        self.chart = chart
        self.v = []
        self.f = []
        self.moves = {}
        self.ports = []
        self.neck = self.add(chart.sdf.neck)
        self.cols = 64
        self.theta = np.interp(np.arange(-32, 32), [-32, -15, 0, 15, 32], [-np.pi, -1.17, 0, 1.17, np.pi])
        self.phi = np.linspace(-1.13, 1.125, 35)
        self.params = np.stack(np.meshgrid(self.theta, self.phi), -1)
        self.mask = np.ones((len(self.phi) - 1, self.cols), bool)

    def add(self, v):
        i = len(self.v)
        self.v.extend(v)
        return np.arange(i, len(self.v))

    def bridge(self, a, b):
        self.f.extend(grid(np.array([a, b]), True))

    def reserve(self, points):
        params = self.chart.angles(self.chart.surface(points))
        lo, hi = params.min(0), params.max(0)
        wh = np.array([10, 6]) if hi[0] - lo[0] > 1.3 * (hi[1] - lo[1]) else np.array([8, 8])
        if hi[1] - lo[1] > 1.35 * (hi[0] - lo[0]):
            wh = wh[::-1] if wh[0] != wh[1] else np.array([6, 10])
        center = (lo + hi) * 0.5
        start = (
            np.rint(
                [
                    np.interp(x, a, np.arange(len(a)))
                    for x, a in zip(center, [self.theta, self.phi], strict=True)
                ]
            ).astype(int)
            - wh // 2
        )
        x, y = start
        w, h = wh
        if (
            x < 1
            or x + w >= self.cols
            or y < 1
            or y + h >= len(self.phi) - 1
            or not self.mask[y : y + h, x : x + w].all()
        ):
            raise ValueError(f"Socket outside chart or overlap: {lo}, {hi}")
        self.mask[y : y + h, x : x + w] = False
        self.ports.append((x, y, w, h, lo, hi))

    def construct(self):
        uv = self.params
        fixed = np.zeros(uv.shape[:2], bool)
        fixed[[0, -1]] = True
        fixed[:, [0, -1]] = True
        for x, y, w, h, lo, hi in self.ports:
            a = uv[y : y + h + 1, x : x + w + 1]
            begin = np.minimum(a[0, 0], lo - [0.065, 0.059])
            end = np.maximum(a[-1, -1], hi + [0.065, 0.059])
            a[:] = np.stack(
                np.meshgrid(np.linspace(begin[0], end[0], w + 1), np.linspace(begin[1], end[1], h + 1)), -1
            )
            fixed[y : y + h + 1, x : x + w + 1] = True
        base = self.params.copy()
        for _ in range(48):
            relaxed = (
                np.roll(uv, 1, 0) + np.roll(uv, -1, 0) + np.roll(uv, -1, 1) + np.roll(uv, 1, 1) + 0.12 * base
            ) / 4.12
            uv[~fixed] = relaxed[~fixed]
        self.ids = self.add(self.chart.point(uv.reshape(-1, 2))).reshape(uv.shape[:2])
        self.f.extend(grid(self.ids, True)[self.mask.ravel()])
        self.crown()
        self.join_neck()

    def rim(self, k):
        x, y, w, h, *_ = self.ports[k]
        return perimeter(self.ids[y : y + h + 1, x : x + w + 1])

    def crown(self):
        rim = self.ids[-1]
        n = len(rim) // 4
        rc = np.zeros((n + 1, n + 1), int)
        ii, jj = np.unravel_index(perimeter(np.arange(rc.size).reshape(rc.shape)), rc.shape)
        rc[ii, jj] = rim
        u = np.array(self.v)[rc] - self.chart.sdf.origin
        u = unit(u)
        for _ in range(n * 6):
            u[1:-1, 1:-1] = (u[2:, 1:-1] + u[:-2, 1:-1] + u[1:-1, :-2] + u[1:-1, 2:]) * 0.25
        rc[1:-1, 1:-1] = self.add(self.chart.sdf.project(u[1:-1, 1:-1].reshape(-1, 3))).reshape(n - 1, n - 1)
        self.f.extend(grid(rc))

    def join_neck(self):
        top = np.roll(self.ids[0], -32 + round(self.chart.yaw / 0.078))
        neck = np.array(self.v)[self.neck]
        head = np.array(self.v)[top]
        for weight in [0.70, 0.36]:
            low = self.add(
                weight * head[::2] + (1 - weight) * neck[np.arange(len(top) // 2) * 32 // len(top)]
            )
            for i in range(0, len(top) // 2, 2):
                a, b, c = low[np.arange(i, i + 3) % len(low)]
                p, q, r, s, t = top[np.arange(2 * i, 2 * i + 5) % len(top)]
                self.f.extend([[a, b, q, p], [b, s, r, q], [b, c, t, s]])
            top = low
            head = np.array(self.v)[top]
        self.bridge(self.neck, top)

    def finish(self, color):
        faces = np.array(self.f)
        used, inv = np.unique(faces, return_inverse=True)
        v = np.array(self.v)[used]
        actions = {}
        for key, items in self.moves.items():
            delta = np.zeros((len(self.v), 3))
            for ids, d in items:
                delta[ids] = d
            actions[key] = delta[used]
        return Part("TotalCranium", color, v, inv.reshape(-1, 4), actions, self.chart.sdf.sample(v)[1])
