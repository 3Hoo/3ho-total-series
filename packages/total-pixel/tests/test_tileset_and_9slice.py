"""Tests for cardinal16/blob47 autotiles, synchronized gutters, and bit-exact UI 9-Slice baking."""

from __future__ import annotations

import numpy as np

from total_pixel.frames import SliceSpec
from total_pixel.hd2d import HD2DSpec
from total_pixel.nine_slice import bake_9slice_bundle, compose_9slice, verify_4corner_exact
from total_pixel.qa import check_hd2d, render_review_board
from total_pixel.style import PaletteSpec, STYLE_PRESETS
from total_pixel.tileset import (
    BLOB47_MASKS,
    CARDINAL16_MASKS,
    bake_tileset_bundle,
    build_autotile_sheet,
    make_offset_preview,
    resolve_autotile_grid,
    seamless_edge_score,
)


def test_autotile_mask_counts_and_resolution():
    assert len(CARDINAL16_MASKS) == 16
    assert len(BLOB47_MASKS) == 47
    assert len(set(BLOB47_MASKS)) == 47

    grid = np.array(
        [
            [1, 1, 1, 0],
            [1, 1, 1, 0],
            [1, 1, 0, 0],
            [0, 0, 0, 1],
        ],
        dtype=np.uint8,
    )
    c16 = resolve_autotile_grid(grid, "cardinal16")
    b47 = resolve_autotile_grid(grid, "blob47")
    assert c16[3, 3] == 0  # isolated tile
    assert b47[3, 3] == 0
    assert c16[0, 3] == -1 and b47[0, 3] == -1
    assert c16[1, 1] == 15  # fully surrounded cardinally
    # Center (1,1) has N,E,S,W,NE,NW,SW but NOT SE (2,2 is 0) -> distinct from full 255 index 46
    assert 0 <= b47[1, 1] < 46


def test_build_and_bake_tileset_bundle_gutters(tmp_path):
    ramp = PaletteSpec.build_hue_shifted_ramp("#5c9ca6", steps=5)
    style = STYLE_PRESETS["crosscode_16bit"]
    spec = HD2DSpec(target_engine="ue5.9_ue6", include_orm=True)

    for layout, expected_count in (("cardinal16", 16), ("blob47", 47)):
        fs = build_autotile_sheet(16, ramp, layout=layout, style=None, seed=7, wall_front_ratio=0.35)
        assert len(fs.frames) == expected_count
        full_tile = fs.frames[-1].base[:, :, :3]
        assert seamless_edge_score(full_tile) > 0.85
        offset = make_offset_preview(full_tile)
        assert offset.shape == full_tile.shape

        res = bake_tileset_bundle(fs, tmp_path / f"ts_{layout}", layout=layout, style=style, spec=spec, gutter_px=2)
        report = check_hd2d(res["manifest_path"])
        assert report["ok"], report
        assert report["tile_count"] == expected_count

    board = render_review_board(tmp_path / "ts_blob47.tileset.json", tmp_path / "ts_review.png")
    assert board.is_file()


def _make_9slice_panel(dither_center: bool = True) -> np.ndarray:
    # 48x48 padded canvas containing a 32x32 panel at (8,8)
    canvas = np.zeros((48, 48, 4), dtype=np.uint8)
    panel = np.zeros((32, 32, 4), dtype=np.uint8)
    panel[:, :] = (40, 46, 68, 255)
    # 2px outer frame
    panel[:2, :] = (210, 175, 110, 255)
    panel[-2:, :] = (120, 92, 58, 255)
    panel[:, :2] = (190, 155, 96, 255)
    panel[:, -2:] = (110, 84, 52, 255)
    # Distinctive corner rivets inside 6x6 borders
    panel[2:5, 2:5] = (255, 232, 168, 255)
    panel[2:5, -5:-2] = (240, 200, 130, 255)
    panel[-5:-2, 2:5] = (180, 120, 90, 255)
    panel[-5:-2, -5:-2] = (150, 95, 72, 255)
    if dither_center:
        # 2x2 Bayer checkerboard inside center
        for y in range(6, 26):
            for x in range(6, 26):
                panel[y, x] = (54, 64, 92, 255) if (x + y) % 2 == 0 else (40, 46, 68, 255)
    canvas[8:40, 8:40] = panel
    return canvas


def test_9slice_scale_and_repeat_corner_exactness(tmp_path):
    img = _make_9slice_panel(dither_center=True)

    # Repeat mode preserves periodic checkerboard (no stretched bars!)
    spec_rep = SliceSpec(bounds=(8, 8, 32, 32), border=(6, 6, 6, 6), content=(8, 8, 8, 8), mode="repeat", repeat_period=(2, 2))
    res_rep = bake_9slice_bundle(img, spec_rep, tmp_path / "panel_repeat")
    rep_report = check_hd2d(res_rep["manifest_path"])
    assert rep_report["ok"], rep_report

    master = img[8:40, 8:40]
    wide = compose_9slice(master, spec_rep.normalized(), (240, 72))
    assert verify_4corner_exact(master, wide, spec_rep.border)
    # Checkerboard center must alternate pixel-by-pixel horizontally (not stretched)
    row = wide[20, 10:30, :3]
    diffs = np.any(row[1:] != row[:-1], axis=-1)
    assert np.all(diffs), "repeat mode stretched checkerboard instead of tiling"

    # Scale mode also keeps 4 corners 0px exact
    spec_scl = SliceSpec(bounds=(8, 8, 32, 32), border=(6, 6, 6, 6), content=(8, 8, 8, 8), mode="scale")
    res_scl = bake_9slice_bundle(img, spec_scl, tmp_path / "panel_scale")
    assert check_hd2d(res_scl["manifest_path"])["ok"]
    assert res_scl["manifest"]["bounds"] == [0, 0, 32, 32]
    assert res_scl["manifest"]["source_bounds"] == [8, 8, 32, 32]

    board = render_review_board(res_rep["manifest_path"], tmp_path / "ns_review.png", zoom=3)
    assert board.is_file()
