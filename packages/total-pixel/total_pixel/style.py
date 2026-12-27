"""Vectorized pixel-art style grammar engine (palette ramps, Bayer dither, protected outlines)."""

from __future__ import annotations

import colorsys
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from total_pixel.frames import Frame, FrameSet

BAYER_2 = np.array([[0, 2], [3, 1]], dtype=np.float32) / 4.0 - 0.5
BAYER_4 = (
    np.array(
        [
            [0, 8, 2, 10],
            [12, 4, 14, 6],
            [3, 11, 1, 9],
            [15, 7, 13, 5],
        ],
        dtype=np.float32,
    )
    / 16.0
    - 0.5
)
BAYER_8 = (
    np.array(
        [
            [0, 32, 8, 40, 2, 34, 10, 42],
            [48, 16, 56, 24, 50, 18, 58, 26],
            [12, 44, 4, 36, 14, 46, 6, 38],
            [60, 28, 52, 20, 62, 30, 54, 22],
            [3, 35, 11, 43, 1, 33, 9, 41],
            [51, 19, 59, 27, 49, 17, 57, 25],
            [15, 47, 7, 39, 13, 45, 5, 37],
            [63, 31, 55, 23, 61, 29, 53, 21],
        ],
        dtype=np.float32,
    )
    / 64.0
    - 0.5
)

_BAYER_MAP: dict[str, np.ndarray] = {
    "bayer2": BAYER_2,
    "bayer4": BAYER_4,
    "bayer8": BAYER_8,
}

_ERROR_DIFFUSION_NAMES = frozenset(
    {
        "floyd",
        "floyd_steinberg",
        "floyd-steinberg",
        "atkinson",
        "jarvis",
        "stucki",
        "burkes",
        "sierra",
        "error_diffusion",
        "error-diffusion",
    }
)


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    s = value.strip().lstrip("#")
    if len(s) != 6:
        raise ValueError(f"invalid hex color: {value!r}")
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _shift_hsv(rgb: tuple[int, int, int], hue_deg: float, sat_delta: float, val_target: float) -> tuple[int, int, int]:
    r, g, b = (c / 255.0 for c in rgb)
    h, s, _ = colorsys.rgb_to_hsv(r, g, b)
    h = (h + hue_deg / 360.0) % 1.0
    s = float(np.clip(s + sat_delta, 0.0, 1.0))
    v = float(np.clip(val_target, 0.02, 1.0))
    nr, ng, nb = colorsys.hsv_to_rgb(h, s, v)
    return (int(round(nr * 255)), int(round(ng * 255)), int(round(nb * 255)))


@dataclass(frozen=True)
class OutlineSpec:
    """Outline generation rule applied strictly after body dither/palette quantization."""

    mode: Literal["lineless", "black", "fixed_color", "tinted", "selective"] = "selective"
    color: tuple[int, int, int] = (20, 18, 28)
    tint_factor: float = 0.38
    connectivity: Literal[4, 8] = 4
    placement: Literal["outside", "inside"] = "outside"
    inner_part_edges: bool = False
    inner_part_factor: float = 0.55

    def __post_init__(self) -> None:
        if self.mode not in ("lineless", "black", "fixed_color", "tinted", "selective"):
            raise ValueError(f"invalid outline mode: {self.mode!r}")
        if self.connectivity not in (4, 8):
            raise ValueError(f"outline connectivity must be 4 or 8, got {self.connectivity}")
        if self.placement not in ("outside", "inside"):
            raise ValueError(f"outline placement must be 'outside' or 'inside', got {self.placement!r}")


