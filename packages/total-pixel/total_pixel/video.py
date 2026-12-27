"""Crisp Nearest-neighbor MP4 (via ffmpeg libx264) and GIF animation exporter for HD-2D manifests."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
from PIL import Image


def _pad_even(frame_rgb: np.ndarray) -> np.ndarray:
    h, w = frame_rgb.shape[:2]
    ph = h % 2
    pw = w % 2
    if ph == 0 and pw == 0:
        return np.ascontiguousarray(frame_rgb, dtype=np.uint8)
    return np.ascontiguousarray(
        np.pad(frame_rgb, ((0, ph), (0, pw), (0, 0)), mode="edge"),
        dtype=np.uint8,
    )


def export_frames_to_gif(
    frames_rgb: list[np.ndarray],
    durations_ms: list[int] | int,
    out_path: Path | str,
    loop: int = 0,
) -> Path:
    """Write a crisp animated GIF from RGB uint8 frames and per-frame ms durations."""
    if not frames_rgb:
        raise ValueError("export_frames_to_gif requires at least one frame")
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    imgs = [Image.fromarray(np.asarray(f, dtype=np.uint8), mode="RGB") for f in frames_rgb]
    dur = durations_ms if isinstance(durations_ms, int) else [max(20, int(d)) for d in durations_ms]
    imgs[0].save(
        dest,
        save_all=True,
        append_images=imgs[1:],
        duration=dur,
        loop=loop,
        disposal=2,
    )
    return dest


def export_frames_to_mp4(
    frames_rgb: list[np.ndarray],
    fps: float,
    out_path: Path | str,
    crf: int = 16,
) -> Path:
    """Encode RGB uint8 frames to H.264 MP4 (yuv420p, faststart) using ffmpeg."""
    if not frames_rgb:
        raise ValueError("export_frames_to_mp4 requires at least one frame")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FileNotFoundError("ffmpeg executable not found on PATH; required for MP4 encoding.")
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    first = _pad_even(np.asarray(frames_rgb[0], dtype=np.uint8))
    h, w = first.shape[:2]

    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-s",
        f"{w}x{h}",
        "-pix_fmt",
        "rgb24",
        "-r",
        f"{fps:.4f}",
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        str(int(crf)),
        "-preset",
        "medium",
        "-movflags",
        "+faststart",
        str(dest),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    for f in frames_rgb:
        pf = _pad_even(np.asarray(f, dtype=np.uint8))
        proc.stdin.write(pf.tobytes())
    _, stderr = proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed (rc={proc.returncode}): {stderr.decode('utf-8', errors='replace')}")
    return dest


def _composite_rgb(rgba: np.ndarray, bg_rgb: tuple[int, int, int]) -> np.ndarray:
    h, w = rgba.shape[:2]
    bg = Image.new("RGBA", (w, h), (*bg_rgb, 255))
    bg.alpha_composite(Image.fromarray(rgba, mode="RGBA"))
    return np.asarray(bg.convert("RGB"), dtype=np.uint8)


def export_hd2d_manifest_animation(
    manifest_path: Path | str,
    out_path: Path | str,
    *,
    scale: int = 4,
    loops: int = 4,
    fps: float = 30.0,
    bg_rgb: tuple[int, int, int] = (20, 22, 32),
    show_normal: bool = False,
) -> Path:
    """Export any .hd2d.json bundle to a real-speed Nearest-upscaled GIF or MP4 animation."""
    mp = Path(manifest_path)
    data = json.loads(mp.read_text(encoding="utf-8"))
    root = mp.parent
    files = data["files"]
    key = "normal" if show_normal else "albedo"
    with Image.open(root / files[key]) as im:
        sheet = np.asarray(im.convert("RGB" if show_normal else "RGBA"), dtype=np.uint8)

    cells: list[np.ndarray] = []
    durations: list[int] = []
    sc = max(1, int(scale))
    for entry in data["frames"]:
        cx, cy, cw, ch = entry["cell_rect"]
        crop = sheet[cy : cy + ch, cx : cx + cw]
        rgb = crop if show_normal else _composite_rgb(crop, bg_rgb)
        if sc > 1:
            rgb = np.asarray(
                Image.fromarray(rgb, mode="RGB").resize((cw * sc, ch * sc), Image.Resampling.NEAREST),
                dtype=np.uint8,
            )
        cells.append(rgb)
        durations.append(max(1, int(entry.get("ms", 100))))

    dest = Path(out_path)
    if dest.suffix.lower() == ".gif":
        return export_frames_to_gif(cells * max(1, loops), durations * max(1, loops), dest)

    # Resample variable-ms sprite timings onto a constant-fps MP4 timeline for exact real-world speed
    total_ms = sum(durations)
    total_frames = max(1, int(round((total_ms * max(1, loops)) / 1000.0 * fps)))
    cum: list[int] = []
    acc = 0
    for d in durations:
        acc += d
        cum.append(acc)

    mp4_frames: list[np.ndarray] = []
    for k in range(total_frames):
        t_ms = ((k / fps) * 1000.0) % total_ms
        idx = 0
        for i, end_ms in enumerate(cum):
            if t_ms < end_ms:
                idx = i
                break
        mp4_frames.append(cells[idx])
    return export_frames_to_mp4(mp4_frames, fps=fps, out_path=dest)
