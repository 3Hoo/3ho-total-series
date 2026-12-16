"""Shared diagnostic review sheet builder and Pre-VLM sanity checker for Total Series production skills.

Modes:
  1. Compare sheet (3D / VFX reference vs output):
     uv run --no-project --with pillow --with numpy python review_sheet.py \
       --pair "3Q:ref.png:render.png" --pair "Front:ref_f.png:ren_f.png" \
       --out review/compare_pass1.png [--grayscale] [--grid] [--max-width 1024]

  2. Timeline / motion strip (3D animation or VFX beats):
     uv run --no-project --with pillow --with numpy python review_sheet.py \
       --strip "f01:f01.png" --strip "f14:f14.png" --strip "f22:f22.png" \
       --out review/strip.png [--cols 3] [--grayscale] [--max-width 1024]

  3. Pre-VLM texture/map sanity check (profile-aware: pbr-prop | env-trim | char-realistic | char-anime):
     uv run --no-project --with pillow --with numpy python review_sheet.py \
       --check-pbr-maps [--profile pbr-prop|env-trim|char-realistic|char-anime] \
       [--normal T_N.png] [--orm T_ORM.png] [--basecolor T_BC.png] [--ao T_AO.png] [--ilm T_ILM.png] [--sdf T_Face_SDF.png]

  4. Pre-VLM VFX peak overexposure / white-clip check:
     uv run --no-project --with pillow --with numpy python review_sheet.py \
       --check-vfx-clip peak.png [--clip-threshold 0.25]
"""

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

BG_CANVAS = (28, 28, 28)
BG_ALPHA = (128, 128, 128)
BG_HEADER = (44, 44, 44)
TEXT_COLOR = (235, 235, 235)
DIVIDER_COLOR = (72, 72, 72)
GRID_COLOR = (210, 210, 210)
GRID_COLS = ("A", "B", "C", "D")


def _load_rgb(path: Path) -> Image.Image:
    if not path.is_file():
        raise FileNotFoundError(f"image not found: {path}")
    with Image.open(path) as img:
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            bg = Image.new("RGBA", rgba.size, (*BG_ALPHA, 255))
            return Image.alpha_composite(bg, rgba).convert("RGB")
        return img.convert("RGB")


RESAMPLE_MODES = {
    "lanczos": Image.Resampling.LANCZOS,
    "nearest": Image.Resampling.NEAREST,
}


def _resolve_resample(mode: str) -> Image.Resampling:
    if mode not in RESAMPLE_MODES:
        raise ValueError(f"invalid --resample '{mode}'; expected one of {', '.join(RESAMPLE_MODES)}")
    return RESAMPLE_MODES[mode]


def _resize_height(img: Image.Image, target_h: int, resample: Image.Resampling = Image.Resampling.LANCZOS) -> Image.Image:
    if img.height == target_h:
        return img
    w = max(1, round(img.width * (target_h / img.height)))
    return img.resize((w, target_h), resample)


def _cap_width(img: Image.Image, max_width: int, resample: Image.Resampling = Image.Resampling.LANCZOS) -> Image.Image:
    if max_width <= 0 or img.width <= max_width:
        return img
    h = max(1, round(img.height * (max_width / img.width)))
    return img.resize((max_width, h), resample)


def _luma_stats(img: Image.Image) -> tuple[Image.Image, dict]:
    gray = img.convert("L")
    arr = np.asarray(gray, dtype=np.float32) / 255.0
    stats = {
        "min": round(float(arr.min()), 2),
        "p50": round(float(np.percentile(arr, 50)), 2),
        "p95": round(float(np.percentile(arr, 95)), 2),
    }
    return gray.convert("RGB"), stats


def _overlay_grid(img: Image.Image) -> Image.Image:
    out = img.copy()
    draw = ImageDraw.Draw(out)
    font = ImageFont.load_default()
    w, h = out.size
    for i in range(1, 4):
        x = round(w * i / 4)
        y = round(h * i / 4)
        draw.line([(x, 0), (x, h)], fill=GRID_COLOR, width=1)
        draw.line([(0, y), (w, y)], fill=GRID_COLOR, width=1)
    for r in range(4):
        for c in range(4):
            draw.text((round(w * c / 4) + 3, round(h * r / 4) + 2), f"{GRID_COLS[c]}{r + 1}", fill=GRID_COLOR, font=font)
    return out


