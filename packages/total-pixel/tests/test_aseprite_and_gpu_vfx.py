"""Tests for native .aseprite raw-asset IO, GPU GLSL 330 VFX/noise, Blender VFX, and MIT adapters."""

from __future__ import annotations

import ast
import json

import numpy as np
from PIL import Image
import pytest

from total_pixel.adapters import MaterialMakerAdapter, PixelComposerAdapter, PixelFXAdapter
from total_pixel.aseprite_io import (
    export_frameset_to_aseprite,
    import_aseprite_to_frameset,
    read_aseprite_slice,
)
from total_pixel.blender_vfx import BlenderVFXSpec, generate_blender_vfx_script
from total_pixel.frames import Frame, FrameSet, SliceSpec
from total_pixel.gpu_vfx import GPU_VFX_PRESETS, render_glsl_seamless_noise, render_glsl_vfx_frameset
from total_pixel.hd2d import HD2DSpec, bake_hd2d_bundle
from total_pixel.qa import check_hd2d
from total_pixel.tileset import seamless_edge_score


def test_native_aseprite_raw_roundtrip_aux_tags_slice_and_human_edit(tmp_path):
    from aseprite import ColorMode, Pixels, Sprite

    b0 = np.zeros((16, 16, 4), dtype=np.uint8)
    b0[4:12, 4:12] = (120, 180, 220, 255)
    b1 = np.zeros((16, 16, 4), dtype=np.uint8)
    b1[3:11, 5:13] = (220, 140, 100, 255)
    h0 = np.where(b0[:, :, 3] > 0, 200, 0).astype(np.uint8)
    p0 = np.where(b0[:, :, 3] > 0, 3, 0).astype(np.uint8)
    e0 = np.zeros((16, 16), dtype=np.uint8)
    e0[7:9, 7:9] = 255
    n0 = np.full((16, 16, 3), (128, 128, 255), dtype=np.uint8)
    n0[4:12, 4:12] = (140, 110, 250)

    fs = FrameSet(
        frames=[
            Frame(base=b0, height=h0, part_id=p0, emit=e0, normal_3d=n0, ms=80),
            Frame(base=b1, height=h0, part_id=p0, emit=e0, normal_3d=n0, ms=120),
        ],
        width=16,
        height=16,
        pivot=(8, 15),
        tags={"idle": (0, 0), "swing": (0, 1)},
    )
    sl_spec = SliceSpec(bounds=(0, 0, 16, 16), border=(4, 4, 4, 4), content=(4, 4, 4, 4), pivot=(8, 8))
    ase_path = export_frameset_to_aseprite(fs, tmp_path / "hero.aseprite", slice_spec=sl_spec, include_aux_layers=True)
    assert ase_path.is_file()

    # Simulate human editing a new visible layer while keeping hidden `_` aux layers untouched
    sp = Sprite.open(ase_path)
    polish = sp.add_layer("Human_Detail")
    overlay = np.zeros((16, 16, 4), dtype=np.uint8)
    overlay[1, 1] = (255, 255, 0, 255)
    sp.frames[0].set_cel(polish, Pixels(16, 16, bytearray(overlay.tobytes()), ColorMode.RGBA))
    sp.save(ase_path)

    re = import_aseprite_to_frameset(ase_path)
    assert re.pivot == (8, 15)
    assert re.tags == {"idle": (0, 0), "swing": (0, 1)}
    assert [f.ms for f in re.frames] == [80, 120]
    assert tuple(re.frames[0].base[1, 1]) == (255, 255, 0, 255)
    assert tuple(re.frames[0].base[6, 6]) == (120, 180, 220, 255)
    assert int(re.frames[0].height[6, 6]) == 200
    assert int(re.frames[0].part_id[6, 6]) == 3
    assert int(re.frames[0].emit[7, 7]) == 255
    assert tuple(re.frames[0].normal_3d[6, 6]) == (140, 110, 250)

    loaded_slice = read_aseprite_slice(ase_path)
    assert loaded_slice is not None
    assert loaded_slice.border == (4, 4, 4, 4)


def test_gpu_glsl_vfx_presets_determinism_and_hd2d(tmp_path):
    assert len(GPU_VFX_PRESETS) == 6
    p0 = GPU_VFX_PRESETS["crosscode_plasma_slash"]
    fs1 = render_glsl_vfx_frameset(p0.spec, p0.fragment_body)
    fs2 = render_glsl_vfx_frameset(p0.spec, p0.fragment_body)
    assert fs1.source_sha256 == fs2.source_sha256

    for preset in GPU_VFX_PRESETS.values():
        fs = render_glsl_vfx_frameset(preset.spec, preset.fragment_body)
        res = bake_hd2d_bundle(
            fs,
            tmp_path / preset.id,
            style=preset.style,
            spec=HD2DSpec(target_engine="ue5.9_ue6", guard_px=2, normal_strength=preset.normal_strength),
            render_preview=False,
            export_raw_aseprite=True,
        )
        rep = check_hd2d(res["manifest_path"])
        assert rep["ok"], (preset.id, rep)
        assert (tmp_path / f"{preset.id}.aseprite").is_file()