@dataclass(frozen=True)
class PaletteSpec:
    """Discrete palette with perceptual quantization and hue-shifted ramp generator."""

    colors: tuple[tuple[int, int, int], ...]
    max_colors: int = 32

    def __post_init__(self) -> None:
        if not self.colors:
            raise ValueError("PaletteSpec requires at least one color")
        if self.max_colors < 1:
            raise ValueError(f"max_colors must be >= 1, got {self.max_colors}")

    @classmethod
    def from_hex(cls, hex_colors: list[str] | tuple[str, ...], max_colors: int | None = None) -> PaletteSpec:
        rgb = tuple(_hex_to_rgb(c) for c in hex_colors)
        cap = max_colors if max_colors is not None else max(1, len(rgb))
        return cls(colors=rgb, max_colors=cap)

    @staticmethod
    def build_hue_shifted_ramp(
        base_hex: str,
        steps: int = 5,
        shadow_hue_shift: float = -22.0,
        highlight_hue_shift: float = 16.0,
        shadow_sat_boost: float = 0.12,
        highlight_sat_drop: float = 0.18,
    ) -> list[tuple[int, int, int]]:
        """Generate a warm-light / cool-shadow hue-shifted RGB ramp."""
        if steps < 2:
            return [_hex_to_rgb(base_hex)]
        base = _hex_to_rgb(base_hex)
        _, _, base_v = colorsys.rgb_to_hsv(*(c / 255.0 for c in base))
        min_v = max(0.08, base_v * 0.28)
        max_v = min(0.98, max(base_v + 0.28, base_v * 1.45))
        ramp: list[tuple[int, int, int]] = []
        mid = (steps - 1) / 2.0
        for i in range(steps):
            t = (i - mid) / mid  # -1..+1
            if t < 0:
                hue_shift = shadow_hue_shift * (-t)
                sat_delta = shadow_sat_boost * (-t)
                val = base_v + (min_v - base_v) * (-t)
            else:
                hue_shift = highlight_hue_shift * t
                sat_delta = -highlight_sat_drop * t
                val = base_v + (max_v - base_v) * t
            ramp.append(_shift_hsv(base, hue_shift, sat_delta, val))
        return ramp

    def array_float(self) -> np.ndarray:
        return np.asarray(self.colors, dtype=np.float32)


@dataclass(frozen=True)
class DitherSpec:
    """Ordered Bayer dither specification. Error-diffusion modes are disallowed for animation stability."""

    mode: Literal["none", "bayer2", "bayer4", "bayer8"] = "bayer4"
    strength: float = 0.25

    def __post_init__(self) -> None:
        key = self.mode.lower().strip()
        if key in _ERROR_DIFFUSION_NAMES:
            raise ValueError(
                f"error-diffusion dithering ({self.mode!r}) is forbidden in total-pixel because it boils across animation frames; use 'none', 'bayer2', 'bayer4', or 'bayer8'."
            )
        if key not in ("none", "bayer2", "bayer4", "bayer8"):
            raise ValueError(f"invalid dither mode: {self.mode!r}")


@dataclass(frozen=True)
class PixelStyleSpec:
    """Complete style grammar applied to a canonical FrameSet."""

    name: str
    outline: OutlineSpec = field(default_factory=OutlineSpec)
    palette: PaletteSpec | None = None
    dither: DitherSpec = field(default_factory=DitherSpec)
    alpha_threshold: int = 128
    de_stray: bool = False
    edge_bleed: bool = True


def _merge_ramps(*ramps: list[tuple[int, int, int]]) -> tuple[tuple[int, int, int], ...]:
    seen: dict[tuple[int, int, int], None] = {}
    for ramp in ramps:
        for c in ramp:
            seen[c] = None
    return tuple(seen.keys())


