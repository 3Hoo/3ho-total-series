"""Tests for post-deformation HD-2D tangent normals (DX -Y / GL +Y), part clamping, QA, and performance."""

from __future__ import annotations

import json
import time

import numpy as np

from total_pixel.frames import Frame, FrameSet
from total_pixel.hd2d import (
    HD2DSpec,
    bake_hd2d_bundle,
    compute_tangent_normal,
    derive_volume_height,
    shade_with_light,
)
from total_pixel.qa import check_hd2d, render_review_board
from total_pixel.style import STYLE_PRESETS


def _make_dome_frame(size: int = 41, radius: float = 16.0) -> Frame:
    c = size // 2
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    dx = xx - c
    dy = yy - c
    r2 = dx * dx + dy * dy
    inside = r2 <= radius * radius
    h = np.where(inside, np.sqrt(np.maximum(0.0, radius * radius - r2)) / radius * 255.0, 0.0)
    rgba = np.zeros((size, size, 4), dtype=np.uint8)
    rgba[inside] = (180, 130, 96, 255)
    emit = np.zeros((size, size), dtype=np.uint8)
    emit[c - 1 : c + 2, c - 1 : c + 2] = 255
    return Frame(
        base=rgba,
        height=np.clip(np.round(h), 0, 255).astype(np.uint8),
        part_id=np.where(inside, 1, 0).astype(np.uint8),
        emit=emit,
        ms=100,
    )


def test_hemisphere_normal_dx_minus_y_vs_gl_plus_y():
    dome = _make_dome_frame(41, 16.0)
    c = 20
    d = 9

    dx_spec = HD2DSpec(target_engine="ue5.9_ue6", normal_strength=2.0)
    gl_spec = HD2DSpec(target_engine="godot", normal_strength=2.0)

    n_dx = compute_tangent_normal(dome, None, dx_spec)
    n_gl = compute_tangent_normal(dome, None, gl_spec)

    # Center points straight out (+Z)
    assert abs(int(n_dx[c, c, 0]) - 128) <= 1
    assert abs(int(n_dx[c, c, 1]) - 128) <= 1
    assert n_dx[c, c, 2] >= 254

    # Left faces -X (R < 128), Right faces +X (R > 128) in BOTH conventions
    assert n_dx[c, c - d, 0] < 100 and n_gl[c, c - d, 0] < 100
    assert n_dx[c, c + d, 0] > 156 and n_gl[c, c + d, 0] > 156

    # Top of dome (y = c - d): DX -Y -> G < 128; GL +Y -> G > 128
    assert n_dx[c - d, c, 1] < 100
    assert n_gl[c - d, c, 1] > 156

    # Bottom of dome (y = c + d): DX -Y -> G > 156; GL +Y -> G < 100
    assert n_dx[c + d, c, 1] > 156
    assert n_gl[c + d, c, 1] < 100

    # Background is exact neutral #8080FF
    assert tuple(n_dx[0, 0]) == (128, 128, 255)
    assert tuple(n_gl[0, 0]) == (128, 128, 255)

    # Relighting with top light (-Y screen) lights the top identically in DX and GL
    alb = dome.base
    mask = np.zeros((41, 41, 4), dtype=np.uint8)
    mask[alb[:, :, 3] > 0, 0] = 255
    em = np.zeros((41, 41, 3), dtype=np.uint8)
    lit_dx = shade_with_light(alb, n_dx, mask, em, dx_spec, (0.0, -1.0, 0.35))
    lit_gl = shade_with_light(alb, n_gl, mask, em, gl_spec, (0.0, -1.0, 0.35))
    assert lit_dx[c - d, c].mean() > lit_dx[c + d, c].mean()
    assert lit_gl[c - d, c].mean() > lit_gl[c + d, c].mean()
    assert np.max(np.abs(lit_dx.astype(int) - lit_gl.astype(int))) <= 2


