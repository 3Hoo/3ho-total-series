"""Auto-compile loose user reference images in references/style/<style_id>/raw/ into a single
numbered Visual Style & Recipe Sheet (compiled_sheet.jpg) + auto-extracted 1D LUT stops.

Zero manual Photoshop stitching required:
- Drop any screenshots, crops, or recipe cards into references/style/<style_id>/raw/
- Run this script to generate compiled_sheet.jpg (with #01..#N badges, 4-stop color temperature
  swatches, and luminance ratios) and palette_manifest.json.
- Pass --init-doc to scaffold a new 6-Block <style_id>.md if it does not exist yet.

Usage:
  uv run --no-project --with numpy --with pillow python skills/shared/compile_style_sheet.py \
    --style-dir skills/total-vfx/references/style/semi-real-elemental
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw


def extract_lut_stops(im: Image.Image) -> tuple[list[str], str, list[float]]:
    """Extracts 4 color-temperature stops (Core p96, Primary p75, Secondary p45, Shadow p15)
    and grayscale luminance percentiles from an RGB image."""
    arr = np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0
    lum = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
    flat_rgb = arr.reshape(-1, 3)
    flat_lum = lum.reshape(-1)

    # Filter out pure background black (<0.03) when enough active pixels exist
    active_mask = flat_lum > 0.035
    if np.count_nonzero(active_mask) > 200:
        pts_rgb = flat_rgb[active_mask]
        pts_lum = flat_lum[active_mask]
    else:
        pts_rgb = flat_rgb
        pts_lum = flat_lum

    order = np.argsort(pts_lum)
    n = len(order)
    quantiles = [0.96, 0.72, 0.42, 0.12]
    positions = ["0.0", "0.35", "0.70", "1.0"]
    hex_stops: list[str] = []
    lum_vals: list[float] = []

    for q in quantiles:
        lo = max(0, int((q - 0.03) * n))
        hi = min(n, max(lo + 1, int((q + 0.03) * n)))
        mean_rgb = pts_rgb[order[lo:hi]].mean(axis=0)
        mean_lum = float(pts_lum[order[lo:hi]].mean())
        r, g, b = [int(np.clip(c * 255.0 + 0.5, 0, 255)) for c in mean_rgb]
        hex_stops.append(f"#{r:02X}{g:02X}{b:02X}")
        lum_vals.append(round(mean_lum, 2))

    stops_arg = ",".join(f"{h}:{p}" for h, p in zip(hex_stops, positions))
    return hex_stops, stops_arg, lum_vals


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def compile_style_dir(style_dir: Path, cols: int = 3, tile_w: int = 420, tile_h: int = 280, init_doc: bool = False) -> dict:
    raw_dir = style_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    files = sorted([
        p for p in raw_dir.iterdir()
        if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp")
    ])
    if not files:
        raise ValueError(f"No images found in {raw_dir}")

    header_h = 54
    footer_bar_h = 44
    cell_h = tile_h + footer_bar_h
    rows = (len(files) + cols - 1) // cols
    sheet_w = tile_w * cols
    sheet_h = header_h + cell_h * rows

    sheet = Image.new("RGB", (sheet_w, sheet_h), (11, 14, 20))
    draw = ImageDraw.Draw(sheet)
    style_id = style_dir.name

    draw.rectangle([0, 0, sheet_w, header_h], fill=(16, 21, 31))
    draw.text(
        (16, 10),
        f"STYLE REFERENCE & VISUAL RECIPE SHEET  |  Profile: {style_id}  |  {len(files)} Indexed Panels (#01..#{len(files):02d})",
        fill=(235, 244, 255),
    )
    draw.text(
        (16, 30),
        "Each tile auto-extracts 4-stop 1D LUT [Core p96 -> Primary p72 -> Secondary p42 -> Shadow/Smoke p12] for vfx_tex.py ramp --stops",
        fill=(145, 170, 205),
    )

    manifest_items = []
    for idx, fp in enumerate(files):
        tag = f"#{idx+1:02d}"
        im = Image.open(fp).convert("RGB")
        hex_stops, stops_arg, lum_vals = extract_lut_stops(im)

        # Fit image into tile_w x tile_h preserving aspect ratio over dark-slate canvas
        canvas = Image.new("RGB", (tile_w, tile_h), (14, 17, 24))
        scale = min(tile_w / im.width, tile_h / im.height)
        nw, nh = max(1, int(im.width * scale)), max(1, int(im.height * scale))
        resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
        canvas.paste(resized, ((tile_w - nw) // 2, (tile_h - nh) // 2))

        gx = (idx % cols) * tile_w
        gy = header_h + (idx // cols) * cell_h
        sheet.paste(canvas, (gx, gy))

        # Top-left index badge
        label_txt = f"{tag}  {fp.stem[:32]}"
        draw.rectangle([gx + 6, gy + 6, gx + min(tile_w - 8, 14 + len(label_txt) * 7), gy + 28], fill=(8, 10, 15))
        draw.rectangle([gx + 6, gy + 6, gx + 40, gy + 28], fill=(2, 132, 199))
        draw.text((gx + 11, gy + 10), tag, fill=(255, 255, 255))
        draw.text((gx + 46, gy + 10), fp.stem[:28], fill=(226, 232, 240))

        # Bottom palette & value bar
        by = gy + tile_h
        draw.rectangle([gx, by, gx + tile_w, by + footer_bar_h], fill=(18, 23, 34))
        sw_w = 24
        for s_idx, hx in enumerate(hex_stops):
            sx = gx + 8 + s_idx * (sw_w + 4)
            draw.rectangle([sx, by + 6, sx + sw_w, by + 24], fill=hex_to_rgb(hx), outline=(70, 85, 110))
        draw.text((gx + 124, by + 6), f"LUT: { ' -> '.join(hex_stops) }", fill=(195, 212, 235))
        draw.text((gx + 124, by + 23), f"Lum(p96..p12): {lum_vals[0]:.2f} / {lum_vals[1]:.2f} / {lum_vals[2]:.2f} / {lum_vals[3]:.2f}", fill=(135, 155, 185))
        draw.rectangle([gx, gy, gx + tile_w - 1, gy + cell_h - 1], outline=(40, 52, 72), width=1)

        manifest_items.append({
            "index": tag,
            "file": fp.name,
            "lut_stops": stops_arg,
            "hex_palette": hex_stops,
            "luminance_quartiles": lum_vals,
        })

    out_sheet = style_dir / "compiled_sheet.jpg"
    sheet.save(out_sheet, quality=90, optimize=True)

    out_json = style_dir / "palette_manifest.json"
    out_json.write_text(json.dumps({
        "style_id": style_id,
        "compiled_sheet": str(out_sheet.name),
        "panel_count": len(manifest_items),
        "panels": manifest_items,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    doc_path = style_dir.parent / f"{style_id}.md"
    if init_doc and not doc_path.exists():
        stops_lines = "\n".join(
            f"- **`{it['index']}` (`{it['file']}`)**: `--stops \"{it['lut_stops']}\"`"
            for it in manifest_items
        )
        doc_path.write_text(f"""# [Style Profile] `{style_id}` — VFX Art Direction & Formula Reference