STYLE_PRESETS: dict[str, PixelStyleSpec] = {
    "crosscode_16bit": PixelStyleSpec(
        name="crosscode_16bit",
        outline=OutlineSpec(
            mode="selective",
            color=(32, 34, 52),
            tint_factor=0.45,
            connectivity=4,
            placement="outside",
            inner_part_edges=True,
            inner_part_factor=0.65,
        ),
        palette=PaletteSpec(
            colors=_merge_ramps(
                PaletteSpec.build_hue_shifted_ramp("#5c9ca6", 5, -18.0, 14.0),
                PaletteSpec.build_hue_shifted_ramp("#e0985c", 4, -20.0, 12.0),
                PaletteSpec.build_hue_shifted_ramp("#5b8d69", 4, -18.0, 16.0),
                PaletteSpec.build_hue_shifted_ramp("#8c9699", 4, -12.0, 10.0),
                PaletteSpec.build_hue_shifted_ramp("#c85a5c", 3, -20.0, 15.0),
                [(32, 34, 52), (242, 240, 218), (112, 232, 214), (255, 234, 158)],
            ),
            max_colors=32,
        ),
        dither=DitherSpec(mode="bayer2", strength=0.14),
        alpha_threshold=128,
        de_stray=True,
        edge_bleed=True,
    ),
    "maplestory_sd": PixelStyleSpec(
        name="maplestory_sd",
        outline=OutlineSpec(
            mode="tinted",
            color=(36, 24, 38),
            tint_factor=0.34,
            connectivity=4,
            placement="outside",
            inner_part_edges=True,
            inner_part_factor=0.58,
        ),
        palette=PaletteSpec(
            colors=_merge_ramps(
                PaletteSpec.build_hue_shifted_ramp("#f2c29d", 4, -18.0, 10.0),
                PaletteSpec.build_hue_shifted_ramp("#4d8be6", 5, -24.0, 18.0),
                PaletteSpec.build_hue_shifted_ramp("#f06c9b", 4, -18.0, 14.0),
                PaletteSpec.build_hue_shifted_ramp("#f5c242", 4, -20.0, 16.0),
                PaletteSpec.build_hue_shifted_ramp("#58c47d", 4, -18.0, 16.0),
                PaletteSpec.build_hue_shifted_ramp("#8f94a8", 4, -14.0, 10.0),
                [(36, 24, 38), (255, 250, 242), (110, 240, 255), (255, 212, 92)],
            ),
            max_colors=48,
        ),
        dither=DitherSpec(mode="bayer4", strength=0.16),
        alpha_threshold=120,
        de_stray=False,
        edge_bleed=True,
    ),
    "dnf_action": PixelStyleSpec(
        name="dnf_action",
        outline=OutlineSpec(
            mode="black",
            color=(16, 12, 22),
            tint_factor=0.25,
            connectivity=4,
            placement="outside",
            inner_part_edges=True,
            inner_part_factor=0.45,
        ),
        palette=PaletteSpec(
            colors=_merge_ramps(
                PaletteSpec.build_hue_shifted_ramp("#d93c32", 6, -24.0, 18.0),
                PaletteSpec.build_hue_shifted_ramp("#ff9b2e", 5, -18.0, 20.0),
                PaletteSpec.build_hue_shifted_ramp("#3a66c9", 5, -24.0, 16.0),
                PaletteSpec.build_hue_shifted_ramp("#a6b0cc", 5, -16.0, 14.0),
                PaletteSpec.build_hue_shifted_ramp("#7c4dcc", 5, -20.0, 18.0),
                PaletteSpec.build_hue_shifted_ramp("#f0c09a", 4, -18.0, 10.0),
                [(16, 12, 22), (255, 252, 232), (255, 118, 208), (120, 228, 255)],
            ),
            max_colors=64,
        ),
        dither=DitherSpec(mode="bayer4", strength=0.22),
        alpha_threshold=112,
        de_stray=False,
        edge_bleed=True,
    ),
    "octopath_hd2d": PixelStyleSpec(
        name="octopath_hd2d",
        outline=OutlineSpec(
            mode="selective",
            color=(26, 20, 24),
            tint_factor=0.38,
            connectivity=4,
            placement="outside",
            inner_part_edges=False,
        ),
        palette=PaletteSpec(
            colors=_merge_ramps(
                PaletteSpec.build_hue_shifted_ramp("#a8643a", 5, -24.0, 16.0),
                PaletteSpec.build_hue_shifted_ramp("#526b82", 5, -22.0, 14.0),
                PaletteSpec.build_hue_shifted_ramp("#6b7a4a", 5, -20.0, 16.0),
                PaletteSpec.build_hue_shifted_ramp("#c2a26b", 5, -22.0, 18.0),
                PaletteSpec.build_hue_shifted_ramp("#8c3832", 4, -22.0, 14.0),
                PaletteSpec.build_hue_shifted_ramp("#b8b2a6", 4, -14.0, 10.0),
                [(26, 20, 24), (250, 232, 186), (255, 166, 74), (144, 212, 248)],
            ),
            max_colors=48,
        ),
        dither=DitherSpec(mode="bayer4", strength=0.28),
        alpha_threshold=128,
        de_stray=True,
        edge_bleed=True,
    ),
    "celeste_crisp": PixelStyleSpec(
        name="celeste_crisp",
        outline=OutlineSpec(
            mode="fixed_color",
            color=(22, 16, 36),
            tint_factor=0.30,
            connectivity=4,
            placement="outside",
            inner_part_edges=False,
        ),
        palette=PaletteSpec(
            colors=_merge_ramps(
                PaletteSpec.build_hue_shifted_ramp("#e84a5f", 3, -24.0, 16.0),
                PaletteSpec.build_hue_shifted_ramp("#41a6b8", 3, -22.0, 14.0),
                PaletteSpec.build_hue_shifted_ramp("#6f5b9e", 3, -20.0, 16.0),
                PaletteSpec.build_hue_shifted_ramp("#d9e4ee", 3, -16.0, 10.0),
                [(22, 16, 36), (255, 242, 180), (96, 255, 224)],
            ),
            max_colors=24,
        ),
        dither=DitherSpec(mode="none", strength=0.0),
        alpha_threshold=128,
        de_stray=True,
        edge_bleed=True,
    ),
    "metal_slug_shaded": PixelStyleSpec(
        name="metal_slug_shaded",
        outline=OutlineSpec(
            mode="tinted",
            color=(24, 22, 20),
            tint_factor=0.36,
            connectivity=8,
            placement="outside",
            inner_part_edges=True,
            inner_part_factor=0.50,
        ),
        palette=PaletteSpec(
            colors=_merge_ramps(
                PaletteSpec.build_hue_shifted_ramp("#7d8768", 6, -24.0, 16.0),
                PaletteSpec.build_hue_shifted_ramp("#a68c64", 5, -22.0, 14.0),
                PaletteSpec.build_hue_shifted_ramp("#c7622c", 5, -22.0, 20.0),
                PaletteSpec.build_hue_shifted_ramp("#6b747d", 5, -18.0, 12.0),
                PaletteSpec.build_hue_shifted_ramp("#d9b44a", 4, -18.0, 16.0),
                [(24, 22, 20), (255, 248, 210), (255, 198, 72), (186, 60, 42)],
            ),
            max_colors=64,
        ),
        dither=DitherSpec(mode="bayer8", strength=0.28),
        alpha_threshold=120,
        de_stray=False,
        edge_bleed=True,
    ),
}


