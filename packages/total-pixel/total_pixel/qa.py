"""Offline integrity auditor (check_hd2d / check_sheet) and diagnostic visual review board."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from total_pixel.frames import SliceSpec
from total_pixel.hd2d import HD2DSpec, shade_with_light, sha256_file
from total_pixel.nine_slice import compose_9slice, verify_4corner_exact


def _load_rgba(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGBA"), dtype=np.uint8)


def _load_rgb(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"), dtype=np.uint8)


def _audit_hd2d_manifest(manifest_path: Path, data: dict[str, Any]) -> dict[str, Any]:
    root = manifest_path.parent
    errors: list[str] = []
    warnings: list[str] = []
    files = data.get("files", {})
    file_sha = data.get("file_sha256", {})

    for key in ("albedo", "normal", "mask", "emissive"):
        if key not in files:
            errors.append(f"missing required channel key: {key}")
            continue
        p = root / files[key]
        if not p.is_file():
            errors.append(f"missing channel file: {p.name}")
            continue
        if key in file_sha and sha256_file(p) != file_sha[key]:
            errors.append(f"sha256 mismatch for {key}: {p.name}")

    if "orm" in files:
        p = root / files["orm"]
        if not p.is_file():
            errors.append(f"missing orm file: {p.name}")
        elif "orm" in file_sha and sha256_file(p) != file_sha["orm"]:
            errors.append(f"sha256 mismatch for orm: {p.name}")

    if errors:
        return {"ok": False, "schema": data.get("schema"), "errors": errors, "warnings": warnings}

    alb = _load_rgba(root / files["albedo"])
    norm = _load_rgb(root / files["normal"])
    mask = _load_rgba(root / files["mask"])
    if alb.shape[:2] != norm.shape[:2] or alb.shape[:2] != mask.shape[:2]:
        errors.append(f"channel dimension mismatch: albedo={alb.shape[:2]}, normal={norm.shape[:2]}, mask={mask.shape[:2]}")
        return {"ok": False, "schema": data.get("schema"), "errors": errors, "warnings": warnings}

    # 1. Hard alpha check
    alpha = alb[:, :, 3]
    non_hard = int(np.count_nonzero((alpha != 0) & (alpha != 255)))
    if non_hard > 0:
        errors.append(f"non-hard alpha pixels detected: {non_hard}")

    # 2. Guard pixel cleanliness + cell_pivot verification
    guard = int(data.get("guard_px", 0))
    cell_w, cell_h = int(data["cell_size"][0]), int(data["cell_size"][1])
    if guard < 1:
        errors.append(f"guard_px must be >= 1, got {guard}")
    for entry in data.get("frames", []):
        cx, cy, cw, ch = entry["cell_rect"]
        cell_alpha = alpha[cy : cy + ch, cx : cx + cw]
        if guard > 0:
            border_opaque = (
                int(np.count_nonzero(cell_alpha[:guard, :]))
                + int(np.count_nonzero(cell_alpha[-guard:, :]))
                + int(np.count_nonzero(cell_alpha[:, :guard]))
                + int(np.count_nonzero(cell_alpha[:, -guard:]))
            )
            if border_opaque > 0:
                errors.append(f"frame {entry['index']} leaked {border_opaque} opaque pixels into guard border")
        pv = entry.get("pivot", [0, 0])
        cpv = entry.get("cell_pivot", [0, 0])
        if cpv != [pv[0] + guard, pv[1] + guard]:
            errors.append(f"frame {entry['index']} cell_pivot {cpv} != pivot+guard {[pv[0] + guard, pv[1] + guard]}")

    # 3. Normal exactness on background + outline
    outline_bool = mask[:, :, 2] > 0
    bg_or_outline = (alpha == 0) | outline_bool
    if bg_or_outline.any():
        delta = np.abs(norm[bg_or_outline].astype(np.int16) - np.array([128, 128, 255], dtype=np.int16))
        max_dev = int(delta.max())
        if max_dev > 1:
            bad = int(np.count_nonzero(np.any(delta > 1, axis=-1)))
            errors.append(f"bg/outline normal not neutral #8080FF ({bad} pixels, max_dev={max_dev})")

    # 4. Opaque body normal unit-vector length & nz > 0
    body = (alpha > 0) & (~outline_bool)
    min_len, max_len = 1.0, 1.0
    if body.any():
        nv = (norm[body].astype(np.float32) - 128.0) / 127.0
        lengths = np.sqrt(np.sum(nv * nv, axis=-1))
        min_len = float(lengths.min())
        max_len = float(lengths.max())
        if min_len < 0.95 or max_len > 1.05:
            errors.append(f"body normal unit length out of [0.95, 1.05]: [{min_len:.3f}, {max_len:.3f}]")
        bad_nz = int(np.count_nonzero(nv[:, 2] <= 0.0))
        if bad_nz > 0:
            errors.append(f"body normal has {bad_nz} pixels with nz <= 0")

    # 5. Palette color count (check body pixels so selective/tinted outlines do not trigger false positives)
    max_colors = data.get("max_colors")
    body_colors = 0
    total_colors = 0
    opaque_all = alpha > 0
    if opaque_all.any():
        total_colors = int(len(np.unique(alb[opaque_all, :3], axis=0)))
    if body.any():
        body_colors = int(len(np.unique(alb[body, :3], axis=0)))
        if max_colors is not None and body_colors > int(max_colors):
            errors.append(f"body color count {body_colors} exceeds max_colors={max_colors}")

    # 6. Subpixel camera metadata
    if data.get("pixel_scale") != 1:
        errors.append(f"pixel_scale must be 1 for 1x native delivery, got {data.get('pixel_scale')}")
    if not data.get("camera_subpixel_offset_ready", False):
        warnings.append("camera_subpixel_offset_ready is false")

    if data.get("raw_aseprite"):
        raw_path = root / data["raw_aseprite"]
        if not raw_path.is_file():
            errors.append(f"missing raw_aseprite file: {raw_path.name}")

    return {
        "ok": len(errors) == 0,
        "schema": data.get("schema"),
        "target_engine": data.get("target_engine"),
        "body_colors": body_colors,
        "total_colors": total_colors,
        "normal_length_range": [round(min_len, 4), round(max_len, 4)],
        "errors": errors,
        "warnings": warnings,
    }


def _audit_tileset_manifest(manifest_path: Path, data: dict[str, Any]) -> dict[str, Any]:
    root = manifest_path.parent
    errors: list[str] = []
    warnings: list[str] = []
    files = data.get("files", {})
    file_sha = data.get("file_sha256", {})

    loaded: dict[str, np.ndarray] = {}
    for key, p_name in files.items():
        p = root / p_name
        if not p.is_file():
            errors.append(f"missing tileset channel file: {p_name}")
            continue
        if key in file_sha and sha256_file(p) != file_sha[key]:
            errors.append(f"sha256 mismatch for {key}: {p_name}")
        with Image.open(p) as im:
            loaded[key] = np.asarray(im)

    if errors:
        return {"ok": False, "schema": data.get("schema"), "errors": errors, "warnings": warnings}

    gutter = int(data.get("gutter_px", 0))
    if gutter < 1:
        errors.append(f"tileset gutter_px must be >= 1, got {gutter}")

    # Verify synchronized edge-replicated gutters across every channel
    for tile in data.get("tiles", []):
        cx, cy, cw, ch = tile["cell_rect"]
        ix, iy, iw, ih = tile["inner_rect"]
        for key, arr in loaded.items():
            cell = arr[cy : cy + ch, cx : cx + cw]
            inner = arr[iy : iy + ih, ix : ix + iw]
            if not np.array_equal(cell[:gutter, gutter : gutter + iw], np.repeat(inner[0:1, :], gutter, axis=0)):
                errors.append(f"tile {tile['index']} channel {key} top gutter mismatch")
                break
            if not np.array_equal(cell[-gutter:, gutter : gutter + iw], np.repeat(inner[-1:, :], gutter, axis=0)):
                errors.append(f"tile {tile['index']} channel {key} bottom gutter mismatch")
                break
            if not np.array_equal(cell[gutter : gutter + ih, :gutter], np.repeat(inner[:, 0:1], gutter, axis=1)):
                errors.append(f"tile {tile['index']} channel {key} left gutter mismatch")
                break
            if not np.array_equal(cell[gutter : gutter + ih, -gutter:], np.repeat(inner[:, -1:], gutter, axis=1)):
                errors.append(f"tile {tile['index']} channel {key} right gutter mismatch")
                break
        if errors:
            break

    seamless = float(data.get("seamless_score_full_tile", 0.0))
    if seamless < 0.7:
        warnings.append(f"low full-tile seamless score: {seamless:.3f}")

    if data.get("raw_aseprite"):
        raw_path = root / data["raw_aseprite"]
        if not raw_path.is_file():
            errors.append(f"missing raw_aseprite file: {raw_path.name}")

    return {
        "ok": len(errors) == 0,
        "schema": data.get("schema"),
        "layout": data.get("layout"),
        "tile_count": data.get("tile_count"),
        "seamless_score_full_tile": seamless,
        "errors": errors,
        "warnings": warnings,
    }


def _audit_9slice_manifest(manifest_path: Path, data: dict[str, Any]) -> dict[str, Any]:
    root = manifest_path.parent
    errors: list[str] = []
    warnings: list[str] = []
    master_name = data.get("master_file", "")
    master_path = root / master_name
    if not master_path.is_file():
        return {"ok": False, "schema": data.get("schema"), "errors": [f"missing master file: {master_name}"], "warnings": warnings}
    if "master_sha256" in data and sha256_file(master_path) != data["master_sha256"]:
        errors.append("master_sha256 mismatch")

    master = _load_rgba(master_path)
    mh, mw = master.shape[:2]
    if data.get("bounds") != [0, 0, mw, mh]:
        errors.append(f"bounds {data.get('bounds')} must be normalized to [0, 0, {mw}, {mh}]")

    non_hard = int(np.count_nonzero((master[:, :, 3] != 0) & (master[:, :, 3] != 255)))
    if non_hard > 0:
        errors.append(f"9-slice master has {non_hard} non-hard alpha pixels")

    margin = data.get("unreal_umg_margin", {})
    border = tuple(int(v) for v in data.get("border", [0, 0, 0, 0]))
    expected_margin = {
        "left": border[0] / mw,
        "top": border[1] / mh,
        "right": border[2] / mw,
        "bottom": border[3] / mh,
    }
    for k, exp in expected_margin.items():
        val = float(margin.get(k, -1.0))
        if val < 0.0 or val > 1.0 or abs(val - exp) > 1e-6:
            errors.append(f"invalid unreal_umg_margin.{k}: got {val}, expected {exp}")

    spec = SliceSpec.from_dict(
        {
            "bounds": data["bounds"],
            "border": data["border"],
            "content": data["content"],
            "pivot": data.get("pivot", [0, 0]),
            "mode": data.get("mode", "scale"),
            "repeat_period": data.get("repeat_period"),
        }
    )
    for label, entry in data.get("stress_results", {}).items():
        sz = (int(entry["size"][0]), int(entry["size"][1]))
        comp = compose_9slice(master, spec, sz)
        if not verify_4corner_exact(master, comp, spec.border):
            errors.append(f"9-slice 4-corner mismatch at stress size {label}={sz}")

    if data.get("raw_aseprite"):
        raw_path = root / data["raw_aseprite"]
        if not raw_path.is_file():
            errors.append(f"missing raw_aseprite file: {raw_path.name}")

    return {
        "ok": len(errors) == 0,
        "schema": data.get("schema"),
        "mode": data.get("mode"),
        "size": [mw, mh],
        "errors": errors,
        "warnings": warnings,
    }


def _audit_paper2d_manifest(manifest_path: Path, data: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    frames = data.get("frames", [])
    if not frames:
        return {"ok": False, "schema": data.get("schema"), "errors": ["empty frames list"], "warnings": warnings}
    durations = [int(f["ms"]) for f in frames]
    g = durations[0]
    for d in durations[1:]:
        g = math.gcd(g, d)
    if int(data.get("gcd_ms", -1)) != g:
        errors.append(f"gcd_ms {data.get('gcd_ms')} != exact GCD {g}")
    expected_fps = 1000.0 / float(g)
    if abs(float(data.get("fps", 0.0)) - expected_fps) > 1e-3:
        errors.append(f"fps {data.get('fps')} != expected {expected_fps:.6f}")
    run_sum = 0
    for f in frames:
        exp_run = int(f["ms"]) // g
        if int(f.get("frame_run", -1)) != exp_run:
            errors.append(f"frame {f['index']} frame_run {f.get('frame_run')} != {exp_run}")
        run_sum += exp_run
    if int(data.get("total_frame_runs", -1)) != run_sum:
        errors.append(f"total_frame_runs {data.get('total_frame_runs')} != {run_sum}")
    return {
        "ok": len(errors) == 0,
        "schema": data.get("schema"),
        "gcd_ms": g,
        "fps": round(expected_fps, 6),
        "total_frame_runs": run_sum,
        "errors": errors,
        "warnings": warnings,
    }


def check_hd2d(manifest_path: Path | str) -> dict[str, Any]:
    """Audit .hd2d.json, .tileset.json, .9slice.json, or .paper2d.json manifest contracts."""
    p = Path(manifest_path)
    data = json.loads(p.read_text(encoding="utf-8"))
    name = p.name.lower()
    schema = str(data.get("schema", ""))
    if name.endswith(".hd2d.json") or schema == "total-pixel.hd2d.v1":
        return _audit_hd2d_manifest(p, data)
    if name.endswith(".tileset.json") or schema == "total-pixel.tileset.v1":
        return _audit_tileset_manifest(p, data)
    if name.endswith(".9slice.json") or schema == "total-pixel.9slice.v1":
        return _audit_9slice_manifest(p, data)
    if name.endswith(".paper2d.json") or schema == "total-pixel.paper2d.v1":
        return _audit_paper2d_manifest(p, data)
    return {"ok": False, "schema": schema, "errors": [f"unrecognized manifest type: {p.name}"], "warnings": []}


def check_sheet(
    path: Path | str,
    frame_w: int,
    frame_h: int,
    frames: int,
    max_colors: int = 64,
    max_stray_ratio: float = 0.05,
    ground_y: int | None = None,
    peak_window: tuple[int, int] | None = None,
) -> dict[str, Any]:
    """Audit raw sprite sheet pixel hygiene: hard alpha, colors, stray pixels, and VFX bounds."""
    arr = _load_rgba(Path(path))
    sh, sw = arr.shape[:2]
    errors: list[str] = []
    warnings: list[str] = []
    if sw % frame_w != 0 or sh % frame_h != 0:
        return {"ok": False, "errors": [f"sheet size {(sw, sh)} not divisible by {(frame_w, frame_h)}"], "warnings": warnings}
    cols = sw // frame_w
    alpha = arr[:, :, 3]
    non_hard = int(np.count_nonzero((alpha != 0) & (alpha != 255)))
    if non_hard > 0:
        errors.append(f"non-hard alpha pixels: {non_hard}")
    opaque_all = alpha > 0
    color_count = int(len(np.unique(arr[opaque_all, :3], axis=0))) if opaque_all.any() else 0
    if color_count > max_colors:
        errors.append(f"color count {color_count} > max_colors {max_colors}")

    stray_total = 0
    opaque_total = int(np.count_nonzero(opaque_all))
    peak_frame = -1
    peak_area = -1
    below_ground = 0

    for i in range(frames):
        r, c = divmod(i, cols)
        cell = arr[r * frame_h : (r + 1) * frame_h, c * frame_w : (c + 1) * frame_w]
        op = cell[:, :, 3] > 0
        area = int(np.count_nonzero(op))
        if area > peak_area:
            peak_area = area
            peak_frame = i
        if ground_y is not None and ground_y + 1 < frame_h:
            below_ground += int(np.count_nonzero(op[ground_y + 1 :, :]))
        if op.any():
            pad = np.pad(op, 1, mode="constant", constant_values=False)
            nb = pad[:-2, 1:-1].astype(np.uint8) + pad[2:, 1:-1] + pad[1:-1, :-2] + pad[1:-1, 2:]
            stray_total += int(np.count_nonzero(op & (nb == 0)))

    stray_ratio = stray_total / max(1, opaque_total)
    if stray_ratio > max_stray_ratio:
        warnings.append(f"stray pixel ratio {stray_ratio:.4f} > {max_stray_ratio}")
    if ground_y is not None and below_ground > 0:
        warnings.append(f"{below_ground} opaque pixels below ground_y={ground_y}")
    if peak_window is not None and not (peak_window[0] <= peak_frame <= peak_window[1]):
        errors.append(f"peak frame {peak_frame} outside peak_window {peak_window}")

    return {
        "ok": len(errors) == 0,
        "colors": color_count,
        "stray_pixels": stray_total,
        "stray_ratio": round(stray_ratio, 4),
        "peak_frame": peak_frame,
        "errors": errors,
        "warnings": warnings,
    }


def _composite_on_bg(rgba: np.ndarray, bg_rgb: tuple[int, int, int]) -> Image.Image:
    h, w = rgba.shape[:2]
    bg = Image.new("RGBA", (w, h), (*bg_rgb, 255))
    bg.alpha_composite(Image.fromarray(rgba, mode="RGBA"))
    return bg.convert("RGB")


def _paste_labeled(canvas: Image.Image, draw: ImageDraw.ImageDraw, img: Image.Image, x: int, y: int, label: str) -> None:
    draw.text((x, y), label, fill=(230, 232, 240))
    canvas.paste(img, (x, y + 14))


def render_review_board(
    manifest_path: Path | str,
    out_path: Path | str,
    zoom: int = 4,
) -> Path:
    """Render diagnostic PNG review board for .hd2d.json, .tileset.json, or .9slice.json."""
    mp = Path(manifest_path)
    data = json.loads(mp.read_text(encoding="utf-8"))
    root = mp.parent
    schema = str(data.get("schema", ""))
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    z = max(1, int(zoom))

    if schema == "total-pixel.hd2d.v1" or mp.name.endswith(".hd2d.json"):
        files = data["files"]
        cx, cy, cw, ch = data["frames"][0]["cell_rect"]
        alb = _load_rgba(root / files["albedo"])[cy : cy + ch, cx : cx + cw]
        norm = _load_rgb(root / files["normal"])[cy : cy + ch, cx : cx + cw]
        # CRITICAL: Never alpha-composite mask.png (A channel is emission intensity, not opacity!)
        mask_rgba = _load_rgba(root / files["mask"])[cy : cy + ch, cx : cx + cw]
        mask_rgb = mask_rgba[:, :, :3]
        emit_a = mask_rgba[:, :, 3]
        emissive = _load_rgb(root / files["emissive"])[cy : cy + ch, cx : cx + cw]

        dark_z = _composite_on_bg(alb, (24, 26, 36)).resize((cw * z, ch * z), Image.Resampling.NEAREST)
        light_z = _composite_on_bg(alb, (214, 220, 228)).resize((cw * z, ch * z), Image.Resampling.NEAREST)
        native_1x = _composite_on_bg(alb, (24, 26, 36))
        norm_z = Image.fromarray(norm, mode="RGB").resize((cw * z, ch * z), Image.Resampling.NEAREST)
        mask_rgb_z = Image.fromarray(mask_rgb, mode="RGB").resize((cw * z, ch * z), Image.Resampling.NEAREST)
        emit_z = Image.fromarray(emit_a, mode="L").convert("RGB").resize((cw * z, ch * z), Image.Resampling.NEAREST)

        spec = HD2DSpec(target_engine=data.get("target_engine", "ue5.9_ue6"))
        lit_tiles = []
        for deg in (0, 90, 180, 270):
            rad = math.radians(deg)
            lit = shade_with_light(alb, norm, mask_rgba, emissive, spec, (math.cos(rad) * 0.85, math.sin(rad) * 0.85, 0.55))
            lit_tiles.append(Image.fromarray(lit, mode="RGB").resize((cw * z, ch * z), Image.Resampling.NEAREST))

        pad = 12
        pw, ph = cw * z, ch * z
        board_w = max(pad * 5 + pw * 4, pad * 3 + max(cw, pw) * 2)
        board_h = pad * 4 + 3 * (ph + 14)
        board = Image.new("RGB", (board_w, board_h), (16, 18, 24))
        draw = ImageDraw.Draw(board)

        y0 = pad
        _paste_labeled(board, draw, native_1x, pad, y0, "1x Native")
        _paste_labeled(board, draw, dark_z, pad * 2 + pw, y0, f"Dark BG ({z}x)")
        _paste_labeled(board, draw, light_z, pad * 3 + pw * 2, y0, f"Light BG ({z}x)")

        y1 = y0 + ph + 14 + pad
        _paste_labeled(board, draw, norm_z, pad, y1, f"Normal ({data.get('normal_convention', '')})")
        _paste_labeled(board, draw, mask_rgb_z, pad * 2 + pw, y1, "Mask_RGB (no A)")
        _paste_labeled(board, draw, emit_z, pad * 3 + pw * 2, y1, "Mask_Emit (A)")

        y2 = y1 + ph + 14 + pad
        for i, (deg, tile) in enumerate(zip((0, 90, 180, 270), lit_tiles)):
            _paste_labeled(board, draw, tile, pad + i * (pw + pad), y2, f"Lit {deg}deg")

        board.save(dest)
        return dest

    if schema == "total-pixel.tileset.v1" or mp.name.endswith(".tileset.json"):
        files = data["files"]
        alb_im = Image.open(root / files["albedo"]).convert("RGBA")
        norm_im = Image.open(root / files["normal"]).convert("RGB")
        mask_arr = _load_rgba(root / files["mask"])
        mask_im = Image.fromarray(mask_arr[:, :, :3], mode="RGB")
        w, h = alb_im.size
        alb_z = _composite_on_bg(np.asarray(alb_im), (24, 26, 36)).resize((w * 2, h * 2), Image.Resampling.NEAREST)
        norm_z = norm_im.resize((w * 2, h * 2), Image.Resampling.NEAREST)
        mask_z = mask_im.resize((w * 2, h * 2), Image.Resampling.NEAREST)
        pad = 12
        board = Image.new("RGB", (pad * 4 + w * 6, pad * 2 + h * 2 + 14), (16, 18, 24))
        draw = ImageDraw.Draw(board)
        _paste_labeled(board, draw, alb_z, pad, pad, "Tileset Albedo (2x)")
        _paste_labeled(board, draw, norm_z, pad * 2 + w * 2, pad, "Normal (2x)")
        _paste_labeled(board, draw, mask_z, pad * 3 + w * 4, pad, "Mask_RGB (2x)")
        board.save(dest)
        return dest

    if schema == "total-pixel.9slice.v1" or mp.name.endswith(".9slice.json"):
        master = _load_rgba(root / data["master_file"])
        stress = Image.open(root / data["stress_sheet"]).convert("RGB")
        mh, mw = master.shape[:2]
        mz = _composite_on_bg(master, (24, 26, 36)).resize((mw * z, mh * z), Image.Resampling.NEAREST)
        pad = 12
        bw = max(mz.width, stress.width) + pad * 2
        bh = mz.height + stress.height + pad * 3 + 28
        board = Image.new("RGB", (bw, bh), (16, 18, 24))
        draw = ImageDraw.Draw(board)
        _paste_labeled(board, draw, mz, pad, pad, f"9-Slice Master ({z}x)")
        _paste_labeled(board, draw, stress, pad, pad * 2 + mz.height + 14, "Stress Sizes (min/orig/odd/wide/tall)")
        board.save(dest)
        return dest

    raise ValueError(f"unsupported manifest for review board: {mp.name}")