def parse_pair(raw: str) -> tuple[str, Path, Path]:
    parts = raw.split(":")
    if len(parts) < 3:
        raise ValueError(f"invalid --pair '{raw}'; expected label:ref_path:render_path")
    label = parts[0].strip()
    rest = ":".join(parts[1:])
    split_candidates = []
    for i, ch in enumerate(rest):
        if ch != ":":
            continue
        if i == 1 and rest[0].isalpha():
            continue
        if i >= 2 and rest[i - 1].isalpha() and rest[i - 2] in (":",):
            continue
        split_candidates.append(i)
    for idx in split_candidates:
        left = rest[:idx].strip()
        right = rest[idx + 1 :].strip()
        if left and right:
            return label, Path(left), Path(right)
    raise ValueError(f"could not parse ref/render paths in --pair '{raw}'")


def parse_strip_item(raw: str) -> tuple[str, Path]:
    idx = raw.find(":")
    if idx <= 0:
        raise ValueError(f"invalid --strip '{raw}'; expected label:image_path")
    return raw[:idx].strip(), Path(raw[idx + 1 :].strip())


def build_compare_sheet(
    pairs: list[tuple[str, Path, Path]],
    out_path: Path,
    *,
    height: int = 360,
    ref_label: str = "Ref",
    render_label: str = "Model",
    grayscale: bool = False,
    grid: bool = False,
    max_width: int = 1024,
    pad: int = 10,
    header_h: int = 26,
    resample: str = "lanczos",
) -> Path:
    if not pairs:
        raise ValueError("at least one reference/render pair is required")

    resampling = _resolve_resample(resample)
    rows: list[tuple[str, str, Image.Image, Image.Image]] = []
    max_left_w = 0
    max_right_w = 0

    for label, ref_path, render_path in pairs:
        ref_img = _resize_height(_load_rgb(ref_path), height, resampling)
        ren_img = _resize_height(_load_rgb(render_path), height, resampling)
        rgb_ref = _overlay_grid(ref_img) if grid else ref_img
        rgb_ren = _overlay_grid(ren_img) if grid else ren_img
        prefix = f"{label} - " if label else ""
        rows.append((f"{prefix}{ref_label}", f"{prefix}{render_label}", rgb_ref, rgb_ren))
        max_left_w = max(max_left_w, rgb_ref.width)
        max_right_w = max(max_right_w, rgb_ren.width)

        if grayscale:
            g_ref, s_ref = _luma_stats(ref_img)
            g_ren, s_ren = _luma_stats(ren_img)
            rows.append(
                (
                    f"{prefix}Value ({s_ref['min']}/{s_ref['p50']}/{s_ref['p95']})",
                    f"{prefix}Value ({s_ren['min']}/{s_ren['p50']}/{s_ren['p95']})",
                    g_ref,
                    g_ren,
                )
            )

    col_gap = pad
    row_h = header_h + height
    total_w = pad + max_left_w + col_gap + max_right_w + pad
    total_h = pad + len(rows) * row_h + (len(rows) - 1) * pad + pad

    canvas = Image.new("RGB", (total_w, total_h), BG_CANVAS)
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()

    y = pad
    for left_lbl, right_lbl, left_img, right_img in rows:
        left_x = pad
        right_x = pad + max_left_w + col_gap
        draw.rectangle([left_x, y, left_x + max_left_w - 1, y + header_h - 1], fill=BG_HEADER)
        draw.rectangle([right_x, y, right_x + max_right_w - 1, y + header_h - 1], fill=BG_HEADER)
        draw.text((left_x + 8, y + 7), left_lbl, fill=TEXT_COLOR, font=font)
        draw.text((right_x + 8, y + 7), right_lbl, fill=TEXT_COLOR, font=font)

        img_y = y + header_h
        canvas.paste(left_img, (left_x + (max_left_w - left_img.width) // 2, img_y))
        canvas.paste(right_img, (right_x + (max_right_w - right_img.width) // 2, img_y))
        draw.line([(pad + max_left_w + col_gap // 2, y), (pad + max_left_w + col_gap // 2, img_y + height)], fill=DIVIDER_COLOR, width=1)
        y += row_h + pad

    canvas = _cap_width(canvas, max_width, resampling)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)
    if not out_path.is_file() or out_path.stat().st_size == 0:
        raise RuntimeError(f"failed to write comparison image: {out_path}")
    return out_path


def build_strip_sheet(
    items: list[tuple[str, Path]],
    out_path: Path,
    *,
    cols: int = 3,
    height: int = 240,
    grayscale: bool = False,
    max_width: int = 1024,
    pad: int = 8,
    header_h: int = 24,
    resample: str = "lanczos",
) -> Path:
    if not items:
        raise ValueError("at least one --strip item is required")

    resampling = _resolve_resample(resample)
    tiles: list[tuple[str, Image.Image]] = []
    max_w = 0
    for label, path in items:
        im = _resize_height(_load_rgb(path), height, resampling)
        tiles.append((label, im))
        max_w = max(max_w, im.width)
        if grayscale:
            g_im, s = _luma_stats(im)
            tiles.append((f"{label} Luma({s['min']}/{s['p50']}/{s['p95']})", g_im))

    cols = max(1, min(cols, len(tiles)))
    n_rows = math.ceil(len(tiles) / cols)
    cell_h = header_h + height
    total_w = pad + cols * (max_w + pad)
    total_h = pad + n_rows * (cell_h + pad)

    canvas = Image.new("RGB", (total_w, total_h), BG_CANVAS)
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()

    for idx, (label, im) in enumerate(tiles):
        r, c = divmod(idx, cols)
        x = pad + c * (max_w + pad)
        y = pad + r * (cell_h + pad)
        draw.rectangle([x, y, x + max_w - 1, y + header_h - 1], fill=BG_HEADER)
        draw.text((x + 6, y + 6), label, fill=TEXT_COLOR, font=font)
        canvas.paste(im, (x + (max_w - im.width) // 2, y + header_h))

    canvas = _cap_width(canvas, max_width, resampling)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)
    return out_path


VALID_PROFILES = ("pbr-prop", "env-trim", "char-realistic", "char-anime")


def check_pbr_maps(
    normal: Path | None,
    orm: Path | None,
    *,
    basecolor: Path | None = None,
    ao: Path | None = None,
    roughness: Path | None = None,
    ilm: Path | None = None,
    sdf: Path | None = None,
    thickness: Path | None = None,
    profile: str = "pbr-prop",
) -> dict:
    if profile not in VALID_PROFILES:
        raise ValueError(f"invalid --profile '{profile}'; expected one of {', '.join(VALID_PROFILES)}")

    errors: list[str] = []
    warnings: list[str] = []
    metrics: dict = {"profile": profile}

    require_normal = profile in ("pbr-prop", "env-trim", "char-realistic")
    require_ao = profile in ("pbr-prop", "char-realistic")
    require_roughness = profile in ("pbr-prop", "env-trim", "char-realistic")
    require_basecolor = profile == "char-anime"
    normal_min_std = 0.003 if profile in ("env-trim", "char-anime") else 0.005
    rough_min_std = 0.005 if profile == "env-trim" else 0.01

    if normal is not None:
        if not normal.is_file():
            errors.append(f"missing normal map: {normal}")
        else:
            n_arr = np.asarray(_load_rgb(normal), dtype=np.float32) / 255.0
            n_std = float(np.std(n_arr[:, :, :2], axis=(0, 1)).max())
            metrics["normal_rg_std"] = round(n_std, 5)
            if n_std < normal_min_std:
                errors.append(f"flat normal map (rg std={n_std:.5f} < {normal_min_std})")
    elif require_normal:
        errors.append(f"missing normal map: {normal}")

    ao_arr = None
    r_arr = None
    if orm is not None:
        if not orm.is_file():
            errors.append(f"missing ORM map: {orm}")
        else:
            o_arr = np.asarray(_load_rgb(orm), dtype=np.float32) / 255.0
            ao_arr = o_arr[:, :, 0]
            r_arr = o_arr[:, :, 1]
            metrics["metallic_mean"] = round(float(o_arr[:, :, 2].mean()), 4)
    if ao is not None:
        if not ao.is_file():
            errors.append(f"missing AO map: {ao}")
        else:
            ao_arr = np.asarray(Image.open(ao).convert("L"), dtype=np.float32) / 255.0
    if roughness is not None:
        if not roughness.is_file():
            errors.append(f"missing Roughness map: {roughness}")
        else:
            r_arr = np.asarray(Image.open(roughness).convert("L"), dtype=np.float32) / 255.0

    if ao_arr is None:
        if require_ao:
            errors.append("missing AO map (provide --orm or --ao)")
    else:
        ao_min = float(ao_arr.min())
        ao_std = float(ao_arr.std())
        metrics["ao_min"] = round(ao_min, 4)
        metrics["ao_std"] = round(ao_std, 5)
        if ao_min > 0.99 or ao_std < 0.003:
            msg = f"flat/constant AO (min={ao_min:.4f}, std={ao_std:.5f})"
            if require_ao:
                errors.append(msg)
            else:
                warnings.append(msg)

    if r_arr is None:
        if require_roughness:
            errors.append("missing Roughness map (provide --orm or --roughness)")
    else:
        r_std = float(r_arr.std())
        metrics["roughness_std"] = round(r_std, 5)
        if r_std < rough_min_std:
            msg = f"constant/flat Roughness (std={r_std:.5f} < {rough_min_std})"
            if require_roughness:
                errors.append(msg)
            else:
                warnings.append(msg)

    if basecolor is not None:
        if not basecolor.is_file():
            errors.append(f"missing BaseColor map: {basecolor}")
        else:
            bc_arr = np.asarray(_load_rgb(basecolor), dtype=np.float32) / 255.0
            bc_std = float(bc_arr.std(axis=(0, 1)).max())
            metrics["basecolor_std"] = round(bc_std, 5)
            bc_min_std = 0.008 if profile == "env-trim" else 0.01
            if bc_std < bc_min_std:
                errors.append(f"solid/flat BaseColor (std={bc_std:.5f} < {bc_min_std})")
    elif require_basecolor:
        errors.append("missing BaseColor map (required for char-anime)")

    if ilm is not None:
        if not ilm.is_file():
            errors.append(f"missing ILM map: {ilm}")
        else:
            ilm_arr = np.asarray(_load_rgb(ilm), dtype=np.float32) / 255.0
            ilm_std = float(ilm_arr.std(axis=(0, 1)).max())
            metrics["ilm_std"] = round(ilm_std, 5)
            if ilm_std < 0.005:
                errors.append(f"flat/blank ILM map (std={ilm_std:.5f} < 0.005)")

    if sdf is not None:
        if not sdf.is_file():
            errors.append(f"missing Face SDF map: {sdf}")
        else:
            sdf_arr = np.asarray(Image.open(sdf).convert("L"), dtype=np.float32) / 255.0
            sdf_span = float(sdf_arr.max() - sdf_arr.min())
            sdf_std = float(sdf_arr.std())
            metrics["sdf_span"] = round(sdf_span, 4)
            metrics["sdf_std"] = round(sdf_std, 5)
            if sdf_span < 0.5 or sdf_std < 0.05:
                errors.append(f"invalid/flat Face SDF map (span={sdf_span:.3f}, std={sdf_std:.5f})")

    if thickness is not None:
        if not thickness.is_file():
            errors.append(f"missing Thickness map: {thickness}")
        else:
            th_arr = np.asarray(Image.open(thickness).convert("L"), dtype=np.float32) / 255.0
            th_std = float(th_arr.std())
            metrics["thickness_std"] = round(th_std, 5)
            if th_std < 0.003:
                errors.append(f"flat/constant Thickness map (std={th_std:.5f} < 0.003)")

    return {"pass": len(errors) == 0, "errors": errors, "warnings": warnings, "metrics": metrics}


def check_vfx_clip(image_path: Path, threshold: float = 0.25) -> dict:
    arr = np.asarray(_load_rgb(image_path), dtype=np.uint8)
    # Focus on active VFX region (pixels brighter than dark backdrop > 15) when present
    active = np.any(arr > 15, axis=2)
    ys, xs = np.where(active)
    if len(xs) > 0:
        roi = arr[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    else:
        roi = arr
    clipped = np.all(roi >= 250, axis=2)
    ratio = float(clipped.mean())
    ok = ratio <= threshold
    return {
        "pass": ok,
        "clipped_white_ratio": round(ratio, 4),
        "threshold": threshold,
        "warning": None if ok else f"VFX white-clipping/bloom overexposure ({ratio:.1%} > {threshold:.0%})",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Shared review sheet builder & Pre-VLM sanity guard.")
    parser.add_argument("--ref", type=Path, help="Single reference image")
    parser.add_argument("--render", type=Path, help="Single render image")
    parser.add_argument("--title", default="", help="Label for single-pair mode")
    parser.add_argument("--pair", action="append", default=[], help="Compare entry: label:ref_path:render_path")
    parser.add_argument("--strip", action="append", default=[], help="Timeline strip entry: label:image_path")
    parser.add_argument("--cols", type=int, default=3, help="Columns for --strip mode (default: 3)")
    parser.add_argument("--out", type=Path, help="Output sheet path")
    parser.add_argument("--height", type=int, default=360, help="Per-row image height (default: 360)")
    parser.add_argument("--max-width", type=int, default=1024, help="Max output width in px (default: 1024)")
    parser.add_argument("--ref-label", default="Ref")
    parser.add_argument("--render-label", default="Model")
    parser.add_argument("--grayscale", action="store_true", help="Include Grayscale Value row with Luma min/p50/p95")
    parser.add_argument("--grid", action="store_true", help="Overlay 4x4 A1..D4 proportion grid on RGB compare")
    parser.add_argument("--resample", default="lanczos", choices=tuple(RESAMPLE_MODES), help="Image resize filter (use 'nearest' for pixel art)")

    parser.add_argument("--check-pbr-maps", action="store_true", help="Run Pre-VLM texture/map sanity guard")
    parser.add_argument("--profile", default="pbr-prop", choices=VALID_PROFILES, help="Sanity check profile (default: pbr-prop)")
    parser.add_argument("--normal", type=Path)
    parser.add_argument("--orm", type=Path)
    parser.add_argument("--basecolor", type=Path)
    parser.add_argument("--ao", type=Path)
    parser.add_argument("--roughness", type=Path)
    parser.add_argument("--ilm", type=Path, help="Anime NPR ILM lightmap (optional, char-anime)")
    parser.add_argument("--sdf", type=Path, help="Anime Face SDF shadow threshold map (optional, char-anime)")
    parser.add_argument("--thickness", type=Path, help="SSS thickness map (optional, char-realistic)")

    parser.add_argument("--check-vfx-clip", type=Path, help="Run Pre-VLM VFX white-clip/overexposure check on peak frame")
    parser.add_argument("--clip-threshold", type=float, default=0.25)
    args = parser.parse_args(argv)

    try:
        if args.check_pbr_maps:
            rep = check_pbr_maps(
                args.normal,
                args.orm,
                basecolor=args.basecolor,
                ao=args.ao,
                roughness=args.roughness,
                ilm=args.ilm,
                sdf=args.sdf,
                thickness=args.thickness,
                profile=args.profile,
            )
            print(json.dumps(rep, indent=2, ensure_ascii=False))
            return 0 if rep["pass"] else 1

        if args.check_vfx_clip:
            rep = check_vfx_clip(args.check_vfx_clip, threshold=args.clip_threshold)
            print(json.dumps(rep, indent=2, ensure_ascii=False))
            return 0 if rep["pass"] else 1

        if not args.out:
            parser.error("--out is required when generating a sheet")

        if args.strip:
            items = [parse_strip_item(raw) for raw in args.strip]
            out = build_strip_sheet(items, args.out, cols=args.cols, height=args.height, grayscale=args.grayscale, max_width=args.max_width, resample=args.resample)
            print(str(out))
            return 0

        pairs: list[tuple[str, Path, Path]] = []
        if args.ref or args.render:
            if not (args.ref and args.render):
                parser.error("--ref and --render must be provided together")
            pairs.append((args.title, args.ref, args.render))
        for raw in args.pair:
            pairs.append(parse_pair(raw))
        if not pairs:
            parser.error("provide --ref/--render, --pair, --strip, --check-pbr-maps, or --check-vfx-clip")

        out = build_compare_sheet(
            pairs,
            args.out,
            height=args.height,
            ref_label=args.ref_label,
            render_label=args.render_label,
            grayscale=args.grayscale,
            grid=args.grid,
            max_width=args.max_width,
            resample=args.resample,
        )
        print(str(out))
        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