def _shift_mask(mask: np.ndarray, dy: int, dx: int) -> np.ndarray:
    h, w = mask.shape
    out = np.zeros_like(mask, dtype=bool)
    sy0 = max(0, -dy)
    sy1 = min(h, h - dy)
    sx0 = max(0, -dx)
    sx1 = min(w, w - dx)
    if sy1 > sy0 and sx1 > sx0:
        out[sy0 + dy : sy1 + dy, sx0 + dx : sx1 + dx] = mask[sy0:sy1, sx0:sx1]
    return out


def _shift_array(arr: np.ndarray, dy: int, dx: int) -> np.ndarray:
    h, w = arr.shape[:2]
    out = np.zeros_like(arr)
    sy0 = max(0, -dy)
    sy1 = min(h, h - dy)
    sx0 = max(0, -dx)
    sx1 = min(w, w - dx)
    if sy1 > sy0 and sx1 > sx0:
        out[sy0 + dy : sy1 + dy, sx0 + dx : sx1 + dx] = arr[sy0:sy1, sx0:sx1]
    return out


def apply_edge_bleed(rgba: np.ndarray, passes: int = 4) -> np.ndarray:
    """Vectorized 4-neighbor RGB dilation into alpha==0 pixels while keeping alpha==0."""
    out = rgba.copy()
    filled = out[:, :, 3] > 0
    rgb = out[:, :, :3].astype(np.float32)

    for _ in range(max(0, passes)):
        if filled.all() or not filled.any():
            break
        acc = np.zeros_like(rgb)
        cnt = np.zeros(filled.shape, dtype=np.float32)
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            n_fill = _shift_mask(filled, dy, dx)
            n_rgb = _shift_array(rgb, dy, dx)
            acc += n_rgb * n_fill[:, :, None]
            cnt += n_fill
        frontier = (~filled) & (cnt > 0)
        if not frontier.any():
            break
        rgb[frontier] = np.round(acc[frontier] / cnt[frontier, None])
        filled[frontier] = True

    empty = out[:, :, 3] == 0
    out[empty, :3] = np.clip(rgb[empty], 0, 255).astype(np.uint8)
    return out


