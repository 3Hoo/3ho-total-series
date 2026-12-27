"""Offline unit tests for Pixel Composer portable bridge (no GUI launch in CI)."""

from __future__ import annotations

import numpy as np
import pytest

from total_pixel.hd2d import HD2DSpec, bake_hd2d_bundle
from total_pixel.pxc_bridge import PXC_VFX_PRESETS, derive_vfx_channels, import_pxc_modules, resolve_pxc_mcp_src
from total_pixel.qa import check_hd2d
from total_pixel.style import STYLE_PRESETS


def test_pxc_vfx_presets_registered():
    assert set(PXC_VFX_PRESETS) == {
        "dnf_hellfire_burst",
        "maplestory_starlight_pillar",
        "crosscode_frost_spikes",
        "metalslug_volumetric_blast",
    }


def test_derive_vfx_channels_and_hd2d_bake(tmp_path):
    # Synthetic 2-frame 32x32 sheet: dim outer smoke + bright hot core
    sheet = np.zeros((32, 64, 4), dtype=np.uint8)
    sheet[8:24, 8:24] = (90, 80, 82, 200)  # frame 0 smoke
    sheet[13:19, 13:19] = (255, 245, 210, 255)  # frame 0 bright core
    sheet[10:22, 42:54] = (180, 80, 40, 220)  # frame 1 ember

    fs = derive_vfx_channels(sheet, 32, 32, 2, alpha_threshold=56, emit_luma_threshold=215, ms=83, pivot=(16, 28), cols=2)
    assert len(fs.frames) == 2
    assert fs.has_channel("height") and fs.has_channel("emit") and fs.has_channel("part_id")
    # Dark smoke must NOT emit; bright core must emit strongly
    assert int(fs.frames[0].emit[9, 9]) == 0
    assert int(fs.frames[0].emit[16, 16]) > 180
    assert int(fs.frames[0].part_id[16, 16]) == 2
    assert int(fs.frames[0].part_id[9, 9]) == 1

    res = bake_hd2d_bundle(
        fs,
        tmp_path / "pxc_synth",
        style=STYLE_PRESETS["dnf_action"],
        spec=HD2DSpec(target_engine="ue5.9_ue6", guard_px=2, cols=2),
        render_preview=True,
        export_raw_aseprite=True,
    )
    assert check_hd2d(res["manifest_path"])["ok"]
    assert (tmp_path / "pxc_synth.aseprite").is_file()


def test_resolve_pxc_mcp_src_portable_missing(monkeypatch, tmp_path):
    monkeypatch.delenv("PXC_MCP_SRC", raising=False)
    monkeypatch.delenv("PXC_MCP_DIR", raising=False)
    assert resolve_pxc_mcp_src(tmp_path / "does_not_exist") is None
    # Verify graceful error message if not already importable
    try:
        import pixel_composer_mcp  # noqa: F401
    except ImportError:
        with pytest.raises(ImportError, match="PXC_MCP_DIR"):
            import_pxc_modules(tmp_path / "does_not_exist")