- **Compiled Visual Reference Sheet (Read this single image to inspect `#01..#{len(manifest_items):02d}`)**:
  `references/style/{style_id}/compiled_sheet.jpg`

---

## 1. Camera, Space & Floor Contrast Law
- **Default Camera Preset**: `55deg-arpg` | `sidescroll-ortho` | `tps-action`
- **Bright-Floor Readability Contract**: Pair additive elements (`renderOrder: 2+`) with a `NormalBlending` dark smoke/ink underlay (`renderOrder: 1`) and keep radial ring centers hollow (`vFade: [0.16, 0.58]`).

---

## 2. Color Temperature 1D LUTs & Value Hierarchy
- **Auto-Extracted 1D LUT Stops from `{style_id}/raw/` (`vfx_tex.py ramp`)**:
{stops_lines}

---

## 3. Edge, Alpha Erosion & Shader Signature
- **Erosion Softness (`erodeSoft`)**: `0.02–0.05` (crisp threshold) | `0.12–0.22` (soft smoke)
- **Dissolve Edge Burn (`Case 2`)**: `edgeWidth: 0.04, edgeGlow: 2.5`

---

## 4. Timing & Hit-Response Rhythm
- **Default Hit Archetype**: `heavy-violent` (`6f:2f:20f`) or `sharp-agile` (`1f:1f:6f`)

---

## 5. Resource-to-Screen Transformation Recipes (`#01..#{len(manifest_items):02d}`)
| Sheet Panel | Base Samples (`samples/`) | Shader / UV Formula & Parameters | Visual Principle (Why) |
|---|---|---|---|
| `#01` | `SM_VFX_*` + `T_*` | `vFade`, `distortStrength`, `pan` | Describe how raw sample transforms into `#01` |

---

## 6. Do & Don't Gate Checklist
- [ ] Zero center-disc pancake overdraw (`vFade: [0.16, 0.58]` on `SM_VFX_Disc_Ring`).
- [ ] Zero full-screen bloom whiteout (`uWhite <= 0.35` on narrow core only).
""", encoding="utf-8")

    return {"ok": True, "style_id": style_id, "panels": len(manifest_items), "sheet": str(out_sheet)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--style-dir", required=True, help="Path to references/style/<style_id> directory")
    ap.add_argument("--cols", type=int, default=3)
    ap.add_argument("--init-doc", action="store_true", help="Scaffold <style_id>.md if missing")
    args = ap.parse_args()
    res = compile_style_dir(Path(args.style_dir).resolve(), cols=args.cols, init_doc=args.init_doc)
    print("STYLE_SHEET_OK " + json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
