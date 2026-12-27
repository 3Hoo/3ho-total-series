"""Tests for canonical FrameSet contracts and vectorized pixel-art style engine."""

from __future__ import annotations

import numpy as np
import pytest

from total_pixel.frames import Frame, FrameSet, PROJECTION_PRESETS, SliceSpec
from total_pixel.style import (
    DitherSpec,
    OutlineSpec,
    PaletteSpec,
    PixelStyleSpec,
    STYLE_PRESETS,
    apply_edge_bleed,
    apply_style_frame,
    apply_style_frameset,
)


def _make_sample_sprite(w: int = 24, h: int = 24) -> Frame:
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = w // 2, h // 2
    rad = max(3, min(w, h) // 3 - 1)
    body = ((xx - cx) ** 2 + (yy - cy) ** 2) <= rad * rad
    rgba[body, 0] = np.clip(90 + (xx[body] - (cx - rad)) * 8, 0, 255)
    rgba[body, 1] = np.clip(140 + (yy[body] - (cy - rad)) * 6, 0, 255)
    rgba[body, 2] = 165
    rgba[body, 3] = 200  # semi-opaque to test hard alpha thresholding
    # Add a soft halo pixel below threshold
    rgba[1, 1] = (200, 100, 50, 40)
    # Add an isolated stray opaque pixel
    rgba[h - 3, w - 3] = (255, 0, 0, 255)
    part_id = np.where(body, np.where(yy < cy, 1, 2), 0).astype(np.uint8)
    height = np.where(body, np.clip(220 - np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) * 20, 0, 255), 0).astype(np.uint8)
    emit = np.zeros((h, w), dtype=np.uint8)
    emit[cy - 1 : cy + 1, cx - 1 : cx + 1] = 255
    return Frame(base=rgba, height=height, part_id=part_id, emit=emit, ms=120)


def test_frameset_snapshot_roundtrip_and_sha256_determinism(tmp_path):
    f0 = _make_sample_sprite()
    f1 = f0.copy()
    f1.ms = 80
    fs = FrameSet(
        frames=[f0, f1],
        width=24,
        height=24,
        pivot=(12, 22),
        tags={"idle": (0, 0), "step": (1, 1)},
        projection=PROJECTION_PRESETS["topdown_8way"],
    )
    snap = fs.save_snapshot(tmp_path / "snap")
    loaded = FrameSet.load_snapshot(snap)
    assert loaded.source_sha256 == fs.source_sha256
    assert loaded.tags == fs.tags
    assert loaded.pivot == fs.pivot
    assert loaded.projection == fs.projection
    assert [f.ms for f in loaded.frames] == [120, 80]
    assert np.array_equal(loaded.frames[0].base, fs.frames[0].base)
    assert np.array_equal(loaded.frames[0].height, fs.frames[0].height)
    assert np.array_equal(loaded.frames[0].part_id, fs.frames[0].part_id)
    assert np.array_equal(loaded.frames[0].emit, fs.frames[0].emit)


def test_frameset_ingest_grid_and_to_sheet_guard():
    f0 = _make_sample_sprite(16, 16)
    f1 = _make_sample_sprite(16, 16)
    fs = FrameSet(frames=[f0, f1], width=16, height=16, pivot=(8, 15))
    sheet = fs.to_sheet("base", cols=2, guard_px=2, edge_bleed=True)
    assert sheet.shape == (20, 40, 4)
    # Guard rows remain alpha=0
    assert np.all(sheet[:2, :, 3] == 0)
    assert np.all(sheet[-2:, :, 3] == 0)
    re = FrameSet.ingest_grid(fs.to_sheet("base", cols=2), 16, 16, cols=2, frame_count=2)
    assert len(re.frames) == 2
    assert np.array_equal(re.frames[0].base, f0.base)


def test_slice_spec_validation():
    spec = SliceSpec(bounds=(4, 4, 32, 32), border=(6, 6, 6, 6), content=(8, 8, 8, 8))
    assert spec.normalized().bounds == (0, 0, 32, 32)
    umg = spec.unreal_umg_margin()
    assert pytest.approx(umg["left"]) == 6 / 32
    with pytest.raises(ValueError):
        SliceSpec(bounds=(0, 0, 12, 12), border=(6, 2, 6, 2), content=(2, 2, 2, 2))
    with pytest.raises(ValueError):
        SliceSpec(bounds=(0, 0, 16, 16), border=(2, 2, 2, 2), content=(2, 2, 2, 2), mode="invalid")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_mode", ["floyd", "floyd_steinberg", "atkinson", "error_diffusion"])
def test_dither_rejects_error_diffusion(bad_mode: str):
    with pytest.raises(ValueError, match="error-diffusion"):
        DitherSpec(mode=bad_mode)  # type: ignore[arg-type]


def test_hue_shifted_ramp_and_edge_bleed():
    ramp = PaletteSpec.build_hue_shifted_ramp("#4d8be6", steps=5)
    assert len(ramp) == 5
    # Shadows darker than highlights
    assert sum(ramp[0]) < sum(ramp[2]) < sum(ramp[4])

    rgba = np.zeros((8, 8, 4), dtype=np.uint8)
    rgba[3:5, 3:5] = (220, 120, 40, 255)
    bled = apply_edge_bleed(rgba, passes=2)
    # Adjacent transparent pixel gains RGB while staying alpha=0
    assert bled[2, 3, 3] == 0
    assert tuple(bled[2, 3, :3]) == (220, 120, 40)
    assert tuple(bled[3, 3]) == (220, 120, 40, 255)


def test_protected_outline_integrity_and_all_style_presets():
    frame = _make_sample_sprite()
    assert set(STYLE_PRESETS) == {
        "crosscode_16bit",
        "maplestory_sd",
        "dnf_action",
        "octopath_hd2d",
        "celeste_crisp",
        "metal_slug_shaded",
    }
    for name, style in STYLE_PRESETS.items():
        styled_rgba, omask = apply_style_frame(frame, style)
        # Hard alpha strictly 0 or 255
        alpha = styled_rgba[:, :, 3]
        assert np.all((alpha == 0) | (alpha == 255)), f"non-hard alpha in {name}"
        # Outline must be fully opaque and contiguous (no dither holes in outline)
        ob = omask > 0
        assert ob.any(), f"expected outline pixels in {name}"
        assert np.all(alpha[ob] == 255), f"broken outline alpha in {name}"
        if style.de_stray:
            assert styled_rgba[21, 21, 3] == 0, f"stray pixel not removed in {name}"

    # Verify fixed black outline pixels are exact (no dither mixing)
    black_style = PixelStyleSpec(
        name="black_test",
        outline=OutlineSpec(mode="black", color=(10, 12, 14), connectivity=4, placement="outside"),
        palette=PaletteSpec.from_hex(["#ff0000", "#880000", "#ff8888"]),
        dither=DitherSpec(mode="bayer4", strength=0.45),
        edge_bleed=False,
    )
    out_rgba, out_mask = apply_style_frame(frame, black_style)
    assert np.all(out_rgba[out_mask > 0, :3] == (10, 12, 14))

    fs = FrameSet(frames=[frame], width=24, height=24, pivot=(12, 22))
    sfs, masks = apply_style_frameset(fs, black_style)
    assert len(sfs.frames) == 1 and len(masks) == 1
