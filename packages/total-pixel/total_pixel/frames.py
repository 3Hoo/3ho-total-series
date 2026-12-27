"""Canonical FrameSet, ProjectionSpec, and SliceSpec contracts for Total Pixel."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Literal

import numpy as np
from PIL import Image

ResolutionTier = Literal["classic_pixel", "mid_hd_pixel", "hd_crisp"]


@dataclass(frozen=True)
class ProjectionSpec:
    """Projection, facing, lighting, and density specification for a game style."""

    name: str
    projection: Literal["side", "topdown", "oblique", "isometric", "hd2d"]
    directions: tuple[str, ...]
    mirror_safe: bool = True
    wall_front_ratio: float = 0.0
    light_dir: tuple[float, float, float] = (-0.45, -0.60, 0.66)
    ppu: int = 32
    cell_size: tuple[int, int] = (32, 32)
    tier: ResolutionTier = "mid_hd_pixel"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "projection": self.projection,
            "directions": list(self.directions),
            "mirror_safe": self.mirror_safe,
            "wall_front_ratio": self.wall_front_ratio,
            "light_dir": list(self.light_dir),
            "ppu": self.ppu,
            "cell_size": list(self.cell_size),
            "tier": self.tier,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectionSpec:
        return cls(
            name=str(data["name"]),
            projection=data["projection"],
            directions=tuple(data["directions"]),
            mirror_safe=bool(data.get("mirror_safe", True)),
            wall_front_ratio=float(data.get("wall_front_ratio", 0.0)),
            light_dir=tuple(float(x) for x in data.get("light_dir", (-0.45, -0.60, 0.66))),
            ppu=int(data.get("ppu", 32)),
            cell_size=(int(data["cell_size"][0]), int(data["cell_size"][1]))
            if "cell_size" in data
            else (32, 32),
            tier=data.get("tier", "mid_hd_pixel"),
        )


PROJECTION_PRESETS: dict[str, ProjectionSpec] = {
    "side_scroll": ProjectionSpec(
        name="side_scroll",
        projection="side",
        directions=("E", "W"),
        mirror_safe=True,
        wall_front_ratio=0.0,
        light_dir=(-0.40, -0.65, 0.64),
        ppu=32,
        cell_size=(64, 64),
        tier="mid_hd_pixel",
    ),
    "topdown_4way": ProjectionSpec(
        name="topdown_4way",
        projection="topdown",
        directions=("S", "E", "N", "W"),
        mirror_safe=True,
        wall_front_ratio=0.5,
        light_dir=(-0.45, -0.55, 0.70),
        ppu=16,
        cell_size=(32, 32),
        tier="classic_pixel",
    ),
    "topdown_8way": ProjectionSpec(
        name="topdown_8way",
        projection="topdown",
        directions=("S", "SE", "E", "NE", "N", "NW", "W", "SW"),
        mirror_safe=False,
        wall_front_ratio=0.5,
        light_dir=(-0.45, -0.55, 0.70),
        ppu=24,
        cell_size=(48, 48),
        tier="mid_hd_pixel",
    ),
    "oblique_3_4": ProjectionSpec(
        name="oblique_3_4",
        projection="oblique",
        directions=("S", "E", "N", "W"),
        mirror_safe=True,
        wall_front_ratio=0.75,
        light_dir=(-0.42, -0.58, 0.70),
        ppu=16,
        cell_size=(32, 48),
        tier="classic_pixel",
    ),
    "isometric_2_1": ProjectionSpec(
        name="isometric_2_1",
        projection="isometric",
        directions=("SE", "SW", "NW", "NE"),
        mirror_safe=False,
        wall_front_ratio=0.5,
        light_dir=(-0.50, -0.45, 0.74),
        ppu=32,
        cell_size=(64, 64),
        tier="mid_hd_pixel",
    ),
    "hd2d_ortho": ProjectionSpec(
        name="hd2d_ortho",
        projection="hd2d",
        directions=("S", "SE", "E", "NE", "N", "NW", "W", "SW"),
        mirror_safe=False,
        wall_front_ratio=0.65,
        light_dir=(-0.45, -0.60, 0.66),
        ppu=32,
        cell_size=(48, 64),
        tier="mid_hd_pixel",
    ),
}


@dataclass(frozen=True)
class SliceSpec:
    """Integer 9-slice specification separating border stretch regions from content margin."""

    bounds: tuple[int, int, int, int]  # (x, y, w, h)
    border: tuple[int, int, int, int]  # (L, T, R, B)
    content: tuple[int, int, int, int]  # (L, T, R, B)
    pivot: tuple[int, int] = (0, 0)
    mode: Literal["scale", "repeat"] = "scale"
    repeat_period: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        if len(self.bounds) != 4 or len(self.border) != 4 or len(self.content) != 4:
            raise ValueError("bounds, border, and content must each have 4 integer elements")
        bx, by, bw, bh = self.bounds
        bl, bt, br, bb = self.border
        cl, ct, cr, cb = self.content
        if bx < 0 or by < 0 or bw <= 0 or bh <= 0:
            raise ValueError(f"invalid SliceSpec bounds: {self.bounds}")
        if any(v < 0 for v in (bl, bt, br, bb)):
            raise ValueError(f"SliceSpec border must be non-negative: {self.border}")
        if any(v < 0 for v in (cl, ct, cr, cb)):
            raise ValueError(f"SliceSpec content must be non-negative: {self.content}")
        if bl + br >= bw:
            raise ValueError(f"SliceSpec horizontal borders ({bl}+{br}) must be < width ({bw})")
        if bt + bb >= bh:
            raise ValueError(f"SliceSpec vertical borders ({bt}+{bb}) must be < height ({bh})")
        if self.mode not in ("scale", "repeat"):
            raise ValueError(f"invalid SliceSpec mode: {self.mode!r}")
        if self.repeat_period is not None:
            rw, rh = self.repeat_period
            if rw <= 0 or rh <= 0:
                raise ValueError(f"repeat_period must be positive integers: {self.repeat_period}")

    def normalized(self) -> SliceSpec:
        _, _, bw, bh = self.bounds
        return SliceSpec(
            bounds=(0, 0, bw, bh),
            border=self.border,
            content=self.content,
            pivot=self.pivot,
            mode=self.mode,
            repeat_period=self.repeat_period,
        )

    def unreal_umg_margin(self) -> dict[str, float]:
        _, _, bw, bh = self.bounds
        bl, bt, br, bb = self.border
        return {
            "left": bl / bw,
            "top": bt / bh,
            "right": br / bw,
            "bottom": bb / bh,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "bounds": list(self.bounds),
            "border": list(self.border),
            "content": list(self.content),
            "pivot": list(self.pivot),
            "mode": self.mode,
            "repeat_period": list(self.repeat_period) if self.repeat_period is not None else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SliceSpec:
        rp = data.get("repeat_period")
        return cls(
            bounds=tuple(int(v) for v in data["bounds"]),
            border=tuple(int(v) for v in data["border"]),
            content=tuple(int(v) for v in data["content"]),
            pivot=(int(data["pivot"][0]), int(data["pivot"][1])) if "pivot" in data else (0, 0),
            mode=data.get("mode", "scale"),
            repeat_period=(int(rp[0]), int(rp[1])) if rp is not None else None,
        )


def _as_uint8_array(arr: np.ndarray, name: str, expected_ndim: int, last_dim: int | None = None) -> np.ndarray:
    a = np.asarray(arr)
    if a.dtype != np.uint8:
        a = np.clip(a, 0, 255).astype(np.uint8)
    if a.ndim != expected_ndim:
        raise ValueError(f"{name} must have {expected_ndim} dims, got shape {a.shape}")
    if last_dim is not None and a.shape[-1] != last_dim:
        raise ValueError(f"{name} last dim must be {last_dim}, got shape {a.shape}")
    return np.ascontiguousarray(a)


@dataclass
class Frame:
    """Single pixel frame with synchronized auxiliary spatial channels."""

    base: np.ndarray  # (H, W, 4) RGBA uint8
    height: np.ndarray | None = None  # (H, W) L uint8
    part_id: np.ndarray | None = None  # (H, W) L uint8
    emit: np.ndarray | None = None  # (H, W) L uint8
    emit_rgb: np.ndarray | None = None  # (H, W, 3) RGB uint8
    normal_3d: np.ndarray | None = None  # (H, W, 3) RGB uint8
    ms: int = 100
    pivot: tuple[int, int] | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.base = _as_uint8_array(self.base, "base", 3, 4)
        h, w = self.base.shape[:2]
        if self.height is not None:
            self.height = _as_uint8_array(self.height, "height", 2)
            if self.height.shape != (h, w):
                raise ValueError(f"height shape {self.height.shape} != base {(h, w)}")
        if self.part_id is not None:
            self.part_id = _as_uint8_array(self.part_id, "part_id", 2)
            if self.part_id.shape != (h, w):
                raise ValueError(f"part_id shape {self.part_id.shape} != base {(h, w)}")
        if self.emit is not None:
            self.emit = _as_uint8_array(self.emit, "emit", 2)
            if self.emit.shape != (h, w):
                raise ValueError(f"emit shape {self.emit.shape} != base {(h, w)}")
        if self.emit_rgb is not None:
            self.emit_rgb = _as_uint8_array(self.emit_rgb, "emit_rgb", 3, 3)
            if self.emit_rgb.shape != (h, w, 3):
                raise ValueError(f"emit_rgb shape {self.emit_rgb.shape} != base {(h, w, 3)}")
        if self.normal_3d is not None:
            self.normal_3d = _as_uint8_array(self.normal_3d, "normal_3d", 3, 3)
            if self.normal_3d.shape != (h, w, 3):
                raise ValueError(f"normal_3d shape {self.normal_3d.shape} != base {(h, w, 3)}")
        if self.ms <= 0:
            raise ValueError(f"frame ms must be > 0, got {self.ms}")

    def copy(self) -> Frame:
        return Frame(
            base=self.base.copy(),
            height=self.height.copy() if self.height is not None else None,
            part_id=self.part_id.copy() if self.part_id is not None else None,
            emit=self.emit.copy() if self.emit is not None else None,
            emit_rgb=self.emit_rgb.copy() if self.emit_rgb is not None else None,
            normal_3d=self.normal_3d.copy() if self.normal_3d is not None else None,
            ms=self.ms,
            pivot=self.pivot,
            meta=dict(self.meta),
        )


def _load_sheet_array(src: np.ndarray | Image.Image | Path | str, mode: str) -> np.ndarray:
    if isinstance(src, np.ndarray):
        arr = np.asarray(src)
        if arr.dtype != np.uint8:
            arr = np.clip(arr, 0, 255).astype(np.uint8)
        if mode == "RGBA":
            if arr.ndim == 3 and arr.shape[2] == 4:
                return arr
            if arr.ndim == 3 and arr.shape[2] == 3:
                alpha = np.full(arr.shape[:2] + (1,), 255, dtype=np.uint8)
                return np.concatenate([arr, alpha], axis=2)
            raise ValueError(f"expected RGBA/RGB array, got shape {arr.shape}")
        if mode == "RGB":
            if arr.ndim == 3 and arr.shape[2] >= 3:
                return arr[:, :, :3]
            raise ValueError(f"expected RGB array, got shape {arr.shape}")
        if mode == "L":
            if arr.ndim == 2:
                return arr
            if arr.ndim == 3:
                return arr[:, :, 0]
            raise ValueError(f"expected L array, got shape {arr.shape}")
        raise ValueError(f"unsupported mode: {mode}")
    if isinstance(src, Image.Image):
        return np.asarray(src.convert(mode), dtype=np.uint8)
    with Image.open(Path(src)) as img:
        return np.asarray(img.convert(mode), dtype=np.uint8)


def _default_cols(count: int) -> int:
    return max(1, math.ceil(math.sqrt(max(1, count))))


@dataclass
class FrameSet:
    """Canonical multi-frame, multi-channel interchange container with SHA-256 lock."""

    frames: list[Frame]
    width: int
    height: int
    pivot: tuple[int, int]
    tags: dict[str, tuple[int, int]] = field(default_factory=dict)
    projection: ProjectionSpec | None = None
    source_sha256: str = ""

    def __post_init__(self) -> None:
        if not self.frames:
            raise ValueError("FrameSet requires at least one frame")
        if self.width <= 0 or self.height <= 0:
            raise ValueError(f"invalid FrameSet size: {(self.width, self.height)}")
        for idx, frame in enumerate(self.frames):
            fh, fw = frame.base.shape[:2]
            if (fw, fh) != (self.width, self.height):
                raise ValueError(
                    f"frame {idx} size {(fw, fh)} does not match FrameSet {(self.width, self.height)}"
                )
        for name, (start, end) in self.tags.items():
            if start < 0 or end < start or end >= len(self.frames):
                raise ValueError(
                    f"tag {name!r} range {(start, end)} out of bounds for {len(self.frames)} frames"
                )
        if not self.source_sha256:
            self.source_sha256 = self.compute_sha256()

    def compute_sha256(self) -> str:
        h = hashlib.sha256()
        h.update(f"{self.width}x{self.height}:{self.pivot[0]},{self.pivot[1]}:{len(self.frames)}".encode("utf-8"))
        for k in sorted(self.tags):
            a, b = self.tags[k]
            h.update(f"|tag:{k}={a}-{b}".encode("utf-8"))
        if self.projection is not None:
            h.update(json.dumps(self.projection.to_dict(), sort_keys=True).encode("utf-8"))
        for f in self.frames:
            h.update(f"|ms:{f.ms}|pv:{f.pivot}".encode("utf-8"))
            h.update(f.base.tobytes())
            for ch in (f.height, f.part_id, f.emit, f.emit_rgb, f.normal_3d):
                if ch is None:
                    h.update(b"\x00")
                else:
                    h.update(b"\x01")
                    h.update(ch.tobytes())
        return h.hexdigest()

    def has_channel(self, channel: str) -> bool:
        if channel == "base":
            return True
        return any(getattr(f, channel) is not None for f in self.frames)

    def frame_pivot(self, index: int) -> tuple[int, int]:
        pv = self.frames[index].pivot
        return pv if pv is not None else self.pivot

    @classmethod
    def ingest_grid(
        cls,
        base_sheet: np.ndarray | Image.Image | Path | str,
        frame_w: int,
        frame_h: int,
        *,
        height_sheet: np.ndarray | Image.Image | Path | str | None = None,
        part_id_sheet: np.ndarray | Image.Image | Path | str | None = None,
        emit_sheet: np.ndarray | Image.Image | Path | str | None = None,
        emit_rgb_sheet: np.ndarray | Image.Image | Path | str | None = None,
        normal_3d_sheet: np.ndarray | Image.Image | Path | str | None = None,
        ms: int | list[int] = 100,
        pivot: tuple[int, int] | None = None,
        tags: dict[str, tuple[int, int]] | None = None,
        cols: int | None = None,
        frame_count: int | None = None,
        projection: ProjectionSpec | None = None,
    ) -> FrameSet:
        base_arr = _load_sheet_array(base_sheet, "RGBA")
        sh, sw = base_arr.shape[:2]
        if sw % frame_w != 0 or sh % frame_h != 0:
            raise ValueError(
                f"sheet size {(sw, sh)} is not divisible by frame size {(frame_w, frame_h)}"
            )
        grid_cols = cols if cols is not None else (sw // frame_w)
        if grid_cols <= 0 or grid_cols > (sw // frame_w):
            raise ValueError(f"invalid cols={cols} for sheet width {sw} and frame_w {frame_w}")
        grid_rows = sh // frame_h
        max_frames = grid_cols * grid_rows
        total = frame_count if frame_count is not None else max_frames
        if total <= 0 or total > max_frames:
            raise ValueError(f"frame_count={total} exceeds grid capacity {max_frames}")

        h_arr = _load_sheet_array(height_sheet, "L") if height_sheet is not None else None
        p_arr = _load_sheet_array(part_id_sheet, "L") if part_id_sheet is not None else None
        e_arr = _load_sheet_array(emit_sheet, "L") if emit_sheet is not None else None
        er_arr = _load_sheet_array(emit_rgb_sheet, "RGB") if emit_rgb_sheet is not None else None
        n_arr = _load_sheet_array(normal_3d_sheet, "RGB") if normal_3d_sheet is not None else None
        for label, opt in (
            ("height_sheet", h_arr),
            ("part_id_sheet", p_arr),
            ("emit_sheet", e_arr),
            ("emit_rgb_sheet", er_arr),
            ("normal_3d_sheet", n_arr),
        ):
            if opt is not None and opt.shape[:2] != (sh, sw):
                raise ValueError(f"{label} shape {opt.shape[:2]} != base_sheet {(sh, sw)}")

        frames: list[Frame] = []
        for idx in range(total):
            r, c = divmod(idx, grid_cols)
            y0, y1 = r * frame_h, (r + 1) * frame_h
            x0, x1 = c * frame_w, (c + 1) * frame_w
            f_ms = ms[idx] if isinstance(ms, list) else int(ms)
            frames.append(
                Frame(
                    base=base_arr[y0:y1, x0:x1].copy(),
                    height=h_arr[y0:y1, x0:x1].copy() if h_arr is not None else None,
                    part_id=p_arr[y0:y1, x0:x1].copy() if p_arr is not None else None,
                    emit=e_arr[y0:y1, x0:x1].copy() if e_arr is not None else None,
                    emit_rgb=er_arr[y0:y1, x0:x1].copy() if er_arr is not None else None,
                    normal_3d=n_arr[y0:y1, x0:x1].copy() if n_arr is not None else None,
                    ms=f_ms,
                )
            )
        pv = pivot if pivot is not None else (frame_w // 2, frame_h - 1)
        return cls(
            frames=frames,
            width=frame_w,
            height=frame_h,
            pivot=pv,
            tags=dict(tags) if tags else {},
            projection=projection,
        )

    def to_sheet(
        self,
        channel: str = "base",
        cols: int | None = None,
        guard_px: int = 0,
        edge_bleed: bool = False,
        neutral_bg: int | tuple[int, ...] | None = None,
    ) -> np.ndarray:
        """Pack frames into a grid sprite sheet with optional guard margins."""
        if guard_px < 0:
            raise ValueError(f"guard_px must be >= 0, got {guard_px}")
        n = len(self.frames)
        grid_cols = cols if cols is not None else _default_cols(n)
        if grid_cols <= 0:
            raise ValueError(f"cols must be > 0, got {cols}")
        grid_rows = math.ceil(n / grid_cols)
        cell_w = self.width + 2 * guard_px
        cell_h = self.height + 2 * guard_px

        if channel == "base":
            shape = (grid_rows * cell_h, grid_cols * cell_w, 4)
            bg = (0, 0, 0, 0) if neutral_bg is None else neutral_bg
        elif channel in ("emit_rgb", "normal_3d"):
            shape = (grid_rows * cell_h, grid_cols * cell_w, 3)
            default_bg = (128, 128, 255) if channel == "normal_3d" else (0, 0, 0)
            bg = default_bg if neutral_bg is None else neutral_bg
        elif channel in ("height", "part_id", "emit"):
            shape = (grid_rows * cell_h, grid_cols * cell_w)
            bg = 0 if neutral_bg is None else neutral_bg
        else:
            raise ValueError(f"unknown channel: {channel!r}")

        sheet = np.empty(shape, dtype=np.uint8)
        sheet[...] = bg

        bleed_fn = None
        if edge_bleed and channel == "base":
            from total_pixel.style import apply_edge_bleed as bleed_fn

        for idx, frame in enumerate(self.frames):
            r, c = divmod(idx, grid_cols)
            y0 = r * cell_h + guard_px
            x0 = c * cell_w + guard_px
            arr = getattr(frame, channel)
            if arr is None:
                continue
            if edge_bleed and channel == "base" and bleed_fn is not None and guard_px > 0:
                padded = np.zeros((cell_h, cell_w, 4), dtype=np.uint8)
                padded[guard_px : guard_px + self.height, guard_px : guard_px + self.width] = arr
                padded = bleed_fn(padded, passes=max(2, guard_px))
                ry0, rx0 = r * cell_h, c * cell_w
                sheet[ry0 : ry0 + cell_h, rx0 : rx0 + cell_w] = padded
            else:
                sheet[y0 : y0 + self.height, x0 : x0 + self.width] = arr
        return sheet

    def save_snapshot(self, out_dir: Path | str, cols: int | None = None) -> Path:
        """Persist lossless multi-channel PNG sheets + frameset.json metadata."""
        dest = Path(out_dir)
        dest.mkdir(parents=True, exist_ok=True)
        grid_cols = cols if cols is not None else _default_cols(len(self.frames))

        channels: dict[str, str] = {}
        Image.fromarray(self.to_sheet("base", cols=grid_cols), mode="RGBA").save(dest / "base.png")
        channels["base"] = "base.png"

        for ch, mode in (
            ("height", "L"),
            ("part_id", "L"),
            ("emit", "L"),
            ("emit_rgb", "RGB"),
            ("normal_3d", "RGB"),
        ):
            if self.has_channel(ch):
                fname = f"{ch}.png"
                Image.fromarray(self.to_sheet(ch, cols=grid_cols), mode=mode).save(dest / fname)
                channels[ch] = fname

        meta = {
            "schema": "total-pixel.frameset.v1",
            "width": self.width,
            "height": self.height,
            "pivot": list(self.pivot),
            "cols": grid_cols,
            "frame_count": len(self.frames),
            "tags": {k: [a, b] for k, (a, b) in self.tags.items()},
            "projection": self.projection.to_dict() if self.projection is not None else None,
            "source_sha256": self.compute_sha256(),
            "channels": channels,
            "frames": [
                {
                    "ms": f.ms,
                    "pivot": list(f.pivot) if f.pivot is not None else None,
                    "meta": f.meta,
                }
                for f in self.frames
            ],
        }
        manifest_path = dest / "frameset.json"
        manifest_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return manifest_path

    @classmethod
    def load_snapshot(cls, in_dir: Path | str) -> FrameSet:
        """Load a FrameSet snapshot written by save_snapshot()."""
        src = Path(in_dir)
        manifest_path = src / "frameset.json" if src.is_dir() else src
        root = manifest_path.parent
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        channels = data["channels"]
        ms_list = [int(f["ms"]) for f in data["frames"]]
        proj = ProjectionSpec.from_dict(data["projection"]) if data.get("projection") else None
        fs = cls.ingest_grid(
            root / channels["base"],
            int(data["width"]),
            int(data["height"]),
            height_sheet=(root / channels["height"]) if "height" in channels else None,
            part_id_sheet=(root / channels["part_id"]) if "part_id" in channels else None,
            emit_sheet=(root / channels["emit"]) if "emit" in channels else None,
            emit_rgb_sheet=(root / channels["emit_rgb"]) if "emit_rgb" in channels else None,
            normal_3d_sheet=(root / channels["normal_3d"]) if "normal_3d" in channels else None,
            ms=ms_list,
            pivot=(int(data["pivot"][0]), int(data["pivot"][1])),
            tags={k: (int(v[0]), int(v[1])) for k, v in data.get("tags", {}).items()},
            cols=int(data["cols"]),
            frame_count=int(data["frame_count"]),
            projection=proj,
        )
        for frame, fmeta in zip(fs.frames, data["frames"]):
            if fmeta.get("pivot") is not None:
                frame.pivot = (int(fmeta["pivot"][0]), int(fmeta["pivot"][1]))
            frame.meta = dict(fmeta.get("meta", {}))
        fs.source_sha256 = fs.compute_sha256()
        return fs
