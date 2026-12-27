"""Track A: Deterministic PCG64 multi-style procedural VFX layer engine."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Literal, Protocol

import numpy as np

from total_pixel.frames import Frame, FrameSet, ProjectionSpec


def _ease_out_cubic(t: float) -> float:
    u = 1.0 - max(0.0, min(1.0, t))
    return 1.0 - u * u * u


def _ease_in_out(t: float) -> float:
    x = max(0.0, min(1.0, t))
    return x * x * (3.0 - 2.0 * x)


def _sample_ramp(values: np.ndarray, ramp: tuple[tuple[int, int, int], ...]) -> np.ndarray:
    arr = np.asarray(ramp, dtype=np.float32)
    idx = np.clip(values, 0.0, 1.0) * (len(arr) - 1)
    i0 = np.floor(idx).astype(np.int32)
    i1 = np.minimum(i0 + 1, len(arr) - 1)
    frac = (idx - i0)[:, :, None]
    return np.clip(arr[i0] * (1.0 - frac) + arr[i1] * frac, 0.0, 255.0)


@dataclass(frozen=True)
class VFXSpec:
    """Timing, canvas, pivot, and deterministic seed specification for a VFX sequence."""

    width: int
    height: int
    frames: int
    ms: int = 50
    pivot: tuple[int, int] | None = None
    seed: int = 42
    projection: ProjectionSpec | None = None
    hit_frames: tuple[int, ...] = ()
    anticipation_end: int = 0
    peak_frame: int = 0
    dissolve_start: int = 0

    def resolved_pivot(self) -> tuple[int, int]:
        return self.pivot if self.pivot is not None else (self.width // 2, self.height // 2)


class VFXLayer(Protocol):
    """Protocol implemented by deterministic composable VFX layers."""

    def render_frame(
        self,
        frame_idx: int,
        t: float,
        spec: VFXSpec,
        rng: np.random.Generator,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Return (rgba_float32, height_float32, emit_float32, part_id_uint8)."""
        ...


def _empty_buf(spec: VFXSpec) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    h, w = spec.height, spec.width
    return (
        np.zeros((h, w, 4), dtype=np.float32),
        np.zeros((h, w), dtype=np.float32),
        np.zeros((h, w), dtype=np.float32),
        np.zeros((h, w), dtype=np.uint8),
    )


