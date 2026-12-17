"""Generate 2D shading/line-art/clay/background domain-augmented DINOv2 tokens
ONLY on ICT train and VIPE train splits (never touches val, test, eval, or private diagnostics).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Tuple

import numpy as np
import torch
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.geometry import encode_dinov2_images, load_dinov2  # noqa: E402


def _foreground_mask(arr: np.ndarray) -> np.ndarray:
    """Segment foreground head from uniform studio background using border median color."""
    border = np.concatenate([arr[:4, :, :].reshape(-1, 3), arr[-4:, :, :].reshape(-1, 3)], axis=0)
    bg = np.median(border, axis=0)
    dist = np.linalg.norm(arr.astype(np.float32) - bg[None, None, :], axis=-1)
    mask = dist > 11.0
    # Smooth binary mask slightly via PIL filter
    m_im = Image.fromarray((mask.astype(np.uint8) * 255), mode="L").filter(ImageFilter.GaussianBlur(radius=1.0))
    return (np.asarray(m_im, dtype=np.float32) / 255.0)[..., None]


def _sobel_edges(gray: np.ndarray) -> np.ndarray:
    """Compute normalized edge magnitude in [0, 1] using pure NumPy Sobel kernels."""
    gx = (
        -1.0 * np.pad(gray, 1, mode="edge")[:-2, :-2]
        + 1.0 * np.pad(gray, 1, mode="edge")[:-2, 2:]
        - 2.0 * np.pad(gray, 1, mode="edge")[1:-1, :-2]
        + 2.0 * np.pad(gray, 1, mode="edge")[1:-1, 2:]
        - 1.0 * np.pad(gray, 1, mode="edge")[2:, :-2]
        + 1.0 * np.pad(gray, 1, mode="edge")[2:, 2:]
    )
    gy = (
        -1.0 * np.pad(gray, 1, mode="edge")[:-2, :-2]
        - 2.0 * np.pad(gray, 1, mode="edge")[:-2, 1:-1]
        - 1.0 * np.pad(gray, 1, mode="edge")[:-2, 2:]
        + 1.0 * np.pad(gray, 1, mode="edge")[2:, :-2]
        + 2.0 * np.pad(gray, 1, mode="edge")[2:, 1:-1]
        + 1.0 * np.pad(gray, 1, mode="edge")[2:, 2:]
    )
    mag = np.sqrt(gx * gx + gy * gy)
    return np.clip((mag - 18.0) / 70.0, 0.0, 1.0)


def _zoom_jitter(im: Image.Image, scale: float, bg_fill: Tuple[int, int, int]) -> Image.Image:
    w, h = im.size
    if abs(scale - 1.0) < 0.01:
        return im
    nw, nh = int(round(w * scale)), int(round(h * scale))
    resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
    if scale >= 1.0:
        left = (nw - w) // 2
        top = (nh - h) // 2
        return resized.crop((left, top, left + w, top + h))
    canvas = Image.new("RGB", (w, h), bg_fill)
    canvas.paste(resized, ((w - nw) // 2, (h - nh) // 2))
    return canvas


def augment_ict_view(im: Image.Image, rng: np.random.Generator) -> Tuple[Image.Image, Image.Image]:
    """Produce (color_studio, toon_ink_globe) variants for ICT train images."""
    arr = np.asarray(im.convert("RGB"), dtype=np.float32)
    fg_alpha = _foreground_mask(arr)

    # Variant 1: warm stylized color studio + bright/pastel/white bg + zoom jitter
    bg_choices = [(235, 237, 242), (222, 230, 240), (242, 230, 226), (175, 182, 194), (248, 248, 250)]
    bg1 = np.array(bg_choices[int(rng.integers(len(bg_choices)))], dtype=np.float32)
    tint = np.array([rng.uniform(0.95, 1.08), rng.uniform(0.90, 1.02), rng.uniform(0.84, 0.98)], dtype=np.float32)
    fg1 = np.clip(arr * tint[None, None, :] + rng.uniform(-6.0, 12.0), 0.0, 255.0)
    out1_arr = np.clip(fg_alpha * fg1 + (1.0 - fg_alpha) * bg1[None, None, :], 0.0, 255.0).astype(np.uint8)
    out1 = ImageEnhance.Contrast(Image.fromarray(out1_arr)).enhance(float(rng.uniform(0.92, 1.12)))
    out1 = _zoom_jitter(out1, float(rng.uniform(0.93, 1.07)), tuple(int(x) for x in bg1))

    # Variant 2: posterized cel + Sobel ink contours + light pastel bg + synthetic soft forehead shadow/bangs hint
    bg2 = np.array(bg_choices[int(rng.integers(len(bg_choices)))], dtype=np.float32)
    gray = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
    edges = _sobel_edges(gray) * fg_alpha[..., 0]
    quant = np.round(arr / 42.0) * 42.0
    cel_fg = np.clip(0.55 * quant + 0.45 * arr, 0.0, 255.0)
    cel_fg = cel_fg * (1.0 - 0.65 * edges[..., None])
    out2_arr = np.clip(fg_alpha * cel_fg + (1.0 - fg_alpha) * bg2[None, None, :], 0.0, 255.0).astype(np.uint8)
    out2 = Image.fromarray(out2_arr)
    if float(rng.random()) < 0.55:
        draw = ImageDraw.Draw(out2)
        h, w = out2.height, out2.width
        x0 = int(w * rng.uniform(0.28, 0.38))
        x1 = int(w * rng.uniform(0.62, 0.72))
        y1 = int(h * rng.uniform(0.26, 0.34))
        draw.polygon([(x0, 0), (x1, 0), ((x0 + x1) // 2 + int(rng.uniform(-12, 12)), y1)], fill=(45, 42, 52))
    out2 = _zoom_jitter(out2, float(rng.uniform(0.93, 1.07)), tuple(int(x) for x in bg2))
    return out1, out2


def augment_vipe_view(im: Image.Image, rng: np.random.Generator) -> Tuple[Image.Image, Image.Image]:
    """Produce (pale_clay_anime, 2d_lineart_anime) variants for VIPE train images."""
    arr = np.asarray(im.convert("RGB"), dtype=np.float32)
    fg_alpha = _foreground_mask(arr)

    # Variant 1: smooth pale porcelain clay shader (bridges untextured anime meshes like amarillo)
    gray = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
    # Lift luminance into warm pale porcelain range while keeping dark eyes/lashes crisp
    lifted = np.where(gray > 75.0, 145.0 + 0.42 * (gray - 75.0), gray * 0.95)
    clay_rgb = np.stack([lifted * 1.02, lifted * 0.99, lifted * 0.97], axis=-1)
    # Subtle blend back of 15% original chromaticity for eye tint
    fg1 = np.clip(0.85 * clay_rgb + 0.15 * arr, 0.0, 255.0)
    bg_choices = [(238, 240, 244), (210, 214, 222), (42, 46, 54), (245, 242, 238)]
    bg1 = np.array(bg_choices[int(rng.integers(len(bg_choices)))], dtype=np.float32)
    out1_arr = np.clip(fg_alpha * fg1 + (1.0 - fg_alpha) * bg1[None, None, :], 0.0, 255.0).astype(np.uint8)
    out1 = _zoom_jitter(Image.fromarray(out1_arr), float(rng.uniform(0.93, 1.07)), tuple(int(x) for x in bg1))

    # Variant 2: high-key 2D anime illustration look (flat cel + crisp Sobel dark ink lines + white/pastel bg)
    edges = _sobel_edges(gray) * fg_alpha[..., 0]
    poster = np.round(arr / 48.0) * 48.0
    bright = np.clip(0.65 * poster + 0.35 * arr + 22.0, 0.0, 255.0)
    ink_col = np.array([22.0, 18.0, 26.0], dtype=np.float32)
    fg2 = bright * (1.0 - 0.85 * edges[..., None]) + ink_col[None, None, :] * (0.85 * edges[..., None])
    bg2_choices = [(248, 249, 252), (240, 236, 242), (234, 242, 248)]
    bg2 = np.array(bg2_choices[int(rng.integers(len(bg2_choices)))], dtype=np.float32)
    out2_arr = np.clip(fg_alpha * fg2 + (1.0 - fg_alpha) * bg2[None, None, :], 0.0, 255.0).astype(np.uint8)
    out2 = _zoom_jitter(Image.fromarray(out2_arr), float(rng.uniform(0.93, 1.07)), tuple(int(x) for x in bg2))
    return out1, out2


@torch.inference_mode()
def encode_pil_list(dino, images: List[Image.Image], batch_size: int = 32) -> Tuple[np.ndarray, np.ndarray]:
    dev = next(dino.parameters()).device
    mean = torch.tensor([0.485, 0.456, 0.406], device=dev)[None, :, None, None]
    std = torch.tensor([0.229, 0.224, 0.225], device=dev)[None, :, None, None]
    all_p, all_c = [], []
    for st in range(0, len(images), batch_size):
        batch = []
        for im in images[st : st + batch_size]:
            im_pad = ImageOps.pad(im.convert("RGB"), (224, 224), method=Image.Resampling.LANCZOS, color=(56, 62, 72))
            batch.append(np.asarray(im_pad, dtype=np.float32) / 255.0)
        x = torch.from_numpy(np.stack(batch)).permute(0, 3, 1, 2).to(dev)
        x = (x - mean) / std
        feats = dino.forward_features(x)
        all_p.append(feats["x_norm_patchtokens"].cpu().half().numpy())
        all_c.append(feats["x_norm_clstoken"].cpu().half().numpy())
    return np.concatenate(all_p, axis=0), np.concatenate(all_c, axis=0)


def process_dataset(
    name: str,
    manifest_path: Path,
    tokens_aug_dir: Path,
    aug_fn,
    dino,
    rng: np.random.Generator,
    preview_rows: List[Tuple[str, Image.Image, Image.Image, Image.Image]],
) -> int:
    m = json.loads(manifest_path.read_text(encoding="utf-8"))
    yaws = [float(y) for y in m["yaws"]]
    tokens_aug_dir.mkdir(parents=True, exist_ok=True)
    train_samples = [s for s in m["samples"] if s["split"] == "train"]

    pil_list: List[Image.Image] = []
    meta: List[Tuple[str, List[float]]] = []
    for s in train_samples:
        aug_yaws: List[float] = []
        for vi, rrel in enumerate(s["renders"]):
            rpath = ROOT / rrel.replace("\\", "/")
            with Image.open(rpath) as im:
                v1, v2 = aug_fn(im, rng)
                if len(preview_rows) < (2 if name == "ict" else 4) and vi == 0:
                    preview_rows.append((f"{s['id']} ({name})", im.convert("RGB"), v1, v2))
            pil_list.extend([v1, v2])
            aug_yaws.extend([yaws[vi], yaws[vi]])
        meta.append((s["id"], aug_yaws))

    patches, cls_tok = encode_pil_list(dino, pil_list, batch_size=32)
    idx = 0
    for sid, ay in meta:
        n = len(ay)
        np.savez_compressed(
            tokens_aug_dir / f"{sid}.npz",
            patches=patches[idx : idx + n],
            cls=cls_tok[idx : idx + n],
            yaws=np.asarray(ay, dtype=np.float32),
        )
        idx += n
    print(f"[{name}] Wrote {len(meta)} train augmented token files ({len(pil_list)} views) -> {tokens_aug_dir}")
    return len(pil_list)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=202604)
    args = ap.parse_args()

    rng = np.random.default_rng(args.seed)
    dino = load_dinov2("cuda")
    previews: List[Tuple[str, Image.Image, Image.Image, Image.Image]] = []

    n_ict = process_dataset(
        "ict",
        ROOT / "data/ict/manifest.json",
        ROOT / "data/ict/tokens_aug",
        augment_ict_view,
        dino,
        rng,
        previews,
    )
    n_vipe = process_dataset(
        "vipe",
        ROOT / "data/vipe/manifest.json",
        ROOT / "data/vipe/tokens_aug",
        augment_vipe_view,
        dino,
        rng,
        previews,
    )

    # Save 4x3 preview contact sheet (Original | Variant 1 | Variant 2)
    if previews:
        sz = 224
        sheet = Image.new("RGB", (3 * sz, len(previews) * sz), (20, 22, 26))
        draw = ImageDraw.Draw(sheet)
        labels = ["Original", "Aug1 (Color/Clay)", "Aug2 (Cel/LineArt)"]
        for r, (title, im0, im1, im2) in enumerate(previews):
            for c, im in enumerate((im0, im1, im2)):
                tile = im.resize((sz, sz), Image.Resampling.LANCZOS)
                sheet.paste(tile, (c * sz, r * sz))
                draw.rectangle([c * sz + 4, r * sz + 4, c * sz + 185, r * sz + 22], fill=(0, 0, 0))
                txt = f"{title} | {labels[c]}" if c == 0 else labels[c]
                draw.text((c * sz + 8, r * sz + 6), txt, fill=(240, 240, 240))
        out_sheet = ROOT / "data/aug_sanity_sheet.png"
        sheet.save(out_sheet)
        print(f"Saved domain-aug preview sheet: {out_sheet} (total views={n_ict + n_vipe})")

    _ = torch.cuda.empty_cache()


if __name__ == "__main__":
    main()