def _quantize_palette(rgb: np.ndarray, palette: PaletteSpec, mask: np.ndarray) -> np.ndarray:
    """Vectorized perceptual RGB nearest-neighbor quantization (2*dR^2 + 4*dG^2 + 3*dB^2)."""
    if not mask.any():
        return rgb
    pal = palette.array_float()  # (K, 3)
    pts = rgb[mask].astype(np.float32)  # (N, 3)
    # Chunked to avoid excessive peak memory on large sheets while staying fully vectorized
    out_pts = np.empty_like(pts, dtype=np.uint8)
    chunk = 16384
    weights = np.array([2.0, 4.0, 3.0], dtype=np.float32)
    for start in range(0, pts.shape[0], chunk):
        sub = pts[start : start + chunk]
        diff = sub[:, None, :] - pal[None, :, :]
        dist = np.sum(diff * diff * weights[None, None, :], axis=2)
        idx = np.argmin(dist, axis=1)
        out_pts[start : start + chunk] = np.clip(np.round(pal[idx]), 0, 255).astype(np.uint8)
    out = rgb.copy()
    out[mask] = out_pts
    return out


def _apply_bayer_dither(rgb: np.ndarray, dither: DitherSpec, mask: np.ndarray) -> np.ndarray:
    if dither.mode == "none" or dither.strength <= 0.0 or not mask.any():
        return rgb.astype(np.float32)
    mat = _BAYER_MAP[dither.mode]
    h, w = rgb.shape[:2]
    mh, mw = mat.shape
    tiled = np.tile(mat, ((h + mh - 1) // mh, (w + mw - 1) // mw))[:h, :w]
    spread = dither.strength * 64.0
    out = rgb.astype(np.float32)
    out[mask] = np.clip(out[mask] + tiled[mask, None] * spread, 0.0, 255.0)
    return out


def _remove_stray_pixels(opaque: np.ndarray, emit: np.ndarray | None) -> np.ndarray:
    if not opaque.any():
        return opaque
    n_count = (
        _shift_mask(opaque, -1, 0).astype(np.uint8)
        + _shift_mask(opaque, 1, 0).astype(np.uint8)
        + _shift_mask(opaque, 0, -1).astype(np.uint8)
        + _shift_mask(opaque, 0, 1).astype(np.uint8)
    )
    stray = opaque & (n_count == 0)
    if emit is not None:
        stray &= emit == 0
    return opaque & (~stray)


def _neighbor_offsets(connectivity: int) -> tuple[tuple[int, int], ...]:
    if connectivity == 8:
        return ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1))
    return ((-1, 0), (1, 0), (0, -1), (0, 1))


