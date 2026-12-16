"""Tests for shared/review_sheet.py (diagnostic sheets + Pre-VLM sanity guards)."""

import json
from pathlib import Path

import numpy as np
from PIL import Image

import review_sheet


def _save_grad(path: Path, size=(200, 150)):
    w, h = size
    x = np.linspace(20, 220, w, dtype=np.uint8)
    y = np.linspace(30, 200, h, dtype=np.uint8)
    arr = np.stack([np.tile(x, (h, 1)), np.tile(y[:, None], (1, w)), np.full((h, w), 120, dtype=np.uint8)], axis=2)
    Image.fromarray(arr, mode="RGB").save(path)


def test_compare_sheet_grayscale_grid_and_width_cap(tmp_path: Path):
    ref = tmp_path / "ref.png"
    ren = tmp_path / "ren.png"
    _save_grad(ref, (800, 600))
    _save_grad(ren, (800, 600))
    out = tmp_path / "compare.png"
    rc = review_sheet.main([
        "--pair", f"3Q:{ref}:{ren}",
        "--grayscale", "--grid", "--height", "400", "--max-width", "1024",
        "--out", str(out),
    ])
    assert rc == 0
    with Image.open(out) as im:
        assert im.width <= 1024
        assert im.height > 400


def test_strip_sheet(tmp_path: Path):
    f1, f2, f3 = tmp_path / "f1.png", tmp_path / "f2.png", tmp_path / "f3.png"
    for p in (f1, f2, f3):
        _save_grad(p, (300, 200))
    out = tmp_path / "strip.png"
    rc = review_sheet.main([
        "--strip", f"f01:{f1}", "--strip", f"f14:{f2}", "--strip", f"f22:{f3}",
        "--cols", "3", "--grayscale", "--out", str(out),
    ])
    assert rc == 0
    with Image.open(out) as im:
        assert im.width <= 1024 and im.height > 200


def test_check_pbr_maps_pass_and_fail(tmp_path: Path, capsys):
    # Flat plastic / constant AO=1 / flat normal -> MUST FAIL
    flat_n = tmp_path / "flat_n.png"
    flat_orm = tmp_path / "flat_orm.png"
    flat_bc = tmp_path / "flat_bc.png"
    Image.new("RGB", (64, 64), (128, 128, 255)).save(flat_n)
    Image.new("RGB", (64, 64), (255, 128, 0)).save(flat_orm)
    Image.new("RGB", (64, 64), (100, 60, 30)).save(flat_bc)

    assert review_sheet.main(["--check-pbr-maps", "--normal", str(flat_n), "--orm", str(flat_orm), "--basecolor", str(flat_bc)]) == 1
    rep_fail = json.loads(capsys.readouterr().out)
    assert rep_fail["pass"] is False
    assert len(rep_fail["errors"]) == 4

    # Real textured maps -> MUST PASS
    real_n = tmp_path / "real_n.png"
    real_orm = tmp_path / "real_orm.png"
    real_bc = tmp_path / "real_bc.png"
    _save_grad(real_n, (64, 64))
    _save_grad(real_orm, (64, 64))
    _save_grad(real_bc, (64, 64))

    assert review_sheet.main(["--check-pbr-maps", "--normal", str(real_n), "--orm", str(real_orm), "--basecolor", str(real_bc)]) == 0
    rep_ok = json.loads(capsys.readouterr().out)
    assert rep_ok["pass"] is True