def test_part_id_boundary_clamping_zero_cross_bleed():
    # Two adjacent flat parts with drastically different heights (20 vs 240).
    # Strict part_id clamping must keep normals perfectly flat (128, 128, 255) along the seam!
    rgba = np.full((16, 16, 4), (160, 160, 160, 255), dtype=np.uint8)
    height = np.zeros((16, 16), dtype=np.uint8)
    part_id = np.zeros((16, 16), dtype=np.uint8)
    height[:, :8] = 20
    part_id[:, :8] = 1
    height[:, 8:] = 240
    part_id[:, 8:] = 2

    frame = Frame(base=rgba, height=height, part_id=part_id)
    n = compute_tangent_normal(frame, None, HD2DSpec(target_engine="ue5.9_ue6", normal_strength=3.0))
    assert np.all(n == np.array([128, 128, 255], dtype=np.uint8))

    # Auto volume height also inflates islands independently
    vh = derive_volume_height(rgba[:, :, 3] > 0, part_id)
    assert vh[8, 7] < vh[8, 4]  # seam pixel is an edge of part 1, not interior of whole sheet
    assert vh[8, 8] < vh[8, 11]


def test_hd2d_bundle_check_and_negative_detection(tmp_path):
    dome = _make_dome_frame(41, 14.0)
    f2 = dome.copy()
    f2.ms = 150
    fs = FrameSet(frames=[dome, f2], width=41, height=41, pivot=(20, 36), tags={"pulse": (0, 1)})
    style = STYLE_PRESETS["octopath_hd2d"]
    spec = HD2DSpec(target_engine="ue5.9_ue6", guard_px=2, include_orm=True)
    res = bake_hd2d_bundle(fs, tmp_path / "relic", style=style, spec=spec)

    mp = res["manifest_path"]
    report = check_hd2d(mp)
    assert report["ok"], report
    assert report["normal_length_range"][0] >= 0.95
    assert report["normal_length_range"][1] <= 1.05

    # Paper2D GCD timing check: gcd(100, 150) == 50ms -> 20 fps, runs [2, 3]
    p2d_path = tmp_path / "relic.paper2d.json"
    p2d_report = check_hd2d(p2d_path)
    assert p2d_report["ok"], p2d_report
    assert p2d_report["gcd_ms"] == 50
    assert p2d_report["total_frame_runs"] == 5

    # Review board renders cleanly
    board = render_review_board(mp, tmp_path / "review.png", zoom=3)
    assert board.is_file()

    # Negative test: corrupt normal background pixel and verify check_hd2d catches it
    data = json.loads((tmp_path / "relic.hd2d.json").read_text(encoding="utf-8"))
    from PIL import Image
    norm_path = tmp_path / data["files"]["normal"]
    arr = np.asarray(Image.open(norm_path).convert("RGB"), dtype=np.uint8).copy()
    arr[0, 0] = (0, 0, 0)
    Image.fromarray(arr, mode="RGB").save(norm_path)
    bad_report = check_hd2d(mp)
    assert not bad_report["ok"]
    assert any("sha256 mismatch" in e for e in bad_report["errors"])

    # Update sha to also verify the semantic normal check catches #000000 background
    from total_pixel.hd2d import sha256_file
    data["file_sha256"]["normal"] = sha256_file(norm_path)
    (tmp_path / "relic.hd2d.json").write_text(json.dumps(data), encoding="utf-8")
    bad_report2 = check_hd2d(mp)
    assert not bad_report2["ok"]
    assert any("not neutral" in e for e in bad_report2["errors"])


def test_hd2d_bake_performance_16x64(tmp_path):
    base_frame = _make_dome_frame(64, 24.0)
    frames = [base_frame.copy() for _ in range(16)]
    fs = FrameSet(frames=frames, width=64, height=64, pivot=(32, 58))
    style = STYLE_PRESETS["crosscode_16bit"]
    spec = HD2DSpec(target_engine="ue5.9_ue6", guard_px=2)

    t0 = time.perf_counter()
    res = bake_hd2d_bundle(fs, tmp_path / "perf", style=style, spec=spec, render_preview=True, preview_steps=24, preview_scale=4)
    elapsed = time.perf_counter() - t0

    assert check_hd2d(res["manifest_path"])["ok"]
    assert elapsed < 2.0, f"16x64 HD-2D bake + 24-step GIF took {elapsed:.3f}s (budget < 2.0s)"