def _compute_outline(
    body_rgb: np.ndarray,
    opaque: np.ndarray,
    outline: OutlineSpec,
    light_dir: tuple[float, float, float],
) -> tuple[np.ndarray, np.ndarray]:
    """Return (outline_mask_bool, outline_rgb_uint8)."""
    h, w = opaque.shape
    outline_mask = np.zeros((h, w), dtype=bool)
    outline_rgb = np.zeros((h, w, 3), dtype=np.uint8)
    if outline.mode == "lineless" or not opaque.any():
        return outline_mask, outline_rgb

    offsets = _neighbor_offsets(outline.connectivity)
    if outline.placement == "outside":
        neighbor_any = np.zeros_like(opaque)
        acc = np.zeros((h, w, 3), dtype=np.float32)
        cnt = np.zeros((h, w), dtype=np.float32)
        dir_x = np.zeros((h, w), dtype=np.float32)
        dir_y = np.zeros((h, w), dtype=np.float32)
        body_f = body_rgb.astype(np.float32)
        for dy, dx in offsets:
            nm = _shift_mask(opaque, dy, dx)
            nr = _shift_array(body_f, dy, dx)
            neighbor_any |= nm
            acc += nr * nm[:, :, None]
            cnt += nm
            # Shift moved opaque pixel from (y-dy, x-dx) to (y, x), so outward vector points (+dy, +dx)
            dir_x += float(dx) * nm
            dir_y += float(dy) * nm
        outline_mask = (~opaque) & neighbor_any
        if not outline_mask.any():
            return outline_mask, outline_rgb
        ref_rgb = np.zeros((h, w, 3), dtype=np.float32)
        ref_rgb[outline_mask] = acc[outline_mask] / cnt[outline_mask, None]
    else:
        empty_any = np.zeros_like(opaque)
        dir_x = np.zeros((h, w), dtype=np.float32)
        dir_y = np.zeros((h, w), dtype=np.float32)
        for dy, dx in offsets:
            em = ~_shift_mask(opaque, dy, dx)
            empty_any |= em
            dir_x += float(-dx) * em
            dir_y += float(-dy) * em
        outline_mask = opaque & empty_any
        if not outline_mask.any():
            return outline_mask, outline_rgb
        ref_rgb = body_rgb.astype(np.float32)

    base_col = np.array(outline.color, dtype=np.float32)
    if outline.mode == "black":
        outline_rgb[outline_mask] = np.clip(np.round(base_col), 0, 255).astype(np.uint8)
    elif outline.mode == "fixed_color":
        outline_rgb[outline_mask] = np.clip(np.round(base_col), 0, 255).astype(np.uint8)
    elif outline.mode == "tinted":
        tinted = ref_rgb[outline_mask] * outline.tint_factor + base_col[None, :] * (1.0 - outline.tint_factor) * 0.45
        quant = np.round(tinted / 24.0) * 24.0
        outline_rgb[outline_mask] = np.clip(quant, 0, 255).astype(np.uint8)
    elif outline.mode == "selective":
        ld = np.array(light_dir[:2], dtype=np.float32)
        ln = float(np.linalg.norm(ld))
        if ln > 1e-6:
            ld = ld / ln
        ox = dir_x[outline_mask]
        oy = dir_y[outline_mask]
        on = np.maximum(1e-6, np.sqrt(ox * ox + oy * oy))
        dot = (ox / on) * ld[0] + (oy / on) * ld[1]  # -1..+1
        lit = np.clip(0.5 + 0.5 * dot, 0.0, 1.0)
        factor = outline.tint_factor * (0.55 + 0.85 * lit)
        col = ref_rgb[outline_mask] * factor[:, None] + base_col[None, :] * (1.0 - np.clip(factor, 0.0, 1.0))[:, None] * 0.55
        quant = np.round(col / 24.0) * 24.0
        outline_rgb[outline_mask] = np.clip(quant, 0, 255).astype(np.uint8)

    return outline_mask, outline_rgb


