"""Post-deformation HD-2D tangent normal, lighting mask, preview GIF, Paper2D, and bundle baker."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Literal

import numpy as np
from PIL import Image

from total_pixel.frames import Frame, FrameSet, _default_cols
from total_pixel.style import PixelStyleSpec, _shift_array, _shift_mask, apply_edge_bleed, apply_style_frameset

TargetEngine = Literal["ue5.9_ue6", "godot", "unity"]


@dataclass(frozen=True)
class HD2DSpec:
    """Engine-targeted HD-2D baking contract."""

    target_engine: TargetEngine = "ue5.9_ue6"
    guard_px: int = 2
    normal_strength: float = 2.0
    diffuse_strength: float = 1.0
    rim_strength: float = 1.0
    texel_density_ppu: int = 32
    sampling_mode: Literal["sharp_bilinear_texel_aa", "point_nearest"] = "sharp_bilinear_texel_aa"
    mip_policy: str = "no_mips"
    include_orm: bool = False
    mirror_safe: bool = False
    cols: int | None = None

    def __post_init__(self) -> None:
        if self.target_engine not in ("ue5.9_ue6", "godot", "unity"):
            raise ValueError(f"unsupported target_engine: {self.target_engine!r}")
        if self.guard_px < 1:
            raise ValueError(f"guard_px must be >= 1 for bleed/subpixel safety, got {self.guard_px}")
        if self.normal_strength < 0:
            raise ValueError(f"normal_strength must be >= 0, got {self.normal_strength}")
        if self.texel_density_ppu <= 0:
            raise ValueError(f"texel_density_ppu must be > 0, got {self.texel_density_ppu}")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def derive_volume_height(alpha_mask: np.ndarray, part_id: np.ndarray | None = None) -> np.ndarray:
    """Vectorized per-part chamfer-like distance transform mapped to smooth rounded hemisphere height uint8."""
    opaque = np.asarray(alpha_mask, dtype=bool)
    h, w = opaque.shape
    if not opaque.any():
        return np.zeros((h, w), dtype=np.uint8)

    # Identify pixels strictly inside their own opaque/part island (distance >= 1 to edge).
    same_id = opaque.copy()
    dist = np.where(opaque, float(max(h, w)), 0.0).astype(np.float32)

    # Exact iterative relaxation using 4-neighbors (step 1.0) and diagonals (step 1.414).
    # Clamping across part_id boundaries ensures islands inflate independently.
    max_iters = max(h, w)
    offsets = (
        (-1, 0, 1.0),
        (1, 0, 1.0),
        (0, -1, 1.0),
        (0, 1, 1.0),
        (-1, -1, 1.4142),
        (-1, 1, 1.4142),
        (1, -1, 1.4142),
        (1, 1, 1.4142),
    )

    boundary = np.zeros_like(opaque)
    for dy, dx, _ in offsets[:4]:
        n_op = _shift_mask(opaque, dy, dx)
        if part_id is not None:
            n_pid = _shift_array(part_id, dy, dx)
            boundary |= opaque & ((~n_op) | (n_pid != part_id))
        else:
            boundary |= opaque & (~n_op)

    dist[boundary] = 1.0
    for _ in range(max_iters):
        prev = dist
        cand = dist.copy()
        for dy, dx, step in offsets:
            n_op = _shift_mask(opaque, dy, dx)
            n_dist = _shift_array(dist, dy, dx)
            if part_id is not None:
                n_pid = _shift_array(part_id, dy, dx)
                valid = opaque & n_op & (n_pid == part_id)
            else:
                valid = opaque & n_op
            cand = np.where(valid, np.minimum(cand, n_dist + step), cand)
        dist = np.where(same_id, cand, 0.0)
        if np.array_equal(dist, prev):
            break

    max_d = float(dist.max())
    if max_d <= 0.0:
        return np.zeros((h, w), dtype=np.uint8)

    out = np.zeros((h, w), dtype=np.float32)
    if part_id is not None:
        for pid in np.unique(part_id[opaque]):
            m = opaque & (part_id == pid)
            pm = float(dist[m].max())
            if pm > 0:
                t = np.clip(dist[m] / pm, 0.0, 1.0)
                out[m] = np.sqrt(np.clip(1.0 - (1.0 - t) ** 2, 0.0, 1.0)) * 255.0
    else:
        t = np.clip(dist[opaque] / max_d, 0.0, 1.0)
        out[opaque] = np.sqrt(np.clip(1.0 - (1.0 - t) ** 2, 0.0, 1.0)) * 255.0
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def _encode_normals(nx: np.ndarray, ny: np.ndarray, nz: np.ndarray) -> np.ndarray:
    mag = np.sqrt(nx * nx + ny * ny + nz * nz)
    mag = np.maximum(mag, 1e-6)
    nx = nx / mag
    ny = ny / mag
    nz = np.maximum(nz / mag, 0.05)
    # Re-normalize after clamping nz positive
    mag2 = np.sqrt(nx * nx + ny * ny + nz * nz)
    nx, ny, nz = nx / mag2, ny / mag2, nz / mag2
    rgb = np.stack(
        [
            np.clip(np.round(128.0 + nx * 127.0), 0, 255),
            np.clip(np.round(128.0 + ny * 127.0), 0, 255),
            np.clip(np.round(128.0 + nz * 127.0), 0, 255),
        ],
        axis=-1,
    ).astype(np.uint8)
    return rgb


def compute_tangent_normal(
    frame: Frame,
    outline_mask: np.ndarray | None,
    spec: HD2DSpec,
    alpha_threshold: int = 128,
) -> np.ndarray:
    """Compute post-deformation, pre-outline tangent-space normal map (UE DX -Y / GL +Y).

    Strictly clamps height differences at part_id and alpha boundaries and forces
    transparent background and outline pixels to neutral (128, 128, 255).
    """
    h, w = frame.base.shape[:2]
    opaque = frame.base[:, :, 3] >= alpha_threshold
    omask = (outline_mask > 0) if outline_mask is not None else np.zeros((h, w), dtype=bool)
    neutral = np.array([128, 128, 255], dtype=np.uint8)

    if not opaque.any():
        out = np.empty((h, w, 3), dtype=np.uint8)
        out[...] = neutral
        return out

    if frame.normal_3d is not None:
        raw = (frame.normal_3d.astype(np.float32) - 128.0) / 127.0
        rgb = _encode_normals(raw[:, :, 0], raw[:, :, 1], raw[:, :, 2])
        rgb[~opaque] = neutral
        rgb[omask] = neutral
        return rgb

    height_u8 = frame.height if frame.height is not None else derive_volume_height(opaque, frame.part_id)
    hf = height_u8.astype(np.float32) / 255.0
    pid = frame.part_id

    def sample_clamped(dy: int, dx: int) -> np.ndarray:
        n_h = _shift_array(hf, dy, dx)
        n_op = _shift_mask(opaque, dy, dx)
        valid = opaque & n_op
        if pid is not None:
            n_pid = _shift_array(pid, dy, dx)
            valid &= n_pid == pid
        return np.where(valid, n_h, hf)

    # Note: _shift_array(arr, dy, dx) moves source (y - dy, x - dx) to (y, x).
    # So neighbor at (y, x + 1) is obtained with dx = -1; neighbor at (y + 1, x) is dy = -1.
    h_tl = sample_clamped(1, 1)
    h_t = sample_clamped(1, 0)
    h_tr = sample_clamped(1, -1)
    h_l = sample_clamped(0, 1)
    h_r = sample_clamped(0, -1)
    h_bl = sample_clamped(-1, 1)
    h_b = sample_clamped(-1, 0)
    h_br = sample_clamped(-1, -1)

    dh_dx = ((h_tr + 2.0 * h_r + h_br) - (h_tl + 2.0 * h_l + h_bl)) * 0.125
    dh_dy = ((h_bl + 2.0 * h_b + h_br) - (h_tl + 2.0 * h_t + h_tr)) * 0.125

    strength = float(spec.normal_strength) * 8.0
    nx = -dh_dx * strength
    if spec.target_engine == "ue5.9_ue6":
        # DirectX -Y convention: top of dome (dh_dy > 0) has ny < 0 (G < 128)
        ny = -dh_dy * strength
    else:
        # OpenGL +Y convention (Godot/Unity): top of dome (dh_dy > 0) has ny > 0 (G > 128)
        ny = dh_dy * strength
    nz = np.ones_like(hf)

    rgb = _encode_normals(nx, ny, nz)
    rgb[~opaque] = neutral
    rgb[omask] = neutral
    return rgb


def build_lighting_mask(
    alpha_mask: np.ndarray,
    outline_mask: np.ndarray | None,
    emit: np.ndarray | None,
    spec: HD2DSpec,
) -> np.ndarray:
    """Build linear RGBA lighting mask: R=diffuse, G=rim, B=outline, A=emission intensity."""
    opaque = np.asarray(alpha_mask, dtype=bool)
    h, w = opaque.shape
    omask = (outline_mask > 0) if outline_mask is not None else np.zeros((h, w), dtype=bool)
    em = emit.astype(np.float32) if emit is not None else np.zeros((h, w), dtype=np.float32)

    emit_norm = np.clip(em / 255.0, 0.0, 1.0)
    body = opaque & (~omask)

    diffuse = np.where(body, np.clip(spec.diffuse_strength * (1.0 - 0.85 * emit_norm), 0.0, 1.0) * 255.0, 0.0)
    rim = np.where(body, np.clip(spec.rim_strength * (1.0 - 0.5 * emit_norm), 0.0, 1.0) * 255.0, 0.0)
    outline_ch = np.where(omask, 255.0, 0.0)

    mask = np.stack(
        [
            np.round(diffuse),
            np.round(rim),
            outline_ch,
            np.round(em),
        ],
        axis=-1,
    ).astype(np.uint8)
    return mask


def build_emissive_map(frame: Frame, alpha_mask: np.ndarray) -> np.ndarray:
    """Build RGB8 sRGB emissive map (0,0,0 on non-emissive areas)."""
    h, w = frame.base.shape[:2]
    opaque = np.asarray(alpha_mask, dtype=bool)
    if frame.emit_rgb is not None:
        out = frame.emit_rgb.copy()
        out[~opaque] = 0
        return out
    if frame.emit is not None:
        em = (frame.emit.astype(np.float32) / 255.0)[:, :, None]
        out = np.clip(np.round(frame.base[:, :, :3].astype(np.float32) * em), 0, 255).astype(np.uint8)
        out[~opaque] = 0
        return out
    return np.zeros((h, w, 3), dtype=np.uint8)


def build_orm_map(frame: Frame, alpha_mask: np.ndarray) -> np.ndarray:
    """Build linear RGB8 ORM map (R=AO, G=Roughness, B=Metallic)."""
    h, w = frame.base.shape[:2]
    opaque = np.asarray(alpha_mask, dtype=bool)
    height = frame.height if frame.height is not None else derive_volume_height(opaque, frame.part_id)
    ao = np.clip(145.0 + (height.astype(np.float32) / 255.0) * 110.0, 0, 255)
    rough = np.full((h, w), 195.0, dtype=np.float32)
    if frame.emit is not None:
        rough = np.where(frame.emit > 64, 96.0, rough)
    metal = np.zeros((h, w), dtype=np.float32)
    orm = np.stack([np.round(ao), np.round(rough), np.round(metal)], axis=-1).astype(np.uint8)
    orm[~opaque] = (255, 255, 0)
    return orm


def shade_with_light(
    albedo: np.ndarray,
    normal: np.ndarray,
    mask: np.ndarray,
    emissive: np.ndarray,
    spec: HD2DSpec,
    light_dir_screen: tuple[float, float, float],
    ambient: float = 0.34,
) -> np.ndarray:
    """Vectorized HD-2D relighting matching DX -Y / GL +Y consistently in screen coordinates."""
    lx, ly, lz = light_dir_screen
    ln = math.sqrt(lx * lx + ly * ly + lz * lz) or 1.0
    lx, ly, lz = lx / ln, ly / ln, lz / ln

    alb = albedo[:, :, :3].astype(np.float32) / 255.0
    alpha = albedo[:, :, 3] > 0

    n = (normal.astype(np.float32) - 128.0) / 127.0
    nx = n[:, :, 0]
    # Screen space has +Y downward. DX -Y normals already match; GL +Y normals point upward so flip Y.
    ny = n[:, :, 1] if spec.target_engine == "ue5.9_ue6" else -n[:, :, 1]
    nz = np.maximum(0.0, n[:, :, 2])

    diff_w = mask[:, :, 0].astype(np.float32) / 255.0
    rim_w = mask[:, :, 1].astype(np.float32) / 255.0
    emit_w = mask[:, :, 3].astype(np.float32) / 255.0
    em_rgb = emissive.astype(np.float32) / 255.0

    ndotl = np.clip(nx * lx + ny * ly + nz * lz, 0.0, 1.0)
    rim = np.power(np.clip(1.0 - nz, 0.0, 1.0), 2.0) * (0.35 + 0.65 * ndotl) * rim_w
    shade = ambient + (1.0 - ambient) * (1.0 - diff_w) + ndotl * diff_w * 0.95
    lit = alb * shade[:, :, None] + rim[:, :, None] * np.array([0.85, 0.92, 1.0], dtype=np.float32) * 0.45
    lit += em_rgb * (0.6 + 0.9 * emit_w[:, :, None])

    bg = np.array([0.11, 0.12, 0.16], dtype=np.float32)
    out = np.where(alpha[:, :, None], np.clip(lit, 0.0, 1.0), bg[None, None, :])
    return np.clip(np.round(out * 255.0), 0, 255).astype(np.uint8)


def render_lit_preview_gif(
    albedo: np.ndarray,
    normal: np.ndarray,
    mask: np.ndarray,
    emissive: np.ndarray,
    spec: HD2DSpec,
    out_path: Path | str,
    steps: int = 24,
    scale: int = 4,
    duration_ms: int = 80,
) -> Path:
    """Render a 360-degree orbiting point-light preview GIF."""
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    h, w = albedo.shape[:2]
    frames: list[Image.Image] = []
    for i in range(max(1, steps)):
        theta = (2.0 * math.pi * i) / max(1, steps)
        ld = (math.cos(theta) * 0.85, math.sin(theta) * 0.85, 0.55)
        lit = shade_with_light(albedo, normal, mask, emissive, spec, ld)
        img = Image.fromarray(lit, mode="RGB")
        if scale > 1:
            img = img.resize((w * scale, h * scale), Image.Resampling.NEAREST)
        frames.append(img)
    frames[0].save(
        dest,
        save_all=True,
        append_images=frames[1:],
        duration=duration_ms,
        loop=0,
        disposal=2,
    )
    return dest


def export_paper2d_json(
    frameset: FrameSet,
    albedo_filename: str,
    guard_px: int,
    cols: int,
    out_path: Path | str,
) -> dict[str, Any]:
    """Export Paper2D flipbook manifest with exact GCD fps and integer frame_run counts."""
    durations = [int(f.ms) for f in frameset.frames]
    g = durations[0]
    for d in durations[1:]:
        g = math.gcd(g, d)
    fps = 1000.0 / float(g)
    cell_w = frameset.width + 2 * guard_px
    cell_h = frameset.height + 2 * guard_px
    frame_entries = []
    for idx, f in enumerate(frameset.frames):
        r, c = divmod(idx, cols)
        pv = frameset.frame_pivot(idx)
        frame_entries.append(
            {
                "index": idx,
                "source_uv_px": [c * cell_w, r * cell_h, cell_w, cell_h],
                "ms": f.ms,
                "frame_run": f.ms // g,
                "pivot": [pv[0], pv[1]],
                "cell_pivot": [pv[0] + guard_px, pv[1] + guard_px],
            }
        )
    data: dict[str, Any] = {
        "schema": "total-pixel.paper2d.v1",
        "texture": albedo_filename,
        "gcd_ms": g,
        "fps": round(fps, 6),
        "cell_size": [cell_w, cell_h],
        "logical_size": [frameset.width, frameset.height],
        "guard_px": guard_px,
        "cols": cols,
        "total_duration_ms": sum(durations),
        "total_frame_runs": sum(e["frame_run"] for e in frame_entries),
        "tags": {k: [a, b] for k, (a, b) in frameset.tags.items()},
        "frames": frame_entries,
    }
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


def _pack_grid(arrays: list[np.ndarray], cell_w: int, cell_h: int, cols: int, guard_px: int, bg: Any) -> np.ndarray:
    n = len(arrays)
    rows = math.ceil(n / cols)
    sample = arrays[0]
    shape = (rows * cell_h, cols * cell_w) if sample.ndim == 2 else (rows * cell_h, cols * cell_w, sample.shape[2])
    sheet = np.empty(shape, dtype=np.uint8)
    sheet[...] = bg
    fh, fw = sample.shape[:2]
    for idx, arr in enumerate(arrays):
        r, c = divmod(idx, cols)
        y0 = r * cell_h + guard_px
        x0 = c * cell_w + guard_px
        sheet[y0 : y0 + fh, x0 : x0 + fw] = arr
    return sheet


def bake_hd2d_bundle(
    frameset: FrameSet,
    out_prefix: Path | str,
    style: PixelStyleSpec,
    spec: HD2DSpec,
    render_preview: bool = True,
    preview_steps: int = 24,
    preview_scale: int = 4,
    export_raw_aseprite: bool = True,
) -> dict[str, Any]:
    """Bake synchronized 1x HD-2D sprite sheets, manifests, and orbiting lit preview GIF.

    Normals are strictly computed from the pre-outline, pre-dither FrameSet geometry.
    """
    prefix = Path(out_prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    cols = spec.cols if spec.cols is not None else _default_cols(len(frameset.frames))
    guard = spec.guard_px
    cell_w = frameset.width + 2 * guard
    cell_h = frameset.height + 2 * guard

    styled_fs, outline_masks = apply_style_frameset(frameset, style)

    albedo_cells: list[np.ndarray] = []
    normal_cells: list[np.ndarray] = []
    mask_cells: list[np.ndarray] = []
    emissive_cells: list[np.ndarray] = []
    orm_cells: list[np.ndarray] = []

    for orig_frame, styled_frame, omask in zip(frameset.frames, styled_fs.frames, outline_masks):
        # Post-deformation, pre-outline/dither alpha & height/part_id drive normals.
        pre_opaque = orig_frame.base[:, :, 3] >= style.alpha_threshold
        styled_opaque = styled_frame.base[:, :, 3] > 0

        # Ensure RGB edge bleed extends cleanly into the guard ring without leaking alpha.
        padded_alb = np.zeros((cell_h, cell_w, 4), dtype=np.uint8)
        padded_alb[guard : guard + frameset.height, guard : guard + frameset.width] = styled_frame.base
        if style.edge_bleed:
            padded_alb = apply_edge_bleed(padded_alb, passes=max(2, guard))
        albedo_cells.append(padded_alb)

        norm = compute_tangent_normal(orig_frame, omask, spec, alpha_threshold=style.alpha_threshold)
        # Guarantee neutral normal on any pixel transparent in styled frame or on outline
        norm[~styled_opaque] = (128, 128, 255)
        norm[omask > 0] = (128, 128, 255)
        normal_cells.append(norm)

        mask_cells.append(build_lighting_mask(styled_opaque, omask, orig_frame.emit, spec))
        emissive_cells.append(build_emissive_map(orig_frame, pre_opaque | styled_opaque))
        if spec.include_orm:
            orm_cells.append(build_orm_map(orig_frame, pre_opaque))

    rows = math.ceil(len(albedo_cells) / cols)
    albedo_sheet = np.zeros((rows * cell_h, cols * cell_w, 4), dtype=np.uint8)
    for idx, cell in enumerate(albedo_cells):
        r, c = divmod(idx, cols)
        albedo_sheet[r * cell_h : (r + 1) * cell_h, c * cell_w : (c + 1) * cell_w] = cell

    normal_sheet = _pack_grid(normal_cells, cell_w, cell_h, cols, guard, (128, 128, 255))
    mask_sheet = _pack_grid(mask_cells, cell_w, cell_h, cols, guard, (0, 0, 0, 0))
    emissive_sheet = _pack_grid(emissive_cells, cell_w, cell_h, cols, guard, (0, 0, 0))

    albedo_path = prefix.parent / f"{prefix.name}_albedo.png"
    normal_path = prefix.parent / f"{prefix.name}_normal.png"
    mask_path = prefix.parent / f"{prefix.name}_mask.png"
    emissive_path = prefix.parent / f"{prefix.name}_emissive.png"

    Image.fromarray(albedo_sheet, mode="RGBA").save(albedo_path)
    Image.fromarray(normal_sheet, mode="RGB").save(normal_path)
    Image.fromarray(mask_sheet, mode="RGBA").save(mask_path)
    Image.fromarray(emissive_sheet, mode="RGB").save(emissive_path)

    files: dict[str, str] = {
        "albedo": albedo_path.name,
        "normal": normal_path.name,
        "mask": mask_path.name,
        "emissive": emissive_path.name,
    }
    file_sha: dict[str, str] = {
        "albedo": sha256_file(albedo_path),
        "normal": sha256_file(normal_path),
        "mask": sha256_file(mask_path),
        "emissive": sha256_file(emissive_path),
    }

    if spec.include_orm:
        orm_sheet = _pack_grid(orm_cells, cell_w, cell_h, cols, guard, (255, 255, 0))
        orm_path = prefix.parent / f"{prefix.name}_orm.png"
        Image.fromarray(orm_sheet, mode="RGB").save(orm_path)
        files["orm"] = orm_path.name
        file_sha["orm"] = sha256_file(orm_path)

    preview_name = None
    if render_preview:
        preview_path = prefix.parent / f"{prefix.name}_lit_preview.gif"
        # Pick the peak (largest opaque area) frame so VFX with empty anticipation frame 0 still preview richly.
        peak_idx = max(
            range(len(albedo_cells)),
            key=lambda i: int(np.count_nonzero(albedo_cells[i][:, :, 3] > 0)),
        )
        pr, pc = divmod(peak_idx, cols)
        py0, px0 = pr * cell_h, pc * cell_w
        render_lit_preview_gif(
            albedo_cells[peak_idx],
            normal_sheet[py0 : py0 + cell_h, px0 : px0 + cell_w],
            mask_sheet[py0 : py0 + cell_h, px0 : px0 + cell_w],
            emissive_sheet[py0 : py0 + cell_h, px0 : px0 + cell_w],
            spec,
            preview_path,
            steps=preview_steps,
            scale=preview_scale,
        )
        preview_name = preview_path.name
        files["lit_preview"] = preview_name

    paper2d_path = prefix.parent / f"{prefix.name}.paper2d.json"
    export_paper2d_json(frameset, albedo_path.name, guard, cols, paper2d_path)
    files["paper2d"] = paper2d_path.name

    frame_entries = []
    for idx, f in enumerate(frameset.frames):
        r, c = divmod(idx, cols)
        pv = frameset.frame_pivot(idx)
        frame_entries.append(
            {
                "index": idx,
                "cell_rect": [c * cell_w, r * cell_h, cell_w, cell_h],
                "ms": f.ms,
                "pivot": [pv[0], pv[1]],
                "cell_pivot": [pv[0] + guard, pv[1] + guard],
            }
        )

    raw_ase_name = None
    if export_raw_aseprite:
        from total_pixel.aseprite_io import export_frameset_to_aseprite
        raw_ase_path = prefix.parent / f"{prefix.name}.aseprite"
        export_frameset_to_aseprite(frameset, raw_ase_path, include_aux_layers=True)
        raw_ase_name = raw_ase_path.name

    manifest: dict[str, Any] = {
        "schema": "total-pixel.hd2d.v1",
        "pixel_scale": 1,
        "target_engine": spec.target_engine,
        "normal_convention": "directx_minus_y" if spec.target_engine == "ue5.9_ue6" else "opengl_plus_y",
        "style_name": style.name,
        "max_colors": style.palette.max_colors if style.palette is not None else None,
        "logical_size": [frameset.width, frameset.height],
        "cell_size": [cell_w, cell_h],
        "guard_px": guard,
        "cols": cols,
        "rows": rows,
        "texel_density_ppu": spec.texel_density_ppu,
        "sampling_mode": spec.sampling_mode,
        "camera_subpixel_offset_ready": True,
        "mip_policy": spec.mip_policy,
        "mirror_safe": spec.mirror_safe,
        "source_sha256": frameset.compute_sha256(),
        "raw_aseprite": raw_ase_name,
        "files": files,
        "file_sha256": file_sha,
        "tags": {k: [a, b] for k, (a, b) in frameset.tags.items()},
        "frames": frame_entries,
    }
    manifest_path = prefix.parent / f"{prefix.name}.hd2d.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {"manifest_path": str(manifest_path), "manifest": manifest}
