"""Procedural autotile (cardinal16 / exact blob47), seamlessness metrics, and multi-channel gutter baking."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Literal

import numpy as np
from PIL import Image

from total_pixel.frames import Frame, FrameSet, _default_cols
from total_pixel.hd2d import (
    HD2DSpec,
    build_emissive_map,
    build_lighting_mask,
    build_orm_map,
    compute_tangent_normal,
    sha256_file,
)
from total_pixel.style import PixelStyleSpec, apply_style_frame

# Cardinal bitmask: N=1, E=2, S=4, W=8
CARDINAL16_MASKS: tuple[int, ...] = tuple(range(16))


def _canonical_blob47_masks() -> tuple[int, ...]:
    """Compute exact 47 corner-gated 8-bit neighbor masks (N=1, NE=2, E=4, SE=8, S=16, SW=32, W=64, NW=128)."""
    seen: set[int] = set()
    masks: list[int] = []
    for raw in range(256):
        n = bool(raw & 1)
        e = bool(raw & 4)
        s = bool(raw & 16)
        w = bool(raw & 64)
        ne = bool(raw & 2) and n and e
        se = bool(raw & 8) and s and e
        sw = bool(raw & 32) and s and w
        nw = bool(raw & 128) and n and w
        canon = (
            (1 if n else 0)
            | (2 if ne else 0)
            | (4 if e else 0)
            | (8 if se else 0)
            | (16 if s else 0)
            | (32 if sw else 0)
            | (64 if w else 0)
            | (128 if nw else 0)
        )
        if canon not in seen:
            seen.add(canon)
            masks.append(canon)
    masks.sort()
    assert len(masks) == 47, f"expected 47 blob masks, got {len(masks)}"
    return tuple(masks)


BLOB47_MASKS: tuple[int, ...] = _canonical_blob47_masks()
_BLOB47_INDEX: dict[int, int] = {m: i for i, m in enumerate(BLOB47_MASKS)}


def seamless_edge_score(tile_rgb: np.ndarray) -> float:
    """Measure horizontal & vertical wrap continuity in [0.0, 1.0] (1.0 = zero seam delta)."""
    arr = np.asarray(tile_rgb, dtype=np.float32)
    rgb = arr[:, :, :3]
    lr_diff = float(np.mean(np.abs(rgb[:, 0] - rgb[:, -1]))) / 255.0
    tb_diff = float(np.mean(np.abs(rgb[0, :] - rgb[-1, :]))) / 255.0
    return float(np.clip(1.0 - 0.5 * (lr_diff + tb_diff), 0.0, 1.0))


def make_offset_preview(tile_rgb: np.ndarray) -> np.ndarray:
    """Roll tile by half width/height to visually inspect seams across center crosshair."""
    arr = np.asarray(tile_rgb)
    h, w = arr.shape[:2]
    return np.roll(np.roll(arr, shift=h // 2, axis=0), shift=w // 2, axis=1)


def resolve_autotile_grid(
    binary_grid: np.ndarray,
    layout: Literal["cardinal16", "blob47"] = "blob47",
) -> np.ndarray:
    """Map a 2D boolean/0-1 occupancy grid to tile indices (-1 for empty cells)."""
    grid = np.asarray(binary_grid, dtype=bool)
    h, w = grid.shape
    out = np.full((h, w), -1, dtype=np.int32)

    def occ(y: int, x: int) -> bool:
        if 0 <= y < h and 0 <= x < w:
            return bool(grid[y, x])
        return False

    for y in range(h):
        for x in range(w):
            if not grid[y, x]:
                continue
            n = occ(y - 1, x)
            e = occ(y, x + 1)
            s = occ(y + 1, x)
            wv = occ(y, x - 1)
            if layout == "cardinal16":
                out[y, x] = (1 if n else 0) | (2 if e else 0) | (4 if s else 0) | (8 if wv else 0)
            elif layout == "blob47":
                ne = occ(y - 1, x + 1) and n and e
                se = occ(y + 1, x + 1) and s and e
                sw = occ(y + 1, x - 1) and s and wv
                nw = occ(y - 1, x - 1) and n and wv
                mask = (
                    (1 if n else 0)
                    | (2 if ne else 0)
                    | (4 if e else 0)
                    | (8 if se else 0)
                    | (16 if s else 0)
                    | (32 if sw else 0)
                    | (64 if wv else 0)
                    | (128 if nw else 0)
                )
                out[y, x] = _BLOB47_INDEX[mask]
            else:
                raise ValueError(f"unsupported autotile layout: {layout!r}")
    return out


def _periodic_tile_noise(tile_size: int, seed: int) -> np.ndarray:
    """Deterministic seamlessly tiling 2-octave value noise in [0, 1]."""
    rng = np.random.Generator(np.random.PCG64(seed))
    yy, xx = np.mgrid[0:tile_size, 0:tile_size].astype(np.float32)

    def octave(cells: int) -> np.ndarray:
        g = rng.random((cells, cells), dtype=np.float32)
        fy = (yy / tile_size) * cells
        fx = (xx / tile_size) * cells
        iy0 = np.floor(fy).astype(np.int32) % cells
        ix0 = np.floor(fx).astype(np.int32) % cells
        iy1 = (iy0 + 1) % cells
        ix1 = (ix0 + 1) % cells
        ty = fy - np.floor(fy)
        tx = fx - np.floor(fx)
        ty = ty * ty * (3.0 - 2.0 * ty)
        tx = tx * tx * (3.0 - 2.0 * tx)
        v00 = g[iy0, ix0]
        v10 = g[iy0, ix1]
        v01 = g[iy1, ix0]
        v11 = g[iy1, ix1]
        return (v00 * (1 - tx) + v10 * tx) * (1 - ty) + (v01 * (1 - tx) + v11 * tx) * ty

    c1 = max(2, min(4, tile_size // 4))
    c2 = max(4, min(8, tile_size // 2))
    n = 0.65 * octave(c1) + 0.35 * octave(c2)
    return (n - n.min()) / max(1e-6, float(n.max() - n.min()))


def _render_autotile_cell(
    tile_size: int,
    mask: int,
    layout: Literal["cardinal16", "blob47"],
    ramp: np.ndarray,
    noise: np.ndarray,
    wall_front_ratio: float,
    top_bevel: bool,
) -> Frame:
    s = tile_size
    if layout == "cardinal16":
        n = bool(mask & 1)
        e = bool(mask & 2)
        so = bool(mask & 4)
        w = bool(mask & 8)
        ne = n and e
        se = so and e
        sw = so and w
        nw = n and w
    else:
        n = bool(mask & 1)
        ne = bool(mask & 2)
        e = bool(mask & 4)
        se = bool(mask & 8)
        so = bool(mask & 16)
        sw = bool(mask & 32)
        w = bool(mask & 64)
        nw = bool(mask & 128)

    bw = max(2, s // 8)
    yy, xx = np.mgrid[0:s, 0:s]

    # Interior tone mapped from seamless periodic noise onto mid-range of palette ramp
    tone = 0.38 + 0.34 * noise
    height = 175.0 + 30.0 * noise
    part_id = np.full((s, s), 1, dtype=np.uint8)

    if top_bevel:
        if not n:
            top_edge = yy < bw
            tone = np.where(top_edge, np.minimum(0.95, tone + 0.28), tone)
            height = np.where(top_edge, 235.0, height)
            part_id = np.where(top_edge, 2, part_id)
            if bw >= 2:
                lip = yy == 0
                tone = np.where(lip, 0.96, tone)
                height = np.where(lip, 250.0, height)
        if not w:
            left_edge = xx < bw
            tone = np.where(left_edge, np.minimum(0.92, tone + 0.16), tone)
            height = np.where(left_edge, np.maximum(height, 215.0), height)
        if not e:
            right_edge = xx >= s - bw
            tone = np.where(right_edge, np.maximum(0.08, tone - 0.20), tone)
            height = np.where(right_edge, np.minimum(height, 130.0), height)
        if not so:
            wall_h = max(bw, int(round(s * wall_front_ratio))) if wall_front_ratio > 0 else bw
            bot_edge = yy >= s - wall_h
            tone = np.where(bot_edge, np.maximum(0.05, 0.22 + 0.18 * noise), tone)
            height = np.where(bot_edge, 85.0 + 20.0 * noise, height)
            part_id = np.where(bot_edge, 3, part_id)
            # Crisp rim line where top meets front wall
            if wall_h > 1:
                seam = yy == (s - wall_h)
                tone = np.where(seam, np.maximum(0.04, tone - 0.10), tone)
                height = np.where(seam, 145.0, height)

        # Inner concave corner notches for blob47 readability
        if n and w and not nw:
            c = (yy < bw) & (xx < bw)
            tone = np.where(c, np.maximum(0.06, tone - 0.26), tone)
            height = np.where(c, 110.0, height)
        if n and e and not ne:
            c = (yy < bw) & (xx >= s - bw)
            tone = np.where(c, np.maximum(0.06, tone - 0.28), tone)
            height = np.where(c, 105.0, height)
        if so and w and not sw:
            c = (yy >= s - bw) & (xx < bw)
            tone = np.where(c, np.maximum(0.06, tone - 0.24), tone)
            height = np.where(c, 115.0, height)
        if so and e and not se:
            c = (yy >= s - bw) & (xx >= s - bw)
            tone = np.where(c, np.maximum(0.06, tone - 0.30), tone)
            height = np.where(c, 98.0, height)

    # Sample palette ramp smoothly -> quantized indices
    idx = np.clip(np.round(tone * (len(ramp) - 1)), 0, len(ramp) - 1).astype(np.int32)
    rgb = ramp[idx]
    rgba = np.concatenate([rgb, np.full((s, s, 1), 255, dtype=np.uint8)], axis=2)

    return Frame(
        base=rgba,
        height=np.clip(np.round(height), 0, 255).astype(np.uint8),
        part_id=part_id,
        emit=np.zeros((s, s), dtype=np.uint8),
        ms=100,
        meta={"mask": mask, "layout": layout},
    )


def build_autotile_sheet(
    tile_size: int,
    palette_ramp: list[tuple[int, int, int]] | tuple[tuple[int, int, int], ...],
    layout: Literal["cardinal16", "blob47"] = "blob47",
    style: PixelStyleSpec | None = None,
    seed: int = 0,
    wall_front_ratio: float = 0.0,
    top_bevel: bool = True,
) -> FrameSet:
    """Build a deterministic cardinal16 or exact blob47 autotile FrameSet with bevels and seamless texture."""
    if tile_size < 8:
        raise ValueError(f"tile_size must be >= 8, got {tile_size}")
    if len(palette_ramp) < 2:
        raise ValueError("palette_ramp needs at least 2 RGB colors")
    masks = CARDINAL16_MASKS if layout == "cardinal16" else BLOB47_MASKS
    ramp = np.asarray(palette_ramp, dtype=np.uint8)
    noise = _periodic_tile_noise(tile_size, seed)

    frames: list[Frame] = []
    for mask in masks:
        frame = _render_autotile_cell(tile_size, mask, layout, ramp, noise, wall_front_ratio, top_bevel)
        if style is not None:
            styled_rgba, _ = apply_style_frame(frame, style)
            # Keep tiles fully opaque so seams never expose alpha gaps
            styled_rgba[:, :, 3] = 255
            frame.base = styled_rgba
        frames.append(frame)

    return FrameSet(
        frames=frames,
        width=tile_size,
        height=tile_size,
        pivot=(tile_size // 2, tile_size // 2),
        tags={"all": (0, len(frames) - 1)},
    )


def _extrude_gutter(cell: np.ndarray, gutter_px: int) -> np.ndarray:
    """Replicate edge pixels symmetrically into a gutter_px border around a tile cell."""
    if gutter_px <= 0:
        return cell
    return np.pad(
        cell,
        ((gutter_px, gutter_px), (gutter_px, gutter_px)) + ((0, 0),) * (cell.ndim - 2),
        mode="edge",
    )


def bake_tileset_bundle(
    frameset: FrameSet,
    out_prefix: Path | str,
    layout: Literal["cardinal16", "blob47"],
    style: PixelStyleSpec,
    spec: HD2DSpec,
    gutter_px: int = 2,
    cols: int | None = None,
    export_raw_aseprite: bool = True,
) -> dict[str, Any]:
    """Bake synchronized 4/5-channel autotile sheets with edge-replicated gutters + *.tileset.json."""
    if gutter_px < 1:
        raise ValueError(f"gutter_px must be >= 1, got {gutter_px}")
    prefix = Path(out_prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)

    masks = CARDINAL16_MASKS if layout == "cardinal16" else BLOB47_MASKS
    n = len(frameset.frames)
    grid_cols = cols if cols is not None else (4 if layout == "cardinal16" else 8)
    grid_rows = math.ceil(n / grid_cols)
    ts_w, ts_h = frameset.width, frameset.height
    cell_w = ts_w + 2 * gutter_px
    cell_h = ts_h + 2 * gutter_px

    alb_sheet = np.zeros((grid_rows * cell_h, grid_cols * cell_w, 4), dtype=np.uint8)
    norm_sheet = np.empty((grid_rows * cell_h, grid_cols * cell_w, 3), dtype=np.uint8)
    norm_sheet[...] = (128, 128, 255)
    mask_sheet = np.zeros((grid_rows * cell_h, grid_cols * cell_w, 4), dtype=np.uint8)
    emit_sheet = np.zeros((grid_rows * cell_h, grid_cols * cell_w, 3), dtype=np.uint8)
    orm_sheet = np.empty((grid_rows * cell_h, grid_cols * cell_w, 3), dtype=np.uint8) if spec.include_orm else None
    if orm_sheet is not None:
        orm_sheet[...] = (255, 255, 0)

    # Full-tile interior tile is the last mask (15 for cardinal16, 255 for blob47)
    full_tile_score = 1.0
    tile_entries: list[dict[str, Any]] = []

    for idx, frame in enumerate(frameset.frames):
        r, c = divmod(idx, grid_cols)
        y0, y1 = r * cell_h, (r + 1) * cell_h
        x0, x1 = c * cell_w, (c + 1) * cell_w

        opaque = frame.base[:, :, 3] >= style.alpha_threshold
        # Tiles typically stay lineless/opaque; compute normal before style
        norm = compute_tangent_normal(frame, None, spec, alpha_threshold=style.alpha_threshold)
        lmask = build_lighting_mask(opaque, None, frame.emit, spec)
        em = build_emissive_map(frame, opaque)

        alb_sheet[y0:y1, x0:x1] = _extrude_gutter(frame.base, gutter_px)
        norm_sheet[y0:y1, x0:x1] = _extrude_gutter(norm, gutter_px)
        mask_sheet[y0:y1, x0:x1] = _extrude_gutter(lmask, gutter_px)
        emit_sheet[y0:y1, x0:x1] = _extrude_gutter(em, gutter_px)
        if orm_sheet is not None:
            orm = build_orm_map(frame, opaque)
            orm_sheet[y0:y1, x0:x1] = _extrude_gutter(orm, gutter_px)

        bitmask = int(frame.meta.get("mask", masks[idx] if idx < len(masks) else idx))
        if bitmask == masks[-1]:
            full_tile_score = seamless_edge_score(frame.base[:, :, :3])
        tile_entries.append(
            {
                "index": idx,
                "mask": bitmask,
                "cell_rect": [x0, y0, cell_w, cell_h],
                "inner_rect": [x0 + gutter_px, y0 + gutter_px, ts_w, ts_h],
            }
        )

    albedo_path = prefix.parent / f"{prefix.name}_albedo.png"
    normal_path = prefix.parent / f"{prefix.name}_normal.png"
    mask_path = prefix.parent / f"{prefix.name}_mask.png"
    emissive_path = prefix.parent / f"{prefix.name}_emissive.png"
    Image.fromarray(alb_sheet, mode="RGBA").save(albedo_path)
    Image.fromarray(norm_sheet, mode="RGB").save(normal_path)
    Image.fromarray(mask_sheet, mode="RGBA").save(mask_path)
    Image.fromarray(emit_sheet, mode="RGB").save(emissive_path)

    files = {
        "albedo": albedo_path.name,
        "normal": normal_path.name,
        "mask": mask_path.name,
        "emissive": emissive_path.name,
    }
    file_sha = {
        "albedo": sha256_file(albedo_path),
        "normal": sha256_file(normal_path),
        "mask": sha256_file(mask_path),
        "emissive": sha256_file(emissive_path),
    }
    if orm_sheet is not None:
        orm_path = prefix.parent / f"{prefix.name}_orm.png"
        Image.fromarray(orm_sheet, mode="RGB").save(orm_path)
        files["orm"] = orm_path.name
        file_sha["orm"] = sha256_file(orm_path)

    raw_ase_name = None
    if export_raw_aseprite:
        from total_pixel.aseprite_io import export_frameset_to_aseprite
        raw_ase_path = prefix.parent / f"{prefix.name}.aseprite"
        export_frameset_to_aseprite(frameset, raw_ase_path, include_aux_layers=True)
        raw_ase_name = raw_ase_path.name

    manifest: dict[str, Any] = {
        "schema": "total-pixel.tileset.v1",
        "layout": layout,
        "target_engine": spec.target_engine,
        "tile_size": [ts_w, ts_h],
        "gutter_px": gutter_px,
        "cell_size": [cell_w, cell_h],
        "cols": grid_cols,
        "rows": grid_rows,
        "tile_count": n,
        "seamless_score_full_tile": round(full_tile_score, 4),
        "raw_aseprite": raw_ase_name,
        "files": files,
        "file_sha256": file_sha,
        "source_sha256": frameset.compute_sha256(),
        "tiles": tile_entries,
    }
    manifest_path = prefix.parent / f"{prefix.name}.tileset.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {"manifest_path": str(manifest_path), "manifest": manifest}
