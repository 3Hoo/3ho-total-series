"""Image-space stations, quad orbits and independent lid/optical motion."""

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation

from .cranium_sdf import Part, grid, perimeter, unit
from .total_brow import ribbon


def station(p, t):
    return np.stack([np.interp(t, np.linspace(0, 1, len(p)), a) for a in p.T], axis=-1)


def circle(n):
    angle = np.arange(n) * 2 * np.pi / n
    return np.stack([np.cos(angle), np.sin(angle)], -1)


def disk(n):
    m = n // 4
    a = np.linspace(-1, 1, m + 1)
    u, v = np.meshgrid(a, a)
    r = np.maximum(abs(u), abs(v))
    # Concentric square-to-disk map; the rim is uniformly spaced and has no center pole.
    x = np.divide(u, r, out=np.zeros_like(r), where=r > 0)
    y = np.divide(v, r, out=np.zeros_like(r), where=r > 0)
    t = (
        np.where(y <= -abs(x), 1 + x, np.where(x >= abs(y), 3 + y, np.where(y >= abs(x), 5 - x, 7 - y)))
        * np.pi
        / 4
    )
    return np.stack([r * np.cos(t), r * np.sin(t)], -1)


def cap(points, rim, back=False):
    n = len(rim)
    k = n // 4
    ids = np.zeros((k + 1, k + 1), int)
    ids[1:-1, 1:-1] = np.arange(len(points), len(points) + (k - 1) ** 2).reshape(k - 1, k - 1)
    ids.flat[perimeter(np.arange(ids.size).reshape(ids.shape))] = rim
    f = grid(ids)
    return f[:, ::-1] if back else f


def frame_evidence(data, k):
    uv = np.stack(
        [data[key][k] for key in ("eye_aperture_upper_2d", "eye_aperture_lower_2d", "eye_lash_outer_2d")]
    ).astype(float)
    atlas = data["eye_rgba_atlas"][k]
    a = atlas[:, :, 3] > 140
    ink = atlas[:, :, :3].mean(2)
    if not a.any():
        return uv, False
    dark = a & (ink <= np.percentile(ink[a], 25))
    axis = np.column_stack(np.nonzero(dark)).mean(0) - np.column_stack(np.nonzero(a)).mean(0)
    vertical = abs(axis[1]) > 1.25 * abs(axis[0])
    packet_vertical = np.ptp(uv[0, :, 1]) > np.ptp(uv[0, :, 0])
    if vertical == packet_vertical:
        return uv, False
    # In strong foreshortening aspect ratio alone can swap the lid and canthus axes.
    rgb = atlas[:, :, :3].astype(float)
    a &= (rgb.max(2) - rgb.min(2) < 55) | (ink < 70) | (ink > 103)
    dark = a & (ink < min(85, np.percentile(ink[a], 34)))
    y, x = np.nonzero(a)
    b = data["eye_uv_box_2d"][k]
    p = b[:2] + (np.c_[x, y] + 0.5) / 128 * (b[2:] - b[:2])
    run, drop = (-p[:, 1], p[:, 0]) if vertical else (p[:, 0], p[:, 1])
    t = (1 - np.cos(np.linspace(0, np.pi, 32))) / 2
    u = np.percentile(run, 3) + np.ptp(np.percentile(run, [3, 97])) * t
    lines = []
    for z in u:
        hit = abs(run - z) < 0.048 * np.ptp(run)
        inner = drop[hit & ~dark[a]]
        lo, hi = np.percentile(drop[hit], [3, 97])
        upper = np.percentile(inner, 5) if len(inner) else lo + 0.16 * (hi - lo)
        lines.append([np.clip(upper, lo + 0.002, hi - 0.002), hi, lo])
    v = gaussian_filter1d(np.array(lines), 1, axis=0).T
    v[:2, [0, -1]] = v[:2, [0, -1]].mean(axis=0)
    out = np.stack([np.broadcast_to(u, v.shape), v], -1)
    if vertical:
        out = out[..., ::-1] * [1, -1]
    return out, True


def curve(upper, lower):
    return np.vstack([upper, lower[-2:0:-1]])


def signed(p):
    q = np.roll(p, -1, axis=0)
    return np.sum(p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1])