@pytest.mark.parametrize("mode", ["voronoi_stone", "water_caustics", "fbm_moss"])
def test_gpu_glsl_seamless_noise_wrap_continuity(mode: str):
    f_arr, u8_arr = render_glsl_seamless_noise(32, mode=mode, seed=5, cells=4)
    assert f_arr.shape == (32, 32) and u8_arr.dtype == np.uint8
    # True periodic wrap check: border 1px delta must match interior 1px delta (no seam jump!)
    arr = f_arr.astype(np.float32)
    h_border = float(np.mean(np.abs(arr[:, 0] - arr[:, -1])))
    h_inner = float(np.mean(np.abs(arr[:, 1:] - arr[:, :-1])))
    v_border = float(np.mean(np.abs(arr[0, :] - arr[-1, :])))
    v_inner = float(np.mean(np.abs(arr[1:, :] - arr[:-1, :])))
    assert abs(h_border - h_inner) < 0.08, f"{mode} horizontal seam jump: border={h_border:.3f} vs inner={h_inner:.3f}"
    assert abs(v_border - v_inner) < 0.08, f"{mode} vertical seam jump: border={v_border:.3f} vs inner={v_inner:.3f}"
    assert seamless_edge_score(np.stack([u8_arr, u8_arr, u8_arr], axis=-1)) > 0.78


def test_blender_vfx_script_ast_and_mit_adapters(tmp_path):
    script = generate_blender_vfx_script(BlenderVFXSpec(out_dir="out/vfx", width=64, height=64, frames=4))
    assert ast.parse(script) is not None
    assert "TP_VFX_Normal" in script

    # Material Maker .ptex writer + synthetic map ingest
    ptex = MaterialMakerAdapter.write_ptex_noise_graph(tmp_path / "noise.ptex", seed=3, scale=5)
    parsed = json.loads(ptex.read_text(encoding="utf-8"))
    assert parsed["nodes"][0]["type"] == "fbm"
    mm_out = tmp_path / "mm_maps"
    mm_out.mkdir()
    Image.fromarray(np.full((16, 16, 4), (100, 120, 140, 255), dtype=np.uint8)).save(mm_out / "mat_albedo.png")
    Image.fromarray(np.full((16, 16), 180, dtype=np.uint8)).save(mm_out / "mat_height.png")
    mm_fs = MaterialMakerAdapter.ingest_material_maker_maps(mm_out)
    assert mm_fs.width == 16 and mm_fs.has_channel("height")

    # pixelfx / spritefx synthetic ingest
    sheet = np.zeros((16, 32, 4), dtype=np.uint8)
    sheet[:, :16] = (255, 128, 64, 255)
    sheet[:, 16:] = (64, 192, 255, 255)
    sp_path = tmp_path / "fx.png"
    Image.fromarray(sheet).save(sp_path)
    meta_path = tmp_path / "fx.json"
    meta_path.write_text(
        json.dumps(
            {
                "frames": [
                    {"frame": {"x": 0, "y": 0, "w": 16, "h": 16}, "duration": 50},
                    {"frame": {"x": 16, "y": 0, "w": 16, "h": 16}, "duration": 70},
                ],
                "meta": {"frameTags": [{"name": "hit", "from": 0, "to": 1}]},
            }
        ),
        encoding="utf-8",
    )
    pfx_fs = PixelFXAdapter.ingest_pixelfx_sheet(sp_path, meta_path)
    assert len(pfx_fs.frames) == 2 and pfx_fs.tags == {"hit": (0, 1)}

    # Pixel Composer snapshot adapter round-trip
    snap = PixelComposerAdapter.export_for_pixel_composer(pfx_fs, tmp_path / "pc_snap")
    assert PixelComposerAdapter.ingest_from_pixel_composer(snap).source_sha256 == pfx_fs.source_sha256


def test_hd2d_lit_preview_picks_peak_frame_and_video_export(tmp_path):
    from total_pixel.style import STYLE_PRESETS
    from total_pixel.video import export_hd2d_manifest_animation

    empty = np.zeros((24, 24, 4), dtype=np.uint8)
    full = np.zeros((24, 24, 4), dtype=np.uint8)
    full[4:20, 4:20] = (180, 120, 80, 255)
    fs = FrameSet(
        frames=[Frame(base=empty, ms=60), Frame(base=full, ms=80), Frame(base=empty, ms=60)],
        width=24,
        height=24,
        pivot=(12, 20),
    )
    res = bake_hd2d_bundle(fs, tmp_path / "peak_fx", style=STYLE_PRESETS["crosscode_16bit"], spec=HD2DSpec(guard_px=2))
    gif_path = tmp_path / res["manifest"]["files"]["lit_preview"]
    assert gif_path.stat().st_size > 2000  # non-blank preview picked frame 1 instead of empty frame 0!

    out_gif = export_hd2d_manifest_animation(res["manifest_path"], tmp_path / "anim.gif", scale=2, loops=2)
    assert out_gif.is_file() and out_gif.stat().st_size > 500
    out_mp4 = export_hd2d_manifest_animation(res["manifest_path"], tmp_path / "anim.mp4", scale=4, loops=3)
    assert out_mp4.is_file() and out_mp4.stat().st_size > 1500