@dataclass(frozen=True)
class SlashArcLayer:
    """Curved crescent/blade smear arc with easing, aspect squash, and multi-band ramp."""

    start_deg: float = -140.0
    end_deg: float = 55.0
    radius: float = 28.0
    thickness: float = 10.0
    aspect_y: float = 0.65
    center_offset: tuple[float, float] = (0.0, 0.0)
    t_start: float = 0.08
    t_end: float = 0.85
    ramp: tuple[tuple[int, int, int], ...] = (
        (64, 18, 96),
        (215, 52, 82),
        (255, 168, 64),
        (255, 252, 224),
    )
    emit_gain: float = 1.0
    part_id: int = 10

    def render_frame(
        self,
        frame_idx: int,
        t: float,
        spec: VFXSpec,
        rng: np.random.Generator,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        rgba, height, emit, pid = _empty_buf(spec)
        if t < self.t_start or t > self.t_end:
            return rgba, height, emit, pid
        u = (t - self.t_start) / max(1e-6, self.t_end - self.t_start)
        cx, cy = spec.resolved_pivot()
        cx += self.center_offset[0]
        cy += self.center_offset[1]

        head_u = _ease_out_cubic(min(1.0, u * 1.45))
        tail_u = _ease_in_out(max(0.0, (u - 0.18) / 0.82))
        if head_u <= tail_u + 1e-4:
            return rgba, height, emit, pid

        yy, xx = np.mgrid[0 : spec.height, 0 : spec.width].astype(np.float32)
        dx = xx - cx
        dy = (yy - cy) / max(0.15, self.aspect_y)
        r = np.sqrt(dx * dx + dy * dy)
        ang = np.degrees(np.arctan2(dy, dx))

        span = self.end_deg - self.start_deg
        # Unwrap angle relative to start_deg along sweep direction
        rel = (ang - self.start_deg) % 360.0
        if span < 0:
            rel = (self.start_deg - ang) % 360.0
            abs_span = -span
        else:
            abs_span = span
        arc_u = rel / max(1e-6, abs_span)

        inside_arc = (arc_u >= tail_u) & (arc_u <= head_u)
        arc_pos = np.clip((arc_u - tail_u) / max(1e-6, head_u - tail_u), 0.0, 1.0)
        fade = max(0.0, 1.0 - max(0.0, (u - 0.55) / 0.45))
        local_thick = self.thickness * np.maximum(0.0, np.sin(np.clip(arc_pos, 0.0, 1.0) * math.pi)) ** 0.65 * (0.45 + 0.55 * arc_pos) * fade

        dist = np.abs(r - self.radius)
        cov = np.where(inside_arc & (local_thick > 0.4), np.clip(1.0 - dist / np.maximum(0.5, local_thick), 0.0, 1.0), 0.0)
        # Boost core brightness near leading edge
        band = np.clip(cov * (0.55 + 0.55 * arc_pos), 0.0, 1.0)
        rgb = _sample_ramp(band, self.ramp)
        alpha = np.where(cov > 0.05, np.clip(cov * 255.0 * 1.4, 0.0, 255.0), 0.0)

        rgba[:, :, :3] = rgb
        rgba[:, :, 3] = alpha
        height = cov * 220.0
        emit = np.clip(band * 255.0 * self.emit_gain, 0.0, 255.0) * (cov > 0.05)
        pid = np.where(cov > 0.05, self.part_id, 0).astype(np.uint8)
        return rgba, height, emit, pid


@dataclass(frozen=True)
class ShockwaveRingLayer:
    """Expanding SDF ellipse/ring with optional radial spikes and perspective squash."""

    r_start: float = 4.0
    r_end: float = 34.0
    thickness_start: float = 8.0
    thickness_end: float = 1.5
    aspect_y: float = 0.45
    spikes: int = 0
    spike_amp: float = 0.25
    center_offset: tuple[float, float] = (0.0, 0.0)
    t_start: float = 0.1
    t_end: float = 0.95
    ramp: tuple[tuple[int, int, int], ...] = (
        (60, 120, 180),
        (132, 232, 255),
        (255, 255, 240),
    )
    emit_gain: float = 0.85
    part_id: int = 11

    def render_frame(
        self,
        frame_idx: int,
        t: float,
        spec: VFXSpec,
        rng: np.random.Generator,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        rgba, height, emit, pid = _empty_buf(spec)
        if t < self.t_start or t > self.t_end:
            return rgba, height, emit, pid
        u = (t - self.t_start) / max(1e-6, self.t_end - self.t_start)
        eu = _ease_out_cubic(u)
        radius = self.r_start + (self.r_end - self.r_start) * eu
        thick = self.thickness_start + (self.thickness_end - self.thickness_start) * u
        fade = 1.0 - max(0.0, (u - 0.5) / 0.5)

        cx, cy = spec.resolved_pivot()
        cx += self.center_offset[0]
        cy += self.center_offset[1]
        yy, xx = np.mgrid[0 : spec.height, 0 : spec.width].astype(np.float32)
        dx = xx - cx
        dy = (yy - cy) / max(0.15, self.aspect_y)
        r = np.sqrt(dx * dx + dy * dy)
        if self.spikes > 0:
            ang = np.arctan2(dy, dx)
            mod = 1.0 + self.spike_amp * np.maximum(0.0, np.cos(ang * self.spikes)) ** 3
            target_r = radius * mod
        else:
            target_r = radius

        dist = np.abs(r - target_r)
        cov = np.clip(1.0 - dist / max(0.75, thick), 0.0, 1.0) * fade
        rgb = _sample_ramp(cov, self.ramp)
        alpha = np.where(cov > 0.08, np.clip(cov * 255.0 * 1.3, 0.0, 255.0), 0.0)
        rgba[:, :, :3] = rgb
        rgba[:, :, 3] = alpha
        height = cov * 160.0
        emit = np.clip(cov * 255.0 * self.emit_gain, 0.0, 255.0) * (cov > 0.08)
        pid = np.where(cov > 0.08, self.part_id, 0).astype(np.uint8)
        return rgba, height, emit, pid


@dataclass(frozen=True)
class MagicCircleLayer:
    """Rotating polygonal/star arcane circle with rune rings and pulsing core."""

    radius: float = 24.0
    sides: int = 6
    aspect_y: float = 0.52
    spin_deg: float = 90.0
    center_offset: tuple[float, float] = (0.0, 0.0)
    t_start: float = 0.0
    t_end: float = 1.0
    ramp: tuple[tuple[int, int, int], ...] = (
        (64, 48, 138),
        (132, 128, 255),
        (232, 248, 255),
    )
    emit_gain: float = 0.9
    part_id: int = 12

    def render_frame(
        self,
        frame_idx: int,
        t: float,
        spec: VFXSpec,
        rng: np.random.Generator,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        rgba, height, emit, pid = _empty_buf(spec)
        if t < self.t_start or t > self.t_end:
            return rgba, height, emit, pid
        u = (t - self.t_start) / max(1e-6, self.t_end - self.t_start)
        env = min(1.0, u / 0.2) * (1.0 - max(0.0, (u - 0.78) / 0.22))
        pulse = 0.8 + 0.2 * math.sin(u * math.pi * 4.0)
        cur_r = self.radius * (0.45 + 0.55 * _ease_out_cubic(min(1.0, u / 0.35)))

        cx, cy = spec.resolved_pivot()
        cx += self.center_offset[0]
        cy += self.center_offset[1]
        yy, xx = np.mgrid[0 : spec.height, 0 : spec.width].astype(np.float32)
        dx = xx - cx
        dy = (yy - cy) / max(0.2, self.aspect_y)
        r = np.sqrt(dx * dx + dy * dy)
        ang = np.arctan2(dy, dx) + math.radians(self.spin_deg * u)

        outer = np.clip(1.0 - np.abs(r - cur_r) / 1.4, 0.0, 1.0)
        inner = np.clip(1.0 - np.abs(r - cur_r * 0.68) / 1.1, 0.0, 1.0)
        # Inscribed star/polygon via cosine radial modulation
        sector = (2.0 * math.pi) / max(3, self.sides)
        local = np.abs(((ang % sector) - 0.5 * sector))
        poly_r = (cur_r * 0.84 * math.cos(sector * 0.5)) / np.maximum(0.25, np.cos(local))
        poly = np.clip(1.0 - np.abs(r - poly_r) / 1.2, 0.0, 1.0)
        ticks = ((np.abs(np.cos(ang * self.sides * 2.0)) > 0.92) & (np.abs(r - cur_r * 0.84) < cur_r * 0.14)).astype(np.float32)
        core = np.clip(1.0 - r / max(2.0, cur_r * 0.28), 0.0, 1.0) * pulse

        cov = np.maximum.reduce([outer, inner, poly, ticks * 0.85, core * 0.9]) * env
        rgb = _sample_ramp(np.clip(cov * 1.1, 0.0, 1.0), self.ramp)
        alpha = np.where(cov > 0.12, np.clip(cov * 255.0 * 1.2, 0.0, 255.0), 0.0)
        rgba[:, :, :3] = rgb
        rgba[:, :, 3] = alpha
        height = cov * 130.0
        emit = np.clip(cov * 255.0 * self.emit_gain, 0.0, 255.0) * (cov > 0.12)
        pid = np.where(cov > 0.12, self.part_id, 0).astype(np.uint8)
        return rgba, height, emit, pid


@dataclass(frozen=True)
class ParticleEmitterLayer:
    """Deterministic ballistic particles (burst / gather / stream / debris) with floor bounce."""

    mode: Literal["burst", "gather", "stream", "debris"] = "burst"
    count: int = 24
    speed_min: float = 16.0
    speed_max: float = 48.0
    gravity: float = 65.0
    drag: float = 1.1
    radius_px: float = 2.0
    streak: float = 0.0
    ground_y: int | None = None
    center_offset: tuple[float, float] = (0.0, 0.0)
    t_start: float = 0.05
    t_end: float = 1.0
    ramp: tuple[tuple[int, int, int], ...] = (
        (168, 48, 36),
        (255, 168, 48),
        (255, 250, 212),
    )
    emit_gain: float = 1.0
    part_id: int = 13

    def _spawn_params(self, spec: VFXSpec, seed_offset: int) -> dict[str, np.ndarray]:
        rng = np.random.Generator(np.random.PCG64(spec.seed * 1009 + seed_offset))
        angles = rng.uniform(0.0, 2.0 * math.pi, self.count)
        if self.mode == "stream":
            angles = rng.uniform(-math.pi * 0.72, -math.pi * 0.28, self.count)
        elif self.mode == "debris":
            angles = rng.uniform(-math.pi * 0.9, -math.pi * 0.1, self.count)
        speeds = rng.uniform(self.speed_min, self.speed_max, self.count)
        lifetimes = rng.uniform(0.35, 0.95, self.count)
        delays = rng.uniform(0.0, 0.45, self.count) if self.mode == "stream" else rng.uniform(0.0, 0.08, self.count)
        radii = rng.uniform(max(0.8, self.radius_px * 0.55), max(1.1, self.radius_px * 1.25), self.count)
        return {"ang": angles, "spd": speeds, "life": lifetimes, "delay": delays, "rad": radii}

    def render_frame(
        self,
        frame_idx: int,
        t: float,
        spec: VFXSpec,
        rng: np.random.Generator,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        rgba, height, emit, pid = _empty_buf(spec)
        if t < self.t_start or t > self.t_end:
            return rgba, height, emit, pid
        # Use stable emitter seed derived from spec.seed + part_id so particle trajectories are frame-coherent
        params = self._spawn_params(spec, self.part_id * 37)
        cx, cy = spec.resolved_pivot()
        cx += self.center_offset[0]
        cy += self.center_offset[1]
        yy, xx = np.mgrid[0 : spec.height, 0 : spec.width].astype(np.float32)

        best_cov = np.zeros((spec.height, spec.width), dtype=np.float32)
        best_heat = np.zeros((spec.height, spec.width), dtype=np.float32)

        local_t = (t - self.t_start) / max(1e-6, self.t_end - self.t_start)
        gy = float(self.ground_y) if self.ground_y is not None else float(spec.height + 100)

        for i in range(self.count):
            age = local_t - float(params["delay"][i])
            life = float(params["life"][i])
            if age < 0.0 or age > life:
                continue
            p = age / life
            ang = float(params["ang"][i])
            spd = float(params["spd"][i])
            vx0 = math.cos(ang) * spd
            vy0 = math.sin(ang) * spd

            if self.mode == "gather":
                dist = spd * 0.55 * (1.0 - _ease_in_out(p))
                px = cx + math.cos(ang) * dist
                py = cy + math.sin(ang) * dist
                vx = -math.cos(ang) * spd
                vy = -math.sin(ang) * spd
            else:
                eff_t = (1.0 - math.exp(-self.drag * age)) / max(1e-3, self.drag)
                px = cx + vx0 * eff_t
                py = cy + vy0 * eff_t + 0.5 * self.gravity * age * age
                if py > gy:
                    over = py - gy
                    py = gy - over * 0.42
                vx = vx0 * math.exp(-self.drag * age)
                vy = vy0 * math.exp(-self.drag * age) + self.gravity * age

            rad = float(params["rad"][i]) * (1.0 - 0.55 * p)
            dx = xx - px
            dy = yy - py
            if self.streak > 0.0:
                vmag = max(1e-3, math.sqrt(vx * vx + vy * vy))
                ux, uy = vx / vmag, vy / vmag
                slen = self.streak * (0.4 + 0.6 * (1.0 - p))
                along = dx * ux + dy * uy
                perp = -dx * uy + dy * ux
                clamped = np.clip(along, -slen, 0.0)
                d = np.sqrt((along - clamped) ** 2 + perp * perp)
            else:
                d = np.sqrt(dx * dx + dy * dy)

            cov = np.clip(1.0 - d / max(0.7, rad), 0.0, 1.0) * (1.0 - p * 0.65)
            heat = np.full_like(cov, 1.0 - 0.75 * p)
            better = cov > best_cov
            best_cov = np.where(better, cov, best_cov)
            best_heat = np.where(better, heat, best_heat)

        rgb = _sample_ramp(best_heat, self.ramp)
        alpha = np.where(best_cov > 0.12, np.clip(best_cov * 255.0 * 1.4, 0.0, 255.0), 0.0)
        rgba[:, :, :3] = rgb
        rgba[:, :, 3] = alpha
        height = best_cov * 200.0
        emit = np.clip(best_cov * best_heat * 255.0 * self.emit_gain, 0.0, 255.0) * (best_cov > 0.12)
        pid = np.where(best_cov > 0.12, self.part_id, 0).astype(np.uint8)
        return rgba, height, emit, pid


@dataclass(frozen=True)
class NoisePlumeLayer:
    """Deterministic multi-octave fBm plume for fire, smoke, water pillars, and plasma."""

    shape: Literal["radial", "pillar", "cone"] = "radial"
    scale: float = 10.0
    advect_xy: tuple[float, float] = (0.0, -2.5)
    radius: float = 20.0
    plume_height: float = 34.0
    center_offset: tuple[float, float] = (0.0, 0.0)
    t_start: float = 0.0
    t_end: float = 1.0
    ramp: tuple[tuple[int, int, int], ...] = (
        (46, 20, 24),
        (182, 48, 32),
        (255, 148, 42),
        (255, 248, 196),
    )
    emit_gain: float = 0.9
    part_id: int = 14

    def _fbm(self, xx: np.ndarray, yy: np.ndarray, seed: int) -> np.ndarray:
        rng = np.random.Generator(np.random.PCG64(seed))
        grid = rng.random((16, 16), dtype=np.float32)
        acc = np.zeros_like(xx, dtype=np.float32)
        amp = 0.55
        freq = 1.0
        for _ in range(3):
            sx = (xx * freq) / max(1.0, self.scale)
            sy = (yy * freq) / max(1.0, self.scale)
            ix0 = np.floor(sx).astype(np.int32) % 16
            iy0 = np.floor(sy).astype(np.int32) % 16
            ix1 = (ix0 + 1) % 16
            iy1 = (iy0 + 1) % 16
            tx = sx - np.floor(sx)
            ty = sy - np.floor(sy)
            tx = tx * tx * (3.0 - 2.0 * tx)
            ty = ty * ty * (3.0 - 2.0 * ty)
            val = (
                grid[iy0, ix0] * (1 - tx) * (1 - ty)
                + grid[iy0, ix1] * tx * (1 - ty)
                + grid[iy1, ix0] * (1 - tx) * ty
                + grid[iy1, ix1] * tx * ty
            )
            acc += amp * val
            amp *= 0.5
            freq *= 2.0
        return acc

    def render_frame(
        self,
        frame_idx: int,
        t: float,
        spec: VFXSpec,
        rng: np.random.Generator,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        rgba, height, emit, pid = _empty_buf(spec)
        if t < self.t_start or t > self.t_end:
            return rgba, height, emit, pid
        u = (t - self.t_start) / max(1e-6, self.t_end - self.t_start)
        env_t = min(1.0, u / 0.22) * (1.0 - max(0.0, (u - 0.58) / 0.42))

        cx, cy = spec.resolved_pivot()
        cx += self.center_offset[0]
        cy += self.center_offset[1]
        yy, xx = np.mgrid[0 : spec.height, 0 : spec.width].astype(np.float32)
        dx = xx - cx
        dy = yy - cy

        if self.shape == "radial":
            cur_r = self.radius * (0.4 + 0.8 * _ease_out_cubic(u))
            falloff = np.clip(1.0 - np.sqrt(dx * dx + dy * dy) / max(1.0, cur_r), 0.0, 1.0)
        elif self.shape == "pillar":
            ny = -dy / max(1.0, self.plume_height)  # 0 at base, 1 at top
            in_y = np.where((ny >= -0.05) & (ny <= 1.0), 1.0 - np.abs(ny - 0.45) * 0.85, 0.0)
            falloff = np.clip(in_y * (1.0 - np.abs(dx) / np.maximum(1.0, self.radius * (1.0 - 0.35 * np.clip(ny, 0.0, 1.0)))), 0.0, 1.0)
        else:  # cone
            ny = -dy / max(1.0, self.plume_height)
            half_w = self.radius * (0.25 + 0.85 * np.clip(ny, 0.0, 1.0))
            in_y = np.where((ny >= 0.0) & (ny <= 1.0), 1.0 - ny * 0.65, 0.0)
            falloff = np.clip(in_y * (1.0 - np.abs(dx) / np.maximum(1.0, half_w)), 0.0, 1.0)

        n = self._fbm(xx - self.advect_xy[0] * u * 12.0, yy - self.advect_xy[1] * u * 12.0, spec.seed * 31 + self.part_id)
        density = np.clip((falloff * (0.62 + 0.88 * n) - 0.22) * 1.65 * env_t, 0.0, 1.0)
        rgb = _sample_ramp(density, self.ramp)
        alpha = np.where(density > 0.08, np.clip(density * 255.0 * 1.35, 0.0, 255.0), 0.0)
        rgba[:, :, :3] = rgb
        rgba[:, :, 3] = alpha
        height = density * 210.0
        emit = np.clip((density ** 1.2) * 255.0 * self.emit_gain, 0.0, 255.0) * (density > 0.08)
        pid = np.where(density > 0.08, self.part_id, 0).astype(np.uint8)
        return rgba, height, emit, pid


@dataclass(frozen=True)
class LightningBoltLayer:
    """Deterministic midpoint-displacement fractal lightning bolt with optional branches."""

    start: tuple[float, float] | None = None
    end: tuple[float, float] | None = None
    segments: int = 12
    jitter: float = 8.0
    thickness: float = 2.0
    forks: int = 2
    t_start: float = 0.08
    t_end: float = 0.72
    reseed_every: int = 2
    ramp: tuple[tuple[int, int, int], ...] = (
        (60, 108, 224),
        (132, 224, 255),
        (255, 255, 255),
    )
    emit_gain: float = 1.0
    part_id: int = 15

    def _polyline_dist(
        self,
        xx: np.ndarray,
        yy: np.ndarray,
        pts: list[tuple[float, float]],
    ) -> np.ndarray:
        best = np.full(xx.shape, 1e6, dtype=np.float32)
        for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
            vx, vy = x1 - x0, y1 - y0
            l2 = max(1e-6, vx * vx + vy * vy)
            u = np.clip(((xx - x0) * vx + (yy - y0) * vy) / l2, 0.0, 1.0)
            px = x0 + u * vx
            py = y0 + u * vy
            d = np.sqrt((xx - px) ** 2 + (yy - py) ** 2)
            best = np.minimum(best, d)
        return best

    def _displace(
        self,
        p0: tuple[float, float],
        p1: tuple[float, float],
        rng: np.random.Generator,
        jitter: float,
    ) -> list[tuple[float, float]]:
        pts = [p0, p1]
        cur_j = jitter
        while len(pts) - 1 < self.segments:
            nxt: list[tuple[float, float]] = [pts[0]]
            for a, b in zip(pts[:-1], pts[1:]):
                mx = 0.5 * (a[0] + b[0])
                my = 0.5 * (a[1] + b[1])
                dx, dy = b[0] - a[0], b[1] - a[1]
                ln = max(1e-3, math.sqrt(dx * dx + dy * dy))
                nx, ny = -dy / ln, dx / ln
                off = float(rng.uniform(-cur_j, cur_j))
                nxt.append((mx + nx * off, my + ny * off))
                nxt.append(b)
            pts = nxt
            cur_j *= 0.55
        return pts

    def render_frame(
        self,
        frame_idx: int,
        t: float,
        spec: VFXSpec,
        rng: np.random.Generator,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        rgba, height, emit, pid = _empty_buf(spec)
        if t < self.t_start or t > self.t_end:
            return rgba, height, emit, pid
        step_seed = spec.seed * 733 + self.part_id * 19 + (frame_idx // max(1, self.reseed_every))
        lrng = np.random.Generator(np.random.PCG64(step_seed))
        p0 = self.start if self.start is not None else (spec.width * 0.5, 4.0)
        p1 = self.end if self.end is not None else (spec.width * 0.5, spec.height - 6.0)
        main_pts = self._displace(p0, p1, lrng, self.jitter)

        yy, xx = np.mgrid[0 : spec.height, 0 : spec.width].astype(np.float32)
        d_main = self._polyline_dist(xx, yy, main_pts)
        cov = np.clip(1.0 - d_main / max(0.8, self.thickness * 1.45), 0.0, 1.0)
        core = np.clip(1.0 - d_main / max(0.5, self.thickness * 0.65), 0.0, 1.0)

        for _ in range(self.forks):
            anchor = main_pts[int(lrng.integers(1, max(2, len(main_pts) - 2)))]
            end_x = anchor[0] + float(lrng.uniform(-14.0, 14.0))
            end_y = anchor[1] + float(lrng.uniform(6.0, 18.0))
            fork_pts = self._displace(anchor, (end_x, end_y), lrng, self.jitter * 0.55)
            d_f = self._polyline_dist(xx, yy, fork_pts)
            cov = np.maximum(cov, np.clip(1.0 - d_f / max(0.7, self.thickness * 0.9), 0.0, 1.0) * 0.85)

        u = (t - self.t_start) / max(1e-6, self.t_end - self.t_start)
        fade = 1.0 - max(0.0, (u - 0.65) / 0.35)
        band = np.clip((0.55 * cov + 0.65 * core) * fade, 0.0, 1.0)
        rgb = _sample_ramp(band, self.ramp)
        alpha = np.where(cov * fade > 0.12, np.clip(cov * fade * 255.0 * 1.4, 0.0, 255.0), 0.0)
        rgba[:, :, :3] = rgb
        rgba[:, :, 3] = alpha
        height = cov * 190.0 * fade
        emit = np.clip(band * 255.0 * self.emit_gain, 0.0, 255.0) * (cov * fade > 0.12)
        pid = np.where(cov * fade > 0.12, self.part_id, 0).astype(np.uint8)
        return rgba, height, emit, pid


@dataclass(frozen=True)
class HitFlashLayer:
    """Crisp 1-2 frame star/diamond impact flash with chromatic core."""

    flash_frames: tuple[int, ...] = (2,)
    radius: float = 20.0
    points: int = 4
    center_offset: tuple[float, float] = (0.0, 0.0)
    ramp: tuple[tuple[int, int, int], ...] = (
        (255, 118, 92),
        (255, 224, 128),
        (255, 255, 255),
    )
    emit_gain: float = 1.0
    part_id: int = 16

    def render_frame(
        self,
        frame_idx: int,
        t: float,
        spec: VFXSpec,
        rng: np.random.Generator,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        rgba, height, emit, pid = _empty_buf(spec)
        if frame_idx not in self.flash_frames:
            return rgba, height, emit, pid
        cx, cy = spec.resolved_pivot()
        cx += self.center_offset[0]
        cy += self.center_offset[1]
        yy, xx = np.mgrid[0 : spec.height, 0 : spec.width].astype(np.float32)
        dx = xx - cx
        dy = yy - cy
        r = np.sqrt(dx * dx + dy * dy)
        ang = np.arctan2(dy, dx)
        star_r = self.radius * (0.14 + 0.86 * np.abs(np.cos(ang * (self.points * 0.5))) ** 14)
        cov = np.clip(1.0 - r / np.maximum(0.8, star_r), 0.0, 1.0)
        rgb = _sample_ramp(cov, self.ramp)
        alpha = np.where(cov > 0.1, np.clip(cov * 255.0 * 1.5, 0.0, 255.0), 0.0)
        rgba[:, :, :3] = rgb
        rgba[:, :, 3] = alpha
        height = cov * 255.0
        emit = np.clip(cov * 255.0 * self.emit_gain, 0.0, 255.0) * (cov > 0.1)
        pid = np.where(cov > 0.1, self.part_id, 0).astype(np.uint8)
        return rgba, height, emit, pid


def compose_vfx_frameset(
    spec: VFXSpec,
    layers: list[VFXLayer],
    tags: dict[str, tuple[int, int]] | None = None,
) -> FrameSet:
    """Compose deterministic procedural VFX layers into a synchronized canonical FrameSet."""
    if spec.frames <= 0:
        raise ValueError(f"VFXSpec.frames must be > 0, got {spec.frames}")
    frames: list[Frame] = []
    pv = spec.resolved_pivot()
    for fi in range(spec.frames):
        t = fi / max(1, spec.frames - 1) if spec.frames > 1 else 0.5
        acc_rgb = np.zeros((spec.height, spec.width, 3), dtype=np.float32)
        acc_a = np.zeros((spec.height, spec.width), dtype=np.float32)
        acc_h = np.zeros((spec.height, spec.width), dtype=np.float32)
        acc_e = np.zeros((spec.height, spec.width), dtype=np.float32)
        acc_pid = np.zeros((spec.height, spec.width), dtype=np.uint8)

        for li, layer in enumerate(layers):
            lrng = np.random.Generator(np.random.PCG64(spec.seed * 997 + fi * 131 + li * 17))
            l_rgba, l_h, l_e, l_pid = layer.render_frame(fi, t, spec, lrng)
            la = np.clip(l_rgba[:, :, 3] / 255.0, 0.0, 1.0)
            out_a = la + acc_a * (1.0 - la)
            safe_a = np.maximum(1e-6, out_a)
            acc_rgb = (l_rgba[:, :, :3] * la[:, :, None] + acc_rgb * acc_a[:, :, None] * (1.0 - la[:, :, None])) / safe_a[:, :, None]
            acc_a = out_a
            acc_h = np.maximum(acc_h, l_h)
            acc_e = np.maximum(acc_e, l_e)
            acc_pid = np.where(la > 0.25, l_pid, acc_pid)

        base = np.concatenate(
            [
                np.clip(np.round(acc_rgb), 0, 255),
                np.clip(np.round(acc_a * 255.0), 0, 255)[:, :, None],
            ],
            axis=-1,
        ).astype(np.uint8)
        meta: dict[str, Any] = {
            "is_hit_frame": fi in spec.hit_frames,
            "phase": (
                "anticipation"
                if fi < spec.anticipation_end
                else "dissolve"
                if (spec.dissolve_start > 0 and fi >= spec.dissolve_start)
                else "peak"
                if fi == spec.peak_frame
                else "active"
            ),
        }
        frames.append(
            Frame(
                base=base,
                height=np.clip(np.round(acc_h), 0, 255).astype(np.uint8),
                part_id=acc_pid,
                emit=np.clip(np.round(acc_e), 0, 255).astype(np.uint8),
                ms=spec.ms,
                pivot=pv,
                meta=meta,
            )
        )

    return FrameSet(
        frames=frames,
        width=spec.width,
        height=spec.height,
        pivot=pv,
        tags=dict(tags) if tags else {"vfx": (0, spec.frames - 1)},
        projection=spec.projection,
    )