def _apply_inner_part_edges(
    body_rgb: np.ndarray,
    opaque: np.ndarray,
    part_id: np.ndarray,
    factor: float,
    base_color: tuple[int, int, int],
) -> np.ndarray:
    """Darken seams between distinct non-zero part_id islands for visual readability."""
    edge = np.zeros_like(opaque)
    for dy, dx in ((1, 0), (0, 1)):
        np_id = _shift_array(part_id, dy, dx)
        n_op = _shift_mask(opaque, dy, dx)
        diff = opaque & n_op & (part_id != np_id) & (part_id > 0) & (np_id > 0)
        edge |= diff
    if not edge.any():
        return body_rgb
    out = body_rgb.copy()
    bc = np.array(base_color, dtype=np.float32)
    blended = body_rgb[edge].astype(np.float32) * factor + bc[None, :] * (1.0 - factor) * 0.4
    out[edge] = np.clip(np.round(blended), 0, 255).astype(np.uint8)
    return out


def apply_style_frame(
    frame: Frame,
    style: PixelStyleSpec,
    light_dir: tuple[float, float, float] = (-0.45, -0.60, 0.66),
) -> tuple[np.ndarray, np.ndarray]:
    """Apply hard alpha, de-stray, ordered Bayer dither, palette quantization, protected outline, and edge bleed.

    Returns:
        (styled_rgba uint8 (H,W,4), outline_mask uint8 (H,W) with 255 on outline pixels)
    """
    rgba = frame.base
    opaque = rgba[:, :, 3] >= style.alpha_threshold
    if style.de_stray:
        opaque = _remove_stray_pixels(opaque, frame.emit)

    body_rgb = rgba[:, :, :3].copy()
    if style.palette is not None:
        dithered = _apply_bayer_dither(body_rgb, style.dither, opaque)
        body_rgb = _quantize_palette(dithered, style.palette, opaque)
    elif style.dither.mode != "none" and style.dither.strength > 0.0:
        body_rgb = np.clip(np.round(_apply_bayer_dither(body_rgb, style.dither, opaque)), 0, 255).astype(np.uint8)

    if style.outline.inner_part_edges and frame.part_id is not None:
        body_rgb = _apply_inner_part_edges(
            body_rgb, opaque, frame.part_id, style.outline.inner_part_factor, style.outline.color
        )

    # Apply protected outline strictly AFTER body dither/palette so it never breaks into dotted artifacts.
    outline_bool, outline_rgb = _compute_outline(body_rgb, opaque, style.outline, light_dir)

    out = np.zeros_like(rgba, dtype=np.uint8)
    out[opaque, :3] = body_rgb[opaque]
    out[opaque, 3] = 255
    if outline_bool.any():
        out[outline_bool, :3] = outline_rgb[outline_bool]
        out[outline_bool, 3] = 255

    if style.edge_bleed:
        out = apply_edge_bleed(out, passes=4)

    outline_mask = np.where(outline_bool, 255, 0).astype(np.uint8)
    return out, outline_mask


def apply_style_frameset(
    frameset: FrameSet,
    style: PixelStyleSpec,
    light_dir: tuple[float, float, float] | None = None,
) -> tuple[FrameSet, list[np.ndarray]]:
    """Apply style to every frame in a FrameSet while preserving auxiliary channels and timing."""
    ld = light_dir if light_dir is not None else (
        frameset.projection.light_dir if frameset.projection is not None else (-0.45, -0.60, 0.66)
    )
    styled_frames: list[Frame] = []
    outline_masks: list[np.ndarray] = []
    for f in frameset.frames:
        styled_rgba, omask = apply_style_frame(f, style, light_dir=ld)
        nf = f.copy()
        nf.base = styled_rgba
        styled_frames.append(nf)
        outline_masks.append(omask)
    styled_fs = FrameSet(
        frames=styled_frames,
        width=frameset.width,
        height=frameset.height,
        pivot=frameset.pivot,
        tags=dict(frameset.tags),
        projection=frameset.projection,
    )
    return styled_fs, outline_masks