def test_check_pbr_maps_domain_profiles(tmp_path: Path, capsys):
    # env-trim: tileable Normal + Roughness without unique AO -> MUST PASS
    real_n = tmp_path / "trim_n.png"
    real_r = tmp_path / "trim_r.png"
    real_bc = tmp_path / "trim_bc.png"
    _save_grad(real_n, (64, 64))
    _save_grad(real_r, (64, 64))
    _save_grad(real_bc, (64, 64))
    assert review_sheet.main(["--check-pbr-maps", "--profile", "env-trim", "--normal", str(real_n), "--roughness", str(real_r), "--basecolor", str(real_bc)]) == 0
    assert json.loads(capsys.readouterr().out)["pass"] is True

    # char-anime: BaseColor + ILM + Face SDF WITHOUT Normal/AO -> MUST PASS
    ilm = tmp_path / "ilm.png"
    sdf_ok = tmp_path / "sdf_ok.png"
    sdf_flat = tmp_path / "sdf_flat.png"
    _save_grad(ilm, (64, 64))
    grad = np.tile(np.linspace(0, 255, 64, dtype=np.uint8), (64, 1))
    Image.fromarray(grad, mode="L").save(sdf_ok)
    Image.new("L", (64, 64), 128).save(sdf_flat)

    assert review_sheet.main(["--check-pbr-maps", "--profile", "char-anime", "--basecolor", str(real_bc), "--ilm", str(ilm), "--sdf", str(sdf_ok)]) == 0
    assert json.loads(capsys.readouterr().out)["pass"] is True

    # char-anime with flat SDF -> MUST FAIL
    assert review_sheet.main(["--check-pbr-maps", "--profile", "char-anime", "--basecolor", str(real_bc), "--sdf", str(sdf_flat)]) == 1
    assert json.loads(capsys.readouterr().out)["pass"] is False

    # char-realistic with flat thickness -> MUST FAIL
    flat_th = tmp_path / "flat_th.png"
    Image.new("L", (64, 64), 255).save(flat_th)
    real_orm = tmp_path / "real_orm.png"
    _save_grad(real_orm, (64, 64))
    assert review_sheet.main(["--check-pbr-maps", "--profile", "char-realistic", "--normal", str(real_n), "--orm", str(real_orm), "--thickness", str(flat_th)]) == 1
    assert json.loads(capsys.readouterr().out)["pass"] is False


def test_check_vfx_clip(tmp_path: Path, capsys):
    blown = tmp_path / "blown.png"
    arr = np.zeros((100, 100, 3), dtype=np.uint8)
    arr[20:80, 20:80] = 255  # 100% white-clipped ROI
    Image.fromarray(arr).save(blown)
    assert review_sheet.main(["--check-vfx-clip", str(blown), "--clip-threshold", "0.25"]) == 1
    assert json.loads(capsys.readouterr().out)["pass"] is False

    clean = tmp_path / "clean.png"
    arr2 = np.zeros((100, 100, 3), dtype=np.uint8)
    arr2[20:80, 20:80] = (200, 120, 40)
    arr2[45:55, 45:55] = 255  # small hot core (~3%)
    Image.fromarray(arr2).save(clean)
    assert review_sheet.main(["--check-vfx-clip", str(clean), "--clip-threshold", "0.25"]) == 0
    assert json.loads(capsys.readouterr().out)["pass"] is True


def test_nearest_resample_preserves_crisp_pixel_art(tmp_path: Path):
    src = tmp_path / "checker.png"
    arr = np.zeros((8, 8, 3), dtype=np.uint8)
    arr[0:4, 0:4] = (255, 0, 0)
    arr[4:8, 4:8] = (255, 0, 0)
    arr[0:4, 4:8] = (0, 0, 255)
    arr[4:8, 0:4] = (0, 0, 255)
    Image.fromarray(arr, mode="RGB").save(src)

    out_nearest = tmp_path / "strip_nearest.png"
    rc = review_sheet.main([
        "--strip", f"px:{src}",
        "--height", "64", "--resample", "nearest", "--out", str(out_nearest),
    ])
    assert rc == 0
    with Image.open(out_nearest) as im:
        crop = np.asarray(im.crop((8, 8 + 24, 8 + 64, 8 + 24 + 64)))
        unique = {tuple(int(v) for v in px) for px in crop.reshape(-1, 3)}
        assert unique == {(255, 0, 0), (0, 0, 255)}

