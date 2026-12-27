"""Bit-exact UI 9-Slice composition (scale & repeat modes) and UMG bundle baking."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from total_pixel.frames import Frame, SliceSpec
from total_pixel.hd2d import sha256_file
from total_pixel.style import PixelStyleSpec, apply_style_frame


def _resize_patch(patch: np.ndarray, out_w: int, out_h: int, mode: str) -> np.ndarray:
    ph, pw = patch.shape[:2]
    if out_w <= 0 or out_h <= 0:
        return np.zeros((max(0, out_h), max(0, out_w), patch.shape[2]), dtype=np.uint8)
    if (pw, ph) == (out_w, out_h):
        return patch.copy()
    if mode == "repeat":
        ry = (out_h + ph - 1) // ph
        rx = (out_w + pw - 1) // pw
        return np.tile(patch, (ry, rx, 1))[:out_h, :out_w]
    # mode == "scale" using strict nearest-neighbor sampling
    img = Image.fromarray(patch, mode="RGBA")
    return np.asarray(img.resize((out_w, out_h), Image.Resampling.NEAREST), dtype=np.uint8)


def compose_9slice(
    master_rgba: np.ndarray,
    spec: SliceSpec,
    target_size: tuple[int, int],
) -> np.ndarray:
    """Compose a 9-slice patch to target_size (W, H) with bit-exact 4-corner preservation."""
    arr = np.asarray(master_rgba, dtype=np.uint8)
    bx, by, bw, bh = spec.bounds
    crop = arr[by : by + bh, bx : bx + bw]
    if crop.shape[:2] != (bh, bw):
        raise ValueError(f"master image {arr.shape[:2]} too small for bounds {spec.bounds}")

    bl, bt, br, bb = spec.border
    tw, th = int(target_size[0]), int(target_size[1])
    if tw < bl + br or th < bt + bb:
        raise ValueError(f"target_size {target_size} smaller than border sum {(bl + br, bt + bb)}")

    out = np.zeros((th, tw, 4), dtype=np.uint8)
    mid_sw = bw - bl - br
    mid_sh = bh - bt - bb
    mid_tw = tw - bl - br
    mid_th = th - bt - bb

    # 4 corners: strict bit-exact copy
    if bt > 0 and bl > 0:
        out[:bt, :bl] = crop[:bt, :bl]
    if bt > 0 and br > 0:
        out[:bt, tw - br :] = crop[:bt, bw - br :]
    if bb > 0 and bl > 0:
        out[th - bb :, :bl] = crop[bh - bb :, :bl]
    if bb > 0 and br > 0:
        out[th - bb :, tw - br :] = crop[bh - bb :, bw - br :]

    # Edges and center
    if bt > 0 and mid_tw > 0:
        out[:bt, bl : tw - br] = _resize_patch(crop[:bt, bl : bw - br], mid_tw, bt, spec.mode)
    if bb > 0 and mid_tw > 0:
        out[th - bb :, bl : tw - br] = _resize_patch(crop[bh - bb :, bl : bw - br], mid_tw, bb, spec.mode)
    if bl > 0 and mid_th > 0:
        out[bt : th - bb, :bl] = _resize_patch(crop[bt : bh - bb, :bl], bl, mid_th, spec.mode)
    if br > 0 and mid_th > 0:
        out[bt : th - bb, tw - br :] = _resize_patch(crop[bt : bh - bb, bw - br :], br, mid_th, spec.mode)
    if mid_tw > 0 and mid_th > 0:
        out[bt : th - bb, bl : tw - br] = _resize_patch(
            crop[bt : bh - bb, bl : bw - br], mid_tw, mid_th, spec.mode
        )
    return out


def verify_4corner_exact(master: np.ndarray, composed: np.ndarray, border: tuple[int, int, int, int]) -> bool:
    bl, bt, br, bb = border
    mh, mw = master.shape[:2]
    ch, cw = composed.shape[:2]
    checks = [
        np.array_equal(master[:bt, :bl], composed[:bt, :bl]) if (bt and bl) else True,
        np.array_equal(master[:bt, mw - br :], composed[:bt, cw - br :]) if (bt and br) else True,
        np.array_equal(master[mh - bb :, :bl], composed[ch - bb :, :bl]) if (bb and bl) else True,
        np.array_equal(master[mh - bb :, mw - br :], composed[ch - bb :, cw - br :]) if (bb and br) else True,
    ]
    return all(checks)


def bake_9slice_bundle(
    image: np.ndarray | Image.Image,
    spec: SliceSpec,
    out_prefix: Path | str,
    style: PixelStyleSpec | None = None,
    export_raw_aseprite: bool = True,
) -> dict[str, Any]:
    """Crop master patch to spec.bounds, run 5 stress tests, and emit *.9slice.json."""
    rgba = np.asarray(image.convert("RGBA"), dtype=np.uint8) if isinstance(image, Image.Image) else np.asarray(image, dtype=np.uint8)
    bx, by, bw, bh = spec.bounds
    master = rgba[by : by + bh, bx : bx + bw].copy()
    if style is not None:
        master, _ = apply_style_frame(Frame(base=master), style)

    norm_spec = spec.normalized()
    bl, bt, br, bb = norm_spec.border

    prefix = Path(out_prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)

    master_path = prefix.parent / f"{prefix.name}_9slice.png"
    Image.fromarray(master, mode="RGBA").save(master_path)

    min_w = max(bl + br + 1, bl + br + (norm_spec.repeat_period[0] if norm_spec.repeat_period else 1))
    min_h = max(bt + bb + 1, bt + bb + (norm_spec.repeat_period[1] if norm_spec.repeat_period else 1))
    stress_sizes: dict[str, tuple[int, int]] = {
        "min": (min_w, min_h),
        "orig": (bw, bh),
        "odd": (bw + 17, bh + 13),
        "wide": (240, 72),
        "tall": (168, 120),
    }

    renders: list[tuple[str, np.ndarray]] = []
    stress_results: dict[str, dict[str, Any]] = {}
    for label, sz in stress_sizes.items():
        comp = compose_9slice(master, norm_spec, sz)
        exact = verify_4corner_exact(master, comp, norm_spec.border)
        stress_results[label] = {"size": list(sz), "corner_exact": exact}
        renders.append((label, comp))

    # Build horizontal stress comparison sheet on dark background
    pad = 8
    total_w = sum(im.shape[1] + pad for _, im in renders) + pad
    max_h = max(im.shape[0] for _, im in renders) + 2 * pad
    sheet = np.full((max_h, total_w, 4), (24, 24, 32, 255), dtype=np.uint8)
    cx = pad
    for _, im in renders:
        sh, sw = im.shape[:2]
        bg = Image.new("RGBA", (sw, sh), (24, 24, 32, 255))
        bg.alpha_composite(Image.fromarray(im, mode="RGBA"))
        sheet[pad : pad + sh, cx : cx + sw] = np.asarray(bg, dtype=np.uint8)
        cx += sw + pad
    stress_path = prefix.parent / f"{prefix.name}_stress.png"
    Image.fromarray(sheet, mode="RGBA").save(stress_path)

    raw_ase_name = None
    if export_raw_aseprite:
        from total_pixel.aseprite_io import export_frameset_to_aseprite
        from total_pixel.frames import FrameSet as _FS
        raw_ase_path = prefix.parent / f"{prefix.name}.aseprite"
        export_frameset_to_aseprite(
            _FS(frames=[Frame(base=master)], width=bw, height=bh, pivot=norm_spec.pivot),
            raw_ase_path,
            slice_spec=norm_spec,
            include_aux_layers=False,
        )
        raw_ase_name = raw_ase_path.name

    manifest: dict[str, Any] = {
        "schema": "total-pixel.9slice.v1",
        "master_file": master_path.name,
        "master_sha256": sha256_file(master_path),
        "raw_aseprite": raw_ase_name,
        "stress_sheet": stress_path.name,
        "size": [bw, bh],
        "bounds": list(norm_spec.bounds),
        "source_bounds": list(spec.bounds),
        "border": list(norm_spec.border),
        "content": list(norm_spec.content),
        "pivot": list(norm_spec.pivot),
        "mode": norm_spec.mode,
        "repeat_period": list(norm_spec.repeat_period) if norm_spec.repeat_period is not None else None,
        "unreal_umg_margin": norm_spec.unreal_umg_margin(),
        "stress_results": stress_results,
    }
    manifest_path = prefix.parent / f"{prefix.name}.9slice.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {"manifest_path": str(manifest_path), "manifest": manifest}