def coons(top, bottom, left, right):
    u = np.linspace(0, 1, len(top))[None, :, None]
    v = np.linspace(0, 1, len(left))[:, None, None]
    a = (1 - v) * top + v * bottom
    return a + (1 - u) * (left[:, None] - a[:, :1]) + u * (right[:, None] - a[:, -1:])


def relax_orbit(rim, lid):
    from scipy.optimize import minimize

    t = np.array([0, 0.25, 0.5, 0.75, 0.91, 1.0])[:, None, None]
    initial = 100 * ((1 - t) * rim + t * lid)
    faces = grid(np.arange(initial.size // 2).reshape(initial.shape[:2]), True)

    def energy(flat):
        q = initial.copy()
        q[1:-1] = flat.reshape(q[1:-1].shape)
        p = q.reshape(-1, 2)[faces]
        e = np.roll(p, -1, 1) - p
        h = np.roll(p, 1, 1) - p
        det = e[:, :, 0] * h[:, :, 1] - e[:, :, 1] * h[:, :, 0]
        err = np.minimum(det - 0.12, 0.0)
        tangent = err[..., None] * np.stack([h[:, :, 1], -h[:, :, 0]], axis=-1)
        cross = err[..., None] * np.stack([-e[:, :, 1], e[:, :, 0]], axis=-1)
        g = np.roll(tangent, 1, 1) + np.roll(cross, -1, 1) - tangent - cross
        residual = q - initial
        grad = residual * 0.002
        np.add.at(grad.reshape(-1, 2), faces, g)
        return 0.5 * (np.sum(err**2) + 0.002 * np.sum(residual**2)), grad[1:-1].ravel()

    result = minimize(
        energy, initial[1:-1].ravel(), jac=True, method="L-BFGS-B", options={"maxiter": 120, "ftol": 1.0e-11}
    )
    initial[1:-1] = result.x.reshape(initial[1:-1].shape)
    return initial[1:] / 100


class Eye:
    def __init__(self, k, d, chart):
        self.chart = chart
        self.i = k
        self.name = f"Eye_{k}"
        self.key = self.name + ".Blink"
        self.mode = d["eye_mode_id"][k]
        self.palette = d["eye_palette_rgb"][k].astype(float)
        self.atlas = d["eye_rgba_atlas"][k]
        self.box = d["eye_uv_box_2d"][k]
        uv, self.restated = frame_evidence(d, k)
        self.upper, self.lower, self.outer = chart.xy(uv)
        self.vertical = bool(
            np.ptp((self.upper - self.lower)[:, 0]) > np.ptp((self.upper - self.lower)[:, 1])
        )
        self.direction = np.array([1, 0]) if self.vertical else np.array([0, -1])
        q = curve(self.upper, self.lower)
        self.center = 0.5 * (q.max(0) + q.min(0))
        self.span = np.ptp(q, axis=0)
        self.width = np.max(self.span)
        self.iris = chart.xy(d["eye_iris_ellipse_2d"][k, :2])
        self.axes = d["eye_iris_ellipse_2d"][k, 2:] / chart.scale
        self.pupil = d["eye_pupil_params"][k]
        self.refine_optics(d)
        self.radius = np.max(np.linalg.norm(q - self.center, axis=-1)) * 1.28
        self.front = float(chart.depth(self.center))
        self.origin = self.front - self.radius - 0.013
        if self.mode == 2:
            probe = self.center + circle(32) * self.radius * 0.58
            self.origin = min(self.origin, (chart.depth(probe) - self.radius * 0.815 - 0.022).min())
        elif self.mode == 1:
            from scipy.interpolate import RectBivariateSpline

            rx, ry = self.span * 0.67
            x = self.center[0] + np.linspace(-rx, rx, 21)
            y = self.center[1] + np.linspace(-ry, ry, 21)
            self.field = RectBivariateSpline(
                x, y, chart.depth(np.stack(np.meshgrid(x, y, indexing="ij"), -1))
            )
        self.parts = []
        self.anchors = None

    def refine_optics(self, d):
        y, x = np.where(self.atlas[:, :, 3] > 185)
        if not len(x):
            return
        rgb = self.atlas[y, x, :3].astype(float) / 255
        lum = rgb.mean(1)
        uv = self.box[:2] + (np.c_[x, y] + 0.5) / 128 * (self.box[2:] - self.box[:2])
        xy = self.chart.xy(uv)
        near = np.linalg.norm((xy - self.iris) / self.axes, axis=1) < 1.3
        chroma = np.ptp(rgb, axis=1)
        pigment = (
            (lum > 0.25)
            & (chroma > 0.13)
            & near
            & (np.linalg.norm(rgb - d["skin_albedo_rgb"], axis=1) > 0.095)
        )
        if (lum < 0.23).sum() > 20:
            self.palette[3] = np.median(rgb[lum < 0.23], 0)
        if pigment.sum() > 0.12 * near.sum():
            lo, hi = np.percentile(xy[pigment], [3, 97], axis=0)
            self.iris = (lo + hi) * 0.5
            self.axes = (hi - lo) * 0.55
            self.palette[1] = np.median(rgb[pigment], 0)
            self.palette[2] = self.palette[1] * 0.78
        elif self.mode == 1:
            self.axes = np.minimum(self.axes, self.span * [0.31, 0.39])
        if self.restated:
            self.pupil = self.pupil.copy()
            self.pupil[2] = np.pi * 0.5 if self.vertical else 0.0

    def sphere(self, xy):
        d = np.linalg.norm(xy - self.center, axis=-1) / self.radius
        return self.origin + self.radius * np.sqrt(np.maximum(0, 1 - d**2))

    def dish(self, xy):
        off = xy - self.center
        return (
            self.field.ev(xy[..., 0], xy[..., 1]) - 0.032 - 0.036 * np.sum((off / self.width) ** 2, axis=-1)
        )

    def surface(self, xy):
        return self.sphere(xy) if self.mode == 2 else self.dish(xy)

    def arc(self, upper, lower, w):
        closed = 0.31 * upper + 0.69 * lower
        if self.mode == 2:
            delta = upper - self.center
            chord = delta - (delta @ self.direction)[..., None] * self.direction
            r = np.sqrt(np.maximum(self.radius**2 - np.sum(chord**2, axis=-1), 1e-8))

            def sweep(p):
                a = np.arcsin(np.clip((p - self.center) @ self.direction / r, -1, 1))
                b = np.arcsin(np.clip((closed - self.center) @ self.direction / r, -1, 1))
                return self.center + chord + (r * np.sin(a + w * 0.998 * (b - a)))[..., None] * self.direction

            return sweep(upper), sweep(lower)
        return upper + 0.998 * w * (closed - upper), lower + 0.998 * w * (closed - lower)

    def socket(self, shell, j):
        rim = shell.rim(j)
        outer = np.array(shell.v)[rim]
        chart = self.chart
        t = np.linspace(0, 1, 17)
        a = station(self.upper, t)
        b = station(self.lower, t)
        ring = curve(a, b)
        order = np.arange(len(ring))
        if signed(ring) < 0:
            order = order[::-1]
        xy = np.column_stack([outer @ chart.right, outer[:, 2]])
        cost = [
            np.mean((unit(xy - self.center) - unit(ring[np.roll(order, n)] - self.center)) ** 2)
            for n in range(len(order))
        ]
        order = np.roll(order, int(np.argmin(cost)))

        def at(w):
            lid = curve(*self.arc(a, b, w))[order]
            h = self.surface(lid)
            layers = []
            for u, p in zip((0.25, 0.5, 0.75, 0.91, 1), relax_orbit(xy, lid), strict=True):
                if self.mode == 2:
                    height = (1 - u) * (outer @ chart.front) + u * (h + 0.046)
                    height = np.maximum(height, self.sphere(p) + 0.026 + 0.020 * u)
                else:
                    height = (
                        chart.depth(p)
                        + 0.016
                        - 0.036 * np.sum(((p - self.center) / self.width) ** 2, axis=-1) * u
                    )
                layers.append(chart.lift(p, height + 0.009 * np.sin(np.pi * u)))
            layers.append(chart.lift(lid, h + 0.018))
            return np.asarray(layers)

        rest = at(0)
        shut = at(1)
        ids = shell.add(rest.reshape(-1, 3)).reshape(rest.shape[:2])
        shell.f.extend(grid(np.vstack([rim, ids]), True))
        self.anchors = ids[-1, np.argsort(order)]
        shell.moves[self.key] = [(ids, shut - rest)]
        if self.mode == 2:
            shell.moves[self.name + ".Arc"] = [(ids, at(0.5) - 0.5 * (rest + shut))]

    def lash(self):
        s = np.array([0, 0.09, 0.47, 0.92, 1.0])[:, None, None]

        def at(w):
            a, _ = self.arc(self.upper, self.lower, w)
            close = self.arc(
                station(self.upper, np.linspace(0, 1, 17)), station(self.lower, np.linspace(0, 1, 17)), w
            )[0]
            axis = 0 if not self.vertical else 1
            run = np.argsort(close[:, axis])
            a[:, 1 - axis] = (1 - w) * a[:, 1 - axis] + w * np.interp(
                a[:, axis], close[run, axis], close[run, 1 - axis]
            )
            xy = (
                a[None]
                + s * (self.outer - self.upper)[None] * (1 - 0.61 * w)
                + (0.008 * w * (1 - 2 * s)) * self.direction
            )
            base = self.surface(a) + 0.058
            h = np.maximum(base[None, :], self.chart.depth(xy) + 0.033) + 0.006 * np.sin(np.pi * s[:, :, 0])
            return xy, self.chart.lift(xy, h)

        xy, v = at(0)
        part = ribbon(self.name + ".Lash", self.palette[3], xy, v)
        end = at(1)[1].reshape(-1, 3)
        part.moves[self.key] = end - part.v
        if self.mode == 2:
            part.moves[self.name + ".Arc"] = at(0.5)[1].reshape(-1, 3) - 0.5 * (end + part.v)
        self.parts.append(part)

    def decal(self):
        uv = 0.5 * (self.box[:2] + self.box[2:]) + 0.56 * disk(64) * (self.box[2:] - self.box[:2])
        xy = self.chart.xy(uv)
        # Integrate meridian arc length on the fitted zero set, then contract along it.
        path = self.chart.surface(xy, 0.009)
        span = self.span[1 if self.vertical else 0]
        along = xy[..., 1 if self.vertical else 0] - self.center[1 if self.vertical else 0]
        target = self.center + (xy - self.center) * ([0.026, 1] if self.vertical else [1, 0.026])
        target += self.direction * (0.021 - 0.055 * (along / span) ** 2)[..., None]
        t = np.linspace(0, 1, 13)
        sweep = self.chart.surface(xy[..., None, :] + (target - xy)[..., None, :] * t[:, None], 0.009)
        length = np.cumsum(np.linalg.norm(np.diff(sweep, axis=-2), axis=-1), axis=-1)
        length = np.concatenate([np.zeros_like(length[..., :1]), length], -1)
        half = np.array([np.interp(dist[-1] * 0.5, dist, t) for dist in length.reshape(-1, len(t))]).reshape(
            xy.shape[:2]
        )
        half = self.chart.surface(xy + half[..., None] * (target - xy), 0.009)
        v = path.reshape(-1, 3)
        end = sweep[..., -1, :].reshape(-1, 3)
        tex = (uv - self.box[:2]) / (self.box[2:] - self.box[:2])
        tex[..., 1] = 1 - tex[..., 1]
        self.parts.append(
            Part(
                self.name + ".Decal",
                np.ones(3),
                v,
                grid(np.arange(len(v)).reshape(xy.shape[:2])),
                {self.key: end - v, self.name + ".Arc": half.reshape(-1, 3) - 0.5 * (end + v)},
                self.chart.sdf.sample(v)[1],
                tex.reshape(-1, 2),
                self.atlas,
            )
        )

        axis = 1 if self.vertical else 0
        ink = 1 - axis
        direction = self.direction[ink]
        run = self.upper[:, axis] - self.center[axis]
        shut = self.upper.copy()
        shut[:, axis] = self.center[axis] + run * 1.16
        shut[:, ink] = self.center[ink] + direction * (0.021 - 0.055 * (1.16 * run / span) ** 2)
        line = np.linspace(-1, 1, 3)[:, None, None] * self.direction
        start = self.upper[None] + 0.0015 * line
        endline = shut[None] + line * (0.009 + 0.004 * np.sin(np.linspace(0, np.pi, len(run))))[None, :, None]
        start_v = self.chart.surface(start, 0.016)
        lid = ribbon(self.name + ".Lash", self.palette[3], start, start_v)
        stop_v = self.chart.surface(endline, 0.018)
        lid.moves[self.key] = (stop_v - start_v).reshape(-1, 3)
        lid.moves[self.name + ".Arc"] = (
            self.chart.surface(0.5 * (start + endline), 0.017) - 0.5 * (start_v + stop_v)
        ).reshape(-1, 3)
        self.parts.append(lid)

    def sclera(self):
        x, y = self.span * 0.65
        u = np.linspace(-x, x, 17)
        v = np.linspace(-y, y, 13)

        def edge(x, y):
            p = np.stack(np.broadcast_arrays(x, y), -1) + self.center
            return self.chart.lift(p, self.dish(p))

        patch = coons(edge(u, -y), edge(u, y), edge(-x, v), edge(x, v))
        xy = np.stack([patch @ self.chart.right, patch[..., 2]], -1)
        patch += ((self.dish(xy) - patch @ self.chart.front)[..., None]) * self.chart.front
        self.parts.append(
            Part(
                self.name + ".Sclera",
                self.palette[0],
                patch.reshape(-1, 3),
                grid(np.arange(221).reshape(13, 17)),
            )
        )

    def globe(self):
        center = self.chart.lift(self.center, self.origin)
        n = 32
        circles = circle(n)
        lat = np.linspace(-1.24, 1.24, 21)

        def point(q, h):
            p = self.radius * q + self.center
            relief = 0.009 * np.exp(-np.sum(((p - self.iris) / self.axes) ** 2, axis=-1) * 1.35) * (h > 0)
            return self.chart.lift(p, self.origin + self.radius * h + relief)

        xyz = point(circles[None] * np.cos(lat)[:, None, None], np.sin(lat)[:, None])
        idx = np.arange(len(lat) * n).reshape(-1, n)
        f = grid(idx, True)
        pts = xyz.reshape(-1, 3)
        sq = disk(n)[1:-1, 1:-1].reshape(-1, 2) * np.cos(lat[-1])
        for side in [-1, 1]:
            f = np.vstack([f, cap(pts, idx[0 if side < 0 else -1], side < 0)])
            pts = np.vstack([pts, point(sq, side * np.sqrt(1 - np.sum(sq**2, axis=-1)))])
        self.parts.append(Part(self.name + ".Globe", self.palette[0], pts, f, self.looks(pts, center)))

    def looks(self, v, center):
        result = {}
        for label, delta in [("Left", [1, 0]), ("Right", [-1, 0]), ("Up", [0, 1]), ("Down", [0, -1])]:
            shift = np.array(delta) * self.span * 0.083
            if self.mode == 2:
                axis = np.cross(self.chart.front, self.chart.lift(shift, 0))
                q = center + Rotation.from_rotvec(axis / self.radius).apply(v - center)
            else:
                p = np.column_stack([v @ self.chart.right, v[:, 2]])
                q = v + self.chart.lift(shift, self.dish(p + shift) - self.dish(p))
            result[self.name + ".Look" + label] = q - v
        return result

    def optics(self):
        eye = self.chart.lift(self.center, self.origin)
        angle = self.pupil[2]
        rot = np.array([[np.cos(angle), np.sin(angle)], [-np.sin(angle), np.cos(angle)]])

        def add(label, center, axes, color, h, rotation=None):
            sq = disk(32)
            p = center + ((sq * axes) @ rotation if rotation is not None else sq * axes)
            v = self.chart.lift(p, self.surface(p) + h).reshape(-1, 3)
            self.parts.append(
                Part(
                    self.name + "." + label,
                    color,
                    v,
                    grid(np.arange(len(v)).reshape(sq.shape[:2])),
                    self.looks(v, eye),
                )
            )

        axes = np.minimum(self.axes, self.span * 0.43)
        if self.mode == 2:
            axes = np.minimum(axes, self.radius * 0.56)
        base, dark = self.palette[1:3]
        add("Limbus", self.iris, axes, dark * 0.63, 0.010)
        add("Iris", self.iris, axes * 0.89, base, 0.0115)
        add("Pupil", self.iris, axes * self.pupil[:2] * 0.79, dark * 0.46, 0.013, rot)
        add("Catchlight", self.iris + axes * [-0.34, 0.45], np.full(2, axes.min() * 0.133), np.ones(3), 0.014)

    def build(self, shell, j):
        if self.mode == 0:
            self.decal()
        else:
            self.socket(shell, j)
            if self.mode == 1:
                self.sclera()
            else:
                self.globe()
            self.optics()
            self.lash()
        return self.parts
